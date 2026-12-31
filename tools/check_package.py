"""Check the finished FileTransferMonitor.exe the way a new user meets it. Runs on Windows, on GitHub or a test PC.

    python tools/check_package.py dist\\FileTransferMonitor.exe

The program is started from a folder with spaces and non-English letters, and without Python on its path. Python is only used
here to do the checking. It uses a test entry in Credential Manager and the normal data folder, which must not exist yet.
"""
import argparse
import base64
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

import keyring
import psutil
from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import Api  # noqa: E402

DATA = Path(os.environ["LOCALAPPDATA"], "FileTransferMonitor")
SERVICE, ACCOUNT, FAKE_KEY = "SecureFileTransferMonitor", "groq_api_key", "gsk_not_a_real_key_only_for_this_test"
user32 = ctypes.WinDLL("user32")
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def check(ok, text):
    print(("PASS  " if ok else "FAIL  ") + text, flush=True)
    if not ok:
        log = DATA / "monitor.log"
        print(log.read_text(encoding="utf-8")[-4000:] if log.is_file() else "no monitor.log")
        raise SystemExit(1)


def wait(what, seconds, text):
    until = time.time() + seconds
    while time.time() < until:
        found = what()
        if found:
            check(True, text)
            return found
        time.sleep(0.3)
    check(False, text)


def close_window():
    """Press the X, then Yes, like a person does."""
    user32.PostMessageW(user32.FindWindowW(None, "File Transfer Monitor"), 0x0010, 0, 0)
    box = wait(lambda: user32.FindWindowW(None, "Stop the monitor?"), 10, "closing the window asks first")
    user32.PostMessageW(box, 0x0111, 6, 0)


def main():
    socket.setdefaulttimeout(60)   # a hung answer is a failure, not an endless wait
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("exe")
    a = p.parse_args()
    if DATA.exists():
        raise SystemExit(f"{DATA} already exists. This check needs a PC where the program has not been used.")
    lab = Path(tempfile.mkdtemp()) / "Téléchargements नया folder"
    lab.mkdir()
    exe, temp = lab / "FileTransferMonitor.exe", lab / "temp"
    shutil.copy(a.exe, exe)
    temp.mkdir()
    windir = os.environ["WINDIR"]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "PIP", "GROQ"))}
    env.update(PATH=rf"{windir}\System32;{windir}", TEMP=str(temp), TMP=str(temp))

    def launch(*args):
        return subprocess.Popen([str(exe), *args], env=env, cwd=lab)

    def running():
        return [q for q in psutil.process_iter(["name"]) if q.info["name"] == exe.name]

    def ready():
        try:
            port = (DATA / "port.txt").read_text()
            return Api(f"http://127.0.0.1:{port}") if port else None
        except (OSError, urllib.error.URLError):
            return None

    keyring.set_password(SERVICE, ACCOUNT, FAKE_KEY)
    began = time.time()
    first = launch()   # opens the browser too, as it would for a person
    api = wait(ready, 90, "starts and serves the dashboard")
    print(f"      ready after {time.time() - began:.0f} seconds")
    window = wait(lambda: user32.FindWindowW(None, "File Transfer Monitor"), 20, "shows its window")
    for name in ("app.js", "style.css", "icon.svg", "fonts/overpass.woff2"):
        with urllib.request.urlopen(f"{api.base}/static/{name}") as r:
            check(r.status == 200 and len(r.read()) > 100, f"has {name}")

    loaded = {m.path.lower() for q in running() for m in q.memory_maps()}
    check(any("python3" in os.path.basename(x) for x in loaded), "carries its own Python")
    check(not [x for x in loaded if x.startswith((sys.base_prefix.lower(), sys.prefix.lower()))], "uses nothing from the Python installed here")

    state = api("ai")
    check(state["configured"] and state["stored_in"] == "system credential store", "reads the key from Windows Credential Manager")
    try:
        api("ai/key", {"key": FAKE_KEY})
        answer = "accepted"
    except urllib.error.HTTPError as e:
        answer = json.loads(e.read())["error"]
    check("rejected this API key" in answer, f"reaches Groq over a secure connection: {answer}")
    api("ai/forget", {})
    check(keyring.get_password(SERVICE, ACCOUNT) is None, "removes the key from Windows Credential Manager")

    alert = api("practice", {"on": True})
    check(alert["event"] and alert["alert"], "practice run catches the copy to the pretend USB drive")
    api("practice", {"on": False})
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("exercise.py")), "--url", api.base, "--folder", str(lab / "practice"),
                    "--bulk", "60", "--save", str(lab / "report")], check=True)
    total = api("events?limit=500")
    kinds = {e["type"] for e in total["events"]}
    check({"COPY", "UPLOAD", "DOWNLOAD", "MOVE", "MODIFY", "DELETE"} <= kinds, f"catches real file activity: {', '.join(sorted(kinds))}")
    print(f"      program named for {sum(bool(e['process']) for e in total['events'])} of {total['total']} events")
    check((lab / "report/sample-audit-report.pdf").read_bytes().startswith(b"%PDF"), "makes a PDF report")

    count = len(running())
    again = launch()
    wait(lambda: again.poll() is not None, 60, "a second double-click closes again")
    check(again.returncode == 0 and len(running()) == count, "and leaves one monitor running")

    user32.SetForegroundWindow(window)
    time.sleep(2.5)
    r = wintypes.RECT()
    user32.GetWindowRect(window, ctypes.byref(r))
    shot = lab / "window.png"
    ImageGrab.grab((r.left, r.top, r.right, r.bottom)).save(shot)
    print("WINDOW-PNG " + base64.b64encode(shot.read_bytes()).decode())

    close_window()
    wait(lambda: first.poll() is not None and not running(), 40, "stops completely")
    check(not (DATA / "port.txt").exists(), "forgets its old address")
    check(not list(temp.glob("_MEI*")), "leaves no unpacked files behind")
    check(sorted(x.name for x in lab.iterdir()) == ["FileTransferMonitor.exe", "practice", "report", "temp", "window.png"], "writes nothing next to itself")

    with socket.socket() as busy:   # another program has the usual port
        busy.bind(("127.0.0.1", 8765))
        busy.listen()
        second = launch("--no-browser")
        api = wait(ready, 90, "starts again while another program uses the usual port")
        check(not api.base.endswith(":8765"), f"on another port: {api.base}")
        kept = api("events?limit=1")["total"]
        check(kept >= total["total"], f"still has its history: {kept} events")
        check(any(x["label"] == "Finance" for x in api("locations")["locations"]), "still has its folders")
        wait(lambda: user32.FindWindowW(None, "File Transfer Monitor"), 20, "shows its window again")
        close_window()
        wait(lambda: second.poll() is not None and not running(), 40, "stops again")
    log = DATA / "monitor.log"
    print("monitor.log:", (log.read_text(encoding="utf-8") if log.is_file() else "") or "empty")


if __name__ == "__main__":
    main()
