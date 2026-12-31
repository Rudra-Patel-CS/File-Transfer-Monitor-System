"use strict";
/* Dashboard. File names come from other people, so everything is written with textContent, never as HTML. */
const TOKEN = document.querySelector("meta[name=monitor-token]").content;
const $ = s => document.querySelector(s);
const main = $("#main"), drawer = $("#drawer"), modal = $("#modal"), tip = $("#tip");
let state = {}, view = "", redraw = null, lastAlert = null;

// ---------------------------------------------------------------- helpers
function h(tag, props, ...kids) {
  const svg = ["svg", "path", "rect", "line", "text", "g", "circle"].includes(tag);
  const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "style") el.style.cssText = v;
    else if (k in el && !svg && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k)));
  return el;
}
async function api(path, data) {
  let r;
  try {
    r = await fetch("/api/" + path, {
      method: data ? "POST" : "GET",
      headers: { "X-Monitor-Token": TOKEN, ...(data ? { "Content-Type": "application/json" } : {}) },
      body: data ? JSON.stringify(data) : undefined
    });
  } catch { throw new Error("The monitor is not running. Start it again, then reload this page."); }
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || "Request failed");
  return out;
}
async function download(path, name) {
  const r = await fetch("/api/" + path, { headers: { "X-Monitor-Token": TOKEN } });
  if (!r.ok) throw new Error("Download failed");
  const a = h("a", { href: URL.createObjectURL(await r.blob()), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function toast(text, detail, go) {
  const t = h(go ? "button" : "div", { class: "toast", onclick: go && (() => { t.remove(); go(); }) }, h("b", {}, text), detail);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 7000);
}
/** Button that disables itself while it works and reports failures. */
function act(label, fn, cls = "btn", busy) {
  const b = h("button", { class: cls, type: "button", onclick: async () => {
    b.disabled = true; if (busy) b.textContent = busy;
    try { await fn(b); } catch (e) { toast("That did not work", e.message); }
    b.disabled = false; if (busy) b.textContent = label;
  } }, label);
  return b;
}
const pad = n => String(n).padStart(2, "0");
const hm = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function when(ts, long) {
  const d = new Date(ts * 1000), today = new Date().toDateString() === d.toDateString();
  const day = `${d.getDate()} ${MON[d.getMonth()]}`;
  if (long) return `${day} ${d.getFullYear()}, ${hm(d)}:${pad(d.getSeconds())}`;
  return today ? `${hm(d)}:${pad(d.getSeconds())}` : `${day}, ${hm(d)}`;
}
const num = n => (n || 0).toLocaleString("en-US");
const many = (n, one, more) => `${num(n)} ${n === 1 ? one : more || one + "s"}`;
function bytes(n) {
  if (n == null) return "Unknown";
  for (const u of ["B", "KB", "MB", "GB", "TB"]) { if (n < 1024 || u === "TB") return `${u === "B" ? n : n.toFixed(1)} ${u}`; n /= 1024; }
}
function short(p) {
  if (!p) return "";
  if (/^https?:/.test(p)) return p.split("/")[2];
  const sep = p.includes("\\") ? "\\" : "/", parts = p.split(sep);
  return parts.length > 4 ? "…" + sep + parts.slice(-2).join(sep) : p;
}
const folder = p => p && !/^https?:/.test(p) ? p.replace(/[\\/][^\\/]*$/, "") || p : p;
const TYPE = { COPY: "Copied", MOVE: "Moved", RENAME: "Renamed", UPLOAD: "Uploaded", DOWNLOAD: "Downloaded", CREATE: "Created", MODIFY: "Changed", DELETE: "Deleted", ACCESS: "Opened" };
const ZONE = { usb: "USB drive", network: "Network share", cloud: "Cloud folder", watched: "This PC", downloads: "Downloads", unmonitored: "Not monitored", internet: "Internet" };
const RESULT = { VERIFIED: ["Hashes match", "ok"], MISMATCH: ["Hash mismatch", "bad"], CHANGED: ["Content changed", "bad"], MISSING: ["File missing", "bad"], BASELINE: ["Hash recorded", ""], UNVERIFIED: ["Not verified", ""], NOT_APPLICABLE: ["", ""] };
const result = (r, normal) => { const [t, c] = RESULT[r] || [r, ""]; return t && h("span", { class: "tag " + (normal && r === "CHANGED" ? "" : c) }, t); };
function sev(s) {
  const shape = { critical: "M4 0h6l4 4v6l-4 4H4l-4-4V4z", high: "M7 0l7 14H0z", medium: "M7 0l7 7-7 7-7-7z", low: "M7 1a6 6 0 100 12A6 6 0 007 1z" }[s];
  return h("span", { class: "sev" }, h("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" }, h("path", { d: shape, style: `fill:var(--${s})` })), s);
}
const empty = (title, text, ...more) => h("div", { class: "empty" }, h("strong", {}, title), text, more.length ? h("div", { class: "row", style: "margin-top:12px" }, more) : null);
function table(head, rows) {
  return h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, head.map(x => h("th", { scope: "col" }, x)))), h("tbody", {}, rows)));
}
const head = (title, text, ...right) => h("div", { class: "head" }, h("div", {}, h("h1", {}, title), text && h("p", {}, text)), h("div", { class: "row" }, right));
const seg = (options, value, pick, label) => h("div", { class: "seg", role: "group", "aria-label": label },
  options.map(([v, t]) => h("button", { type: "button", "aria-pressed": String(v === value), onclick: () => pick(v) }, t)));
