import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ftms import engine as engine_module  # noqa: E402
from ftms.server import App, create_server  # noqa: E402


class Lab:
    """A running monitor over real temporary folders. Every test does real file operations."""

    def __init__(self, base):
        self.base = base
        for d in ("work", "secure", "other", "usb", "share", "cloud", "downloads"):
            (base / d).mkdir()
            setattr(self, d, base / d)
        self.app = App(str(base / "appdata"))
        self.db, self.engine, self.monitor = self.app.db, self.app.engine, self.app.monitor
        self.engine.policy.update({"auto_usb": False, "auto_network": False, "auto_cloud": False,
                                   "watch_access": False, "sensitive_dirs": [str(self.secure)]})
        self.client = create_server(self.app).test_client()
        self.headers = {"X-Monitor-Token": self.app.token}

    def start(self):
        for name, role in (("work", "watched"), ("secure", "watched"), ("other", "watched"), ("usb", "usb"),
                           ("share", "network"), ("cloud", "cloud"), ("downloads", "downloads")):
            self.monitor.add_root(str(self.base / name), role)
        self.app.start()
        self.wait_ready()
        return self

    def wait_ready(self):
        deadline = time.time() + 20
        while time.time() < deadline:
            states = [s["state"] for s in list(self.monitor.status.values())]
            if states and all(s == "watching" for s in states):
                return
            time.sleep(0.05)
        raise AssertionError(self.monitor.status)

    def settle(self, timeout=40):
        """Wait until every notification has been worked through."""
        time.sleep(0.6)
        deadline, quiet = time.time() + timeout, 0
        while time.time() < deadline:
            quiet = quiet + 1 if self.engine.idle() else 0
            if quiet > 6:
                return
            time.sleep(0.1)
        raise AssertionError("events never settled")

    def events(self, *types):
        rows = self.db.all("SELECT * FROM events ORDER BY id")
        return [r for r in rows if not types or r["type"] in types]

    def alerts(self, rule=None):
        rows = self.db.all("SELECT * FROM alerts ORDER BY id")
        return [r for r in rows if rule is None or r["rule"] == rule]

    def get(self, url):
        return self.client.get(url, headers=self.headers)

    def post(self, url, json=None):
        return self.client.post(url, json=json or {}, headers=self.headers)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(engine_module, "SETTLE", 0.4)
    monkeypatch.setattr(engine_module, "TEMP_SETTLE", 0.8)
    monkeypatch.setattr(engine_module, "MOVE_WINDOW", 1.5)


@pytest.fixture
def lab(tmp_path, fast):
    lab = Lab(tmp_path)
    yield lab
    lab.app.stop()
