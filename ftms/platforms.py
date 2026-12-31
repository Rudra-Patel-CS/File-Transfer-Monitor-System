"""Everything that depends on the operating system: volumes, cloud folders, processes, users, download marks."""
import getpass
import json
import os
import sys
from pathlib import Path

import psutil

WINDOWS = os.name == "nt"
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "sshfs", "fuse.sshfs", "afpfs", "webdav", "davfs"}


def norm(path):
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(path))))


def key(path):
    """Comparison key. Windows paths are case-insensitive."""
    return os.path.normcase(os.path.normpath(str(path)))


def is_within(path, parent):
    p, q = key(path), key(parent)
    return p == q or p.startswith(q if q.endswith(os.sep) else q + os.sep)


# --- volumes ------------------------------------------------------------------
if WINDOWS:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    INVALID_HANDLE = ctypes.c_void_p(-1).value
    BUS_USB, BUS_SD, BUS_MMC, BUS_1394 = 7, 12, 13, 4

    def _bus_type(letter):
        """Ask the disk which bus it is on. USB hard disks report as 'fixed', so the drive type is not enough."""
        h = k32.CreateFileW(f"\\\\.\\{letter}:", 0, 3, None, 3, 0, None)
        if not h or h == INVALID_HANDLE:
            return None
        try:
            query = (ctypes.c_byte * 12)()   # StorageDeviceProperty, PropertyStandardQuery
            out = ctypes.create_string_buffer(1024)
            got = wintypes.DWORD()
            if not k32.DeviceIoControl(h, 0x002D1400, query, 12, out, 1024, ctypes.byref(got), None):
                return None
            return int.from_bytes(out.raw[28:32], "little")  # STORAGE_DEVICE_DESCRIPTOR.BusType
        finally:
            k32.CloseHandle(h)

    def _label(root):
        buf = ctypes.create_unicode_buffer(261)
        ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0)
        return buf.value if ok else ""

    def list_volumes():
        found = []
        mask = k32.GetLogicalDrives()
        for i in range(26):
            if not mask >> i & 1:
                continue
            letter = chr(65 + i)
            root = f"{letter}:\\"
            kind = k32.GetDriveTypeW(root)
            if kind == 4:
                # A share that is offline can block for a long time, so its label is not read.
                found.append({"path": root, "role": "network", "label": f"Network drive ({letter}:)"})
                continue
            if kind not in (2, 3):
                continue
            label = _label(root)
            if kind == 2 and not label and not os.path.isdir(root):
                continue  # card reader with no card
            if kind == 2 or _bus_type(letter) in (BUS_USB, BUS_SD, BUS_MMC, BUS_1394):
                found.append({"path": root, "role": "usb", "label": f"{label or 'USB drive'} ({letter}:)"})
            elif label.lower().startswith("google drive"):
                found.append({"path": root, "role": "cloud", "label": f"Google Drive ({letter}:)"})
        return found
else:
    def _removable(device):
        name = os.path.basename(os.path.realpath(device))
        sysdir = os.path.realpath(f"/sys/class/block/{name}")
        for d in (sysdir, os.path.dirname(sysdir)):
            try:
                if Path(d, "removable").read_text().strip() == "1":
                    return True
            except OSError:
                pass
        return "/usb" in sysdir

    def list_volumes():
        found = []
        for p in psutil.disk_partitions(all=True):
            if p.fstype.lower() in NETWORK_FS:
                found.append({"path": p.mountpoint, "role": "network", "label": f"Network share ({p.mountpoint})"})
            elif p.device.startswith("/dev/") and p.mountpoint != "/" and os.path.isdir(p.mountpoint) \
                    and (_removable(p.device) or (sys.platform == "darwin" and p.mountpoint.startswith("/Volumes/"))):
                found.append({"path": p.mountpoint, "role": "usb",
                              "label": f"USB drive ({os.path.basename(p.mountpoint)})"})
        return found


def cloud_folders():
    """Local folders that a sync client uploads from."""
    home = Path.home()
    found = {}

    def add(path, label):
        if path and os.path.isdir(path):
            found.setdefault(key(path), {"path": norm(path), "role": "cloud", "label": label})

    for var, label in (("OneDriveCommercial", "OneDrive (work)"), ("OneDriveConsumer", "OneDrive"),
                       ("OneDrive", "OneDrive")):
        add(os.environ.get(var), label)
    for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")):
        info = Path(base, "Dropbox", "info.json") if base else None
        if info and info.is_file():
            try:
                for account in json.loads(info.read_text(encoding="utf-8")).values():
                    add(account.get("path"), "Dropbox")
            except (OSError, ValueError, AttributeError):
                pass
    for name, label in (("OneDrive", "OneDrive"), ("Dropbox", "Dropbox"), ("Google Drive", "Google Drive"),
                        ("My Drive", "Google Drive"), ("iCloudDrive", "iCloud Drive"), ("Box", "Box"), ("MEGA", "MEGA")):
        add(home / name, label)
    return list(found.values())


