"""A safe practice run: copies a made-up sensitive file to a pretend USB drive, so a new user sees a real alert."""
import os
import shutil
import threading
import time

NAME = "File Monitor practice"
PRIVATE, USB, FILE = "My papers", "Pretend USB drive", "confidential-practice.txt"
NOTE = "practice-folder.txt"


class Practice:
    def __init__(self, db, monitor, folder=None):
        self.db, self.monitor = db, monitor
        self.folder = folder or os.path.join(os.path.expanduser("~"), NAME)
        self.lock = threading.Lock()

    def _roots(self):
        return [r for r in self.db.all("SELECT * FROM roots") if os.path.dirname(r["path"]) == os.path.normpath(self.folder)]

    def active(self):
        return bool(self._roots())

    def start(self, patience=30):
        """Do the copy and wait until the monitor has noticed it by itself. Returns the event and alert ids."""
        if not self.monitor.running:
            raise ValueError("Turn monitoring on first")
        if not self.lock.acquire(blocking=False):
            raise ValueError("The practice run is already going")
        try:
            self._clean()
            if os.path.exists(self.folder):
                raise ValueError(f"Move or rename {self.folder} first. It holds files that the practice run did not make.")
            for d in (PRIVATE, USB):
                os.makedirs(os.path.join(self.folder, d))
            with open(os.path.join(self.folder, NOTE), "w", encoding="utf-8") as f:
                f.write("Made by File Transfer Monitor for its practice run. You can delete this folder.\n")
            source = os.path.join(self.folder, PRIVATE, FILE)
            with open(source, "w", encoding="utf-8") as f:
                f.write(f"This is a made-up file for practice, written at {time.time()}.\n")
            before = self.db.scalar("SELECT MAX(id) FROM events") or 0
            ids = [self.monitor.add_root(os.path.join(self.folder, d), role) for d, role in ((PRIVATE, "watched"), (USB, "usb"))]
            until = time.time() + patience
            while not all(self.monitor.status.get(i, {}).get("state") == "watching" for i in ids):
                self._wait(until)
            shutil.copy(source, os.path.join(self.folder, USB, FILE))
            target = os.path.join(os.path.normpath(self.folder), USB, FILE)
            until = time.time() + patience
            while True:
                ev = self.db.one("SELECT id FROM events WHERE id>? AND dst=? ORDER BY id LIMIT 1", (before, target))
                if ev:
                    break
                self._wait(until)
            time.sleep(0.3)  # the alert is written just after the event
            alert = self.db.one("SELECT a.id FROM alerts a JOIN alert_events x ON x.alert_id=a.id WHERE x.event_id=? "
                                "ORDER BY a.severity='critical' DESC,a.id DESC LIMIT 1", (ev["id"],))
            return {"event": ev["id"], "alert": alert and alert["id"]}
        finally:
            self.lock.release()

    def finish(self):
        """Stop watching the practice folders and delete them. What was recorded stays in the log."""
        with self.lock:
            self._clean()

    @staticmethod
    def _wait(until):
        if time.time() > until:
            raise ValueError("The monitor did not notice the practice copy in time. Try again in a moment.")
        time.sleep(0.2)

    def _clean(self):
        for r in self._roots():
            self.monitor.remove_root(r["id"])
        if not os.path.isfile(os.path.join(self.folder, NOTE)):
            return
        # Only what the practice run made. Anything else the user put there stays.
        for f in (os.path.join(PRIVATE, FILE), os.path.join(USB, FILE), NOTE):
            if os.path.isfile(os.path.join(self.folder, f)):
                os.remove(os.path.join(self.folder, f))
        for d in (PRIVATE, USB, ""):
            try:
                os.rmdir(os.path.join(self.folder, d))
            except OSError:
                pass
