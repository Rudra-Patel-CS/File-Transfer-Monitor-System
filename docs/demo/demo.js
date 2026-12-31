"use strict";
/* Public demo. Loaded before the real dashboard code (app.js, copied unchanged) and answers its API calls from
   recorded data, so there is no server, nothing is monitored and nothing a visitor does is sent anywhere. */
(() => {
  const REPO = "https://github.com/Rudra-Patel-CS/File-Transfer-Monitor-System";
  const realFetch = window.fetch.bind(window);
  const pageReady = new Promise(r => document.addEventListener("DOMContentLoaded", r));
  const loaded = realFetch("demo/data.json").then(r => { if (!r.ok) throw new Error(); return r.json(); });
  loaded.catch(() => {});
  let edits = 0;

  const byNewest = (a, b) => b.id - a.id;
  const countBy = (rows, key) => rows.reduce((o, r) => { if (r[key] != null) o[r[key]] = (o[r[key]] || 0) + 1; return o; }, {});

  function filtered(d, q) {
    const text = (q.get("q") || "").toLowerCase(), flag = q.get("flag");
    return d.events.filter(e => (!q.get("type") || e.type === q.get("type")) && (!q.get("direction") || e.direction === q.get("direction"))
      && (flag !== "sensitive" || e.sensitive) && (flag !== "unauthorized" || !e.authorized) && (flag !== "integrity" || ["MISMATCH", "CHANGED"].includes(e.integrity))
      && (!text || [e.src, e.dst, e.process, e.user].some(v => v && v.toLowerCase().includes(text)))).sort(byNewest);
  }

  // Same buckets as the real server, but "now" is the moment the recording ended.
  function overviewData(d, hours) {
    const step = hours <= 1 ? 300 : 3600 * (hours <= 24 ? 1 : hours <= 168 ? 6 : 24);
    const off = -new Date(d.now * 1000).getTimezoneOffset() * 60, last = Math.floor((d.now + off) / step), n = hours * 3600 / step, first = last - n + 1;
    const buckets = Array.from({ length: n }, (_, i) => ({ t: (first + i) * step - off, internal: 0, outbound: 0, inbound: 0 }));
    const events = d.events.filter(e => e.ts >= first * step - off), out = events.filter(e => e.direction === "outbound");
    for (const e of events) buckets[Math.floor((e.ts + off) / step) - first][e.direction]++;
    const rank = ["critical", "high", "medium", "low"], open = d.alerts.filter(a => a.status === "open");
    return { buckets, step, total_events: events.length, sensitive_events: events.filter(e => e.sensitive).length, unauthorized_events: events.filter(e => !e.authorized).length,
      outbound: countBy(out, "zone_dst"), bytes_outbound: out.reduce((s, e) => s + (e.size || 0), 0), alerts_by_severity: countBy(d.alerts, "severity"), open_alerts: open.length,
      integrity: countBy(d.checks, "result"), audit_chain: d.chain, locations: d.locations, indexed: d.locations.reduce((s, l) => s + l.indexed, 0), indexed_sensitive: d.files.length,
      alerts: open.sort((a, b) => rank.indexOf(a.severity) - rank.indexOf(b.severity) || b.ts - a.ts).slice(0, 6), recent: [...d.events].sort(byNewest).slice(0, 8) };
  }

  function csv(rows) {
    const cols = ["id", "time", ...Object.keys(rows[0] || {}).filter(k => k !== "id" && k !== "ts")];
    const cell = v => { v = v == null ? "" : String(v); if (/^[=+\-@\t\r]/.test(v)) v = "'" + v; return /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; };
    return "\ufeff" + [cols, ...rows.map(e => cols.map(c => c === "time" ? new Date(e.ts * 1000).toISOString() : e[c]))].map(r => r.map(cell).join(",")).join("\r\n");
  }

  const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
  async function answer(url, options) {
    let d;
    try { d = await loaded; } catch { return json({ error: "The recorded data could not be loaded. Reload the page." }, 500); }
    await pageReady;
    const path = url.pathname.slice(5), q = url.searchParams, id = +path.split("/")[1];
    if (options.method === "POST") {
      const a = /^alerts\/\d+$/.test(path) && d.alerts.find(x => x.id === id);
      if (!a) return json({ error: "This is a recorded demo. Install the program to use this." }, 400);
      Object.assign(a, JSON.parse(options.body)); edits++;
      return json({ ok: true });
    }
    if (path === "status") {
      const open = d.alerts.filter(a => a.status === "open");
      return json({ running: true, version: d.version, open_alerts: open.length, critical: open.filter(a => a.severity === "critical").length, latest_alert: null, change: edits, scanning: false, ai: true });
    }
    if (path === "overview") return json(overviewData(d, +q.get("hours") || 24));
    if (path === "events") { const rows = filtered(d, q); return json({ total: rows.length, events: rows.slice(0, +q.get("limit") || 100) }); }
    if (path === "events.csv") return new Response(csv(filtered(d, q)), { headers: { "Content-Type": "text/csv" } });
    if (path.startsWith("events/")) {
      const e = d.events.find(x => x.id === id);
      return e ? json({ ...e, alerts: d.alerts.filter(a => a.event_ids.includes(id)) }) : json({ error: "Event not found" }, 404);
    }
    if (path === "alerts") return json({ alerts: d.alerts.filter(a => !q.get("status") || a.status === q.get("status")).sort((a, b) => b.last_ts - a.last_ts || byNewest(a, b)) });
    if (path.startsWith("alerts/")) {
      const a = d.alerts.find(x => x.id === id);
      return a ? json({ ...a, events: d.events.filter(e => a.event_ids.includes(e.id)).sort(byNewest) }) : json({ error: "Alert not found" }, 404);
    }
    if (path === "integrity") return json({ checks: [...d.checks].sort((a, b) => b.event_id - a.event_id).slice(0, 200), files: d.files, chain: d.chain });
    if (path === "locations") return json({ locations: d.locations });
    if (path === "policy") return json({ settings: d.policy });
    if (path === "reports") return json({ reports: [d.report] });
    if (/^reports\/1\.(pdf|html|csv|json)$/.test(path)) return realFetch("evidence/sample-audit-report." + path.split(".")[1]);
    return json({ error: "Not part of this demo" }, 404);
  }
  window.fetch = (input, options = {}) => {
    const url = new URL(input, location.href);
    return url.origin === location.origin && url.pathname.startsWith("/api/") ? answer(url, options) : realFetch(input, options);
  };

  // app.js has run by now but has not drawn anything yet, because every answer waits for pageReady.
  document.addEventListener("DOMContentLoaded", () => {
    const why = "Works in the installed program";
    const lock = (parts, all) => {
      for (const p of parts.flat(9)) if (p instanceof Element) {
        for (const b of p.querySelectorAll("button")) if (/^(Rescan|Remove|Add a location|Verify|Verify all now|Accept change|Browse|Suggest patterns with AI|Create report)$/.test(b.textContent)) { b.disabled = true; b.title = why; }
        if (all) for (const i of p.querySelectorAll("input,textarea,select")) { if (i.localName === "textarea" || i.type === "number") i.readOnly = true; else i.disabled = true; }
      }
      return parts;
    };
    for (const v of ["integrity", "locations", "policy", "reports"]) {
      const original = VIEWS[v];
      VIEWS[v] = async () => {
        const parts = lock(await original(), v === "policy" || v === "reports");
        parts.splice(1, 0, h("p", { class: "soft small", style: "margin:-8px 0 16px" }, { integrity: "Recorded results. Checking files again works in the installed program.", locations: "These practice folders were watched during the recording. The USB, network and cloud ones stand in for real devices.", policy: "The policy used during the recording. You can edit it in the installed program.", reports: "This is the real report from the recording. Creating new ones works in the installed program." }[v]));
        return parts;
      };
    }
    const realOpenAlert = openAlert;
    window.openAlert = async id => {
      await realOpenAlert(id);
      const s = [...drawer.querySelectorAll("section")].find(x => x.querySelector("h3")?.textContent === "Assistant");
      s?.replaceChildren(h("h3", {}, "Assistant"), h("p", { class: "soft" }, "In the installed program, AI can explain this alert using your own Groq key."));
    };

    const link = (href, text, cls = "btn") => h("a", { class: cls, href, target: "_blank", rel: "noreferrer" }, text);
    VIEWS.assistant = async () => [head("Assistant", "In the installed program you can ask questions about your file activity in plain language."),
      h("section", { class: "card prose" }, h("p", {}, "The assistant is turned off in this demo. It runs on each person's own Groq account, and this public page never asks for a key."),
        h("p", {}, "With it connected, the program can:"), h("ul", {}, ["answer questions such as “Did any sensitive file leave this PC?”", "explain an alert and suggest what to check", "write the summary of an audit report", "suggest name patterns for sensitive files"].map(t => h("li", {}, t))),
        h("p", {}, "It is sent file names, paths and event details, never file contents."))];
    VIEWS.settings = async () => [head("Settings"), h("section", { class: "card stack" }, h("h2", {}, "This browser"),
      h("div", { class: "row" }, h("span", {}, "Theme"), seg([["light", "Light"], ["dark", "Dark"], ["", "Match system"]], localStorage.theme || "", v => { localStorage.theme = v; theme(); redraw(); }, "Theme")),
      h("p", { class: "soft" }, "The installed program also has the Groq connection and desktop notifications here."))];
    VIEWS.about = async () => [head("About this project", "Secure File Transfer Monitoring System"), h("div", { class: "stack" },
      h("section", { class: "card" }, h("div", { class: "prose" }, h("p", {}, "A program for Windows that watches folders, USB drives, network shares and cloud-synced folders. It records every copy, move, edit and delete, compares each file's hash before and after, and raises an alert when a sensitive file goes somewhere it should not.")),
        h("div", { class: "row", style: "margin-top:16px" }, link("Project-Documentation.pdf", "Documentation (PDF)", "btn primary"), link("Presentation.pptx", "Presentation"), link("evidence/sample-audit-report.pdf", "Sample audit report"), link(REPO, "Source code"))),
      h("section", { class: "card prose" }, h("h2", { style: "margin-bottom:8px" }, "What to look at"), h("ol", {},
        h("li", {}, h("a", { href: "#alerts" }, "Alerts"), ": open “Sensitive file copied to cloud-synced folder”. A payroll file was renamed holiday-photos.csv and was still recognised."),
        h("li", {}, h("a", { href: "#activity" }, "Activity"), ": filter by “Changed or mismatched”, then open a file to compare its hashes."),
        h("li", {}, h("a", { href: "#integrity" }, "Integrity"), ": see which sensitive files changed and the state of the sealed audit log."),
        h("li", {}, h("a", { href: "#reports" }, "Reports"), ": download the audit report in four formats."))),
      h("section", { class: "card prose" }, h("h2", { style: "margin-bottom:8px" }, "Where this data comes from"),
        h("p", {}, "The program ran on a Windows test PC while a script did real file operations in practice folders. The files were made up for the test. Folders stood in for the USB drive, network share and cloud folder."),
        h("p", {}, "You can resolve alerts here to try it. That stays in your browser and resets when you reload.")),
      h("section", { class: "card" }, h("h2", {}, "How it works"), h("a", { href: "diagrams/architecture.png", target: "_blank" }, h("img", { class: "diagram", src: "diagrams/architecture.png", alt: "Architecture diagram of the monitoring program. Opens full size.", loading: "lazy" }))),
      h("section", { class: "card prose" }, h("h2", { style: "margin-bottom:8px" }, "Run it on your own PC"), h("p", {}, "Monitoring works only on the computer where the program is installed. The ", link(REPO + "#readme", "setup steps", ""), " are on GitHub.")))];
    $("#nav").append(h("a", { href: "#about", "data-v": "about" }, h("svg", { viewBox: "0 0 20 20", "aria-hidden": "true" }, h("path", { d: "M10 2a8 8 0 100 16 8 8 0 000-16zM10 9v5M10 6v.1", style: "fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round" })), "About"));
  });
})();