def looks_like_network(path):
    return str(path).startswith("\\\\") and not str(path).startswith("\\\\?\\")


# --- which process has a file open -----------------------------------------------
if WINDOWS:
    class _UniqueProcess(ctypes.Structure):
        _fields_ = [("pid", wintypes.DWORD), ("start", wintypes.FILETIME)]

    class _ProcessInfo(ctypes.Structure):
        _fields_ = [("process", _UniqueProcess), ("app", ctypes.c_wchar * 256), ("service", ctypes.c_wchar * 64),
                    ("type", ctypes.c_int), ("status", wintypes.ULONG), ("session", wintypes.DWORD),
                    ("restartable", wintypes.BOOL)]

    try:
        _rm = ctypes.WinDLL("rstrtmgr")
    except OSError:
        _rm = None

    def open_by(path):
        """PIDs with the file open right now, from the Windows Restart Manager. No admin rights needed."""
        if _rm is None:
            return []
        session = wintypes.DWORD()
        name = ctypes.create_unicode_buffer(33)
        if _rm.RmStartSession(ctypes.byref(session), 0, name):
            return []
        try:
            files = (wintypes.LPCWSTR * 1)(path)
            if _rm.RmRegisterResources(session, 1, files, 0, None, 0, None):
                return []
            needed, count, reason = wintypes.UINT(), wintypes.UINT(16), wintypes.DWORD()
            info = (_ProcessInfo * 16)()
            if _rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), info, ctypes.byref(reason)):
                return []
            return [info[i].process.pid for i in range(count.value)]
        finally:
            _rm.RmEndSession(session)

    def open_files_map(paths):
        out = {}
        for p in paths:
            pids = open_by(p)
            if pids:
                out[p] = pids
        return out
else:
    def open_files_map(paths):
        """Scan /proc once and return {path: [pid, ...]} for the wanted paths."""
        wanted = {os.path.realpath(p): p for p in paths}
        out = {}
        if not os.path.isdir("/proc/self/fd"):
            for proc in psutil.process_iter(["pid"]):
                try:
                    for f in proc.open_files():
                        if f.path in wanted:
                            out.setdefault(wanted[f.path], []).append(proc.pid)
                except (psutil.Error, OSError):
                    pass
            return out
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                for fd in os.scandir(f"/proc/{pid}/fd"):
                    try:
                        target = os.readlink(fd.path)
                    except OSError:
                        continue
                    if target in wanted:
                        pids = out.setdefault(wanted[target], [])
                        if int(pid) not in pids:
                            pids.append(int(pid))
            except OSError:
                pass
        return out

    def open_by(path):
        return open_files_map([path]).get(path, [])


def process_info(pid):
    try:
        p = psutil.Process(pid)
        with p.oneshot():
            name = p.name()
            try:
                user = p.username()
            except (psutil.Error, KeyError):
                user = None
        return {"process": name, "pid": pid, "user": user}
    except psutil.Error:
        return None


def session_user():
    try:
        name = getpass.getuser()
    except (OSError, KeyError, ImportError):
        return "unknown"
    domain = os.environ.get("USERDOMAIN") if WINDOWS else None
    return f"{domain}\\{name}" if domain else name


# --- where a downloaded file came from -----------------------------------------------
def download_origin(path):
    """Browsers record the origin of a download: Zone.Identifier on Windows, an xattr on Linux.

    Returns None when there is no mark, otherwise the site (or '' if the mark names none).
    Query strings are dropped because they often carry access tokens.
    """
    url = None
    if WINDOWS:
        try:
            with open(path + ":Zone.Identifier", encoding="utf-8", errors="replace") as f:
                text = f.read(8192)
        except OSError:
            return None
        fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        if fields.get("ZoneId", "").strip() not in ("3", "4"):
            return None
        url = fields.get("HostUrl") or fields.get("ReferrerUrl") or ""
    elif hasattr(os, "getxattr"):
        try:
            url = os.getxattr(path, "user.xdg.origin.url").decode("utf-8", "replace")
        except OSError:
            return None
    return None if url is None else url.split("?", 1)[0].split("#", 1)[0].strip()