/** Small safe Markdown: headings, lists, bold, code. */
function md(text) {
  const box = h("div", { class: "md" }); let list = null;
  const inline = s => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map(p => /^\*\*.+\*\*$/.test(p) ? h("strong", {}, p.slice(2, -2)) : /^`.+`$/.test(p) ? h("code", {}, p.slice(1, -1)) : p);
  for (const raw of text.split("\n")) {
    const s = raw.trim(), li = s.match(/^([-*]|\d+[.)])\s+(.*)/);
    if (!s) { continue; }
    if (li) {
      const kind = /\d/.test(li[1]) ? "ol" : "ul";
      if (!list || list.localName !== kind) box.append(list = h(kind));
      list.append(h("li", {}, inline(li[2])));
    } else { list = null; box.append(/^#+\s/.test(s) ? h("h3", {}, inline(s.replace(/^#+\s*/, ""))) : h("p", {}, inline(s))); }
  }
  return box;
}
function showTip(e, ...kids) {
  tip.replaceChildren(...kids); tip.hidden = false;
  const r = tip.getBoundingClientRect(), x = e.clientX ?? 0, y = e.clientY ?? 0;
  tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - r.width - 8)) + "px";
  tip.style.top = (y - r.height - 12 < 8 ? y + 16 : y - r.height - 12) + "px";
}
const hideTip = () => { tip.hidden = true; };
function openDialog(d, title, ...body) {
  d.replaceChildren(h("header", {}, h("h2", {}, title), h("button", { class: "btn small", onclick: () => d.close() }, "Close")), ...body.flat(9).filter(Boolean));
  if (!d.open) d.showModal();
  d.scrollTop = 0;
}
for (const d of [drawer, modal]) d.addEventListener("click", e => { if (e.target === d) d.close(); });

// ---------------------------------------------------------------- shared pieces
const byWhom = e => e.process ? `${e.user || "Unknown user"}, ${e.process}` : e.user ? `${e.user} (assumed)` : "Unknown";
function eventRow(e) {
  return h("tr", { class: "go", onclick: () => openEvent(e.id) },
    h("td", { class: "num soft", style: "white-space:nowrap" }, when(e.ts)),
    h("td", { style: "white-space:nowrap" }, TYPE[e.type]),
    h("td", {}, h("button", { class: "link path", onclick: x => { x.stopPropagation(); openEvent(e.id); } }, e.name), e.sensitive ? h("span", { class: "tag" }, "Sensitive") : null),
    h("td", {}, h("span", { class: "path small", title: e.src }, e.type === "MODIFY" ? "" : short(folder(e.src)))),
    h("td", {}, h("span", { class: "path small", title: e.dst }, short(folder(e.dst))), e.direction === "outbound" ? h("span", { class: "small soft" }, ZONE[e.zone_dst]) : null),
    h("td", { class: "small" }, byWhom(e)),
    h("td", {}, result(e.integrity, !e.sensitive)),
    h("td", {}, e.authorized ? h("span", { class: "small soft" }, "Allowed") : h("span", { class: "tag bad" }, "Not allowed")));
}
const EVENT_HEAD = ["Time", "Event", "File", "From", "To", "By", "Integrity", "Policy"];
const alertRow = a => h("li", {}, h("button", { onclick: () => openAlert(a.id) }, sev(a.severity),
  h("span", {}, h("strong", {}, a.title), h("span", { class: "soft small" }, a.detail)),
  h("span", { class: "small soft num", style: "text-align:right" }, when(a.last_ts || a.ts), a.count > 1 ? h("br") : null, a.count > 1 ? many(a.count, "file") : null)));
const facts = rows => h("dl", { class: "facts" }, rows.filter(r => r && r[1] != null && r[1] !== "").map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));

async function openEvent(id) {
  const e = await api("events/" + id);
  const who = { process: "", session: " (assumed: the person logged in)", unavailable: "" }[e.user_source];
  openDialog(drawer, `${TYPE[e.type]}: ${e.name}`,
    h("p", { class: "soft" }, `Event ${e.id}, ${when(e.ts, true)}`),
    h("section", {}, facts([["From", e.src], ["To", e.dst], ["Size", bytes(e.size)], ["Direction", { outbound: `Left this PC (${ZONE[e.zone_dst] || "outside"})`, inbound: "Came in", internal: "Stayed inside monitored folders" }[e.direction]],
      ["User", (e.user || "Not known") + who], ["Process", e.process ? `${e.process}, process id ${e.pid}` : "Not seen holding the file"], ["How we know", e.basis[0].toUpperCase() + e.basis.slice(1)]])),
    h("section", {}, h("h3", {}, "Authorization"), h("p", {}, e.authorized ? "Allowed: " : h("span", { class: "tag bad" }, "Not allowed"), e.authorized ? "" : " ", e.auth_reason),
      e.sensitive ? h("p", { class: "soft" }, "Sensitive because: " + e.sens_reason) : null),
    e.type !== "ACCESS" && (e.pre_sha256 || e.post_sha256) ? h("section", {}, h("h3", {}, "Integrity ", result(e.integrity, !e.sensitive)),
      h("div", { class: "compare mono" }, h("span", {}, "SHA-256 before"), h("span", {}, e.pre_sha256 || "none"), h("span", {}, "SHA-256 after"), h("span", {}, e.post_sha256 || "none"),
        h("span", {}, "MD5 before"), h("span", {}, e.pre_md5 || "none"), h("span", {}, "MD5 after"), h("span", {}, e.post_md5 || "none"))) : null,
    e.alerts.length ? h("section", {}, h("h3", {}, "Alerts from this event"), h("ul", { class: "list" }, e.alerts.map(a => h("li", {}, h("button", { onclick: () => openAlert(a.id) }, sev(a.severity), a.title))))) : null);
}

