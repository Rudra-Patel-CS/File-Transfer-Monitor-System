"""Local web server: JSON API and dashboard. Listens on this computer only."""
import hmac
import io
import logging
import os
import secrets
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from . import __version__, journeys, platforms as pf, reports
from .ai import AIError, Assistant
from .db import Database
from .engine import Engine
from .monitor import ROLES, Monitor
from .policy import DEFAULTS, Policy
from .practice import Practice

WEB = Path(__file__).parent / "web"
log = logging.getLogger("ftms.server")


class App:
    """Everything the server needs, wired together."""

    def __init__(self, data_dir):
        self.data_dir = pf.norm(data_dir)
        self.db = Database(os.path.join(self.data_dir, "monitor.db"))
        self.engine = Engine(self.db, Policy(self.db), self.data_dir)
        self.monitor = Monitor(self.db, self.engine)
        self.ai = Assistant(self.db)
        self.practice = Practice(self.db, self.monitor)
        self.token = secrets.token_urlsafe(32)

    def start(self):
        self.engine.start()
        if self.db.get_setting("monitoring", True):
            self.monitor.start()

    def stop(self):
        self.monitor.stop()
        self.engine.stop()
        self.db.close()


def create_server(app: App):
    web = Flask(__name__, static_folder=None)
    web.config["MAX_CONTENT_LENGTH"] = 1 << 20
    db, engine, monitor, ai = app.db, app.engine, app.monitor, app.ai

    @web.before_request
    def guard():
        # Host check stops DNS rebinding; the token stops other websites and programs from driving the API.
        host = request.host.rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):
            return jsonify(error="This address is not allowed"), 403
        if request.path.startswith("/api/"):
            sent = request.headers.get("X-Monitor-Token", "")
            if not hmac.compare_digest(sent.encode(), app.token.encode()):
                return jsonify(error="Session expired. Reload the page."), 403

    @web.after_request
    def headers(r):
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        return r

    @web.errorhandler(ValueError)
    def bad_value(e):
        return jsonify(error=str(e)), 400

    @web.errorhandler(AIError)
    def ai_failed(e):
        return jsonify(error=str(e)), 502

    @web.errorhandler(Exception)
    def failed(e):
        code = getattr(e, "code", 500)
        if code == 500:
            log.exception("request failed")
        return jsonify(error="Not found" if code == 404 else f"Something went wrong. See {os.path.join(app.data_dir, 'monitor.log')}." if code == 500 else str(e)), code

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object")
        return data

    # --- pages ---------------------------------------------------------------------
    @web.get("/")
    def index():
        page = (WEB / "index.html").read_text(encoding="utf-8").replace("{{TOKEN}}", app.token)
        return Response(page, mimetype="text/html")

    @web.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(WEB, name)

    # --- overview -------------------------------------------------------------------
    @web.get("/api/status")
    def status():
        latest = db.one("SELECT id,rule,ts,title,severity,detail,count FROM alerts ORDER BY id DESC LIMIT 1")
        return jsonify(running=monitor.running, version=__version__, user=pf.session_user(), windows=pf.WINDOWS,
                       open_alerts=db.scalar("SELECT COUNT(*) FROM alerts WHERE status='open'"),
                       critical=db.scalar("SELECT COUNT(*) FROM alerts WHERE status='open' AND severity='critical'"),
                       last_event=db.scalar("SELECT MAX(id) FROM events") or 0, latest_alert=latest,
                       change=db.scalar("SELECT MAX(id) FROM audit_log") or 0,
                       scanning=any(s["state"] == "scanning" for s in list(monitor.status.values())),
                       ai=ai.keys.describe()["configured"])

    @web.get("/api/overview")
    def overview():
        hours = min(max(request.args.get("hours", 24, int), 1), 24 * 90)
        now = time.time()
        step = 3600 * (1 if hours <= 24 else 6 if hours <= 24 * 7 else 24)
        if hours <= 1:
            step = 300
        # Whole local-time buckets, so labels fall on round times.
        off = time.localtime(now).tm_gmtoff or 0
        last = int((now + off) // step)
        n = int(hours * 3600 // step)
        first = last - n + 1
        start = first * step - off
        buckets = [{"t": (first + i) * step - off, "internal": 0, "outbound": 0, "inbound": 0} for i in range(n)]
        for r in db.all("SELECT CAST((ts+?)/? AS INTEGER) b,direction,COUNT(*) n FROM events WHERE ts>=? AND type<>'ACCESS' "
                        "GROUP BY b,direction", (off, step, start)):
            if 0 <= r["b"] - first < n:
                buckets[r["b"] - first][r["direction"]] = r["n"]
        s = reports.build_summary(db, start, now, chain_age=30)
        s.pop("integrity_failures")
        s["alerts"] = [a for a in s["alerts"] if a["status"] == "open"][:6]
        s["recent"] = db.all("SELECT * FROM events ORDER BY id DESC LIMIT 8")
        s["indexed"] = db.scalar("SELECT COUNT(*) FROM file_index")
        s["indexed_sensitive"] = db.scalar("SELECT COUNT(*) FROM file_index WHERE sensitive=1")
        return jsonify(buckets=buckets, step=step, **s)

    def places():
        rows = db.all("SELECT id,path,label,role,auto FROM roots WHERE enabled=1 ORDER BY auto,id")
        for r in rows:
            r["state"] = (monitor.status.get(r["id"]) or {"state": "stopped"})["state"]
            r["indexed"] = engine.count_children(r["path"])
        return rows

    @web.get("/api/map")
    def file_map():
        hours = min(max(request.args.get("hours", 24, int), 1), 24 * 366)
        start = time.time() - hours * 3600
        events = db.all("SELECT id,ts,type,name,src,dst,zone_src,zone_dst,direction,sensitive,authorized,integrity FROM events "
                        "WHERE ts>=? ORDER BY id DESC LIMIT 50000", (start,))[::-1]
        alerts_of = {}
        for r in db.all("SELECT x.event_id e,x.alert_id a FROM alert_events x JOIN alerts a ON a.id=x.alert_id "
                        "WHERE a.status='open' AND a.severity<>'low'"):
            alerts_of.setdefault(r["e"], []).append(r["a"])
        spots = places()
        return jsonify(places=spots, chain=db.verify_audit(30), practice=app.practice.active(),
                       **journeys.build_map(events, spots, alerts_of))

    @web.post("/api/practice")
    def practice():
        if body().get("on"):
            return jsonify(app.practice.start())
        app.practice.finish()
        return jsonify(ok=True)

    @web.post("/api/monitoring")
    def monitoring():
        on = bool(body().get("on"))
        db.set_setting("monitoring", on)
        monitor.start() if on else monitor.stop()
        return jsonify(running=monitor.running)

    # --- events ---------------------------------------------------------------------
    def event_filter():
        a, where, args = request.args, ["1=1"], []
        if a.get("type"):
            where.append("type=?"); args.append(a["type"])
        if a.get("direction"):
            where.append("direction=?"); args.append(a["direction"])
        if a.get("flag") == "sensitive":
            where.append("sensitive=1")
        elif a.get("flag") == "unauthorized":
            where.append("authorized=0")
        elif a.get("flag") == "integrity":
            where.append("integrity IN ('MISMATCH','CHANGED')")
        # Both ends of a route on the map. Compared as prefixes, so wildcard characters in a path are harmless.
        for name, col in (("from", "src"), ("to", "dst")):
            if a.get(name):
                p = a[name].rstrip("\\/") + os.sep
                where.append(f"substr({col},1,?)=?"); args += [len(p), p]
        if a.get("place"):
            p = a["place"].rstrip("\\/") + os.sep
            where.append("(substr(src,1,?)=? OR substr(dst,1,?)=?)"); args += [len(p), p] * 2
        if a.get("q"):
            q = "%" + a["q"].replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            where.append("(src LIKE ? ESCAPE '!' OR dst LIKE ? ESCAPE '!' OR process LIKE ? ESCAPE '!' OR user LIKE ? ESCAPE '!')")
            args += [q] * 4
        return " AND ".join(where), args

    @web.get("/api/events")
    def events():
        where, args = event_filter()
        limit = min(max(request.args.get("limit", 100, int), 1), 500)
        offset = max(request.args.get("offset", 0, int), 0)
        return jsonify(total=db.scalar(f"SELECT COUNT(*) FROM events WHERE {where}", args),
                       events=db.all(f"SELECT * FROM events WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit, offset)))

    @web.get("/api/events/<int:eid>")
    def event(eid):
        ev = db.one("SELECT * FROM events WHERE id=?", (eid,))
        if not ev:
            return jsonify(error="Event not found"), 404
        ev["alerts"] = db.all("SELECT a.id,a.title,a.severity FROM alerts a JOIN alert_events x ON x.alert_id=a.id WHERE x.event_id=?", (eid,))
        return jsonify(ev)

    @web.get("/api/events/<int:eid>/journey")
    def event_journey(eid):
        ev = db.one("SELECT * FROM events WHERE id=?", (eid,))
        if not ev:
            return jsonify(error="Event not found"), 404

        def lookup(paths):
            marks = ",".join("?" * len(paths))
            return db.all(f"SELECT * FROM events WHERE type<>'ACCESS' AND (src IN ({marks}) OR dst IN ({marks})) ORDER BY id LIMIT 60", (*paths, *paths))
        return jsonify(events=journeys.journey(ev, lookup))

    @web.get("/api/events.csv")
    def events_csv():
        where, args = event_filter()
        f = io.StringIO()
        reports.write_events_csv(f, db.all(f"SELECT * FROM events WHERE {where} ORDER BY id DESC", args))
        return Response("\ufeff" + f.getvalue().encode("utf-8", "replace").decode(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=file-activity.csv"})

    # --- alerts ----------------------------------------------------------------------
    def alert_or_none(aid):
        a = db.one("SELECT * FROM alerts WHERE id=?", (aid,))
        if a:
            a["events"] = db.all("SELECT e.* FROM events e JOIN alert_events x ON x.event_id=e.id WHERE x.alert_id=? "
                                 "ORDER BY e.id DESC LIMIT 200", (aid,))
        return a

    @web.get("/api/alerts")
    def alerts():
        where, args = ["1=1"], []
        for f in ("status", "severity"):
            if request.args.get(f):
                where.append(f"{f}=?"); args.append(request.args[f])
        return jsonify(alerts=db.all(f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY last_ts DESC,id DESC LIMIT 300", args))

    @web.get("/api/alerts/<int:aid>")
    def alert(aid):
        a = alert_or_none(aid)
        return jsonify(a) if a else (jsonify(error="Alert not found"), 404)

    @web.post("/api/alerts/<int:aid>")
    def update_alert(aid):
        data = body()
        state = data.get("status")
        if state not in ("open", "resolved", "false_positive"):
            raise ValueError("Unknown alert status")
        note = str(data.get("note") or "")[:1000]
        if not db.execute("UPDATE alerts SET status=?,note=?,resolved_ts=? WHERE id=?",
                          (state, note, None if state == "open" else time.time(), aid)).rowcount:
            return jsonify(error="Alert not found"), 404
        db.audit("alert_status", {"id": aid, "status": state, "note": note, "by": pf.session_user()})
        return jsonify(ok=True)

    # --- integrity --------------------------------------------------------------------
    @web.get("/api/integrity")
    def integrity():
        return jsonify(
            checks=db.all("SELECT * FROM integrity_checks ORDER BY id DESC LIMIT 200"),
            files=db.all("SELECT path,name,size,sha256,md5,baseline_sha256,baseline_ts,sens_reason,updated FROM file_index "
                         "WHERE sensitive=1 ORDER BY (sha256 IS NOT baseline_sha256) DESC,path LIMIT 500"),
            results={r["result"]: r["n"] for r in db.all("SELECT result,COUNT(*) n FROM integrity_checks GROUP BY result")},
            chain=db.verify_audit())

    @web.post("/api/integrity/verify")
    def verify():
        path = body().get("path")
        paths = [path] if path else [r["path"] for r in db.all("SELECT path FROM file_index WHERE sensitive=1 LIMIT 5000")]
        results = {}
        for p in paths:
            r = engine.verify_file(p)
            if r is None:
                raise ValueError("That file is not in the index")
            results[r] = results.get(r, 0) + 1
        db.audit("integrity_verified", {"files": len(paths), "results": results})
        return jsonify(results=results, files=len(paths))

    @web.post("/api/integrity/baseline")
    def baseline():
        if not engine.accept_baseline(str(body().get("path", ""))):
            raise ValueError("That file has no recorded hash")
        return jsonify(ok=True)

    # --- locations ----------------------------------------------------------------------
    @web.get("/api/locations")
    def locations():
        rows = db.all("SELECT * FROM roots ORDER BY auto,role DESC,label")
        for r in rows:
            r.update(monitor.status.get(r["id"]) or {"state": "stopped", "detail": "Monitoring is off", "files": 0})
            r["indexed"] = engine.count_children(r["path"])
        return jsonify(locations=rows, roles=ROLES)

    @web.post("/api/locations")
    def add_location():
        d = body()
        path = str(d.get("path", "")).strip().strip('"')
        if not path or not os.path.isabs(os.path.expanduser(path)):
            raise ValueError("Enter the full path of a folder")
        return jsonify(id=monitor.add_root(path, d.get("role", "watched")))

    @web.post("/api/locations/<int:rid>/<action>")
    def location_action(rid, action):
        fn = {"remove": monitor.remove_root, "release": monitor.release, "rescan": lambda i: monitor.rescan(i, deep=True)}.get(action)
        if not fn or not fn(rid):
            return jsonify(error="Location not found"), 404
        return jsonify(ok=True)

    @web.get("/api/browse")
    def browse():
        path = request.args.get("path", "")
        home = os.path.expanduser("~")
        if not path:
            places = [{"name": n, "path": os.path.join(home, n)} for n in ("Desktop", "Documents", "Downloads", "Pictures")
                      if os.path.isdir(os.path.join(home, n))]
            drives = [{"name": f"{c}:\\", "path": f"{c}:\\"} for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")] \
                if pf.WINDOWS else [{"name": "/", "path": "/"}]
            return jsonify(path="", parent=None, folders=[{"name": "Home", "path": home}, *places, *drives])
        path = pf.norm(path)
        try:
            names = sorted((d.name for d in os.scandir(path) if d.is_dir() and not d.name.startswith((".", "$"))), key=str.lower)
        except OSError:
            raise ValueError("That folder cannot be opened") from None
        parent = os.path.dirname(path)
        return jsonify(path=path, parent="" if parent == path else parent,
                       folders=[{"name": n, "path": os.path.join(path, n)} for n in names[:1000]])

    # --- policy -------------------------------------------------------------------------
    @web.get("/api/policy")
    def get_policy():
        return jsonify(settings=engine.policy.settings, defaults=DEFAULTS)

    @web.post("/api/policy")
    def set_policy():
        changed = engine.policy.update(body())
        db.audit("policy_changed", {"by": pf.session_user(), "changes": changed})
        engine.reclassify()
        if monitor.running and any(k.startswith("auto_") for k in changed):
            monitor.refresh_volumes()
        return jsonify(settings=engine.policy.settings)

    # --- reports --------------------------------------------------------------------------
    report_dir = os.path.join(app.data_dir, "reports")

    @web.get("/api/reports")
    def list_reports():
        return jsonify(reports=db.all("SELECT * FROM reports ORDER BY id DESC LIMIT 100"))

    @web.post("/api/reports")
    def make_report():
        d = body()
        hours = d.get("hours")
        if hours is not None and (isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < hours <= 24 * 366):
            raise ValueError("Choose a report period")
        end = time.time()
        start = end - hours * 3600 if hours else (db.scalar("SELECT MIN(ts) FROM events") or end)
        return jsonify(id=reports.generate(db, report_dir, start, end, ai if d.get("ai") else None))

    @web.get("/api/reports/<int:rid>.<fmt>")
    def download_report(rid, fmt):
        r = db.one("SELECT * FROM reports WHERE id=?", (rid,))
        if not r or fmt not in ("pdf", "html", "csv", "json"):
            return jsonify(error="Report not found"), 404
        return send_from_directory(report_dir, f"{r['base']}.{fmt}", as_attachment=True)

    @web.get("/api/audit")
    def audit():
        return jsonify(chain=db.verify_audit(), records=db.all("SELECT id,ts,kind,data,hash FROM audit_log ORDER BY id DESC LIMIT 100"))

    # --- assistant --------------------------------------------------------------------------
    def with_time(rows):
        return [{**r, "time": reports.stamp(r["ts"])} for r in rows]

    @web.get("/api/ai")
    def ai_state():
        return jsonify(**ai.keys.describe(), provider=ai.provider, model=ai.model, redact=ai.redacting)

    @web.get("/api/ai/models")
    def ai_models():
        return jsonify(models=ai.models())

    @web.post("/api/ai/key")
    def ai_key():
        d = body()
        models = ai.connect(str(d.get("key", "")), d.get("provider"))
        db.audit("ai_key_set", {"by": pf.session_user(), "provider": ai.provider})
        return jsonify(models=models, provider=ai.provider, model=ai.model, redact=ai.redacting, **ai.keys.describe())

    @web.post("/api/ai/forget")
    def ai_forget():
        ai.keys.clear()
        db.audit("ai_key_removed", {"by": pf.session_user()})
        return jsonify(**ai.keys.describe())

    @web.post("/api/ai/options")
    def ai_options():
        d = body()
        if "model" in d:
            if not isinstance(d["model"], str) or not 0 < len(d["model"]) < 100:
                raise ValueError("Choose a model")
            db.set_setting("ai_model", d["model"])
        if "redact" in d:
            db.set_setting("ai_redact", bool(d["redact"]))
        return jsonify(model=ai.model, redact=ai.redacting)

    @web.post("/api/ai/alert/<int:aid>")
    def ai_alert(aid):
        a = alert_or_none(aid)
        if not a:
            return jsonify(error="Alert not found"), 404
        slim = {k: a[k] for k in ("id", "rule", "severity", "title", "detail", "count", "status")}
        return jsonify(text=ai.explain_alert(slim, with_time(a["events"])))

    @web.post("/api/ai/chat")
    def ai_chat():
        d = body()
        q = str(d.get("question", "")).strip()[:2000]
        if not q:
            raise ValueError("Type a question")
        history = [{"role": h["role"], "content": str(h["content"])[:3000]} for h in d.get("history", [])[-6:]
                   if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content")]
        now = time.time()
        s = reports.build_summary(db, now - 7 * 86400, now, chain_age=30)
        words = [w for w in q.replace('"', " ").split() if len(w) > 3 and ("." in w or "_" in w)][:4]
        rows = db.all("SELECT * FROM events ORDER BY id DESC LIMIT 25")
        flagged = db.all("SELECT * FROM events WHERE authorized=0 ORDER BY id DESC LIMIT 20")
        for w in words:
            flagged += db.all("SELECT * FROM events WHERE instr(lower(name),?)>0 ORDER BY id DESC LIMIT 10", (w.lower().strip("?.,'"),))
        merged = {e["id"]: e for e in rows + flagged}
        context = {"now": reports.stamp(now), "last_7_days": {k: s[k] for k in (
            "total_events", "by_type", "outbound", "sensitive_events", "unauthorized_events", "alerts_by_severity", "open_alerts",
            "integrity", "processes", "locations")},
            "alerts": [{"time": reports.stamp(a["ts"]), **{k: a[k] for k in ("id", "severity", "title", "detail", "count", "status")}}
                       for a in s["alerts"][:20]],
            "events": [ai.slim(e) for e in with_time(sorted(merged.values(), key=lambda e: -e["id"]))]}
        return jsonify(text=ai.chat(q, context, history))

    @web.post("/api/ai/policy")
    def ai_policy():
        names = [r["name"] for r in db.all("SELECT DISTINCT name FROM file_index WHERE sensitive=0 ORDER BY updated DESC LIMIT 200")]
        return jsonify(suggestions=ai.suggest_policy({"current_patterns": engine.policy.settings["sensitive_patterns"], "file_names": names}))

    return web
