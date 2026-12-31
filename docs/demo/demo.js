"use strict";
/* Public demo. Loaded before the real dashboard code (app.js, copied unchanged) and answers its API calls from
   recorded data, so there is no server, nothing is monitored and nothing a visitor does is sent anywhere. */
window.FTMS_DEMO = { menu: [["about", "About this project", "file"]] };
(() => {
  const REPO = "https://github.com/Rudra-Patel-CS/File-Transfer-Monitor-System";
  const realFetch = window.fetch.bind(window);
  const pageReady = new Promise(r => document.addEventListener("DOMContentLoaded", r));
  const loaded = realFetch("demo/data.json?v=2").then(r => { if (!r.ok) throw new Error(); return r.json(); });
  loaded.catch(() => {});
  let edits = 0;
  const byNewest = (a, b) => b.id - a.id;

  function filtered(d, q) {
    const text = (q.get("q") || "").toLowerCase(), flag = q.get("flag"), under = (path, k) => !q.get(k) || (path || "").startsWith(q.get(k) + "\\");
    return d.events.filter(e => (!q.get("type") || e.type === q.get("type")) && (!q.get("direction") || e.direction === q.get("direction"))
      && under(e.src, "from") && under(e.dst, "to") && (under(e.src, "place") || under(e.dst, "place"))
      && (flag !== "sensitive" || e.sensitive) && (flag !== "unauthorized" || !e.authorized) && (flag !== "integrity" || ["MISMATCH", "CHANGED"].includes(e.integrity))
      && (!text || [e.src, e.dst, e.process, e.user].some(v => v && v.toLowerCase().includes(text)))).sort(byNewest);
  }
  /** The recorded map, without the alerts this visitor has already finished. */
  function mapNow(d) {
    const open = new Set(d.alerts.filter(a => a.status === "open").map(a => a.id)), left = x => ({ ...x, alerts: x.alerts.filter(i => open.has(i)) });
    return { ...d.map, flows: d.map.flows.map(left), story: d.map.story.map(left), marks: Object.fromEntries(Object.entries(d.map.marks).map(([k, v]) => [k, left(v)])), places: d.locations, chain: d.chain, practice: false };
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
    if (path === "status") return json({ running: true, version: d.version, open_alerts: d.alerts.filter(a => a.status === "open").length, latest_alert: null, change: edits, scanning: false, ai: false });
    if (path === "map") return json(mapNow(d));
    if (path === "events") { const rows = filtered(d, q); return json({ total: rows.length, events: rows.slice(0, +q.get("limit") || 100) }); }
    if (path === "events.csv") return new Response(csv(filtered(d, q)), { headers: { "Content-Type": "text/csv" } });
    if (path.startsWith("events/")) {
      const e = d.events.find(x => x.id === id);
      if (!e) return json({ error: "Event not found" }, 404);
      return path.endsWith("/journey") ? json({ events: d.routes[id].map(i => d.events.find(x => x.id === i)) }) : json({ ...e, alerts: d.alerts.filter(a => a.event_ids.includes(id)) });
    }
    if (path === "alerts") return json({ alerts: d.alerts });
    if (path.startsWith("alerts/")) {
      const a = d.alerts.find(x => x.id === id);
      return a ? json({ ...a, events: d.events.filter(e => a.event_ids.includes(e.id)).sort(byNewest) }) : json({ error: "Alert not found" }, 404);
    }
    if (path === "integrity") return json({ checks: [...d.checks].sort((a, b) => b.event_id - a.event_id).slice(0, 200), files: d.files, chain: d.chain });
    if (path === "locations") return json({ locations: d.locations });
    if (path === "policy") return json({ settings: d.policy });
    if (path === "ai") return json({ configured: false, redact: true, model: "" });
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
    const link = (href, text, cls = "btn") => h("a", { class: cls, href, target: "_blank", rel: "noreferrer" }, text);
    VIEWS.ask = async () => [head("ask", "Ask", "In the installed program you can ask questions about your files in your own words."),
      h("section", { class: "rule" }, h("h2", {}, "Switched off in this demo"), h("p", {}, "The AI assistant runs on each person’s own Groq account, and this public page never asks for a key. With it connected, the program can:"),
        h("ul", { class: "todo" }, ["answer questions such as “Did any sensitive file leave this PC?”", "explain an alert and suggest what to check", "write the summary of a report", "suggest words that mark a file as sensitive"].map(t => h("li", {}, t))),
        h("p", {}, "It is sent file names, folders and event details, never the contents of files."))];
    VIEWS.about = async () => [head("file", "About this project", "Secure File Transfer Monitoring System"),
      h("section", { class: "rule" }, h("p", {}, "A program for Windows that watches folders, USB drives, shared network folders and cloud folders. It records every copy, move, change and delete, compares each file’s fingerprint before and after, and tells you when a sensitive file goes somewhere it should not."),
        h("div", { class: "row" }, link("Project-Documentation.pdf", "Documentation (PDF)", "btn primary"), link("Presentation.pptx", "Presentation"), link("evidence/sample-audit-report.pdf", "Sample report"), link(REPO, "Source code"))),
      h("section", { class: "rule" }, h("h2", {}, "Try these"), h("ol", { class: "todo" },
        h("li", {}, "On the ", h("a", { href: "#map" }, "map"), ", press “Replay what happened”."),
        h("li", {}, "In ", h("a", { href: "#check" }, "To check"), ", open “A sensitive file was copied to a cloud folder”. A payroll file was renamed holiday-photos.csv, and the program still knew what it was."),
        h("li", {}, "In ", h("a", { href: "#history" }, "History"), ", click any line to see the whole route of that file."),
        h("li", {}, "Switch from Simple to Detailed to see fingerprints, users and rules."))),
      h("section", { class: "rule" }, h("h2", {}, "Where this data comes from"), h("p", {}, "The program ran on a Windows test PC while a script copied, moved, changed and deleted real files in practice folders. The files were made up for the test. Folders stood in for the USB drive, the network share and the cloud folder."),
        h("p", {}, "You can finish alerts here to try it. That stays in your browser and resets when you reload.")),
      h("section", { class: "rule" }, h("h2", {}, "How it works inside"), h("a", { href: "diagrams/architecture.png", target: "_blank" }, h("img", { class: "diagram", src: "diagrams/architecture.png", alt: "Architecture diagram of the monitoring program. Opens full size.", loading: "lazy" }))),
      h("section", { class: "rule" }, h("h2", {}, "Use it on your own PC"), h("p", {}, "Monitoring works only on the computer where the program is installed. The ", link(REPO + "#readme", "setup steps", ""), " are on GitHub."))];
  });
})();