async function openAlert(id) {
  const a = await api("alerts/" + id);
  const note = h("input", { type: "text", placeholder: "Note (optional)", value: a.note || "", "aria-label": "Note", style: "flex:1" });
  note.value = a.note || "";
  const set = (status, label) => act(label, async () => { await api("alerts/" + id, { status, note: note.value }); drawer.close(); toast(status === "open" ? "Alert reopened" : "Alert closed"); await poll(); redraw && redraw(); }, status === "resolved" ? "btn primary" : "btn");
  const ai = h("div");
  const explain = act("Explain with AI", async () => {
    if (!state.ai) { drawer.close(); location.hash = "settings"; return toast("Add your Groq API key first", "The assistant uses your own key."); }
    ai.replaceChildren(md((await api("ai/alert/" + id, {})).text), h("p", { class: "small soft" }, "Written by AI from the events below. Check it before acting."));
  }, "btn", "Asking Groq…");
  openDialog(drawer, a.title,
    h("div", { class: "row" }, sev(a.severity), h("span", { class: "soft small" }, `Alert ${a.id}, first seen ${when(a.ts, true)}`), a.status !== "open" ? h("span", { class: "tag ok" }, a.status === "resolved" ? "Resolved" : "False alarm") : null),
    h("p", { style: "margin-top:10px;overflow-wrap:anywhere" }, a.detail),
    h("section", { style: "margin-top:16px" }, h("div", { class: "row" }, note, a.status === "open" ? [set("resolved", "Resolve"), set("false_positive", "False alarm")] : set("open", "Reopen"))),
    h("section", {}, h("div", { class: "row", style: "justify-content:space-between;margin-bottom:8px" }, h("h3", {}, "Assistant"), explain), ai),
    h("section", {}, h("h3", {}, many(a.events.length, "event") + (a.count > a.events.length ? ` of ${a.count}` : "")),
      h("ul", { class: "list" }, a.events.map(e => h("li", {}, h("button", { onclick: () => openEvent(e.id) }, h("span", { class: "small soft num" }, when(e.ts)), h("span", {}, h("strong", {}, `${TYPE[e.type]}: ${e.name}`), h("span", { class: "small soft" }, e.dst || e.src)), result(e.integrity, !e.sensitive)))))));
}

