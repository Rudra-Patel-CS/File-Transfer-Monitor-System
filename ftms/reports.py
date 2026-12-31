"""Audit reports: one summary, written as PDF, HTML, CSV and JSON."""
import csv
import html
import json
import os
import platform
import re
import time
from datetime import datetime

from . import __version__

TYPES = ("COPY", "MOVE", "RENAME", "UPLOAD", "DOWNLOAD", "CREATE", "MODIFY", "DELETE", "ACCESS")
SEV = ("critical", "high", "medium", "low")
LIMITS = [
    "Copies and moves between folders are worked out by matching file content, because the operating system does not report them as such. The basis column says how each event was determined.",
    "The process is recorded only when it was seen holding the file open. When it was not, the process is left blank and the user is assumed to be the person logged in.",
    "Uploads made inside a web browser cannot be seen as transfers. They show up only as a sensitive file being opened by the browser.",
    "Files outside the monitored locations are not visible to this tool.",
]


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def build_summary(db, start, end, chain_age=0):
    w, a = "ts>=? AND ts<=?", (start, end)

    def counts(sql):
        return {r["k"]: r["n"] for r in db.all(sql, a) if r["k"] is not None}

    by_type = counts(f"SELECT type k,COUNT(*) n FROM events WHERE {w} GROUP BY type")
    sev = counts(f"SELECT severity k,COUNT(*) n FROM alerts WHERE {w} GROUP BY severity")
    alerts = db.all(f"SELECT id,ts,severity,rule,title,detail,count,status,note FROM alerts WHERE {w} ORDER BY "
                    "CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, ts DESC", a)
    unresolved = [x["severity"] for x in alerts if x["status"] == "open"]
    risk = next((s for s in SEV if s in unresolved), "none")
    chain = db.verify_audit(chain_age)
    return {
        "start": start, "end": end, "period": f"{stamp(start)} to {stamp(end)}",
        "total_events": sum(by_type.values()),
        "by_type": {t: by_type.get(t, 0) for t in TYPES},
        "outbound": counts(f"SELECT zone_dst k,COUNT(*) n FROM events WHERE {w} AND direction='outbound' GROUP BY zone_dst"),
        "sensitive_events": db.scalar(f"SELECT COUNT(*) FROM events WHERE {w} AND sensitive=1", a),
        "unauthorized_events": db.scalar(f"SELECT COUNT(*) FROM events WHERE {w} AND authorized=0", a),
        "bytes_outbound": db.scalar(f"SELECT COALESCE(SUM(size),0) FROM events WHERE {w} AND direction='outbound'", a),
        "alerts_by_severity": {s: sev.get(s, 0) for s in SEV},
        "open_alerts": len(unresolved), "risk": risk, "alerts": alerts,
        "integrity": counts(f"SELECT result k,COUNT(*) n FROM integrity_checks WHERE {w} GROUP BY result"),
        "integrity_failures": db.all(f"SELECT ts,kind,path,source,pre_sha256,post_sha256,result,event_id FROM integrity_checks "
                                     f"WHERE {w} AND result IN ('MISMATCH','CHANGED','MISSING') ORDER BY ts DESC LIMIT 200", a),
        "processes": counts(f"SELECT process k,COUNT(*) n FROM events WHERE {w} GROUP BY process ORDER BY n DESC LIMIT 10"),
        "locations": db.all("SELECT path,role,label FROM roots WHERE enabled=1"),
        "audit_chain": chain,
    }


def _human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def _facts(s):
    c = s["audit_chain"]
    return [("Period", s["period"]), ("File events", s["total_events"]), ("Sensitive file events", s["sensitive_events"]),
            ("Unauthorized events", s["unauthorized_events"]),
            ("Outbound", f"{sum(s['outbound'].values())} files, {_human(s['bytes_outbound'])}"),
            ("Alerts", f"{len(s['alerts'])}, {s['open_alerts']} still open"),
            ("Highest open severity", s["risk"]),
            ("Audit log", f"intact, {c['records']} records" if c["ok"] else f"TAMPERED at record {c['broken_at']}"),
            ("Audit log fingerprint", c["head"])]


CSV_COLS = ["id", "time", "type", "op", "name", "src", "dst", "size", "direction", "zone_src", "zone_dst", "user", "user_source",
            "process", "pid", "sensitive", "sens_reason", "authorized", "auth_reason", "integrity", "pre_sha256",
            "post_sha256", "pre_md5", "post_md5", "basis"]


def csv_safe(v):
    """Spreadsheets run cells that start with these characters as formulas, and file names are not trusted."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def write_events_csv(f, events):
    w = csv.writer(f)
    w.writerow(CSV_COLS)
    for e in events:
        e = {**e, "time": stamp(e["ts"])}
        w.writerow([csv_safe(e.get(c)) for c in CSV_COLS])


def _md_lines(text):
    """Very small Markdown reader for the AI summary: yields (kind, plain text)."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            kind = "h" if line.startswith("#") else "li" if re.match(r"([-*]|\d+\.)\s", line) else "p"
            yield kind, re.sub(r"\*\*|`", "", re.sub(r"^(#+|[-*]|\d+\.)\s*", "", line))


