"""The map, the route of one file, the route filters and the practice run."""
import os
import shutil

import pytest

from ftms import journeys
from ftms.practice import FILE, PRIVATE, USB, Practice

PLACES = [{"id": 1, "path": "C:\\Work"}, {"id": 2, "path": "C:\\Work\\Private"}, {"id": 3, "path": "E:\\"}, {"id": 4, "path": "/srv/share"}]


def test_place_is_the_most_specific_one():
    find = lambda p: (journeys.place_of(p, PLACES) or {}).get("id")
    assert [find(p) for p in ("C:\\Work\\a.txt", "c:\\work\\PRIVATE\\a.txt", "C:\\Workshop\\a.txt", "E:\\x\\a.txt", "/srv/share/a", "/srv/Share/a", None)] == [1, 2, None, 3, 4, None, None]


def test_map_follows_real_copies(lab):
    lab.start()
    plan, secret = lab.work / "plan.txt", lab.secure / "secret.txt"
    plan.write_text("plan " * 50)
    secret.write_text("private " * 50)
    old = lab.work / "old.txt"
    old.write_text("nothing like the others")
    lab.settle()
    shutil.copy(plan, lab.other)
    shutil.copy(secret, lab.usb)
    lab.settle()
    os.remove(old)
    lab.settle()
    m = lab.get("/api/map").get_json()
    ids = {p["label"]: p["id"] for p in m["places"]}
    flows = {(f["from"], f["to"]): f for f in m["flows"]}
    assert flows[ids["work"], ids["other"]]["count"] == 1 and not flows[ids["work"], ids["other"]]["alerts"]
    out = flows[ids["secure"], ids["usb"]]
    assert out["alerts"] and m["flows"][0] == out and m["left"] == {"usb": 1}
    assert m["marks"][str(ids["work"])]["deleted"] == 1
    assert [s["type"] for s in m["story"]][-1] == "DELETE"

    # A finished alert no longer marks the line.
    for a in out["alerts"]:
        lab.post(f"/api/alerts/{a}", {"status": "resolved"})
    assert not any(f["alerts"] for f in lab.get("/api/map").get_json()["flows"])

    # The route of a file covers its copies, and the filters return exactly one line of the map.
    shutil.copy(lab.usb / "secret.txt", lab.cloud)
    lab.settle()
    first = next(e for e in lab.events("COPY") if e["dst"] == str(lab.usb / "secret.txt"))
    route = lab.get(f"/api/events/{first['id']}/journey").get_json()["events"]
    assert {str(lab.usb / "secret.txt"), str(lab.cloud / "secret.txt")} <= {e["dst"] for e in route}
    assert all("plan" not in e["name"] for e in route)
    q = {"from": str(lab.secure), "to": str(lab.usb)}
    r = lab.client.get("/api/events", query_string=q, headers=lab.headers).get_json()
    assert [e["name"] for e in r["events"]] == ["secret.txt"]
    assert lab.get("/api/events/999999/journey").status_code == 404


def test_runs_of_files_become_one_step():
    ev = lambda i, **k: {"id": i, "ts": i, "type": "COPY", "name": f"{i}.txt", "src": f"C:\\Work\\{i}.txt", "dst": f"E:\\{i}.txt", "zone_src": "watched",
                         "zone_dst": "usb", "direction": "outbound", "sensitive": 0, "authorized": 1, "integrity": "VERIFIED", **k}
    m = journeys.build_map([ev(1), ev(2), ev(3, sensitive=1, authorized=0), ev(4)], PLACES, {3: [9]})
    assert [(s["count"], s["alerts"]) for s in m["story"]] == [(2, []), (1, [9]), (1, [])]
    assert m["flows"] == [{"from": 1, "to": 3, "count": 4, "alerts": [9]}]


def test_practice_run_raises_an_alert_and_cleans_up(lab, tmp_path):
    lab.start()
    folder = tmp_path / "practice"
    p = lab.app.practice = Practice(lab.db, lab.monitor, str(folder))
    r = lab.post("/api/practice", {"on": True}).get_json()
    a = lab.get(f"/api/alerts/{r['alert']}").get_json()
    assert a["rule"] == "sensitive_outbound" and a["events"][0]["dst"] == str(folder / USB / FILE)
    assert p.active() and lab.get("/api/map").get_json()["practice"]
    (folder / PRIVATE / "mine.txt").write_text("keep me")
    assert lab.post("/api/practice", {"on": False}).status_code == 200
    lab.settle()
    assert not p.active() and not (folder / USB).exists()
    assert (folder / PRIVATE / "mine.txt").read_text() == "keep me"
    assert not lab.events("DELETE")
    # A folder with other files in it is never touched.
    with pytest.raises(ValueError):
        p.start()
    lab.monitor.stop()
    assert lab.post("/api/practice", {"on": True}).status_code == 400