// ---------------------------------------------------------------- overview
let hours = 24;
function timeline(o) {
  const W = 640, H = 200, L = 34, B = 24, T = 8, keys = ["internal", "outbound", "inbound"];
  const totals = o.buckets.map(b => keys.reduce((s, k) => s + b[k], 0));
  const peak = Math.max(4, ...totals), raw = peak / 4, mag = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 5, 10].map(m => m * mag).find(m => m >= raw)), top = step * Math.ceil(peak / step);
  const y = v => T + (H - T - B) * (1 - v / top), slot = (W - L) / o.buckets.length, bw = Math.min(24, Math.max(2, slot - 3));
  const label = t => { const d = new Date(t * 1000); return o.step >= 21600 ? `${d.getDate()} ${MON[d.getMonth()]}${o.step < 86400 ? " " + hm(d) : ""}` : hm(d); };
  const every = Math.ceil(o.buckets.length / 6);
  const svg = h("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `File events over time. Peak ${peak}. The Activity page lists every event.` });
  for (let v = 0; v <= top; v += step) svg.append(h("line", { x1: L, x2: W, y1: y(v), y2: y(v), style: `stroke:var(--${v ? "line" : "axis"})` }), h("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, num(v)));
  o.buckets.forEach((b, i) => {
    const x = L + i * slot + (slot - bw) / 2; let base = 0;
    const present = keys.filter(k => b[k]);
    present.forEach((k, j) => {
      const y1 = y(base), y0 = y(base += b[k]), last = j === present.length - 1, hgt = Math.max(1, y1 - y0 - (j ? 2 : 0)), r = last ? Math.min(4, hgt, bw / 2) : 0;
      svg.append(h("path", { d: `M${x} ${y0 + hgt}V${y0 + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${y0 + hgt}z`, style: `fill:var(--${k})` }));
    });
    if (i % every === 0) svg.append(h("text", { x: x + bw / 2, y: H - 6, "text-anchor": "middle" }, label(b.t)));
    svg.append(h("rect", { class: "hit", x: L + i * slot, y: T, width: slot, height: H - T - B, fill: "transparent", onpointerleave: hideTip,
      onpointermove: e => showTip(e, h("b", {}, label(b.t)), `Inside: ${b.internal}`, h("br"), `Outbound: ${b.outbound}`, h("br"), `Inbound: ${b.inbound}`) }));
  });
  return svg;
}
function lanes(o) {
  const rows = [["usb", "USB drives"], ["network", "Network shares"], ["cloud", "Cloud folders"]].map(([k, t]) => [t, o.outbound[k] || 0, k]);
  const max = Math.max(1, ...rows.map(r => r[1]));
  return rows.map(([t, n]) => h("button", { class: "lane", onclick: () => { filters = { direction: "outbound" }; go("activity"); } }, h("span", {}, t),
    h("span", { class: "bar" }, n ? h("i", { style: `width:${n / max * 100}%;background:var(--outbound)` }) : null), h("span", { class: "n num" }, num(n))));
}
async function overview() {
  const o = await api("overview?hours=" + hours);
  const c = o.alerts_by_severity, open = o.open_alerts;
  const watching = o.locations.length;
  const title = !watching ? "Choose what to watch" : !state.running ? "Monitoring is off" : open ? `${many(open, "alert")} ${open === 1 ? "needs" : "need"} review` : "No open alerts";
  const text = !watching ? "Nothing is being monitored yet." : `Watching ${many(watching, "location")} and ${many(o.indexed, "file")}, ${num(o.indexed_sensitive)} of them sensitive.`;
  const failures = (o.integrity.MISMATCH || 0) + (o.integrity.CHANGED || 0) + (o.integrity.MISSING || 0);
  return [
    head(title, text, seg([[1, "1 hour"], [24, "24 hours"], [168, "7 days"], [720, "30 days"]], hours, v => { hours = v; redraw(); }, "Period")),
    !watching ? h("div", { class: "card" }, empty("Add the folders you want to protect", "The monitor records a hash of every file in them, then reports each copy, move, edit and delete.", act("Add a folder", async () => addFolder(), "btn primary"))) : null,
    h("div", { class: "stack" },
      h("div", { class: "figures" }, [[num(o.total_events), "File events"], [num(o.sensitive_events), "On sensitive files"], [num(o.unauthorized_events), "Not allowed by policy"], [num(Object.values(o.outbound).reduce((a, b) => a + b, 0)), "Files sent out"], [num(failures), "Files changed or mismatched"]].map(([n, t]) => h("div", {}, h("b", {}, n), h("span", {}, t)))),
      h("div", { class: "cols" },
        h("section", { class: "card" }, h("header", {}, h("h2", {}, "File activity"), h("div", { class: "legend" }, [["internal", "Inside"], ["outbound", "Outbound"], ["inbound", "Inbound"]].map(([k, t]) => h("span", {}, h("i", { style: `background:var(--${k})` }), t)))), timeline(o)),
        h("section", { class: "card" }, h("header", {}, h("h2", {}, "Where files went"), h("span", { class: "soft small" }, bytes(o.bytes_outbound) + " sent out")), lanes(o),
          h("p", { class: "small soft", style: "margin-top:10px" }, o.audit_chain.ok ? `Audit log intact, ${num(o.audit_chain.records)} records.` : h("strong", { class: "error" }, `Audit log was altered at record ${o.audit_chain.broken_at}.`)))),
      h("section", { class: "card" }, h("header", {}, h("h2", {}, "Open alerts"), h("div", { class: "row" }, ["critical", "high", "medium", "low"].filter(s => c[s]).map(s => h("span", { class: "row small" }, sev(s), num(c[s]))), h("a", { href: "#alerts" }, "All alerts"))),
        o.alerts.length ? h("ul", { class: "list" }, o.alerts.map(alertRow)) : empty("Nothing to review", "Alerts appear here within a few seconds of a policy violation.")),
      h("section", { class: "card" }, h("header", {}, h("h2", {}, "Latest events"), h("a", { href: "#activity" }, "All activity")),
        o.recent.length ? table(EVENT_HEAD, o.recent.map(eventRow)) : empty("No file events yet", "Copy or edit a file in a monitored folder to see it here.")))
  ];
}

// ---------------------------------------------------------------- activity
let filters = {}, shown = 100;
async function activity() {
  const query = () => new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  const body = h("section", { class: "card" });
  async function load() {
    const d = await api(`events?${query()}&limit=${shown}`);
    body.replaceChildren(h("header", {}, h("span", { class: "soft" }, many(d.total, "event"))),
      d.events.length ? table(EVENT_HEAD, d.events.map(eventRow)) : empty("No events match", Object.values(filters).some(Boolean) ? "Clear the filters to see everything." : "Events appear here as files change in monitored folders."),
      d.total > d.events.length ? h("div", { style: "padding-top:14px" }, act("Show more", async () => { shown = Math.min(shown + 100, 500); await load(); }), shown >= 500 ? h("span", { class: "soft small" }, " Showing the latest 500. Export the CSV for the rest.") : null) : "");
  }
  activity.load = load;
  const pick = (name, label, options) => { const s = h("select", { "aria-label": label, onchange: e => { filters[name] = e.target.value; load(); } }, h("option", { value: "" }, label), options.map(([v, t]) => h("option", { value: v }, t))); s.value = filters[name] || ""; return s; };
  let timer;
  const q = h("input", { type: "search", placeholder: "Search file, folder, user or process", "aria-label": "Search", style: "flex:1 1 240px", oninput: e => { filters.q = e.target.value; clearTimeout(timer); timer = setTimeout(load, 250); } });
  q.value = filters.q || "";
  await load();
  return [head("Activity", "Every file event in the monitored locations. Select one for its hashes and how it was identified.", act("Export CSV", () => download("events.csv?" + query(), "file-activity.csv"))),
    h("div", { class: "row", style: "margin-bottom:12px" }, q, pick("type", "All events", Object.entries(TYPE)), pick("direction", "Any direction", [["outbound", "Outbound"], ["inbound", "Inbound"], ["internal", "Inside"]]),
      pick("flag", "Any status", [["sensitive", "Sensitive files"], ["unauthorized", "Not allowed"], ["integrity", "Changed or mismatched"]])), body];
}

// ---------------------------------------------------------------- alerts
let alertTab = "open";
async function alerts() {
  const d = await api("alerts" + (alertTab === "all" ? "" : "?status=" + alertTab));
  return [head("Alerts", "Policy violations and unusual activity. Resolving one is recorded in the audit log.", seg([["open", "Open"], ["resolved", "Resolved"], ["false_positive", "False alarms"], ["all", "All"]], alertTab, v => { alertTab = v; redraw(); }, "Alert status")),
    h("section", { class: "card" }, d.alerts.length ? h("ul", { class: "list" }, d.alerts.map(alertRow)) : empty("No alerts here", alertTab === "open" ? "Everything has been reviewed." : "Nothing with this status yet."))];
}

// ---------------------------------------------------------------- integrity
async function integrity() {
  const d = await api("integrity"), c = d.chain;
  return [head("Integrity", "Each sensitive file is compared with the hash recorded when monitoring began.",
    act("Verify all now", async () => { const r = (await api("integrity/verify", {})), bad = (r.results.CHANGED || 0) + (r.results.MISSING || 0); toast(`${many(r.files, "file")} checked`, bad ? `${bad} changed or missing` : "All match their recorded hash"); redraw(); }, "btn primary", "Checking…")),
    h("div", { class: "stack" },
      h("section", { class: "card" }, h("h2", {}, c.ok ? "Audit log is intact" : `Audit log was altered at record ${c.broken_at}`),
        h("p", { class: "soft" }, `${num(c.records)} records, each sealed with the hash of the one before it. Keep the latest fingerprint somewhere safe to prove the log has not been rewritten.`), h("p", { class: "mono", style: "margin-top:6px" }, c.head)),
      h("section", { class: "card" }, h("header", {}, h("h2", {}, "Sensitive files")), d.files.length ? table(["File", "State", "Recorded SHA-256", "Why it is sensitive", ""], d.files.map(f => {
        const changed = f.sha256 && f.baseline_sha256 && f.sha256 !== f.baseline_sha256;
        return h("tr", {}, h("td", {}, h("span", { class: "path", title: f.path }, f.path)), h("td", {}, changed ? result("CHANGED") : f.sha256 ? h("span", { class: "tag ok" }, "Unchanged") : result("UNVERIFIED")), h("td", { class: "mono", style: "white-space:nowrap", title: f.baseline_sha256 }, (f.baseline_sha256 || "none").slice(0, 16) + (f.baseline_sha256 ? "…" : "")), h("td", { class: "small soft" }, f.sens_reason),
          h("td", { style: "white-space:nowrap" }, changed ? act("Accept change", async () => { await api("integrity/baseline", { path: f.path }); redraw(); }, "btn small") : act("Verify", async () => { const r = await api("integrity/verify", { path: f.path }); toast(RESULT[Object.keys(r.results)[0]][0], f.path); }, "btn small")));
      })) : empty("No sensitive files found", "Mark folders or name patterns as sensitive on the Policy page.", h("a", { class: "btn", href: "#policy", style: "text-decoration:none" }, "Open policy"))),
      h("section", { class: "card" }, h("header", {}, h("h2", {}, "Check history")), d.checks.length ? table(["Time", "Check", "File", "Result", "Before", "After"], d.checks.map(k => h("tr", { class: k.event_id ? "go" : "", onclick: k.event_id ? () => openEvent(k.event_id) : null }, h("td", { class: "num soft", style: "white-space:nowrap" }, when(k.ts)), h("td", {}, { transfer: "Transfer", edit: "Edit", manual: "Manual check" }[k.kind]), h("td", {}, h("span", { class: "path small" }, k.path)), h("td", {}, result(k.result)), h("td", { class: "mono", title: k.pre_sha256 }, (k.pre_sha256 || "").slice(0, 12)), h("td", { class: "mono", title: k.post_sha256 }, (k.post_sha256 || "").slice(0, 12))))) : empty("No checks yet", "Every transfer and edit adds one."))
    )];
}

// ---------------------------------------------------------------- locations
const ROLE = { watched: "Folder on this PC", downloads: "Downloads folder", usb: "USB drive", network: "Network share", cloud: "Cloud-synced folder" };
function pickFolder(done) {
  const list = h("div", { class: "folders" }), where = h("input", { type: "text", "aria-label": "Folder path", placeholder: "Full path", style: "width:100%" });
  async function open(path) {
    try {
      const d = await api("browse?path=" + encodeURIComponent(path));
      where.value = d.path;
      list.replaceChildren(...(d.parent != null ? [h("button", { type: "button", onclick: () => open(d.parent) }, "↑ Up one level")] : []), ...d.folders.map(f => h("button", { type: "button", onclick: () => open(f.path) }, f.name)), ...(d.folders.length ? [] : [h("p", { class: "soft", style: "padding:10px 12px" }, "No folders inside. You can use this one.")]));
    } catch (e) { toast("Cannot open folder", e.message); }
  }
  open("");
  return { where, list };
}
function addFolder(role = "watched") {
  const { where, list } = pickFolder();
  const kind = h("select", { "aria-label": "Location type" }, Object.entries(ROLE).map(([v, t]) => h("option", { value: v }, t)));
  kind.value = role;
  const sensitive = h("input", { type: "checkbox" });
  openDialog(modal, "Add a location", where, list,
    h("div", { class: "row" }, h("span", {}, "Treat as"), kind),
    h("label", { class: "check", style: "border:0" }, sensitive, h("span", {}, "Everything in it is sensitive", h("small", {}, "Moves out of this folder raise an alert unless the destination is approved."))),
    h("div", { class: "row", style: "justify-content:flex-end" }, act("Add location", async () => {
      await api("locations", { path: where.value, role: kind.value });
      if (sensitive.checked) { const p = (await api("policy")).settings; await api("policy", { sensitive_dirs: [...p.sensitive_dirs, where.value] }); }
      modal.close(); toast("Location added", "Recording baseline hashes now."); redraw && redraw();
    }, "btn primary")));
}
async function locations() {
  const d = await api("locations");
  const STATE = { watching: "Watching", scanning: "Recording hashes", offline: "Not connected", error: "Error", stopped: "Off" };
  return [head("Locations", "Folders to watch, plus the USB drives, network shares and cloud folders that count as leaving this PC. Drives are added by themselves when you plug them in.", act("Add a location", async () => addFolder(), "btn primary")),
    h("section", { class: "card" }, d.locations.length ? table(["Location", "Type", "State", "Files", ""], d.locations.map(l => h("tr", {}, h("td", {}, h("strong", {}, l.label), h("span", { class: "path small soft" }, l.path)), h("td", {}, ROLE[l.role], l.auto ? h("span", { class: "small soft" }, h("br"), "Found automatically") : null),
      h("td", {}, h("span", { class: "tag " + ({ watching: "ok", error: "bad", offline: "bad" }[l.state] || "") }, STATE[l.state]), l.state === "error" ? h("span", { class: "small soft path" }, l.detail) : null), h("td", { class: "num" }, num(l.state === "scanning" ? l.files : l.indexed)),
      h("td", { style: "white-space:nowrap;text-align:right" }, act("Rescan", async () => { await api(`locations/${l.id}/rescan`, {}); redraw(); }, "btn small"), " ", l.auto && l.role === "usb" ? act("Release to eject", async () => { await api(`locations/${l.id}/release`, {}); toast("Drive released", "You can eject it now. It is not monitored until you plug it in again."); redraw(); }, "btn small") : act("Remove", async () => { await api(`locations/${l.id}/remove`, {}); redraw(); }, "btn small")))))
      : empty("Nothing is being watched", "Add the folder that holds your important files first."))];
}

// ---------------------------------------------------------------- policy
async function policy() {
  const s = (await api("policy")).settings, draft = {};
  const bar = h("div", { class: "save", hidden: true }, h("span", {}, "You have unsaved changes"), h("div", { class: "row" }, h("button", { class: "btn", onclick: () => { policy.dirty = false; redraw(); } }, "Discard"), act("Save policy", async () => { await api("policy", draft); policy.dirty = false; toast("Policy saved", "All known files were checked against it."); redraw(); }, "btn primary")));
  policy.dirty = false;
  const change = (k, v) => { draft[k] = v; bar.hidden = false; policy.dirty = true; };
  const boxes = {};
  const list = (k, title, help, browse) => {
    const id = "p-" + k, t = boxes[k] = h("textarea", { id, rows: Math.min(10, Math.max(3, s[k].length + 1)), spellcheck: "false", oninput: e => change(k, e.target.value.split("\n")) });
    t.value = s[k].join("\n");
    return h("div", { class: "field" }, h("div", { class: "row", style: "justify-content:space-between" }, h("label", { for: id, style: "font-weight:600" }, title), browse ? act("Browse", async () => {
      const f = pickFolder(); openDialog(modal, "Choose a folder", f.where, f.list, h("div", { class: "row", style: "justify-content:flex-end" }, act("Use this folder", async () => { t.value = (t.value.trim() + "\n" + f.where.value).trim(); change(k, t.value.split("\n")); modal.close(); }, "btn primary")));
    }, "btn small") : null), t, h("small", {}, help));
  };
  const check = (k, title, help) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: s[k], onchange: e => change(k, e.target.checked) }), h("span", {}, title, h("small", {}, help)));
  const number = (k, title, help) => { const i = h("input", { type: "number", min: 1, id: "p-" + k, style: "width:120px", oninput: e => change(k, parseInt(e.target.value, 10) || 0) }); i.value = s[k]; return h("div", { class: "field" }, h("label", { for: "p-" + k, style: "font-weight:600" }, title), i, h("small", {}, help)); };
  const ideas = h("div");
  const suggest = act("Suggest patterns with AI", async () => {
    if (!state.ai) { location.hash = "settings"; return toast("Add your Groq API key first"); }
    const r = await api("ai/policy", {});
    ideas.replaceChildren(...(r.suggestions.length ? r.suggestions.map(x => h("div", { class: "check" }, act("Add", async b => { const t = boxes.sensitive_patterns; t.value = (t.value.trim() + "\n" + x.pattern).trim(); change("sensitive_patterns", t.value.split("\n")); b.closest(".check").remove(); }, "btn small"), h("span", {}, h("span", { class: "mono" }, x.pattern), h("small", {}, x.why)))) : [h("p", { class: "soft" }, "No useful suggestions for these files.")]));
  }, "btn small", "Asking Groq…");
  return [head("Policy", "What counts as sensitive, where it may go, and what raises an alert."),
    h("div", { class: "stack" },
      h("section", { class: "card stack" }, h("h2", {}, "Sensitive files"), h("div", { class: "half" }, list("sensitive_dirs", "Sensitive folders", "One full path per line. Everything inside is sensitive.", true), list("sensitive_files", "Restricted files", "One full path per line.")),
        list("sensitive_patterns", "Name patterns", "One per line. * matches anything, so *payroll* covers payroll-march.xlsx."), h("div", {}, suggest, ideas)),
      h("section", { class: "card stack" }, h("h2", {}, "Who and where is allowed"), h("div", { class: "half" }, list("approved_destinations", "Approved destinations", "Sensitive files may be copied or moved here without an alert.", true), list("trusted_processes", "Trusted programs", "For example backup.exe. Applies only when the program was seen handling the file."),
        list("authorized_users", "Authorized users", "Applies only when the user was seen through a program, not assumed."), list("ignore_patterns", "Ignored files", "Matching files are not recorded at all."))),
      h("section", { class: "card" }, h("h2", { style: "margin-bottom:8px" }, "Alerts and detection"),
        check("alert_outbound_normal", "Alert on every file sent out", "Low severity when the file is not sensitive."), check("alert_sensitive_modify", "Alert when a sensitive file changes", "Its hash no longer matches the recorded one."),
        check("watch_access", "Watch which programs open sensitive files", "Checks every few seconds, so a very brief read can be missed."), check("auto_usb", "Monitor USB drives when plugged in", "Includes external hard disks and SD cards."),
        check("auto_network", "Monitor mapped network drives", "Turn off if a share is slow."), check("auto_cloud", "Monitor cloud-synced folders", "OneDrive, Google Drive, Dropbox, iCloud Drive, Box and MEGA."),
        h("div", { class: "row", style: "gap:28px;margin-top:14px;align-items:start" }, number("bulk_threshold", "Bulk activity limit", "Files moved, changed or deleted together"), number("bulk_window", "Within seconds", "Time window for the limit"), number("max_hash_mb", "Largest file to hash (MB)", "Bigger files are logged, not verified"))),
      bar)];
}

