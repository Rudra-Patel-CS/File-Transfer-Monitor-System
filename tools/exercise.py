"""Produce real evidence: perform real file operations while the monitor runs, then save what it recorded.

Nothing is faked. The script makes a practice folder, copies, moves, edits and deletes files in it, and the running
monitor has to notice by itself. Practice folders marked as "usb", "network" and "cloud" stand in for real devices,
because a script cannot plug in a USB drive.

    python run.py --data practice-data          (in one window)
    python tools/exercise.py                    (in another)
"""
import argparse
import json
import os
import re
import shutil
import time
import urllib.request


class Api:
    def __init__(self, base):
        self.base = base
        page = urllib.request.urlopen(base).read().decode()
        self.token = re.search(r'monitor-token" content="([^"]+)', page).group(1)

    def __call__(self, path, data=None):
        req = urllib.request.Request(f"{self.base}/api/{path}", None if data is None else json.dumps(data).encode(),
                                     {"X-Monitor-Token": self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            raw = r.read()
        return raw if path.startswith("reports/") else json.loads(raw)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8765")
    p.add_argument("--folder", default=os.path.join(os.path.expanduser("~"), "MonitorPractice"))
    p.add_argument("--bulk", type=int, default=200)
    p.add_argument("--save", help="folder to save the report files in")
    a = p.parse_args()
    if os.path.exists(a.folder):
        raise SystemExit(f"{a.folder} already exists. Delete it or choose another with --folder.")
    api = Api(a.url)
    d = {n: os.path.join(a.folder, n) for n in ("Finance", "Projects", "Downloads", "USB drive", "Team share", "Cloud sync", "Approved archive")}
    for path in d.values():
        os.makedirs(path)

    def write(folder, name, text):
        path = os.path.join(d[folder], name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    payroll = write("Finance", "payroll-december.csv", "name,amount\n" + "".join(f"employee {i},{30000 + i * 7}\n" for i in range(400)))
    budget = write("Finance", "budget-2027.csv", "team,budget\n" + "".join(f"team {i},{i * 1500}\n" for i in range(200)))
    contract = write("Finance", "supplier-contract.txt", "Terms agreed with the supplier.\n" * 80)
    notes = write("Projects", "meeting-notes.txt", "Agenda and actions.\n" * 40)
    plan = write("Projects", "release-plan.txt", "Milestones.\n" * 60)
    os.makedirs(os.path.join(d["Projects"], "dataset"))
    for i in range(a.bulk):
        write("Projects", os.path.join("dataset", f"sample-{i:03}.txt"), f"measurement {i}\n" * 20)

    old = api("policy")["settings"]
    api("policy", {"sensitive_dirs": old["sensitive_dirs"] + [d["Finance"]],
                   "approved_destinations": old["approved_destinations"] + [d["Approved archive"]]})
    for name, role in (("Finance", "watched"), ("Projects", "watched"), ("Approved archive", "watched"), ("Downloads", "downloads"),
                       ("USB drive", "usb"), ("Team share", "network"), ("Cloud sync", "cloud")):
        api("locations", {"path": d[name], "role": role})
    while api("status")["scanning"]:
        time.sleep(0.3)

    def step(text, fn):
        print("-", text, flush=True)
        fn()
        time.sleep(5)

    def download():
        part = os.path.join(d["Downloads"], "driver-setup.zip.crdownload")
        with open(part, "wb") as f:
            f.write(os.urandom(300_000))
        time.sleep(1)
        os.rename(part, part[:-11])

    def tamper():
        with open(contract, encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(d["Team share"], "supplier-contract.txt"), "w", encoding="utf-8") as f:
            f.write(text.replace("agreed", "changed", 1))

    def edit():
        with open(budget, "a", encoding="utf-8") as f:
            f.write("team 999,9999999\n")

    def bulk():
        for i in range(a.bulk):
            shutil.copy(os.path.join(d["Projects"], "dataset", f"sample-{i:03}.txt"), os.path.join(d["USB drive"], "dump"))

    step("Copy an ordinary file between folders", lambda: shutil.copy(notes, d["Approved archive"]))
    step("Copy a sensitive file to an approved folder", lambda: shutil.copy(budget, d["Approved archive"]))
    step("Finish a download", download)
    step("Copy a sensitive file to the USB drive", lambda: shutil.copy(payroll, d["USB drive"]))
    step("Copy a sensitive file to the cloud folder under another name", lambda: shutil.copy(payroll, os.path.join(d["Cloud sync"], "holiday-photos.csv")))
    step("Place an altered copy of a sensitive file on the network share", tamper)
    step("Edit a sensitive file", edit)
    step("Move an ordinary file", lambda: shutil.move(plan, d["Approved archive"]))
    step("Delete a sensitive file", lambda: os.remove(contract))
    os.makedirs(os.path.join(d["USB drive"], "dump"))
    step(f"Copy {a.bulk} files to a new folder on the USB drive", bulk)
    time.sleep(6)

    rid = api("reports", {"hours": 1})["id"]
    o = api("overview?hours=1")
    print(json.dumps({"events": {k: v for k, v in o["by_type"].items() if v}, "alerts": o["alerts_by_severity"],
                      "integrity": o["integrity"], "audit_log_intact": o["audit_chain"]["ok"]}, indent=2))
    if a.save:
        os.makedirs(a.save, exist_ok=True)
        for fmt in ("pdf", "html", "csv", "json"):
            with open(os.path.join(a.save, f"sample-audit-report.{fmt}"), "wb") as f:
                f.write(api(f"reports/{rid}.{fmt}"))
    print(f"Done. Open {a.url} to look around. The practice files are in {a.folder}.")


if __name__ == "__main__":
    main()
