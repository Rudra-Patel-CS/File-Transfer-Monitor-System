"""Turns raw watchdog notifications into file-transfer events.

The operating system only says "created", "modified", "deleted" or "renamed". It never says "copied", and on
Windows a move between folders is reported as an unrelated delete and create. The engine keeps an index of every
monitored file with its hashes and works the transfer out from that:

  new file whose content matches an indexed file              -> COPY
  same, and the original disappeared around the same time     -> MOVE
  new file with a sensitive file's name but other content     -> COPY/MOVE with a hash MISMATCH
  destination is a cloud-synced folder                        -> UPLOAD
  browser download mark or a finished .part/.crdownload file  -> DOWNLOAD
"""
import logging
import os
import queue
import threading
import time

from . import platforms as pf
from .hashing import FileChanged, hash_file
from .policy import OUTBOUND_ROLES, Policy

log = logging.getLogger("ftms.engine")

PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload")
TEMP = (".tmp", ".temp", ".swp", ".swx", "~")

SETTLE = 1.0            # a file must be quiet this long before it is hashed
TEMP_SETTLE = 3.0
MOVE_WINDOW = 3.0       # how long a delete waits for a matching create
MOVE_WINDOW_MAX = 20.0  # ... while other files are still being written
UPGRADE_WINDOW = 15.0   # a delete this soon after a copy makes the copy a move
RETRY_LIMIT = 900.0     # give up on a file that stays locked
MERGE_WINDOW = 60.0     # alerts of one group within this time are merged


def is_temp(path):
    n = os.path.basename(path).lower()
    return n.endswith(TEMP) or n.startswith("~$") or n.startswith(".~lock") or n.startswith("~wr")


def is_partial(path):
    return path.lower().endswith(PARTIAL)