// ---------------------------------------------------------------- reports
async function reports() {
  const d = await api("reports");
  const period = h("select", { "aria-label": "Period" }, [["1", "Last hour"], ["24", "Last 24 hours"], ["168", "Last 7 days"], ["720", "Last 30 days"], ["", "Everything"]].map(([v, t]) => h("option", { value: v }, t)));
  period.value = "24";
  const ai = h("input", { type: "checkbox", disabled: !state.ai });
  return [head("Reports", "An audit report covers alerts, integrity failures, every file event and the state of the audit log."),
    h("div", { class: "stack" }, h("section", { class: "card" }, h("div", { class: "row", style: "gap:16px" }, period, h("label", { class: "row" }, ai, state.ai ? "Add a summary written by AI" : "AI summary (needs a Groq key in Settings)"),
      act("Create report", async () => { await api("reports", { hours: period.value ? +period.value : null, ai: ai.checked }); toast("Report ready"); redraw(); }, "btn primary", "Creating…"))),
      h("section", { class: "card" }, d.reports.length ? table(["Created", "Period covered", "Download"], d.reports.map(r => h("tr", {}, h("td", { class: "num", style: "white-space:nowrap" }, when(r.ts, true)), h("td", {}, r.title, r.ai ? h("span", { class: "tag", style: "margin-left:8px" }, "AI summary") : null),
        h("td", { class: "row" }, ["pdf", "html", "csv", "json"].map(f => act(f.toUpperCase(), () => download(`reports/${r.id}.${f}`, `${r.base}.${f}`), "btn small")))))) : empty("No reports yet", "Create one above. It is saved on this PC as PDF, HTML, CSV and JSON.")))];
}

