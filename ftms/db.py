"""SQLite storage: events, alerts, file index, integrity checks and the hash-chained audit log."""
import hashlib
import json
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS roots(
  id INTEGER PRIMARY KEY, path TEXT NOT NULL, key TEXT NOT NULL UNIQUE, role TEXT NOT NULL,
  label TEXT NOT NULL, auto INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, added REAL NOT NULL);
CREATE TABLE IF NOT EXISTS file_index(
  key TEXT PRIMARY KEY, path TEXT NOT NULL, name TEXT NOT NULL, size INTEGER, mtime REAL,
  sha256 TEXT, md5 TEXT, baseline_sha256 TEXT, baseline_ts REAL,
  sensitive INTEGER NOT NULL DEFAULT 0, sens_reason TEXT, tainted INTEGER NOT NULL DEFAULT 0,
  updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_index_sha ON file_index(sha256);
CREATE INDEX IF NOT EXISTS ix_index_name ON file_index(name);
CREATE INDEX IF NOT EXISTS ix_index_size ON file_index(size);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, type TEXT NOT NULL, op TEXT NOT NULL,
  name TEXT NOT NULL, src TEXT, dst TEXT, size INTEGER, zone_src TEXT, zone_dst TEXT, direction TEXT,
  user TEXT, user_source TEXT, process TEXT, pid INTEGER, process_source TEXT,
  sensitive INTEGER NOT NULL DEFAULT 0, sens_reason TEXT, authorized INTEGER, auth_reason TEXT,
  pre_sha256 TEXT, post_sha256 TEXT, pre_md5 TEXT, post_md5 TEXT, integrity TEXT, basis TEXT, origin TEXT);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS ix_events_dst ON events(dst);
CREATE INDEX IF NOT EXISTS ix_events_src ON events(src);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, last_ts REAL NOT NULL, rule TEXT NOT NULL, severity TEXT NOT NULL,
  title TEXT NOT NULL, detail TEXT NOT NULL, grp TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'open', note TEXT, resolved_ts REAL);
CREATE TABLE IF NOT EXISTS alert_events(alert_id INTEGER, event_id INTEGER, PRIMARY KEY(alert_id, event_id));
CREATE TABLE IF NOT EXISTS integrity_checks(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL, source TEXT,
  pre_sha256 TEXT, post_sha256 TEXT, pre_md5 TEXT, post_md5 TEXT, result TEXT NOT NULL, event_id INTEGER);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, start REAL, end REAL, title TEXT NOT NULL, base TEXT NOT NULL, ai INTEGER DEFAULT 0);
"""

GENESIS = "0" * 64


class Database:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def execute(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def all(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None

    def scalar(self, sql, args=()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return r[0] if r else None

    def insert(self, table, row):
        cols = ",".join(row)
        marks = ",".join("?" * len(row))
        return self.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", tuple(row.values())).lastrowid

    def get_setting(self, key, default=None):
        v = self.scalar("SELECT value FROM settings WHERE key=?", (key,))
        return default if v is None else json.loads(v)

    def set_setting(self, key, value):
        self.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value)))

    # --- tamper-evident audit log -------------------------------------------------
    @staticmethod
    def _chain(prev, ts, kind, data):
        return hashlib.sha256(f"{prev}|{ts!r}|{kind}|{data}".encode("utf-8", "surrogatepass")).hexdigest()

    def audit(self, kind, data):
        """Append a record whose hash covers the previous record, so later edits are detectable."""
        text = json.dumps(data, sort_keys=True)
        with self.lock:
            last = self.conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            prev = last[0] if last else GENESIS
            ts = time.time()
            self.conn.execute("INSERT INTO audit_log(ts,kind,data,prev,hash) VALUES(?,?,?,?,?)",
                              (ts, kind, text, prev, self._chain(prev, ts, kind, text)))
            self.conn.commit()

    def verify_audit(self, max_age=0):
        """Recompute the whole chain. With max_age, a recent result is good enough (dashboard refreshes)."""
        cached = getattr(self, "_verified", None)
        if cached and time.monotonic() - cached[0] < max_age:
            return cached[1]
        result = self._verify_audit()
        self._verified = (time.monotonic(), result)
        return result

    def _verify_audit(self):
        prev, count, expected_id = GENESIS, 0, 1
        with self.lock:
            rows = self.conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        for r in rows:
            if (r["id"] != expected_id or r["prev"] != prev
                    or self._chain(prev, r["ts"], r["kind"], r["data"]) != r["hash"]):
                return {"ok": False, "records": len(rows), "broken_at": r["id"], "head": prev}
            prev, count, expected_id = r["hash"], count + 1, expected_id + 1
        return {"ok": True, "records": count, "broken_at": None, "head": prev}

    def close(self):
        with self.lock:
            self.conn.close()
