"""Rebuild the public demo in docs/ from the real dashboard files and the recorded evidence.

    python tools/build_demo.py

Run it after changing ftms/web or docs/evidence. GitHub Pages serves the docs folder.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ftms import __version__, journeys  # noqa: E402
from ftms.policy import DEFAULTS  # noqa: E402

OUT = ROOT / "docs" / "demo"
BASE = "C:\\MonitorPractice\\"
FINANCE = BASE + "Finance"


def recorded():
    """The dashboard's data, taken from the JSON audit report. The report leaves out a few links between records
    (which events belong to an alert, the list of sensitive files), and those are worked out again here."""
    report = json.loads((ROOT / "docs/evidence/sample-audit-report.json").read_text(encoding="utf-8"))
    s, events = report["summary"], sorted(report["events"], key=lambda e: e["id"])

    def find(folder, name, kind=None):
        path = BASE + folder + "\\" + name
        return next(e for e in events if path in (e["src"], e["dst"]) and kind in (None, e["type"]))

    dump = [e["id"] for e in events if (e["dst"] or "").startswith(BASE + "USB drive\\dump\\")]
    tied = {"sensitive_deleted": [e["id"] for e in events if e["type"] == "DELETE"],
            "sensitive_modified": [e["id"] for e in events if e["type"] == "MODIFY"],
            "integrity_mismatch": [e["id"] for e in events if e["integrity"] == "MISMATCH"],
            "bulk_transfer": dump, "outbound": dump}
    times = {e["id"]: e["ts"] for e in events}
    alerts = []
    for a in s["alerts"]:
        ids = tied.get(a["rule"]) or [e["id"] for e in events if e["dst"] and not e["authorized"] and a["detail"].endswith(f" to {e['dst']}.")]
        if len(ids) != a["count"]:
            raise SystemExit(f"Alert {a['id']} covers {a['count']} events but {len(ids)} were matched")
        alerts.append({**a, "event_ids": ids, "last_ts": max(times[i] for i in ids)})

    checks = [{"event_id": e["id"], "ts": e["ts"], "kind": "edit" if e["type"] == "MODIFY" else "transfer", "path": e["dst"] or e["src"],
               "result": e["integrity"], "pre_sha256": e["pre_sha256"], "post_sha256": e["post_sha256"]}
              for e in events if e["integrity"] in ("VERIFIED", "MISMATCH", "CHANGED")]

    budget, payroll = find("Finance", "budget-2027.csv", "MODIFY"), find("USB drive", "payroll-december.csv")
    contract = find("Team share", "supplier-contract.txt")
    inside = "inside sensitive folder " + FINANCE
    files = [(FINANCE + "\\budget-2027.csv", budget["post_sha256"], budget["pre_sha256"], inside),
             (BASE + "Approved archive\\budget-2027.csv", budget["pre_sha256"], None, f"copy of sensitive file {FINANCE}\\budget-2027.csv"),
             (BASE + "Cloud sync\\holiday-photos.csv", payroll["post_sha256"], None, f"copy of sensitive file {FINANCE}\\payroll-december.csv"),
             (FINANCE + "\\payroll-december.csv", payroll["pre_sha256"], None, inside),
             (BASE + "Team share\\supplier-contract.txt", contract["post_sha256"], None, f"copy of sensitive file {FINANCE}\\supplier-contract.txt"),
             (BASE + "USB drive\\payroll-december.csv", payroll["post_sha256"], None, "name matches rule *payroll*")]
    # File counts as shown on the Locations page during the recording (docs/evidence/screenshots/07-locations.png).
    held = {"Approved archive": 3, "Finance": 2, "Projects": 201, "USB drive": 201, "Team share": 1, "Downloads": 1, "Cloud sync": 1}
    places = {p["label"]: p for p in s["locations"]}
    places = [{**places[n], "id": i, "auto": 0, "state": "watching", "indexed": c} for i, (n, c) in enumerate(held.items(), 1)]
    # The map and the routes come from the same code the program uses.
    alerts_of = {}
    for a in alerts:
        if a["severity"] != "low":
            for i in a["event_ids"]:
                alerts_of.setdefault(i, []).append(a["id"])

    def lookup(paths):
        return [e for e in events if e["src"] in paths or e["dst"] in paths]
    return {
        "map": journeys.build_map(events, places, alerts_of),
        "routes": {e["id"]: [x["id"] for x in journeys.journey(e, lookup)] for e in events},
        "version": __version__, "now": s["end"], "chain": s["audit_chain"], "events": events, "alerts": alerts, "checks": checks,
        "files": [{"path": p, "sha256": now, "baseline_sha256": first or now, "sens_reason": why} for p, now, first, why in files],
        "locations": places,
        "policy": {**DEFAULTS, "sensitive_dirs": [FINANCE], "approved_destinations": [BASE + "Approved archive"]},
        "report": {"id": 1, "ts": s["end"], "title": s["period"], "base": "sample-audit-report", "ai": 0},
    }


def build():
    """Every generated file and its text."""
    files = {n: (ROOT / "ftms/web" / n).read_text(encoding="utf-8") for n in ("app.js", "style.css", "icon.svg")}
    files["fonts/OFL.txt"] = (ROOT / "ftms/web/fonts/OFL.txt").read_text(encoding="utf-8")
    files["data.json"] = json.dumps(recorded(), separators=(",", ":")) + "\n"
    return files


if __name__ == "__main__":
    (OUT / "fonts").mkdir(parents=True, exist_ok=True)
    (OUT / "fonts/overpass.woff2").write_bytes((ROOT / "ftms/web/fonts/overpass.woff2").read_bytes())
    for name, text in build().items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
        print("docs/demo/" + name)