// ---------------------------------------------------------------- assistant
let talk = [];
async function assistant() {
  if (!state.ai) return [head("Assistant", "Ask questions about your file activity in plain language."), h("section", { class: "card" }, keyForm(() => redraw()))];
  const log = h("div", { class: "chat" }), input = h("input", { type: "text", placeholder: "Ask about your file activity", "aria-label": "Question" });
  const draw = busy => log.replaceChildren(...(talk.length ? talk.map(m => m.role === "user" ? h("div", { class: "msg me" }, m.content) : h("div", { class: "msg" + (m.error ? " error" : "") }, md(m.content))) : [h("div", {}, h("p", { class: "soft", style: "margin-bottom:10px" }, "It sees the last 7 days of totals, the latest events and open alerts. It cannot read your files or change anything."),
    h("div", { class: "row" }, ["What should I look at first?", "Did any sensitive file leave this PC?", "Was any file tampered with?", "Summarize today for my manager"].map(q => h("button", { class: "btn", onclick: () => send(q) }, q))))]), busy ? h("div", { class: "msg soft" }, "Reading the logs…") : "");
  async function send(q) {
    q = q.trim(); if (!q || send.busy) return;
    send.busy = true; input.value = "";
    const history = talk.filter(m => !m.error).map(({ role, content }) => ({ role, content }));
    talk.push({ role: "user", content: q }); draw(true);
    try { talk.push({ role: "assistant", content: (await api("ai/chat", { question: q, history })).text }); } catch (e) { talk.push({ role: "assistant", content: e.message, error: true }); }
    send.busy = false; draw(); log.lastChild && log.scrollIntoView({ block: "end" });
  }
  draw();
  return [head("Assistant", "Answers come from your own logs through your Groq account. Check important ones against the events.", talk.length ? h("button", { class: "btn", onclick: () => { talk = []; redraw(); } }, "Clear chat") : null),
    h("section", { class: "card" }, log, h("form", { class: "ask", onsubmit: e => { e.preventDefault(); send(input.value); } }, input, h("button", { class: "btn primary" }, "Ask")))];
}
function keyForm(done) {
  const key = h("input", { type: "password", id: "groq", autocomplete: "off", spellcheck: "false", placeholder: "gsk_…", style: "flex:1;max-width:420px" }), msg = h("p", { class: "error", role: "alert" });
  return h("form", { class: "field", onsubmit: async e => {
    e.preventDefault(); const b = e.target.querySelector("button"); b.disabled = true; b.textContent = "Checking…"; msg.textContent = "";
    try { await api("ai/key", { key: key.value }); key.value = ""; await poll(); toast("Groq connected"); done(); } catch (x) { msg.textContent = x.message; }
    b.disabled = false; b.textContent = "Connect";
  } }, h("label", { for: "groq", style: "font-weight:600" }, "Groq API key"), h("div", { class: "row" }, key, h("button", { class: "btn primary" }, "Connect")), msg,
    h("small", {}, "Create a key at ", h("a", { href: "https://console.groq.com/keys", target: "_blank", rel: "noreferrer" }, "console.groq.com/keys"), ". It is checked with Groq, then kept in Windows Credential Manager or, if there is no credential store, only in memory. It is never written to a file."));
}

