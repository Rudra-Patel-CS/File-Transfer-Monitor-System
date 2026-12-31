"""Real copies, moves, edits and deletes, checked through the whole pipeline."""
import hashlib
import os
import shutil
import subprocess
import sys
import time

import pytest

from ftms import engine as engine_module
from ftms import platforms as pf


def one(rows):
    assert len(rows) == 1, [(r.get("type"), r.get("src"), r.get("dst"), r.get("title")) for r in rows]
    return rows[0]


def test_copy_is_found_with_source_and_hashes(lab):
    (lab.work / "a.txt").write_text("quarterly numbers")
    lab.start()
    shutil.copy(lab.work / "a.txt", lab.other / "a.txt")
    lab.settle()
    e = one(lab.events())
    assert (e["type"], e["src"], e["dst"]) == ("COPY", str(lab.work / "a.txt"), str(lab.other / "a.txt"))
    want = hashlib.sha256(b"quarterly numbers").hexdigest()
    assert e["pre_sha256"] == e["post_sha256"] == want
    assert e["pre_md5"] == hashlib.md5(b"quarterly numbers").hexdigest()
    assert e["integrity"] == "VERIFIED" and e["authorized"] == 1 and not lab.alerts()


def test_move_between_watched_folders(lab):
    (lab.work / "a.txt").write_text("move me")
    lab.start()
    shutil.move(lab.work / "a.txt", lab.other / "a.txt")
    lab.settle()
    e = one(lab.events())
    assert (e["type"], e["src"], e["dst"], e["integrity"]) == \
        ("MOVE", str(lab.work / "a.txt"), str(lab.other / "a.txt"), "VERIFIED")


def test_move_across_drives_is_copy_then_delete(lab):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy2(lab.secure / "plan.docx", lab.usb / "plan.docx")
    os.remove(lab.secure / "plan.docx")
    lab.settle()
    e = one(lab.events())
    assert e["op"] == "MOVE" and e["direction"] == "outbound"


def test_copy_then_later_delete_upgrades_to_move(lab):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy2(lab.secure / "plan.docx", lab.usb / "plan.docx")
    lab.settle()
    assert one(lab.events())["type"] == "COPY"
    os.remove(lab.secure / "plan.docx")
    lab.settle()
    assert one(lab.events())["type"] == "MOVE"
    assert "moved to USB drive" in one(lab.alerts("sensitive_outbound"))["title"]


@pytest.mark.parametrize("target,channel,etype", [
    ("usb", "USB drive", "COPY"), ("share", "network share", "COPY"), ("cloud", "cloud-synced folder", "UPLOAD")])
def test_sensitive_file_leaving_raises_critical_alert(lab, target, channel, etype):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy(lab.secure / "plan.docx", getattr(lab, target) / "plan.docx")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == etype and e["direction"] == "outbound" and e["authorized"] == 0
    a = one(lab.alerts())
    assert a["severity"] == "critical" and a["title"] == f"Sensitive file copied to {channel}"


def test_renamed_copy_is_still_recognised(lab):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy(lab.secure / "plan.docx", lab.work / "holiday.jpg")
    lab.settle()
    shutil.copy(lab.work / "holiday.jpg", lab.usb / "cat.jpg")
    lab.settle()
    assert [e["sensitive"] for e in lab.events()] == [1, 1]
    assert one(lab.alerts("sensitive_outbound"))["severity"] == "critical"


def test_approved_destination_is_logged_without_alert(lab):
    lab.engine.policy.update({"approved_destinations": [str(lab.other)]})
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    shutil.copy(lab.secure / "plan.docx", lab.other / "plan.docx")
    lab.settle()
    e = one(lab.events())
    assert e["authorized"] == 1 and "approved destination" in e["auth_reason"] and not lab.alerts()


def test_tampered_copy_is_a_hash_mismatch(lab):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    (lab.usb / "plan.docx").write_text("secret plan, altered on the way")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == "COPY" and e["integrity"] == "MISMATCH" and e["pre_sha256"] != e["post_sha256"]
    assert one(lab.alerts("integrity_mismatch"))["title"] == "Integrity failure: file hash mismatch detected"
    assert lab.db.one("SELECT result FROM integrity_checks")["result"] == "MISMATCH"