def write_html(path, s, events, ai):
    e = lambda v: html.escape("" if v is None else str(v))

    def table(head, rows):
        if not rows:
            return "<p class=n>None in this period.</p>"
        return "<table><tr>" + "".join(f"<th>{e(h)}" for h in head) + "</tr>" + "".join(
            "<tr>" + "".join(f"<td>{e(c)}" for c in r) + "</tr>" for r in rows) + "</table>"
    ai_html = "".join(f"<{ {'h': 'h3', 'li': 'li', 'p': 'p'}[k] }>{e(t)}</{ {'h': 'h3', 'li': 'li', 'p': 'p'}[k] }>" for k, t in _md_lines(ai))
    doc = f"""<!doctype html><html lang=en><meta charset=utf-8><title>File transfer audit report</title><style>
body{{font:14px/1.5 "Segoe UI",system-ui,sans-serif;color:#15212b;max-width:1100px;margin:32px auto;padding:0 24px}}
h1{{font-size:26px;margin:0}}h2{{font-size:17px;margin:32px 0 8px;border-bottom:1px solid #cdd6dc;padding-bottom:4px}}h3{{font-size:14px;margin:12px 0 2px}}
table{{border-collapse:collapse;width:100%;font-size:12px}}th{{text-align:left;color:#52636f}}th,td{{padding:5px 8px;border-bottom:1px solid #e3e9ed;vertical-align:top;overflow-wrap:anywhere}}
.n{{color:#52636f}}@media print{{body{{margin:0}}tr{{break-inside:avoid}}}}</style>
<h1>File transfer audit report</h1><p class=n>Generated {stamp(time.time())} on {e(platform.node())}, version {__version__}</p>
{table(["Measure", "Value"], _facts(s))}
{'<h2>Summary written by AI</h2>' + ai_html + '<p class=n>Written by a Groq-hosted model from the records below. Check it against them.</p>' if ai else ''}
<h2>Alerts</h2>{table(["Id", "Time", "Severity", "Alert", "Detail", "Files", "Status"], [(a['id'], stamp(a['ts']), a['severity'], a['title'], a['detail'], a['count'], a['status']) for a in s['alerts']])}
<h2>Integrity failures</h2>{table(["Time", "Check", "File", "Result", "SHA-256 before", "SHA-256 after"], [(stamp(i['ts']), i['kind'], i['path'], i['result'], i['pre_sha256'], i['post_sha256']) for i in s['integrity_failures']])}
<h2>Events by type</h2>{table(["Type", "Count"], list(s['by_type'].items()))}
<h2>Monitored locations</h2>{table(["Folder", "Type"], [(r['path'], r['role']) for r in s['locations']])}
<h2>File activity</h2><p class=n>Latest {len(events)} of {s['total_events']} events. The CSV has all of them.</p>
{table(["Id", "Time", "Type", "Source", "Destination", "User", "Process", "Authorized", "Integrity", "Basis"], [(x['id'], stamp(x['ts']), x['type'], x['src'], x['dst'], x['user'], x['process'], 'yes' if x['authorized'] else 'NO', x['integrity'], x['basis']) for x in events])}
<h2>What this report cannot show</h2><ul>{''.join(f'<li>{e(t)}</li>' for t in LIMITS)}</ul></html>"""
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        f.write(doc)