// ---------------------------------------------------------------- settings
async function settings() {
  const a = await api("ai");
  const model = h("select", { "aria-label": "Model", onchange: async e => { await api("ai/options", { model: e.target.value }); toast("Model changed"); } }, h("option", { value: a.model }, a.model));
  if (a.configured) api("ai/models").then(r => { model.replaceChildren(...r.models.map(m => h("option", { value: m }, m))); model.value = a.model; }).catch(e => toast("Could not list models", e.message));
  return [head("Settings"), h("div", { class: "stack" },
    h("section", { class: "card stack" }, h("h2", {}, "Groq assistant"),
      a.configured ? h("div", {}, h("p", {}, `Connected with the key ending ${a.hint || "hidden"}, kept in ${a.stored_in}.`), h("div", { class: "row", style: "margin-top:10px" }, h("span", {}, "Model"), model, act("Remove key", async () => { await api("ai/forget", {}); await poll(); redraw(); }))) : keyForm(() => redraw()),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: a.redact, onchange: e => api("ai/options", { redact: e.target.checked }) }), h("span", {}, "Hide user names before sending", h("small", {}, "File names, paths and times are sent to Groq when you ask for something. File contents never are.")))),
    h("section", { class: "card stack" }, h("h2", {}, "This browser"),
      h("div", { class: "row" }, h("span", {}, "Theme"), seg([["light", "Light"], ["dark", "Dark"], ["", "Match system"]], localStorage.theme || "", v => { localStorage.theme = v; theme(); redraw(); }, "Theme")),
      h("div", { class: "row" }, h("span", {}, "Desktop notifications for high and critical alerts"), !("Notification" in window) ? "Not supported" : Notification.permission === "granted" ? h("span", { class: "tag ok" }, "On") : Notification.permission === "denied" ? h("span", { class: "soft" }, "Blocked in this browser's site settings") : act("Turn on", async () => { await Notification.requestPermission(); redraw(); }))),
    h("section", { class: "card" }, h("h2", {}, "What this tool cannot see"), h("ul", { class: "soft", style: "padding-left:20px;margin-top:8px" }, ["Uploads made inside a web page. They show only as a sensitive file opened by the browser.", "Who ran a program that let go of the file before it could be checked. The user is then assumed to be the person logged in.", "Files outside the monitored locations.", "Anything that happens while the monitor is closed. Changes to monitored files are found at the next start, without a user or process."].map(t => h("li", {}, t))),
      h("p", { class: "small soft", style: "margin-top:12px" }, `Version ${state.version}`)))];
}