class Engine:
    def __init__(self, db, policy=None, data_dir=None):
        self.db = db
        self.policy = policy or Policy(db)
        self.data_dir = data_dir
        self.lock = threading.RLock()
        self.raw = queue.Queue()
        self.writes = {}     # key -> {path, first, last, created, partial}
        self.deletes = {}    # key -> {row, ts}
        self.parked = {}     # original key -> {row, tmp, ts}   (editor "save via temp file")
        self.recent_copies = {}  # source key -> [(event id, ts)]
        self.recent_access = {}  # path key -> (info, ts)
        self.seen_by = {}    # path key -> (info, ts)  process seen holding the file while it was written
        self.attr_queue = queue.Queue(maxsize=500)
        self.roots = []
        self.stop_flag = threading.Event()
        self.threads = []
        self.on_events_lost = None
        self.reload_roots()

    # --- lifecycle ---------------------------------------------------------------
    def start(self):
        for target in (self._loop, self._attribution_loop):
            t = threading.Thread(target=target, daemon=True, name=f"ftms{target.__name__}")
            t.start()
            self.threads.append(t)

    def stop(self):
        self.stop_flag.set()
        for t in self.threads:
            t.join(5)

    def reload_roots(self):
        self.roots = self.db.all("SELECT * FROM roots WHERE enabled=1")

    def zone(self, path):
        best = None
        for r in self.roots:
            if pf.is_within(path, r["path"]) and (best is None or len(r["path"]) > len(best["path"])):
                best = r
        if best:
            return best["role"], best
        return ("network" if pf.looks_like_network(path) else "unmonitored"), None

    # --- intake (called from watchdog threads, so it must be quick) -----------------------
    def submit(self, kind, src, dst=None, is_dir=False):
        self.raw.put((kind, pf.norm(src), pf.norm(dst) if dst else None, is_dir, time.time()))
        if kind in ("created", "modified") and not is_dir:
            try:
                self.attr_queue.put_nowait(pf.norm(src))
            except queue.Full:
                pass  # attribution is best effort

    def _attribution_loop(self):
        own = os.getpid()
        while not self.stop_flag.is_set():
            try:
                paths = {self.attr_queue.get(timeout=0.5)}
            except queue.Empty:
                continue
            while len(paths) < 64:
                try:
                    paths.add(self.attr_queue.get_nowait())
                except queue.Empty:
                    break
            now = time.time()
            paths = [p for p in paths if pf.key(p) not in self.seen_by and not self._skip(p)]
            try:
                found = pf.open_files_map(paths) if paths else {}
            except Exception:
                log.exception("process lookup failed")
                continue
            for p, pids in found.items():
                info = next((i for i in (pf.process_info(x) for x in pids if x != own) if i), None)
                if info:
                    self.seen_by[pf.key(p)] = (info, now)
            for store in (self.seen_by, self.recent_access):
                for k in [k for k, (_, ts) in list(store.items()) if ts < now - 60]:
                    store.pop(k, None)

    def _skip(self, path):
        return (self.data_dir and pf.is_within(path, self.data_dir)) or self.policy.ignored(path)

    def _loop(self):
        while not self.stop_flag.is_set():
            try:
                self.tick(block=0.2)
            except Exception:
                log.exception("event processing failed")

    def tick(self, block=0.0, now=None):
        batch = []
        try:
            batch.append(self.raw.get(timeout=block) if block else self.raw.get_nowait())
            while len(batch) < 5000:
                batch.append(self.raw.get_nowait())
        except queue.Empty:
            pass
        for item in batch:
            try:
                with self.lock:
                    self._intake(*item)
            except Exception:
                log.exception("could not process %s", item[:3])
        self._settle(now or time.time())

    def idle(self):
        return self.raw.empty() and not (self.writes or self.deletes or self.parked)

    # --- index -------------------------------------------------------------------
    def row(self, path):
        return self.db.one("SELECT * FROM file_index WHERE key=?", (pf.key(path),))

    def children(self, path):
        prefix = pf.key(path).rstrip(os.sep) + os.sep
        return self.db.all("SELECT * FROM file_index WHERE key>=? AND key<?", (prefix, prefix + "\U0010ffff"))

    def count_children(self, path):
        prefix = pf.key(path).rstrip(os.sep) + os.sep
        return self.db.scalar("SELECT COUNT(*) FROM file_index WHERE key>=? AND key<?", (prefix, prefix + "\U0010ffff"))

    def put_index(self, path, size, mtime, sha, md5, tainted=False, sens_reason=None, baseline=None):
        """Store a file. `baseline` is (sha, ts) to carry an existing trusted hash along."""
        reason = self.policy.sensitivity(path) or (sens_reason if tainted else None)
        now = time.time()
        base_sha, base_ts = baseline if baseline and baseline[0] else (sha, now if sha else None)
        self.db.execute(
            "INSERT OR REPLACE INTO file_index VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pf.key(path), path, os.path.basename(path).lower(), size, mtime, sha, md5, base_sha, base_ts,
             int(bool(reason)), reason, int(bool(tainted)), now))

    def drop_index(self, path):
        self.db.execute("DELETE FROM file_index WHERE key=?", (pf.key(path),))

    def reclassify(self):
        """Re-apply the sensitivity rules to the whole index after a policy change."""
        with self.lock:
            rows = self.db.all("SELECT key,path,tainted,sens_reason,sensitive FROM file_index")
            with self.db.lock:
                for r in rows:
                    why = self.policy.sensitivity(r["path"])
                    if not why and r["tainted"]:
                        why = r["sens_reason"] if (r["sens_reason"] or "").startswith("copy") else "copy of a sensitive file"
                    if why != r["sens_reason"]:
                        self.db.conn.execute("UPDATE file_index SET sensitive=?,sens_reason=? WHERE key=?",
                                             (int(bool(why)), why, r["key"]))
                self.db.conn.commit()

    # --- raw notifications ----------------------------------------------------------
    def _intake(self, kind, src, dst, is_dir, ts):
        if kind == "moved":
            if is_dir:
                return  # the watcher reports every file inside separately
            return self._moved(src, dst, ts)
        if self._skip(src):
            return
        if kind in ("created", "modified"):
            if is_dir:
                if kind == "created":
                    self._new_folder(src, ts)
                return
            w = self.writes.setdefault(pf.key(src), {"path": src, "first": ts, "created": False, "partial": False})
            w["last"] = ts
            w["created"] |= kind == "created"
        elif kind == "deleted":
            self.writes.pop(pf.key(src), None)
            row = self.row(src)
            # Windows reports a deleted folder as one deleted "file".
            for r in ([row] if row else []) + self.children(src):
                self.deletes.setdefault(r["key"], {"row": r, "ts": ts})

    def _new_folder(self, folder, ts):
        """Files can land in a new folder before the watcher is listening to it."""
        for base, dirs, files in os.walk(folder):
            for f in files:
                p = os.path.join(base, f)
                if not self._skip(p) and pf.key(p) not in self.writes and not self.row(p):
                    self.writes[pf.key(p)] = {"path": p, "first": ts, "last": ts, "created": True, "partial": False}

    def _moved(self, src, dst, ts):
        row = self.row(src)
        pending = self.writes.pop(pf.key(src), None)
        if self._skip(dst):
            if row:
                self.deletes[row["key"]] = {"row": row, "ts": ts}
            return
        if row is None or is_partial(src):
            # Never indexed: a download finishing, or an editor swapping its temp file in.
            if row:
                self.drop_index(src)
            seen = self.seen_by.get(pf.key(src))
            if seen:
                self.seen_by[pf.key(dst)] = seen
            self.writes[pf.key(dst)] = {"path": dst, "first": pending["first"] if pending else ts, "last": ts,
                                        "created": True, "partial": is_partial(src)}
            return
        if is_temp(dst) and not is_temp(src):
            self.parked[row["key"]] = {"row": row, "tmp": dst, "ts": ts}
            return
        self._finish_move(row, dst, ts, "rename reported by the operating system")

    def _finish_move(self, row, dst, ts, basis):
        old = self.row(dst)
        try:
            size, mtime, sha, md5 = self._hash(dst)
        except FileNotFoundError:
            # Renamed again or removed already. Keep the trail by treating dst as known.
            size, mtime, sha, md5 = row["size"], row["mtime"], None, None
        except (OSError, FileChanged):
            size, mtime, sha, md5 = row["size"], row["mtime"], None, None
        self.drop_index(row["path"])
        src = row["path"]
        same_dir = pf.key(os.path.dirname(src)) == pf.key(os.path.dirname(dst))
        if old:
            basis += "; it replaced an existing file"
        self._transfer("RENAME" if same_dir else "MOVE", row, dst, size, mtime, sha, md5, ts, basis)

    # --- settling ------------------------------------------------------------------
    def _hash(self, path):
        return hash_file(path, self.policy.settings["max_hash_mb"] << 20)

    def _settle(self, now):
        for k, w in list(self.writes.items()):
            if now - w["last"] < (TEMP_SETTLE if is_temp(w["path"]) else SETTLE) or is_partial(w["path"]):
                if is_partial(w["path"]) and now - w["last"] > RETRY_LIMIT:
                    self.writes.pop(k, None)
                continue
            if not self.raw.empty() and self.stop_flag.is_set():
                return
            digest = None
            try:
                if not os.path.isfile(w["path"]):
                    self.writes.pop(k, None)
                    continue
                digest = self._hash(w["path"])
            except FileChanged:
                w["last"] = now
                continue
            except FileNotFoundError:
                self.writes.pop(k, None)
                continue
            except OSError:
                if now - w["first"] < RETRY_LIMIT:   # still locked by the program writing it
                    w["last"] = now
                    continue
                try:
                    st = os.stat(w["path"])
                except OSError:
                    self.writes.pop(k, None)
                    continue
                digest = (st.st_size, st.st_mtime, None, None)
            with self.lock:
                self.writes.pop(k, None)
                self._finish_write(w, *digest)
        with self.lock:
            for k, d in list(self.deletes.items()):
                age = now - d["ts"]
                if age < MOVE_WINDOW or (self.writes and age < MOVE_WINDOW_MAX):
                    continue
                self.deletes.pop(k, None)
                self._finish_delete(d["row"], d["ts"])
            for k, p in list(self.parked.items()):
                if now - p["ts"] < MOVE_WINDOW or k in self.writes:
                    continue
                self.parked.pop(k, None)
                if os.path.exists(p["tmp"]):
                    self._finish_move(p["row"], p["tmp"], p["ts"], "rename reported by the operating system")
                else:
                    self._finish_delete(p["row"], p["ts"])
            for k in [k for k, v in self.recent_copies.items() if v[-1][1] < now - UPGRADE_WINDOW]:
                self.recent_copies.pop(k, None)

    def _finish_write(self, w, size, mtime, sha, md5):
        path, k = w["path"], pf.key(w["path"])
        old = self.row(path)
        parked = self.parked.pop(k, None)
        if parked:
            old = parked["row"]
        gone = self.deletes.pop(k, None)      # deleted and recreated: replaced in place
        old = (gone["row"] if gone else None) or old
        if old and w["created"] and not gone and not parked and old["updated"] >= w["first"] and old["sha256"] == sha:
            old = None                          # the baseline scan got to this new file first
        if old and old["sha256"] == sha and sha:
            self.db.execute("UPDATE file_index SET mtime=?,size=? WHERE key=?", (mtime, size, k))
            return                              # touched, content unchanged
        if old and (old["sha256"] or not w["created"]):
            return self._modified(old, path, size, mtime, sha, md5, time.time(),
                                  "replaced by a new file" if gone or parked else "content hash changed")
        self._new_file(w, path, size, mtime, sha, md5)

    def _new_file(self, w, path, size, mtime, sha, md5):
        k, now = pf.key(path), time.time()
        name = os.path.basename(path).lower()
        origin = pf.download_origin(path)
        if not w["partial"] and size and sha:
            # 1. a file that just disappeared, 2. a file that is still there
            for gk, g in list(self.deletes.items()):
                if g["row"]["sha256"] == sha:
                    self.deletes.pop(gk)
                    self.drop_index(g["row"]["path"])
                    return self._transfer("MOVE", g["row"], path, size, mtime, sha, md5, now,
                                          "same content as a file that disappeared at the same time")
            src = self._find_source(k, name, size, sha)
            if src and not os.path.exists(src["path"]):   # its delete notification is still on the way
                self.drop_index(src["path"])
                return self._transfer("MOVE", src, path, size, mtime, sha, md5, now,
                                      "same content as a file that disappeared at the same time")
            if src:
                return self._transfer("COPY", src, path, size, mtime, sha, md5, now, "content matches the source file")
            src = self._find_name_match(k, name, path)
            if src and not is_temp(path) and origin is None:
                gone = self.deletes.pop(src["key"], None) or not os.path.exists(src["path"])
                if gone:
                    self.drop_index(src["path"])
                return self._transfer("MOVE" if gone else "COPY", src, path, size, mtime, sha, md5, now,
                                      "same file name as the source, but the content differs")
        if is_temp(path):
            return
        role, root = self.zone(path)
        if w["partial"] or origin is not None or role == "downloads":
            basis = ("browser finished a partial download" if w["partial"] else
                     "file carries a download mark" if origin is not None else "arrived in a downloads folder")
            self._record("DOWNLOAD", "DOWNLOAD", origin or None, path, size, now, basis, post=(sha, md5),
                         direction="inbound")
        else:
            self._record("CREATE", "CREATE", None, path, size, now, "no known file has this content",
                         post=(sha, md5), direction="outbound" if role in OUTBOUND_ROLES else "internal")
        self.put_index(path, size, mtime, sha, md5)

    def _find_source(self, k, name, size, sha):
        rows = self.db.all("SELECT * FROM file_index WHERE sha256=? AND key<>?", (sha, k))
        if not rows:
            # Removable drives are listed without hashing them, so hash likely candidates now.
            for r in self.db.all("SELECT * FROM file_index WHERE sha256 IS NULL AND size=? AND name=? AND key<>? LIMIT 5",
                                 (size, name, k)):
                try:
                    s, m, h, d = self._hash(r["path"])
                except (OSError, FileChanged):
                    continue
                self.put_index(r["path"], s, m, h, d, r["tainted"], r["sens_reason"])
                if h == sha:
                    rows.append(self.row(r["path"]))
        if not rows:
            return None
        # A file that has just gone means a move. Otherwise prefer the same name, then a sensitive original, then a rule-covered one over a tracked copy.
        return max(rows, key=lambda r: (not os.path.exists(r["path"]), r["name"] == name, r["sensitive"], not r["tainted"], -r["updated"]))

    def _find_name_match(self, k, name, path):
        role, _ = self.zone(path)
        rows = self.db.all("SELECT * FROM file_index WHERE name=? AND key<>? AND sha256 IS NOT NULL", (name, k))
        rows = [r for r in rows if r["sensitive"] and not r["tainted"]
                or (role in OUTBOUND_ROLES and self.zone(r["path"])[0] not in OUTBOUND_ROLES)]
        return max(rows, key=lambda r: (r["sensitive"], r["updated"])) if len(rows) == 1 or \
            any(r["sensitive"] for r in rows) else None

    # --- finished events --------------------------------------------------------------
    def _transfer(self, op, src, dst, size, mtime, sha, md5, ts, basis):
        role_src, root_src = self.zone(src["path"])
        role_dst, root_dst = self.zone(dst)
        crossed = (root_src or {}).get("id") != (root_dst or {}).get("id")
        direction = ("outbound" if role_dst in OUTBOUND_ROLES and crossed else
                     "inbound" if role_src in OUTBOUND_ROLES and crossed else "internal")
        etype = "UPLOAD" if direction == "outbound" and role_dst == "cloud" else op
        if not src["sha256"] or not sha:
            integrity = "UNVERIFIED"
        else:
            integrity = "VERIFIED" if src["sha256"] == sha else "MISMATCH"
        reason = src["sens_reason"] or self.policy.sensitivity(dst)
        eid = self._record(etype, op, src["path"], dst, size, ts, basis, pre=(src["sha256"], src["md5"]),
                           post=(sha, md5), direction=direction, integrity=integrity, sens_reason=reason,
                           hint=src["path"])
        tainted = bool(src["sensitive"])
        why = src["sens_reason"] if src["tainted"] else f"copy of sensitive file {src['path']}"
        moved = op in ("MOVE", "RENAME")
        self.put_index(dst, size, mtime, sha, md5, tainted, why,
                       (src["baseline_sha256"], src["baseline_ts"]) if moved and sha else None)
        if op == "COPY" and integrity != "MISMATCH":
            self.recent_copies.setdefault(src["key"], []).append((eid, time.time()))
        return eid

    def _modified(self, old, path, size, mtime, sha, md5, ts, basis, origin="live"):
        role, _ = self.zone(path)
        self._record("MODIFY", "MODIFY", path, path, size, ts, basis, pre=(old["sha256"], old["md5"]),
                     post=(sha, md5), direction="internal", sens_reason=old["sens_reason"],
                     integrity="CHANGED" if old["sha256"] and sha else "UNVERIFIED", origin=origin)
        self.put_index(path, size, mtime, sha, md5, old["tainted"], old["sens_reason"],
                       (old["baseline_sha256"], old["baseline_ts"]) if old["sensitive"] else None)

    def _finish_delete(self, row, ts, origin="live"):
        k = row["key"]
        if os.path.exists(row["path"]) and not self.parked.get(k):
            return                              # came back unchanged
        self.drop_index(row["path"])
        copies = [e for e, t in self.recent_copies.pop(k, []) if t > ts - UPGRADE_WINDOW]
        if copies and origin == "live":
            return self._upgrade_to_move(copies[-1])
        if is_temp(row["path"]) and not row["sensitive"]:
            return
        self._record("DELETE", "DELETE", row["path"], None, row["size"], ts,
                     "missing at the start-up check" if origin == "scan" else "delete reported by the operating system",
                     pre=(row["sha256"], row["md5"]), direction="internal", sens_reason=row["sens_reason"], origin=origin)

    def _upgrade_to_move(self, eid):
        """The original vanished right after it was copied: a move between drives."""
        ev = self.db.one("SELECT * FROM events WHERE id=?", (eid,))
        self.db.execute("UPDATE events SET type=CASE type WHEN 'COPY' THEN 'MOVE' ELSE type END, op='MOVE', basis=? WHERE id=?",
                        (ev["basis"] + "; the original was removed right after", eid))
        self.db.execute("UPDATE alerts SET title=replace(title,' copied ',' moved ') WHERE count=1 AND id IN "
                        "(SELECT alert_id FROM alert_events WHERE event_id=?)", (eid,))
        self.db.audit("event_reclassified", {"event": eid, "from": "copy", "to": "move", "removed": ev["src"]})

    def _attribute(self, *paths):
        """Who did it: (user, user source, process, pid, process source)."""
        for store, how in ((self.seen_by, "observed"), (self.recent_access, "observed")):
            for p in paths:
                hit = store.get(pf.key(p)) if p else None
                if hit and hit[1] > time.time() - 60:
                    i = hit[0]
                    return i["user"] or pf.session_user(), "process" if i["user"] else "session", i["process"], i["pid"], how
        return pf.session_user(), "session", None, None, "unavailable"

    def _record(self, etype, op, src, dst, size, ts, basis, pre=(None, None), post=(None, None), direction="internal",
                integrity=None, sens_reason=None, origin="live", hint=None, who=None):
        subject = dst or src
        reason = sens_reason or self.policy.sensitivity(subject)
        if not integrity:
            integrity = "BASELINE" if etype in ("CREATE", "DOWNLOAD") and post[0] else \
                "NOT_APPLICABLE" if etype in ("DELETE", "ACCESS") else "UNVERIFIED"
        if who is None:
            who = (None, "unavailable", None, None, "unavailable") if origin == "scan" else self._attribute(dst, hint or src)
        url = etype == "DOWNLOAD"
        ev = {"ts": ts, "type": etype, "op": op, "name": os.path.basename(subject), "src": src, "dst": dst, "size": size,
              "zone_src": ("internet" if url else self.zone(src)[0]) if src else None,
              "zone_dst": self.zone(dst)[0] if dst else None, "direction": direction,
              "user": who[0], "user_source": who[1], "process": who[2], "pid": who[3], "process_source": who[4],
              "sensitive": int(bool(reason)), "sens_reason": reason, "authorized": None, "auth_reason": None,
              "pre_sha256": pre[0], "post_sha256": post[0], "pre_md5": pre[1], "post_md5": post[1],
              "integrity": integrity, "basis": basis, "origin": origin}
        ok, why = self.policy.authorize(ev)
        ev["authorized"], ev["auth_reason"] = int(ok), why
        ev["id"] = self.db.insert("events", ev)
        self.db.audit("event", ev)
        if etype in ("COPY", "MOVE", "RENAME", "UPLOAD", "MODIFY"):
            self.add_check("edit" if etype == "MODIFY" else "transfer", dst, src, pre, post, integrity, ev["id"])
        for a in self.policy.alerts_for(ev):
            self.raise_alert(a, ev)
        return ev["id"]

    def add_check(self, kind, path, src, pre, post, result, event_id=None):
        self.db.insert("integrity_checks", {
            "ts": time.time(), "kind": kind, "path": path, "source": src, "pre_sha256": pre[0], "post_sha256": post[0],
            "pre_md5": pre[1], "post_md5": post[1], "result": result, "event_id": event_id})

    def raise_alert(self, a, ev):
        now = time.time()
        prev = self.db.one("SELECT * FROM alerts WHERE grp=? AND status='open' AND last_ts>? ORDER BY id DESC LIMIT 1",
                           (a["grp"], now - max(MERGE_WINDOW, self.policy.settings["bulk_window"])))
        bulk = "count" in a
        if prev:
            count = max(prev["count"], a["count"]) if bulk else prev["count"] + 1
            title = a["title"].format(n=count) if bulk else prev["title"]
            if bulk:
                count = max(count, prev["count"] + 1)
                title = a["title"].format(n=count)
            self.db.execute("UPDATE alerts SET count=?,last_ts=?,title=? WHERE id=?", (count, now, title, prev["id"]))
            aid = prev["id"]
        else:
            count = a.get("count", 1)
            title = a["title"].format(n=count) if bulk else a["title"]
            aid = self.db.insert("alerts", {"ts": now, "last_ts": now, "rule": a["rule"], "severity": a["severity"],
                                            "title": title, "detail": a["detail"], "grp": a["grp"], "count": count})
            self.db.audit("alert", {"id": aid, "severity": a["severity"], "title": title, "detail": a["detail"]})
        # A new bulk alert also covers the files that led up to the limit.
        for eid in (a["event_ids"] if bulk and not prev else [ev["id"]]):
            self.db.execute("INSERT OR IGNORE INTO alert_events VALUES(?,?)", (aid, eid))
        return aid

    # --- access monitoring -------------------------------------------------------------
    def record_access(self, path, info):
        """A process other than this one has a sensitive file open."""
        with self.lock:
            k = pf.key(path)
            self.recent_access[k] = (info, time.time())
            background = [p.lower() for p in self.policy.settings["background_readers"]]
            if (info["process"] or "").lower() in background or k in self.writes:
                return
            row = self.row(path)
            if row:
                who = (info["user"] or pf.session_user(), "process" if info["user"] else "session",
                       info["process"], info["pid"], "observed")
                self._record("ACCESS", "ACCESS", row["path"], None, row["size"], time.time(),
                             "seen open in this process", pre=(row["sha256"], row["md5"]),
                             sens_reason=row["sens_reason"], who=who)

    # --- scanning ---------------------------------------------------------------------
    def scan(self, root, stop=None, progress=None, deep=False):
        """Bring the index in line with the disk. Differences that happened while the app was off become events.

        Outbound locations are listed, not hashed, because reading a whole USB drive or share is slow.
        deep=True re-hashes every file even when size and time look unchanged.
        """
        light = root["role"] in OUTBOUND_ROLES
        base = root["path"]
        known = {r["key"]: r for r in self.children(base)}
        # Outbound volumes can be swapped or used elsewhere, so their old listing says nothing about this PC.
        first = not known or light
        seen, count, limit, stats = set(), 0, 20000 if light else None, {"files": 0, "changed": 0, "missing": 0, "errors": 0}
        nested = [r["path"] for r in self.roots if r["id"] != root["id"] and pf.is_within(r["path"], base)
                  and pf.key(r["path"]) != pf.key(base)]
        for folder, dirs, files in os.walk(base, onerror=lambda e: stats.__setitem__("errors", stats["errors"] + 1)):
            if stop and stop():
                return stats
            dirs[:] = [d for d in dirs if not self._skip(os.path.join(folder, d, "x"))
                       and not any(pf.key(os.path.join(folder, d)) == pf.key(n) for n in nested)]
            for f in files:
                p = os.path.join(folder, f)
                if self._skip(p) or is_temp(p) or is_partial(p):
                    continue
                k = pf.key(p)
                seen.add(k)
                count += 1
                stats["files"] = count
                if limit and count > limit:
                    return stats
                if progress and count % 25 == 0:
                    progress(count)
                old = known.get(k)
                try:
                    st = os.stat(p)
                    if old and not deep and old["size"] == st.st_size and old["mtime"] == st.st_mtime \
                            and (old["sha256"] or light):
                        continue
                    digest = (st.st_size, st.st_mtime, None, None) if light and not deep else self._hash(p)
                except (OSError, FileChanged):
                    stats["errors"] += 1
                    continue
                with self.lock:
                    if k in self.writes or k in self.deletes:
                        continue
                    old = self.row(p)
                    if old and old["sha256"] and digest[2] and old["sha256"] != digest[2]:
                        stats["changed"] += 1
                        self._modified(old, p, *digest, time.time(), "changed while it was not being watched", origin="scan")
                    elif old and old["sha256"] and (digest[2] or light):
                        self.db.execute("UPDATE file_index SET mtime=?,size=? WHERE key=?", (digest[1], digest[0], k))
                    elif not old and not first and not light:
                        self._record("CREATE", "CREATE", None, p, digest[0], time.time(),
                                     "appeared while monitoring was off", post=digest[2:], origin="scan")
                        self.put_index(p, *digest)
                    else:
                        self.put_index(p, *digest, tainted=bool(old and old["tainted"]),
                                       sens_reason=old and old["sens_reason"])
        for k, r in known.items():
            if k in seen or any(pf.is_within(r["path"], n) for n in nested):
                continue
            with self.lock:
                if k in self.deletes or k in self.writes or os.path.exists(r["path"]) or not self.row(r["path"]):
                    continue
                if light:
                    self.drop_index(r["path"])
                elif os.path.isdir(base):
                    stats["missing"] += 1
                    self._finish_delete(r, time.time(), origin="scan")
        return stats

    def verify_file(self, path):
        """Compare a file on disk with its trusted baseline."""
        row = self.row(path)
        if not row:
            return None
        pre = (row["baseline_sha256"], None)
        try:
            size, mtime, sha, md5 = self._hash(row["path"])
        except FileNotFoundError:
            result, sha, md5 = "MISSING", None, None
        except (OSError, FileChanged):
            result, sha, md5 = "UNVERIFIED", None, None
        else:
            result = "UNVERIFIED" if not sha or not pre[0] else "VERIFIED" if sha == pre[0] else "CHANGED"
        self.add_check("manual", row["path"], None, pre, (sha, md5), result)
        return result

    def accept_baseline(self, path):
        row = self.row(path)
        if row and row["sha256"]:
            self.db.execute("UPDATE file_index SET baseline_sha256=sha256,baseline_ts=? WHERE key=?", (time.time(), row["key"]))
            self.db.audit("baseline_accepted", {"path": row["path"], "sha256": row["sha256"]})
            return True
        return False