def _pdf_fonts():
    """Use a font that covers the file names people really have, if the PC has one."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for regular, bold in ((os.path.join(fonts, "segoeui.ttf"), os.path.join(fonts, "segoeuib.ttf")),
                          (os.path.join(fonts, "arial.ttf"), os.path.join(fonts, "arialbd.ttf")),
                          ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        if os.path.isfile(regular) and os.path.isfile(bold):
            try:
                pdfmetrics.registerFont(TTFont("Body", regular))
                pdfmetrics.registerFont(TTFont("BodyBold", bold))
                return "Body", "BodyBold"
            except Exception:
                continue
    return "Helvetica", "Helvetica-Bold"


def write_pdf(path, s, events, ai):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    body, bold = _pdf_fonts()
    ink, soft, rule = colors.HexColor("#15212b"), colors.HexColor("#52636f"), colors.HexColor("#cdd6dc")
    P = ParagraphStyle("p", fontName=body, fontSize=9, leading=13, textColor=ink)
    C = ParagraphStyle("c", parent=P, fontSize=7, leading=9, wordWrap="CJK")
    TH = ParagraphStyle("th", parent=C, fontName=bold, textColor=soft)
    H1 = ParagraphStyle("h1", parent=P, fontName=bold, fontSize=20, leading=26)
    H2 = ParagraphStyle("h2", parent=P, fontName=bold, fontSize=12, leading=16, spaceBefore=14, spaceAfter=4)
    H3 = ParagraphStyle("h3", parent=P, fontName=bold, spaceBefore=6)
    NOTE = ParagraphStyle("n", parent=P, textColor=soft, fontSize=8, leading=11)
    esc = lambda v: html.escape("" if v is None else str(v).encode("utf-8", "replace").decode())

    def table(head, rows, widths):
        if not rows:
            return Paragraph("None in this period.", NOTE)
        t = Table([[Paragraph(h, TH) for h in head]] + [[Paragraph(esc(c), C) for c in r] for r in rows],
                  colWidths=[w * mm for w in widths], repeatRows=1)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, rule),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        return t

    out = [Paragraph("File transfer audit report", H1),
           Paragraph(f"Generated {stamp(time.time())} on {esc(platform.node())}, version {__version__}", NOTE), Spacer(1, 8),
           table(["Measure", "Value"], _facts(s), [55, 210])]
    if ai:
        out.append(Paragraph("Summary written by AI", H2))
        for k, t in _md_lines(ai):
            out.append(Paragraph(("• " if k == "li" else "") + esc(t), H3 if k == "h" else P))
        out.append(Paragraph("Written by a Groq-hosted model from the records below. Check it against them.", NOTE))
    out += [Paragraph("Alerts", H2),
            table(["Id", "Time", "Severity", "Alert", "Detail", "Files", "Status"],
                  [(a["id"], stamp(a["ts"]), a["severity"], a["title"], a["detail"], a["count"], a["status"]) for a in s["alerts"][:200]],
                  [12, 30, 18, 62, 105, 14, 24]),
            Paragraph("Integrity failures", H2),
            table(["Time", "Check", "File", "Result", "SHA-256 before", "SHA-256 after"],
                  [(stamp(i["ts"]), i["kind"], i["path"], i["result"], i["pre_sha256"], i["post_sha256"]) for i in s["integrity_failures"][:100]],
                  [30, 18, 75, 22, 60, 60]),
            Paragraph("Events by type", H2), table(["Type", "Count"], list(s["by_type"].items()), [40, 30]),
            Paragraph("Monitored locations", H2), table(["Folder", "Type"], [(r["path"], r["role"]) for r in s["locations"]], [200, 40]),
            Paragraph("File activity", H2),
            Paragraph(f"Latest {min(len(events), 300)} of {s['total_events']} events. The CSV has all of them.", NOTE),
            table(["Id", "Time", "Type", "Source", "Destination", "User", "Process", "OK", "Integrity"],
                  [(x["id"], stamp(x["ts"]), x["type"], x["src"], x["dst"], x["user"], x["process"], "yes" if x["authorized"] else "NO", x["integrity"])
                   for x in events[:300]], [12, 30, 20, 68, 68, 22, 18, 9, 22]),
            Paragraph("What this report cannot show", H2)] + [Paragraph("• " + t, P) for t in LIMITS]

    def footer(canvas, doc):
        canvas.setFont(body, 7)
        canvas.setFillColor(soft)
        canvas.drawRightString(landscape(A4)[0] - 14 * mm, 8 * mm, f"Page {doc.page}")
    SimpleDocTemplate(path, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                      bottomMargin=14 * mm, title="File transfer audit report").build(out, onFirstPage=footer, onLaterPages=footer)


def generate(db, folder, start, end, assistant=None):
    """Create a report in every format and return its database row id."""
    os.makedirs(folder, exist_ok=True)
    s = build_summary(db, start, end)
    ai = None
    if assistant:
        brief = {k: v for k, v in s.items() if k not in ("alerts", "integrity_failures", "audit_chain", "start", "end")}
        brief["alerts"] = [{k: a[k] for k in ("id", "severity", "title", "detail", "count", "status")} for a in s["alerts"][:30]]
        brief["integrity_failures"] = [{"path": i["path"], "result": i["result"], "check": i["kind"]} for i in s["integrity_failures"][:15]]
        ai = assistant.summarize(brief)
    events = db.all("SELECT * FROM events WHERE ts>=? AND ts<=? ORDER BY ts DESC,id DESC", (start, end))
    now = time.time()
    base = "audit-" + datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S") + f"-{int(now * 1000) % 1000:03d}"
    p = os.path.join(folder, base)
    write_html(p + ".html", s, events[:1000], ai)
    write_pdf(p + ".pdf", s, events, ai)
    with open(p + ".csv", "w", newline="", encoding="utf-8-sig", errors="replace") as f:
        write_events_csv(f, events)
    with open(p + ".json", "w", encoding="utf-8") as f:
        json.dump({"summary": s, "ai_summary": ai, "limits": LIMITS, "events": events}, f, indent=2)
    rid = db.insert("reports", {"ts": now, "start": start, "end": end, "title": s["period"], "base": base, "ai": int(bool(ai))})
    db.audit("report_created", {"id": rid, "base": base, "events": len(events)})
    return rid
