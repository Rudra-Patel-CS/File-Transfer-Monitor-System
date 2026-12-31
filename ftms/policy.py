"""Policy: what is sensitive, what is authorized, and which alerts an event raises."""
import fnmatch
import os
from collections import deque

from . import platforms as pf

OUTBOUND_ROLES = ("usb", "network", "cloud")
CHANNEL = {"usb": "USB drive", "network": "network share", "cloud": "cloud-synced folder"}
SEVERITIES = ("low", "medium", "high", "critical")

DEFAULTS = {
    "sensitive_dirs": [],
    "sensitive_files": [],
    "sensitive_patterns": ["*.pem", "*.key", "*.pfx", "*.kdbx", "*confidential*", "*restricted*", "*secret*",
                           "*payroll*", "*salary*", "*password*"],
    "approved_destinations": [],
    "trusted_processes": [],
    "authorized_users": [],
    "ignore_patterns": ["Thumbs.db", "desktop.ini", ".DS_Store", "*/.git/*", "*/node_modules/*", "*/__pycache__/*",
                        "*/$RECYCLE.BIN/*", "*/System Volume Information/*"],
    "background_readers": ["MsMpEng.exe", "SearchIndexer.exe", "SearchProtocolHost.exe", "explorer.exe",
                           "OneDrive.exe", "dllhost.exe"],
    "alert_outbound_normal": True,
    "alert_sensitive_modify": True,
    "watch_access": True,
    "auto_usb": True,
    "auto_network": True,
    "auto_cloud": True,
    "bulk_threshold": 50,
    "bulk_window": 60,
    "max_hash_mb": 2048,
}
LISTS = [k for k, v in DEFAULTS.items() if isinstance(v, list)]
UPLOADERS = ("chrome", "msedge", "firefox", "brave", "opera", "safari", "outlook", "thunderbird", "teams", "slack",
             "telegram", "whatsapp", "discord", "filezilla", "winscp", "dropbox", "googledrivefs", "curl", "scp",
             "rclone", "ftp")


def clean_settings(changes):
    """Validate a settings change coming from the UI. Raises ValueError with a readable message."""
    out = {}
    for name, value in changes.items():
        if name not in DEFAULTS:
            raise ValueError(f"Unknown setting: {name}")
        default = DEFAULTS[name]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError(f"{name} must be on or off")
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1_000_000:
                raise ValueError(f"{name} must be a whole number of 1 or more")
        else:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{name} must be a list of text values")
            value = list(dict.fromkeys(v.strip().strip('"') for v in value if v.strip().strip('"')))
            if name in ("sensitive_dirs", "sensitive_files", "approved_destinations"):
                for v in value:
                    if not os.path.isabs(os.path.expanduser(v)):
                        raise ValueError(f"Use a full path: {v}")
                value = [pf.norm(v) for v in value]
        out[name] = value
    return out


def match(patterns, path):
    name, full = os.path.basename(path).lower(), path.replace("\\", "/").lower()
    for p in patterns:
        q = p.replace("\\", "/").lower()
        if fnmatch.fnmatchcase(full if "/" in q else name, q):
            return p
    return None


