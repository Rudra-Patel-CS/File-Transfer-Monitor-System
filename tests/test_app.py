"""API, policy, audit log, reports and the Groq client."""
import json
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ftms import ai as ai_module
from ftms import platforms as pf
from ftms.policy import clean_settings
from ftms.reports import csv_safe


def test_api_needs_token_and_local_host(lab):
    assert lab.client.get("/api/status").status_code == 403
    assert lab.client.get("/api/status", headers={**lab.headers, "Host": "evil.example"}).status_code == 403
    assert lab.get("/api/status").status_code == 200
    assert lab.app.token in lab.client.get("/").text


def test_audit_log_detects_edits_and_removals(lab):
    for i in range(5):
        lab.db.audit("note", {"i": i})
    assert lab.db.verify_audit()["ok"]
    lab.db.execute("UPDATE audit_log SET data='{\"i\": 99}' WHERE id=3")
    assert lab.db.verify_audit()["broken_at"] == 3


def test_audit_log_detects_removed_record(lab):
    for i in range(5):
        lab.db.audit("note", {"i": i})
    lab.db.execute("DELETE FROM audit_log WHERE id=2")
    assert not lab.db.verify_audit()["ok"]


def test_policy_validation(lab):
    for bad in ({"nope": 1}, {"bulk_threshold": 0}, {"sensitive_dirs": ["relative"]}, {"watch_access": "yes"}, {"sensitive_patterns": "x"}):
        with pytest.raises(ValueError):
            clean_settings(bad)
        assert lab.post("/api/policy", bad).status_code == 400


def test_policy_change_reclassifies_files(lab):
    f = lab.work / "invoice.txt"
    f.write_text("x")
    lab.start()
    assert not lab.engine.row(str(f))["sensitive"]
    assert lab.post("/api/policy", {"sensitive_patterns": ["*invoice*"]}).status_code == 200
    assert lab.engine.row(str(f))["sensitive"]


def test_trust_needs_an_observed_process(lab):
    lab.engine.policy.update({"trusted_processes": ["backup.exe"], "authorized_users": ["asha"]})
    ev = {"sensitive": 1, "type": "DELETE", "src": "x", "dst": None, "direction": "internal", "process": "backup.exe",
          "user": "PC\\asha", "process_source": "unavailable"}
    assert not lab.engine.policy.authorize(ev)[0]
    assert lab.engine.policy.authorize({**ev, "process_source": "observed"})[0]


