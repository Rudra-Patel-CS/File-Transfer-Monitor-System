"""Watches locations: starts and stops watchdog observers, follows USB drives, shares and cloud folders."""
import logging
import os
import threading
import time

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver

from . import platforms as pf
from .engine import Engine

log = logging.getLogger("ftms.monitor")
ROLES = ("watched", "downloads", "usb", "network", "cloud")


class Handler(FileSystemEventHandler):
    def __init__(self, engine, on_lost):
        self.engine, self.on_lost = engine, on_lost

    def on_any_event(self, event):
        kind = event.event_type
        if type(event).__name__ == "EventsLostEvent":
            return self.on_lost()
        if kind in ("created", "modified", "deleted"):
            self.engine.submit(kind, os.fsdecode(event.src_path), None, event.is_directory)
        elif kind == "moved":
            src, dst = os.fsdecode(event.src_path), os.fsdecode(event.dest_path)
            if src and dst:
                self.engine.submit(kind, src, dst, event.is_directory)
            elif dst:
                self.engine.submit("created", dst, None, event.is_directory)
            elif src:
                self.engine.submit("deleted", src, None, event.is_directory)


class Monitor:
    def __init__(self, db, engine: Engine):
        self.db, self.engine = db, engine
        self.lock = threading.RLock()
        self.observers = {}   # root id -> observer
        self.status = {}      # root id -> {"state", "detail", "files"}
        self.released = set()  # drive keys the user released so they can be ejected
        self.stop_flag = threading.Event()
        self.running = False
        self.access_seen = {}
        self.threads = []

    # --- lifecycle -----------------------------------------------------------------
    def start(self):
        if self.running:
            return
        self.running = True
        self.stop_flag = threading.Event()
        self.db.audit("monitoring_started", {"user": pf.session_user()})
        self.refresh_volumes()
        self.sync()
        for target in (self._volume_loop, self._access_loop):
            t = threading.Thread(target=target, args=(self.stop_flag,), daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.stop_flag.set()
        with self.lock:
            for rid in list(self.observers):
                self._unwatch(rid)
            self.status.clear()
        for t in self.threads:
            t.join(5)
        self.threads = []
        self.db.audit("monitoring_stopped", {"user": pf.session_user()})

    # --- locations -----------------------------------------------------------------
    def add_root(self, path, role="watched", label=None, auto=False):
        path = pf.norm(path)
        if role not in ROLES:
            raise ValueError("Unknown location type")
        if not os.path.isdir(path):
            raise ValueError(f"Folder not found: {path}")
        if self.engine.data_dir and pf.is_within(path, self.engine.data_dir):
            raise ValueError("That is this app's own data folder")
        existing = self.db.one("SELECT * FROM roots WHERE key=?", (pf.key(path),))
        label = label or os.path.basename(path.rstrip("\\/")) or path
        if existing:
            self.db.execute("UPDATE roots SET role=?,label=?,enabled=1,auto=? WHERE id=?",
                            (role, label, int(auto and existing["auto"]), existing["id"]))
            rid = existing["id"]
        else:
            rid = self.db.insert("roots", {"path": path, "key": pf.key(path), "role": role, "label": label,
                                           "auto": int(auto), "enabled": 1, "added": time.time()})
        self.db.audit("location_added", {"path": path, "role": role, "auto": auto})
        self.engine.reload_roots()
        if self.running:
            self.sync()
        return rid

    def remove_root(self, rid):
        root = self.db.one("SELECT * FROM roots WHERE id=?", (rid,))
        if not root:
            return False
        with self.lock:
            self._unwatch(rid)
            self.status.pop(rid, None)
            self.db.execute("DELETE FROM roots WHERE id=?", (rid,))
            self.engine.reload_roots()
            others = [r["path"] for r in self.engine.roots]
            for row in self.engine.children(root["path"]):
                if not any(pf.is_within(row["path"], o) for o in others):
                    self.engine.drop_index(row["path"])
        self.db.audit("location_removed", {"path": root["path"]})
        if self.running:
            self.sync()
        return True

    def release(self, rid):
        """Let go of a USB drive. Windows refuses to eject a drive while something is watching it."""
        root = self.db.one("SELECT * FROM roots WHERE id=?", (rid,))
        if root:
            self.released.add(root["key"])
            self.remove_root(rid)
        return bool(root)

    def _unwatch(self, rid):
        obs = self.observers.pop(rid, None)
        if obs:
            obs.stop()
            obs.join(5)

    def sync(self):
        """Match the running observers to the enabled locations."""
        with self.lock:
            if not self.running:
                return
            roots = self.engine.roots
            wanted = {}
            for r in roots:
                parent = next((o for o in roots if o["id"] != r["id"] and pf.is_within(r["path"], o["path"])), None)
                wanted[r["id"]] = (r, parent)
            for rid in [i for i in self.observers if i not in wanted or wanted[i][1]]:
                self._unwatch(rid)
            for rid, (r, parent) in wanted.items():
                obs = self.observers.get(rid)
                if obs and obs.is_alive() and os.path.isdir(r["path"]):
                    continue
                if obs:
                    self._unwatch(rid)
                if not os.path.isdir(r["path"]):
                    self.status[rid] = {"state": "offline", "detail": "Not connected", "files": 0}
                    continue
                if not parent:
                    try:
                        self.observers[rid] = self._observe(r)
                    except Exception as e:
                        log.warning("cannot watch %s: %s", r["path"], e)
                        self.status[rid] = {"state": "error", "detail": f"Cannot watch: {e}", "files": 0}
                        continue
                if self.status.get(rid, {}).get("state") not in ("scanning", "watching"):
                    self.rescan(rid)

    def _observe(self, r):
        lost = lambda: self._events_lost(r["id"])
        last = None
        # Some network shares do not deliver change notifications, so fall back to polling there.
        for cls in ([Observer, PollingObserver] if r["role"] == "network" else [Observer]):
            obs = cls()
            try:
                obs.schedule(Handler(self.engine, lost), r["path"], recursive=True)
                obs.start()
                return obs
            except Exception as e:
                last = e
        raise last

    def _events_lost(self, rid):
        self.db.audit("events_lost", {"location": rid})
        self.rescan(rid)

    def rescan(self, rid, deep=False):
        root = self.db.one("SELECT * FROM roots WHERE id=?", (rid,))
        if not root:
            return False
        flag = self.stop_flag
        self.status[rid] = {"state": "scanning", "detail": "Recording baseline hashes", "files": 0}

        def run():
            def progress(n):
                if rid in self.status:
                    self.status[rid]["files"] = n
            try:
                stats = self.engine.scan(root, stop=flag.is_set, progress=progress, deep=deep)
                state = {"state": "watching", "detail": "", "files": stats["files"], "errors": stats["errors"]}
                self.db.audit("scan", {"path": root["path"], **stats})
            except Exception as e:
                log.exception("scan failed")
                state = {"state": "error", "detail": str(e), "files": 0}
            if rid in self.status and not flag.is_set():
                self.status[rid] = state
        threading.Thread(target=run, daemon=True).start()
        return True

    # --- drives and shares ------------------------------------------------------------
    def refresh_volumes(self):
        s = self.engine.policy.settings
        found = []
        try:
            volumes = pf.list_volumes()
        except Exception:
            log.exception("cannot list drives")
            return
        present = {pf.key(v["path"]) for v in volumes}
        self.released &= present
        found += [v for v in volumes if s[f"auto_{v['role']}"]]
        if s["auto_cloud"]:
            found += pf.cloud_folders()
        known = {r["key"]: r for r in self.db.all("SELECT * FROM roots")}
        changed = False
        for v in found:
            k = pf.key(v["path"])
            if k in known or k in self.released or not os.path.isdir(v["path"]):
                continue
            self.add_root(v["path"], v["role"], v["label"], auto=True)
            changed = True
        wanted = {pf.key(v["path"]) for v in found}
        for k, r in known.items():
            if r["auto"] and k not in wanted:
                # Dropped without delete events: an unplugged drive is not a mass deletion.
                self.remove_root(r["id"])
                changed = True
        return changed

    def _volume_loop(self, stop):
        while not stop.wait(3):
            try:
                self.refresh_volumes()
                if any((not o.is_alive()) for o in list(self.observers.values())) or \
                        any(s["state"] in ("offline", "error") for s in list(self.status.values())):
                    self.sync()
                for r in list(self.engine.roots):
                    if r["id"] in self.observers and not os.path.isdir(r["path"]):
                        self.sync()
                        break
            except Exception:
                log.exception("drive check failed")

    # --- who has sensitive files open ----------------------------------------------------
    def _access_loop(self, stop):
        own = os.getpid()
        while not stop.wait(2 if not pf.WINDOWS else 4):
            if not self.engine.policy.settings["watch_access"]:
                continue
            try:
                rows = self.db.all("SELECT path FROM file_index WHERE sensitive=1 ORDER BY updated DESC LIMIT 300")
                if not rows:
                    continue
                now = time.time()
                for path, pids in pf.open_files_map([r["path"] for r in rows]).items():
                    for pid in pids:
                        if pid == own:
                            continue
                        last = self.access_seen.get((path, pid), 0)
                        self.access_seen[(path, pid)] = now
                        if now - last < 60:
                            continue            # still the same open handle
                        info = pf.process_info(pid)
                        if info:
                            self.engine.record_access(path, info)
                for k in [k for k, t in self.access_seen.items() if t < now - 600]:
                    del self.access_seen[k]
            except Exception:
                log.exception("access check failed")