def test_edit_of_sensitive_file(lab):
    f = lab.secure / "plan.docx"
    f.write_text("secret plan")
    (lab.work / "n.txt").write_text("x")
    lab.start()
    f.write_text("tampered")
    (lab.work / "n.txt").write_text("y")
    lab.settle()
    assert len(lab.events("MODIFY")) == 2
    assert one(lab.alerts())["rule"] == "sensitive_modified"
    assert lab.engine.verify_file(str(f)) == "CHANGED"
    lab.engine.accept_baseline(str(f))
    assert lab.engine.verify_file(str(f)) == "VERIFIED"


def test_touch_without_content_change_is_silent(lab):
    f = lab.secure / "plan.docx"
    f.write_text("secret plan")
    lab.start()
    os.utime(f)
    f.write_text("secret plan")
    lab.settle()
    assert not lab.events()


def test_editor_save_through_temp_file_is_one_edit(lab):
    f = lab.secure / "plan.docx"
    f.write_text("v1")
    lab.start()
    (lab.secure / "~WRD0001.tmp").write_text("v2")
    os.rename(f, lab.secure / "~WRL0002.tmp")
    os.rename(lab.secure / "~WRD0001.tmp", f)
    os.remove(lab.secure / "~WRL0002.tmp")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == "MODIFY" and e["pre_sha256"] == hashlib.sha256(b"v1").hexdigest()


def test_hiding_sensitive_file_under_temp_name(lab):
    f = lab.secure / "plan.docx"
    f.write_text("secret")
    lab.start()
    shutil.copy(f, lab.usb / "x.tmp")
    lab.settle()
    assert one(lab.alerts("sensitive_outbound"))


def test_rename_away_from_rule(lab):
    f = lab.work / "payroll.xlsx"
    f.write_text("salaries")
    lab.start()
    os.rename(f, lab.work / "notes.xlsx")
    lab.settle()
    assert one(lab.events())["type"] == "RENAME"
    assert one(lab.alerts())["rule"] == "sensitive_renamed"
    shutil.copy(lab.work / "notes.xlsx", lab.usb / "notes.xlsx")
    lab.settle()
    assert one(lab.alerts("sensitive_outbound"))


def test_delete(lab):
    (lab.secure / "plan.docx").write_text("secret")
    lab.start()
    os.remove(lab.secure / "plan.docx")
    lab.settle()
    assert one(lab.events())["type"] == "DELETE"
    assert one(lab.alerts())["rule"] == "sensitive_deleted"


def test_folder_delete_reports_each_file(lab):
    d = lab.work / "sub"
    d.mkdir()
    for i in range(3):
        (d / f"{i}.txt").write_text(str(i))
    lab.start()
    shutil.rmtree(d)
    lab.settle()
    assert len(lab.events("DELETE")) == 3 and len(lab.events()) == 3


def test_folder_move_reports_each_file(lab):
    d = lab.work / "sub"
    d.mkdir()
    for i in range(3):
        (d / f"{i}.txt").write_text(f"file {i}")
    lab.start()
    shutil.move(str(d), str(lab.other / "sub"))
    lab.settle()
    assert sorted(e["dst"] for e in lab.events("MOVE")) == [str(lab.other / "sub" / f"{i}.txt") for i in range(3)]
    assert len(lab.events()) == 3


def test_windows_style_move_reported_as_delete_and_create(lab):
    """Windows reports a move between folders as delete + create, and a deleted folder as one path."""
    d = lab.work / "sub"
    d.mkdir()
    for i in range(3):
        (d / f"{i}.txt").write_text(f"file {i}")
    lab.engine.start()
    for i in range(3):
        st = pf.norm(d / f"{i}.txt")
        lab.engine.put_index(st, *engine_module.hash_file(st))
    shutil.move(str(d), str(lab.other / "sub"))
    lab.engine.submit("deleted", str(d))
    for i in range(3):
        lab.engine.submit("created", str(lab.other / "sub" / f"{i}.txt"))
    lab.settle()
    assert len(lab.events("MOVE")) == 3 and len(lab.events()) == 3


def test_download_with_partial_file(lab):
    lab.start()
    p = lab.downloads / "setup.zip.crdownload"
    p.write_bytes(b"half")
    time.sleep(0.6)
    p.write_bytes(b"complete file")
    os.rename(p, lab.downloads / "setup.zip")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == "DOWNLOAD" and e["direction"] == "inbound" and "partial" in e["basis"]