def test_reports_in_every_format(lab):
    (lab.secure / "plan <b>.docx" if os.name != "nt" else lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    for f in lab.secure.iterdir():
        shutil.copy(f, lab.usb)
    lab.settle()
    r = lab.post("/api/reports", {"hours": 24})
    assert r.status_code == 200, r.json
    for fmt, start in (("pdf", b"%PDF"), ("html", b"<!doctype"), ("csv", b"\xef\xbb\xbfid"), ("json", b"{")):
        got = lab.get(f"/api/reports/{r.json['id']}.{fmt}")
        assert got.status_code == 200 and got.data.startswith(start)
        assert b"plan <b>" not in got.data or fmt in ("csv", "json")
        got.close()
    assert csv_safe("=cmd()") == "'=cmd()"


def test_all_pages_of_the_api_answer(lab):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy(lab.secure / "plan.docx", lab.usb)
    lab.settle()
    for url in ("overview", "overview?hours=1", "overview?hours=720", "events?q=plan&flag=sensitive&type=COPY&direction=outbound",
                "events/1", "events.csv", "alerts?status=open", "alerts/1", "integrity", "locations", "browse",
                f"browse?path={lab.base}", "policy", "reports", "audit", "ai"):
        assert lab.get("/api/" + url).status_code == 200, url
    o = lab.get("/api/overview").json
    assert sum(b["outbound"] for b in o["buckets"]) == 1 and o["risk"] == "critical"
    assert lab.post("/api/alerts/1", {"status": "resolved", "note": "approved by phone"}).status_code == 200
    assert lab.get("/api/overview").json["open_alerts"] == 0
    assert lab.post("/api/integrity/verify").json["results"] == {"VERIFIED": 2}


# --- Groq client against a local stand-in server ---------------------------------------------
class FakeGroq(BaseHTTPRequestHandler):
    seen = []
    reply = "**Risk: high.** See alert 1."

    def _send(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers["Authorization"] != "Bearer gsk_test_key_000000000000":
            return self._send(401, {"error": {"message": "Invalid API Key"}})
        self._send(200, {"data": [{"id": "openai/gpt-oss-120b", "active": True}, {"id": "whisper-large-v3", "active": True}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeGroq.seen.append(body)
        self._send(200, {"choices": [{"message": {"content": FakeGroq.reply}}]})

    def log_message(self, *a):
        pass


@pytest.fixture
def groq(lab, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    srv = HTTPServer(("127.0.0.1", 0), FakeGroq)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    lab.app.ai.base = f"http://127.0.0.1:{srv.server_port}"
    lab.app.ai.keys._ring = None
    FakeGroq.seen.clear()
    yield lab
    srv.shutdown()


def test_groq_key_is_checked_and_never_stored_in_files(groq):
    lab = groq
    assert "Add your Groq API key" in lab.post("/api/ai/chat", {"question": "hi"}).json["error"]
    assert lab.post("/api/ai/key", {"key": "short"}).status_code == 502
    assert "rejected" in lab.post("/api/ai/key", {"key": "gsk_wrong_key_000000000000"}).json["error"]
    r = lab.post("/api/ai/key", {"key": "gsk_test_key_000000000000"})
    assert r.json["models"] == ["openai/gpt-oss-120b"] and r.json["hint"] == "…0000"
    assert "gsk_test" not in r.text
    lab.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for root, _, files in os.walk(lab.app.data_dir):
        for f in files:
            with open(os.path.join(root, f), "rb") as h:
                assert b"gsk_test_key" not in h.read()
    lab.post("/api/ai/forget")
    assert not lab.get("/api/ai").json["configured"]


def test_ai_features(groq):
    lab = groq
    (lab.secure / "plan.docx").write_text("the actual secret content")
    lab.start()
    shutil.copy(lab.secure / "plan.docx", lab.usb)
    lab.settle()
    lab.post("/api/ai/key", {"key": "gsk_test_key_000000000000"})
    assert "high" in lab.post("/api/ai/alert/1").json["text"]
    assert lab.post("/api/ai/chat", {"question": "What happened to plan.docx?", "history": [{"role": "user", "content": "x"}]}).json["text"]
    rid = lab.post("/api/reports", {"hours": 24, "ai": True}).json["id"]
    r = lab.get(f"/api/reports/{rid}.html")
    assert b"See alert 1" in r.data
    r.close()
    assert "the actual secret content" not in json.dumps(FakeGroq.seen)
    FakeGroq.reply = 'Sure: {"patterns":[{"pattern":"*contract*","why":"legal"},{"pattern":"*","why":"too broad"}]}'
    try:
        assert [s["pattern"] for s in lab.post("/api/ai/policy").json["suggestions"]] == ["*contract*"]
    finally:
        FakeGroq.reply = "ok"


def test_redaction():
    out = ai_module.redact({"user": "PC\\asha", "src": r"C:\Users\asha\x.txt", "l": ["/home/asha/y"]})
    assert out == {"user": "<user>", "src": r"C:\Users\<user>\x.txt", "l": ["/home/<user>/y"]}


# --- operating system lookups ------------------------------------------------------------------
def test_volume_listing_runs():
    for v in pf.list_volumes() + pf.cloud_folders():
        assert v["role"] in ("usb", "network", "cloud") and v["path"]


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_fixed_system_drive_is_not_usb():
    assert not any(v["path"].upper().startswith("C:") for v in pf.list_volumes())


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_mapped_share_is_a_network_drive(tmp_path):
    import subprocess
    share = r"\\localhost\C$"
    if subprocess.run(["net", "use", "Q:", share], capture_output=True).returncode:
        pytest.skip("cannot map a share here")
    try:
        assert any(v["path"] == "Q:\\" and v["role"] == "network" for v in pf.list_volumes())
    finally:
        subprocess.run(["net", "use", "Q:", "/delete", "/y"], capture_output=True)


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_credential_manager_keeps_the_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(ai_module, "SERVICE", "FileMonitorTest")
    store = ai_module.KeyStore()
    assert store._ring, "Credential Manager was not used"
    store.set("gsk_test_key_000000000000")
    try:
        assert ai_module.KeyStore().get() == "gsk_test_key_000000000000"
    finally:
        store.clear()
    assert ai_module.KeyStore().get() is None