// ---------------------------------------------------------------- shell
const ICON = { overview: "M3 10l7-6 7 6v7h-5v-5H8v5H3z", activity: "M2 10h4l2-6 4 12 2-6h4", alerts: "M10 3l8 14H2zM10 8v4M10 14.5v.1", integrity: "M10 2l7 3v5c0 4-3 7-7 8-4-1-7-4-7-8V5zM7 10l2 2 4-4", locations: "M2 5h6l2 2h8v9H2z", policy: "M4 5h12M4 10h12M4 15h12M7 3v4M13 8v4M9 13v4", reports: "M5 2h7l4 4v12H5zM8 10h5M8 13h5", assistant: "M3 4h14v10H9l-4 3v-3H3z", settings: "M10 7a3 3 0 100 6 3 3 0 000-6zM10 2v3M10 15v3M2 10h3M15 10h3M4.5 4.5l2 2M13.5 13.5l2 2M15.5 4.5l-2 2M6.5 13.5l-2 2" };
const VIEWS = { overview, activity, alerts, integrity, locations, policy, reports, assistant, settings };
const go = v => location.hash === "#" + v ? render() : location.hash = v;
for (const v in VIEWS) $("#nav").append(h("a", { href: "#" + v, "data-v": v }, h("svg", { viewBox: "0 0 20 20", "aria-hidden": "true" }, h("path", { d: ICON[v], style: "fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round" })), v[0].toUpperCase() + v.slice(1), v === "alerts" ? h("span", { class: "count", hidden: true }) : null));
let turn = 0;
async function render(quiet) {
  const mine = ++turn, name = VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "overview", fresh = name !== view;
  view = name; hideTip();
  if (fresh) { drawer.close(); modal.close(); }
  document.querySelectorAll("#nav a").forEach(a => a.dataset.v === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  try {
    const parts = (await VIEWS[name]()).flat(9).filter(Boolean);
    if (mine !== turn) return;
    main.replaceChildren(...parts);
    if (fresh) { scrollTo(0, 0); shown = 100; }
  } catch (e) { if (mine === turn && !quiet) main.replaceChildren(head("This page did not load"), h("div", { class: "card" }, empty(e.message, "", act("Try again", async () => render())))); }
  redraw = () => render(true);
}
async function poll() {
  const text = $("#power-text"), sw = $("#power"), before = state;
  try { state = await api("status"); } catch (e) { text.textContent = "Not connected"; sw.setAttribute("aria-checked", "false"); return; }
  sw.setAttribute("aria-checked", String(state.running));
  text.textContent = state.scanning ? "Recording hashes" : state.running ? "Monitoring" : "Monitoring off";
  const n = $("#nav .count"); n.textContent = state.open_alerts; n.hidden = !state.open_alerts;
  document.title = (state.open_alerts ? `(${state.open_alerts}) ` : "") + "File Transfer Monitor";
  const a = state.latest_alert;
  if (lastAlert !== null && a && a.id > lastAlert) {
    toast(a.title, a.detail, () => openAlert(a.id));
    if ("Notification" in window && Notification.permission === "granted" && ["high", "critical"].includes(a.severity)) new Notification(a.title, { body: a.detail, tag: "alert" + a.id });
  }
  lastAlert = a ? a.id : 0;
  if (before.change !== undefined && (before.change !== state.change || before.scanning !== state.scanning || state.scanning)) {
    if (view === "activity") activity.load && activity.load().catch(() => {});
    else if (["overview", "alerts", "locations", "integrity"].includes(view) && !main.contains(document.activeElement?.closest("input,select,textarea"))) redraw && redraw();
  }
}
$("#power").addEventListener("click", async () => {
  if (state.running && !confirmOff.ok) return confirmOff();
  await api("monitoring", { on: !state.running }); confirmOff.ok = false; await poll(); redraw && redraw();
});
function confirmOff() {
  openDialog(modal, "Turn monitoring off?", h("p", {}, "Transfers will not be recorded until you turn it on again. Changes to monitored files are found at the next start, but without a user or process."),
    h("div", { class: "row", style: "justify-content:flex-end;margin-top:16px" }, h("button", { class: "btn", onclick: () => modal.close() }, "Keep monitoring"), h("button", { class: "btn primary", onclick: () => { confirmOff.ok = true; modal.close(); $("#power").click(); } }, "Turn off")));
}
function theme() { document.documentElement.dataset.theme = localStorage.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"); }
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", theme);
theme();
addEventListener("hashchange", () => {
  if (policy.dirty && view === "policy") {
    if (location.hash !== "#policy") { history.replaceState(null, "", "#policy"); toast("Save or discard your policy changes first"); }
    return;
  }
  render();
});
addEventListener("beforeunload", e => { if (policy.dirty) e.preventDefault(); });
poll().then(() => render());
setInterval(poll, 2000);