class Policy:
    def __init__(self, db):
        self.db = db
        self.settings = {k: db.get_setting(k, v) for k, v in DEFAULTS.items()}
        self._bulk = {}

    def update(self, changes):
        changes = clean_settings(changes)
        for k, v in changes.items():
            self.db.set_setting(k, v)
        self.settings = {**self.settings, **changes}
        return changes

    def ignored(self, path):
        return bool(match(self.settings["ignore_patterns"], path))

    def sensitivity(self, path):
        """Why this path is sensitive under the rules, or None."""
        s = self.settings
        for d in s["sensitive_dirs"]:
            if pf.is_within(path, d):
                return f"inside sensitive folder {d}"
        for f in s["sensitive_files"]:
            if pf.key(f) == pf.key(path):
                return "listed as a restricted file"
        p = match(s["sensitive_patterns"], path)
        return f"name matches rule {p}" if p else None

    def _exempt(self, ev):
        """Trust needs evidence: only a process or user that was actually observed counts."""
        s = self.settings
        if ev["process_source"] == "observed":
            if ev["process"] and ev["process"].lower() in [p.lower() for p in s["trusted_processes"]]:
                return f"trusted process {ev['process']}"
            user = (ev["user"] or "").lower()
            if user and any(user == u.lower() or user.split("\\")[-1] == u.lower() for u in s["authorized_users"]):
                return f"authorized user {ev['user']}"
        return None

    def authorize(self, ev):
        """Return (authorized, reason)."""
        if not ev["sensitive"]:
            return True, "not a sensitive file"
        why = self._exempt(ev)
        if why:
            return True, why
        t, src, dst = ev["type"], ev["src"], ev["dst"]
        if t == "DELETE":
            return False, "sensitive file removed, or moved somewhere that is not monitored"
        if t == "MODIFY":
            return False, "sensitive file changed by a process that is not on the trusted list"
        if t == "ACCESS":
            return False, f"opened by {ev['process']}, which is not on the trusted list"
        if t in ("CREATE", "DOWNLOAD") and ev["direction"] != "outbound":
            return True, "new file in a monitored folder"
        for d in self.settings["approved_destinations"]:
            if dst and pf.is_within(dst, d):
                return True, f"approved destination {d}"
        if src and dst and ev["direction"] != "outbound":
            for d in self.settings["sensitive_dirs"]:
                if pf.is_within(src, d) and pf.is_within(dst, d):
                    return True, "stayed inside the same sensitive folder"
            if t == "RENAME" and self.sensitivity(dst):
                return True, "renamed in place and still covered by a rule"
        if t == "RENAME":
            return False, "renamed to a name that no sensitive-file rule covers"
        return False, "destination is not on the approved list"

    # --- alerts ------------------------------------------------------------------
    def alerts_for(self, ev):
        """Yield alert dicts: rule, severity, title, detail, grp (alerts of one group are merged)."""
        name, dst, channel = ev["name"], ev["dst"], CHANNEL.get(ev["zone_dst"])
        folder = os.path.dirname(dst or ev["src"] or "")
        verb = {"MOVE": "moved", "RENAME": "renamed", "CREATE": "written"}.get(ev["op"], "copied")
        outbound = ev["direction"] == "outbound"
        out = []

        def add(rule, severity, title, detail, grp):
            out.append({"rule": rule, "severity": severity, "title": title, "detail": detail, "grp": f"{rule}|{grp}"})

        if ev["integrity"] == "MISMATCH":
            add("integrity_mismatch", "critical" if ev["sensitive"] else "high",
                "Integrity failure: file hash mismatch detected",
                f"{name} arrived at {dst} with different content from {ev['src']}.", dst)
        if ev["sensitive"] and not ev["authorized"]:
            t = ev["type"]
            if t == "MODIFY":
                if self.settings["alert_sensitive_modify"]:
                    add("sensitive_modified", "high", "Integrity failure: sensitive file changed",
                        f"{dst or ev['src']} no longer matches its recorded hash.", dst or ev["src"])
            elif t == "DELETE":
                add("sensitive_deleted", "high", "Sensitive file deleted or moved out of view",
                    f"{ev['src']} is gone. If it was moved, the destination is not monitored.", folder)
            elif t == "ACCESS":
                risky = any(u in (ev["process"] or "").lower() for u in UPLOADERS)
                add("sensitive_access", "high" if risky else "low",
                    f"Sensitive file opened by {ev['process']}",
                    f"{ev['src']} was open in {ev['process']}."
                    + (" This program can send files out, so check for an upload." if risky else ""),
                    f"{ev['src']}|{ev['process']}")
            elif outbound:
                add("sensitive_outbound", "critical", f"Sensitive file {verb} to {channel}",
                    f"{name} went from {ev['src'] or 'an unknown source'} to {dst}.", folder)
            elif t == "RENAME":
                add("sensitive_renamed", "medium", "Sensitive file renamed to avoid a rule",
                    f"{ev['src']} is now {dst}. It is still tracked as sensitive.", dst)
            else:
                add("sensitive_moved", "high", f"Sensitive file {verb} without permission",
                    f"{name} went from {ev['src']} to {dst}, which is not an approved destination.", folder)
        elif outbound and not ev["sensitive"] and self.settings["alert_outbound_normal"]:
            add("outbound", "low", f"File {verb} to {channel}", f"{name} went to {dst}.", folder)
        out += self._bulk_alerts(ev)
        return out

    def _bulk_alerts(self, ev):
        if ev["origin"] == "scan":
            return []
        group = {"COPY": "transfer", "MOVE": "transfer", "UPLOAD": "transfer",
                 "DELETE": "delete", "MODIFY": "modify"}.get(ev["type"])
        if not group:
            return []
        window, threshold = self.settings["bulk_window"], self.settings["bulk_threshold"]
        where = self._bulk_root(ev["dst"] if group == "transfer" else (ev["src"] or ev["dst"]))
        q = self._bulk.setdefault((group, where), deque())
        q.append((ev["ts"], ev.get("id")))
        while q and q[0][0] < ev["ts"] - window:
            q.popleft()
        if len(q) < threshold:
            return []
        if group == "transfer":
            first = q[0][0]
            known = self.db.scalar("SELECT 1 FROM events WHERE ts<? AND dst>=? AND dst<? LIMIT 1",
                                   (first, where.rstrip(os.sep) + os.sep, where.rstrip(os.sep) + os.sep + "\U0010ffff"))
            title = f"Suspicious movement: {{n}} files transferred to {'' if known else 'unknown '}directory"
            detail = (f"{where} received them within {window} seconds."
                      + ("" if known else " No earlier transfer to this directory is on record."))
            severity = "critical" if ev["direction"] == "outbound" else "high"
        elif group == "delete":
            title, severity = "Mass deletion: {n} files deleted", "high"
            detail = f"Files under {where} were deleted within {window} seconds."
        else:
            title, severity = "Mass modification: {n} files changed", "critical"
            detail = f"Files under {where} changed within {window} seconds. Ransomware behaves this way."
        return [{"rule": f"bulk_{group}", "severity": severity, "title": title, "detail": detail,
                 "grp": f"bulk_{group}|{where}", "count": len(q), "event_ids": [i for _, i in q if i]}]

    def _bulk_root(self, path):
        """Group a burst by the top folder under its monitored location, so subfolders count together."""
        folder = os.path.dirname(path)
        roots = [r["path"] for r in self.db.all("SELECT path FROM roots") if pf.is_within(folder, r["path"])]
        if not roots:
            return folder
        root = max(roots, key=len)
        rel = os.path.relpath(folder, root)
        return folder if rel == "." else os.path.join(root, rel.split(os.sep)[0])