def test_download_mark_gives_the_site_without_its_query(lab):
    lab.start()
    f = lab.work / "tool.zip"
    f.write_bytes(b"zip")
    url = "https://example.com/tool.zip?token=abc"
    if os.name == "nt":
        with open(str(f) + ":Zone.Identifier", "w") as s:
            s.write(f"[ZoneTransfer]\nZoneId=3\nHostUrl={url}\n")
    else:
        try:
            os.setxattr(f, "user.xdg.origin.url", url.encode())
        except OSError:
            pytest.skip("no extended attributes here")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == "DOWNLOAD" and e["src"] == "https://example.com/tool.zip"


def test_import_from_usb_is_inbound(lab):
    (lab.usb / "photo.jpg").write_bytes(b"jpeg data")
    lab.start()
    shutil.copy(lab.usb / "photo.jpg", lab.work / "photo.jpg")
    lab.settle()
    e = one(lab.events())
    assert e["type"] == "COPY" and e["direction"] == "inbound" and e["integrity"] == "VERIFIED"


def test_bulk_transfer(lab):
    lab.engine.policy.update({"bulk_threshold": 20})
    for i in range(30):
        (lab.work / f"{i}.txt").write_text(f"file number {i}")
    lab.start()
    (lab.other / "dump").mkdir()
    for i in range(30):
        shutil.copy(lab.work / f"{i}.txt", lab.other / "dump")
    lab.settle()
    assert len(lab.events("COPY")) == 30
    a = one(lab.alerts("bulk_transfer"))
    assert a["title"] == "Suspicious movement: 30 files transferred to unknown directory" and a["count"] == 30
    assert lab.db.scalar("SELECT COUNT(*) FROM alert_events WHERE alert_id=?", (a["id"],)) == 30


def test_similar_alerts_are_merged(lab):
    for i in range(4):
        (lab.secure / f"{i}.txt").write_text(f"secret {i}")
    lab.start()
    for i in range(4):
        shutil.copy(lab.secure / f"{i}.txt", lab.usb)
    lab.settle()
    assert one(lab.alerts("sensitive_outbound"))["count"] == 4


def test_changes_made_while_off_are_found_at_start(lab):
    f, g = lab.secure / "a.txt", lab.work / "b.txt"
    f.write_text("one")
    g.write_text("two")
    lab.start()
    lab.monitor.stop()
    f.write_text("tampered while off")
    g.unlink()
    lab.monitor.start()
    lab.wait_ready()
    assert sorted((e["type"], e["origin"], e["process"]) for e in lab.events()) == \
        [("DELETE", "scan", None), ("MODIFY", "scan", None)]
    assert one(lab.alerts())["rule"] == "sensitive_modified"


def test_drive_plugged_in_and_removed(lab, monkeypatch):
    (lab.secure / "plan.docx").write_text("secret plan")
    lab.start()
    lab.monitor.remove_root(lab.db.scalar("SELECT id FROM roots WHERE path=?", (str(lab.usb),)))
    lab.engine.policy.update({"auto_usb": True})
    drives = [{"path": str(lab.usb), "role": "usb", "label": "KINGSTON"}]
    monkeypatch.setattr(pf, "list_volumes", lambda: drives)
    lab.monitor.refresh_volumes()
    lab.wait_ready()
    shutil.copy(lab.secure / "plan.docx", lab.usb)
    lab.settle()
    assert one(lab.alerts("sensitive_outbound"))
    drives.clear()
    lab.monitor.refresh_volumes()
    assert not lab.db.one("SELECT 1 x FROM roots WHERE role='usb'")
    assert not lab.events("DELETE")


def test_process_holding_sensitive_file_is_identified(lab):
    f = lab.secure / "plan.docx"
    f.write_text("secret")
    lab.engine.policy.update({"watch_access": True})
    lab.start()
    child = subprocess.Popen([sys.executable, "-c", "import sys,time;f=open(sys.argv[1]);time.sleep(30)", str(f)])
    try:
        deadline = time.time() + 15
        while time.time() < deadline and not lab.events("ACCESS"):
            time.sleep(0.2)
        e = lab.events("ACCESS")[0]
        assert "python" in e["process"].lower() and e["user"] and e["process_source"] == "observed"
        assert lab.alerts("sensitive_access")
    finally:
        child.kill()
        child.wait()


def test_process_writing_a_file_is_identified(lab):
    lab.start()
    code = "import sys,time;f=open(sys.argv[1],'w');f.write('data');f.flush();time.sleep(3)"
    child = subprocess.Popen([sys.executable, "-c", code, str(lab.work / "out.txt")])
    child.wait()
    lab.settle()
    e = one(lab.events("CREATE"))
    assert "python" in (e["process"] or "").lower() and e["pid"]
