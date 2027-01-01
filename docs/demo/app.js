"use strict";
/* Dashboard. File names come from other people, so everything is written with textContent, never as HTML. */
const TOKEN = document.querySelector("meta[name=monitor-token]").content;
const DEMO = window.FTMS_DEMO || null;   // set only by the public demo in docs/
const $ = s => document.querySelector(s);
const main = $("#main"), drawer = $("#drawer"), modal = $("#modal");
let state = {}, view = "", redraw = null, lastAlert = null, places = [];

// ---------------------------------------------------------------- helpers
const SVG = ["svg", "path", "g", "circle", "rect"];
function h(tag, props, ...kids) {
  const svg = SVG.includes(tag), el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "style") el.style.cssText = v;
    else if (k in el && !svg && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false && k !== "").map(k => k instanceof Node ? k : String(k)));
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
function toast(text, detail, go, label) {
  const t = h("div", { class: "toast" }, h("div", {}, h("b", {}, text), detail), go ? h("button", { class: "btn small", onclick: () => { t.remove(); go(); } }, label || "Show me") : null);
  $("#toasts").append(t);
  while ($("#toasts").children.length > 2) $("#toasts").firstChild.remove();
  setTimeout(() => t.remove(), 8000);
}
/** Button that disables itself while it works and reports failures. */
function act(label, fn, cls = "btn", busy) {
  const b = h("button", { class: cls, type: "button", onclick: async () => {
    b.disabled = true; if (busy) b.textContent = busy;
    try { await fn(b); } catch (e) { toast("That did not work", e.message); }
    b.disabled = false; if (busy) b.replaceChildren(...[label].flat());
  } }, label);
  return b;
}
/** For controls that need the program itself. The public demo shows them switched off. */
function real(el) {
  if (DEMO) for (const x of [el, ...el.querySelectorAll("button,input,textarea,select")]) if ("disabled" in x) { x.disabled = true; x.title = "Works in the installed program"; }
  return el;
}
const keep = { get: k => { try { return localStorage[k]; } catch { return undefined; } }, set: (k, v) => { try { localStorage[k] = v; } catch { /* private window */ } } };
const detailed = () => keep.get("detail") === "1";
const pad = n => String(n).padStart(2, "0");
const MON = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const date = ts => new Date(ts * 1000);
const clock = ts => `${pad(date(ts).getHours())}:${pad(date(ts).getMinutes())}`;
const isToday = ts => date(ts).toDateString() === new Date().toDateString();
const day = ts => isToday(ts) ? "Today" : `${date(ts).getDate()} ${MON[date(ts).getMonth()]}${date(ts).getFullYear() === new Date().getFullYear() ? "" : " " + date(ts).getFullYear()}`;
const when = ts => isToday(ts) ? `today at ${clock(ts)}` : `on ${day(ts)} at ${clock(ts)}`;
const When = ts => when(ts).replace(/^./, c => c.toUpperCase());
const exact = ts => `${date(ts).getDate()} ${MON[date(ts).getMonth()]} ${date(ts).getFullYear()}, ${clock(ts)}:${pad(date(ts).getSeconds())}`;
const num = n => (n || 0).toLocaleString("en-US");
const many = (n, one, more) => `${num(n)} ${n === 1 ? one : more || one + "s"}`;
function bytes(n) {
  if (n == null) return "Unknown";
  for (const u of ["B", "KB", "MB", "GB", "TB"]) { if (n < 1024 || u === "TB") return `${u === "B" ? n : n.toFixed(1)} ${u}`; n /= 1024; }
}
const list = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs.at(-1);

// ---------------------------------------------------------------- pictograms
const GLYPH = {
  map: "M4 19h6V8h8M15 4l4 4-4 4", check: "M12 3l9.5 17h-19zM12 10v4.5M12 17.4v.2", history: "M12 3.5a8.5 8.5 0 108.5 8.5M12 7v5l4 2M20.5 5v4h-4", files: "M12 3l8 3.2V12c0 4.6-3.2 7.8-8 9-4.8-1.2-8-4.4-8-9V6.2zM8.5 12l2.5 2.5 4.6-5",
  reports: "M6 3h8l4 4v14H6zM9 12h6M9 16h6", ask: "M4 4h16v12h-9l-5 4v-4H4z", setup: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5", help: "M8.5 9a3.5 3.5 0 116 2.5c-1.5 1.3-2.5 1.8-2.5 3.5M12 18.8v.2",
  watched: "M3 6h7l2 2.5h9V19H3z", downloads: "M12 3v11M7 10l5 5 5-5M4 20h16", usb: "M8 10h8v11H8zM9.5 10V4h5v6M11.3 6.5h.1M12.8 6.5h.1", network: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4", cloud: "M7 18.5a4.5 4.5 0 01-.4-9A6 6 0 0118 10.6a4 4 0 01-.6 7.9z",
  internet: "M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18", elsewhere: "M4 4h5M15 4h5v5M20 15v5h-5M9 20H4v-5M4 9V4M10 10a2 2 0 113 1.8c-.7.4-1 .7-1 1.4M12 16v.1",
  ok: "M4.5 12.5l5 5 10-11", stop: "M6 6l12 12M18 6L6 18", go: "M4 12h15M13 5.5l6.5 6.5-6.5 6.5", play: "M7 4.5v15l12-7.5z", pause: "M8 5v14M16 5v14", back: "M15 5l-7 7 7 7", next: "M9 5l7 7-7 7", lock: "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 017 0v3", more: "M5 12h.1M12 12h.1M19 12h.1", file: "M6 3h8l4 4v14H6z"
};
const icon = (name, cls = "") => h("svg", { class: "i " + cls, viewBox: "0 0 24 24", "aria-hidden": "true" }, h("path", { d: GLYPH[name] || GLYPH.file }));

// ---------------------------------------------------------------- plain words
const KIND = { watched: "Folder on this PC", downloads: "Downloads folder", usb: "USB drive", network: "Shared network folder", cloud: "Cloud folder" };
const OUT = ["usb", "network", "cloud"];
const LEVEL = { critical: "Urgent", high: "Important", medium: "Worth a look", low: "For your information" };
const FORM = { a: { usb: "a USB drive", network: "a shared network folder", cloud: "a cloud folder" }, many: { usb: "USB drives", network: "shared network folders", cloud: "cloud folders" } };
const TYPE = { COPY: "Copied", MOVE: "Moved", RENAME: "Renamed", UPLOAD: "Uploaded", DOWNLOAD: "Downloaded", CREATE: "Created", MODIFY: "Changed", DELETE: "Deleted", ACCESS: "Opened" };
const RESULT = { VERIFIED: ["Identical copy", "ok"], MISMATCH: ["Not the same as the original", "bad"], CHANGED: ["Contents changed", "bad"], MISSING: ["File missing", "bad"], BASELINE: ["Fingerprint saved", ""], UNVERIFIED: ["Not checked", ""] };
const tag = (text, cls = "") => h("span", { class: "tag " + cls }, text);
const result = r => RESULT[r] ? tag(...RESULT[r]) : null;

const clean = p => { const s = p.replace(/\\/g, "/").replace(/\/+$/, ""); return p.includes("\\") || p[1] === ":" ? s.toLowerCase() : s; };
function placeOf(path) {
  if (!path) return null;
  const p = clean(path);
  return places.filter(l => { const q = clean(l.path); return p === q || p.startsWith(q + "/"); }).sort((a, b) => b.path.length - a.path.length)[0] || null;
}
const base = p => p ? p.split(/[\\/]/).pop() : "";
/** "USB drive / dump": the monitored place and the folder inside it. */
function whereIs(path, isFile = true) {
  if (!path) return null;
  if (/^https?:/.test(path)) return path.split("/")[2];
  const l = placeOf(path), rel = (l ? path.slice(l.path.length) : path).split(/[\\/]/).filter(Boolean);
  if (isFile) rel.pop();
  return l ? [l.label, ...rel].join(" / ") : rel.slice(-2).join(" / ") || path;
}
const spot = id => id === "internet" ? { id, label: "Internet", role: "internet" } : id === "elsewhere" ? { id, label: "Not watched", role: "elsewhere" } : places.find(l => l.id === id) || { id, label: "Removed place", role: "elsewhere" };
/** One event, or a run of similar ones, as a sentence. */
function say(e, count = 1) {
  const b = t => h("strong", {}, t), what = count > 1 ? b(`${num(count)} files`) : b(e.name), was = count > 1 ? " were " : " was ";
  const from = whereIs(e.src), to = whereIs(e.dst);
  switch (e.type) {
    case "COPY": case "UPLOAD": case "MOVE": return [what, was, e.type === "MOVE" ? "moved" : "copied", from ? [" from ", b(from)] : "", " to ", b(to), count === 1 && base(e.src) && base(e.src) !== base(e.dst) ? [" under a new name. It used to be ", b(base(e.src))] : ""];
    case "RENAME": return [b(base(e.src)), " was renamed to ", b(base(e.dst))];
    case "DOWNLOAD": return [what, was, "downloaded to ", b(to)];
    case "CREATE": return [what, was, "added to ", b(to || from)];
    case "MODIFY": return [what, was, "changed in ", b(to || from)];
    case "DELETE": return [what, was, "removed from ", b(from || to)];
    default: return [what, was, "opened by ", b(e.process || "a program")];
  }
}
function verdict(e) {
  if (e.integrity === "MISMATCH") return tag("Not the same as the original", "bad");
  if (!e.authorized) return tag(e.type === "MODIFY" ? "Unexpected change" : "Against your rules", "bad");
  return e.sensitive ? tag("Sensitive, allowed", "ok") : null;
}
const bad = e => !e.authorized || e.integrity === "MISMATCH";

/** What an alert means and what to do about it. One entry for each rule in policy.py. */
const GUIDE = {
  sensitive_outbound: { title: a => `A sensitive file was copied to ${FORM.a[a.role] || "a place outside this PC"}`,
    why: a => ({ usb: "Anyone holding that USB drive can open the file, on any computer.", network: "Everyone who can open that shared folder can now read the file.", cloud: "A cloud folder sends its files to the internet, so there may already be a copy online." }[a.role] || "The file is now outside this PC.") + " You have not approved this place for sensitive files.",
    todo: a => [`Ask whoever was using this PC ${when(a.ts)} if they meant to do this.`, `If not, delete the copy${a.role === "usb" ? " from the drive" : a.role === "cloud" ? " here and in the cloud account" : ""} and change any passwords or numbers it contains.`, "If this place is safe, approve it below and you will not be asked again."], approve: true },
  sensitive_moved: { title: () => "A sensitive file was put in a place you have not approved", why: () => "It is still on this PC, but outside the folders you chose for sensitive files, so other people or programs may reach it.",
    todo: a => [`Ask whoever was using this PC ${when(a.ts)} if they meant to do this.`, "If not, move the file back.", "If this place is safe, approve it below."], approve: true },
  integrity_mismatch: { title: () => "A copy is not the same as the original", why: () => "The file has the same name but different contents. It was edited or damaged on the way, so the copy cannot be trusted.",
    todo: () => ["Do not use the copy yet.", "Open both files and look for the difference.", "If nobody edited it on purpose, delete the copy and make a new one from the original."] },
  sensitive_modified: { title: () => "A sensitive file was changed", why: () => "Its contents are no longer what the monitor first saw. That is normal if somebody was working on it, and serious if nobody was.",
    todo: () => ["Open the file and check that it looks right.", "If you know who changed it, press “This was expected”, then accept the new version on the File checks page.", "If nobody did, restore it from a backup."] },
  sensitive_deleted: { title: () => "A sensitive file is gone", why: () => "It was deleted, or moved to a place the monitor does not watch.",
    todo: () => ["Look in the Recycle Bin.", `Ask the people who use this PC.`, "If you cannot find it, restore it from a backup."] },
  sensitive_access: { title: a => a.title, why: a => a.severity === "high" ? "This program can send files over the internet. The monitor cannot see uploads made inside a web page, only that the file was open." : "This program is not on your list of trusted programs.",
    todo: () => ["Check whether you, or someone you know, opened the file.", "If you were sending it on purpose, press “This was expected”.", "If you do not know the program, close it and run a virus scan."] },
  sensitive_renamed: { title: () => "A sensitive file got a name your rules do not cover", why: () => "Renaming can be a way to hide a file. The monitor still treats it as sensitive.",
    todo: () => ["Check who renamed it and why.", "If it was on purpose, press “This was expected”.", "If not, change the name back."] },
  outbound: { title: a => `${a.count > 1 ? num(a.count) + " files were" : "A file was"} copied to ${FORM.a[a.role] || "a place outside this PC"}`, why: () => "These files are not marked as sensitive. This is only to let you know they left this PC.",
    todo: () => ["Look at the file names below.", "If any of them should be protected, add them on the Rules page.", "Otherwise you can close this."] },
  bulk_transfer: { title: a => `${num(a.count)} files were copied in one go`, why: a => `Many files going to one folder within a minute can mean somebody is taking a lot of data at once.${/unknown/.test(a.title) ? " This folder had never received files before." : ""} It can also be an ordinary backup.`,
    todo: a => [`Ask whoever was using this PC ${when(a.ts)} if they were making a backup or moving a project.`, "If not, find the drive or folder and take the files back.", "If you do this often, raise the limit on the Rules page."] },
  bulk_delete: { title: a => `${num(a.count)} files were deleted in one go`, why: () => "Many files disappearing within a minute is unusual. It can be a clean-up, a mistake or an attack.",
    todo: () => ["Look in the Recycle Bin.", "Ask the people who use this PC.", "If nobody did it, restore from a backup and run a virus scan."] },
  bulk_modify: { title: a => `${num(a.count)} files were changed in one go`, why: () => "Programs that lock your files for ransom do this. So do some ordinary tools, such as a batch photo editor.",
    todo: () => ["If you did not start this, disconnect the PC from the internet now.", "Try to open one of the files. If it does not open, turn the PC off and get help.", "Do not plug in your backup drive until the PC is clean."] }
};
const guide = a => GUIDE[a.rule] || { title: () => a.title, why: () => a.detail, todo: () => ["Look at the files below and decide whether you expected this."] };
/** Adds the kind of place the files went to, which the wording depends on. */
function withRole(a) {
  const channel = Object.entries({ usb: "USB drive", network: "network share", cloud: "cloud-synced folder" }).find(([, t]) => a.title.includes(t));
  return { ...a, role: a.events?.[0]?.zone_dst || (channel && channel[0]) };
}
const titleOf = a => { const x = withRole(a); return guide(x).title(x); };
const badge = s => h("span", { class: "lamp " + s, title: LEVEL[s] }, icon(s === "low" ? "file" : "check"));

// ---------------------------------------------------------------- shared pieces
const head = (glyph, title, text, ...right) => h("div", { class: "head" }, h("div", { class: "plate" }, h("span", { class: "pic" }, icon(glyph)), h("h1", {}, title)), text ? h("p", {}, text) : null, right.length ? h("div", { class: "row" }, right) : null);
const empty = (title, text, ...more) => h("div", { class: "empty" }, h("strong", {}, title), h("p", {}, text), more.length ? h("div", { class: "row" }, more) : null);
const seg = (options, value, pick, label) => h("div", { class: "seg", role: "group", "aria-label": label },
  options.map(([v, t]) => h("button", { type: "button", "aria-pressed": String(v === value), onclick: () => pick(v) }, t)));
const table = (cols, rows) => h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map(x => h("th", { scope: "col" }, x)))), h("tbody", {}, rows)));
const facts = rows => h("dl", { class: "facts" }, rows.filter(r => r && r[1] != null && r[1] !== "").map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
const demoNote = text => DEMO ? h("p", { class: "note" }, text) : null;
/** Small safe Markdown: headings, lists, bold, code. */
function md(text) {
  const box = h("div", { class: "md" }); let items = null;
  const inline = s => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map(p => /^\*\*.+\*\*$/.test(p) ? h("strong", {}, p.slice(2, -2)) : /^`.+`$/.test(p) ? h("code", {}, p.slice(1, -1)) : p);
  for (const raw of text.split("\n")) {
    const s = raw.trim(), li = s.match(/^([-*]|\d+[.)])\s+(.*)/);
    if (!s) continue;
    if (li) {
      const kind = /\d/.test(li[1]) ? "ol" : "ul";
      if (!items || items.localName !== kind) box.append(items = h(kind));
      items.append(h("li", {}, inline(li[2])));
    } else { items = null; box.append(/^#+\s/.test(s) ? h("h3", {}, inline(s.replace(/^#+\s*/, ""))) : h("p", {}, inline(s))); }
  }
  return box;
}
function openDialog(d, title, ...body) {
  d.replaceChildren(h("header", {}, h("h2", {}, title), h("button", { class: "btn small", onclick: () => d.close() }, "Close")), ...body.flat(9).filter(Boolean));
  if (!d.open) d.showModal();
  d.scrollTop = 0;
}
for (const d of [drawer, modal]) d.addEventListener("click", e => { if (e.target === d) d.close(); });

/** One line of the logbook. `last` is the final event of a run. */
function logLine(e, count = 1, open) {
  const look = e.alerts?.length > 0;
  return h("li", { class: "log" + (bad(e) || look ? " bad" : "") }, h("button", { onclick: open || (() => openEvent(e.id)) }, h("time", {}, clock(e.ts)), h("span", { class: "dot" }), h("span", { class: "said" }, say(e, count), "."), verdict(e) || (look ? tag("To check", "bad") : null)));
}
/** Neighbouring events of the same kind between the same folders become one group. */
function groups(events) {
  const out = [], folder = p => (p || "").replace(/[^\\/]*$/, "");
  for (const e of events) {
    const g = out.at(-1), a = g && g[0];
    if (a && !e.sensitive && ["type", "sensitive", "authorized", "integrity"].every(k => a[k] === e[k]) && folder(a.src) === folder(e.src) && folder(a.dst) === folder(e.dst) && Math.abs(a.ts - e.ts) < 600) g.push(e);
    else out.push([e]);
  }
  return out;
}
function logbook(events) {
  const out = []; let shownDay = "";
  for (const g of groups(events)) {
    if (day(g[0].ts) !== shownDay) out.push(h("li", { class: "day" }, shownDay = day(g[0].ts)));
    if (g.length < 3) out.push(...g.map(e => logLine(e)));
    else {
      const inner = h("ul", { class: "inner", hidden: true });
      const line = logLine(g[0], g.length, () => { if (!inner.childNodes.length) inner.append(...g.map(e => h("li", {}, h("button", { class: "link", onclick: () => openEvent(e.id) }, e.name)))); inner.hidden = !inner.hidden; line.querySelector("button").setAttribute("aria-expanded", String(!inner.hidden)); });
      line.querySelector("button").setAttribute("aria-expanded", "false");
      line.querySelector(".said").append(h("span", { class: "fold" }, "Show the files"));
      line.append(inner); out.push(line);
    }
  }
  return h("ul", { class: "book" }, out);
}

// ---------------------------------------------------------------- one file and its route
async function openEvent(id) {
  const [e, j] = await Promise.all([api("events/" + id), api(`events/${id}/journey`)]);
  const who = { process: "", session: ", because they were logged in. Nobody was seen doing it", unavailable: "" }[e.user_source] || "";
  const steps = j.events.filter(x => x.type !== "ACCESS");
  const first = steps[0], origin = first && first.src && !["CREATE", "MODIFY", "DELETE"].includes(first.type) ? first : null;
  const stop = (cls, glyph, ...kids) => h("li", { class: cls }, h("span", { class: "stop" }, icon(glyph)), h("div", {}, kids));
  openDialog(drawer, e.name,
    h("p", { class: "lead" }, `${When(e.ts)}, `, say(e), "."),
    h("div", { class: "row" }, verdict(e), ["COPY", "MOVE", "UPLOAD"].includes(e.type) && e.integrity === "VERIFIED" ? result("VERIFIED") : null, e.sensitive && !e.authorized ? tag("Sensitive file") : null),
    e.alerts.length ? h("p", {}, act([icon("check"), "What this means and what to do"], async () => { drawer.close(); openAlert(e.alerts[0].id); }, "btn primary")) : null,
    steps.length ? h("section", {}, h("h3", {}, steps.length > 1 ? "Everything recorded about this file and its copies" : "Its route"), h("ol", { class: "route" },
      origin ? stop("", placeOf(origin.src)?.role || "elsewhere", h("strong", {}, whereIs(origin.src)), h("span", { class: "soft" }, "Where it started")) : null,
      steps.map(x => stop((bad(x) ? "bad " : "") + (x.id === e.id ? "this" : ""), { DELETE: "stop", MODIFY: "file", RENAME: "file" }[x.type] || placeOf(x.dst || x.src)?.role || "elsewhere",
        x.id === e.id ? h("strong", {}, say(x), ".") : h("button", { class: "link plain", onclick: () => openEvent(x.id) }, say(x), "."), h("span", { class: "soft" }, `${day(x.ts)}, ${clock(x.ts)}`))))) : null,
    h("details", { open: detailed() }, h("summary", {}, "Technical details"),
      facts([["Event", `${TYPE[e.type]}, number ${e.id}`], ["Time", exact(e.ts)], ["From", e.src], ["To", e.dst], ["Size", bytes(e.size)], ["User", (e.user || "Not known") + who], ["Program", e.process ? `${e.process}, process id ${e.pid}` : "Not seen holding the file"],
        ["How we know", e.basis[0].toUpperCase() + e.basis.slice(1)], ["Rule", (e.authorized ? "Allowed: " : "Not allowed: ") + e.auth_reason], ["Sensitive because", e.sens_reason], ["SHA-256 before", e.pre_sha256 && h("code", {}, e.pre_sha256)], ["SHA-256 after", e.post_sha256 && h("code", {}, e.post_sha256)], ["MD5 before", e.pre_md5 && h("code", {}, e.pre_md5)], ["MD5 after", e.post_md5 && h("code", {}, e.post_md5)]]),
      h("p", { class: "soft" }, "SHA-256 and MD5 are fingerprints of the contents. If even one letter changes, the fingerprint is different.")));
}

// ---------------------------------------------------------------- map
let hours = 24, seenStory = null, player = null;
const PERIODS = [[1, "last hour"], [24, "last 24 hours"], [168, "last 7 days"], [720, "last 30 days"]];
const routeText = f => `${spot(f.from).label} to ${spot(f.to).label}`;
function openRoute(f) {
  const a = spot(f.from), b = spot(f.to);
  filters = { from: a.path || "", to: b.path || "", type: a.id === "internet" ? "DOWNLOAD" : "" };
  go("history");
}
function drawMap(m) {
  const columns = [[], [], []], used = new Set(m.flows.flatMap(f => [f.from, f.to]));
  for (const id of ["internet", "elsewhere"]) if (used.has(id)) columns[0].push(spot(id));
  for (const p of places) columns[OUT.includes(p.role) ? 2 : 1].push(p);
  const flows = m.flows.slice(0, 14), nodes = new Map(), ports = {};
  for (const f of flows) for (const id of [f.from, f.to]) ports[id] = (ports[id] || 0) + 1;
  const station = p => {
    const k = m.marks[p.id] || {}, alerts = k.alerts || [];
    const notes = [k.changed && `${num(k.changed)} changed`, k.deleted && `${num(k.deleted)} removed`, k.added && `${num(k.added)} added`].filter(Boolean);
    const el = h("button", { class: "station" + (alerts.length ? " bad" : ""), style: `min-height:${Math.max(66, (ports[p.id] || 0) * 32 + 8)}px`, title: p.path, onclick: () => { if (p.path) { filters = { place: p.path }; go("history"); } else openRoute(flows.find(f => f.from === p.id || f.to === p.id)); } },
      h("span", { class: "pic" }, icon(p.role)), h("span", {}, h("strong", {}, p.label), h("span", { class: "soft" }, p.id === "internet" ? "Downloads come from here" : p.id === "elsewhere" ? "A folder you do not watch" : p.state === "offline" ? "Not connected" : p.state === "scanning" ? "Reading the files…" : many(p.indexed, "file")),
        notes.length ? h("span", { class: "marks" + (alerts.length ? " bad" : "") }, notes.join(", ")) : null));
    nodes.set(p.id, el); return el;
  };
  const col = (i, title, cls) => h("div", { class: "column " + cls }, h("h3", {}, title), columns[i].length ? columns[i].map(station) : h("p", { class: "soft none" }, i === 2 ? "USB drives, shared folders and cloud folders appear here when they are connected." : i === 1 ? "No folders yet." : "Nothing came in."));
  const svg = h("svg", { class: "lines", "aria-hidden": "true" }), chips = h("div", { class: "chips" });
  const box = h("div", { class: "map" }, svg, col(0, "Comes in", "in"), col(1, "On this PC", "pc"), col(2, "Leaves this PC", "out"), chips);
  const strips = h("ul", { class: "strips" }, flows.map(f => h("li", { class: f.alerts.length ? "bad" : "", "data-k": f.from + ">" + f.to }, h("button", { onclick: () => openRoute(f) }, h("strong", {}, spot(f.from).label), h("span", { class: "rail" }, h("b", {}, num(f.count))), h("strong", {}, spot(f.to).label)))));
  const paths = new Map(), colOf = id => columns.findIndex(c => c.some(p => p.id === id));
  function layout() {
    const o = box.getBoundingClientRect(); if (!o.width || getComputedStyle(svg).display === "none") return;
    svg.setAttribute("viewBox", `0 0 ${o.width} ${o.height}`);
    const rect = id => { const r = nodes.get(id).getBoundingClientRect(); return { l: r.left - o.left, r: r.right - o.left, t: r.top - o.top, h: r.height, m: r.top - o.top + r.height / 2 }; };
    const R = new Map([...nodes.keys()].map(id => [id, rect(id)]));
    // Each end of a line gets its own port on the side of the station that faces the other end.
    const side = {}, lines = flows.map(f => {
      const ca = colOf(f.from), cb = colOf(f.to), same = ca === cb, L = { f, ca, cb, same, sa: same || cb < ca ? "l" : "r", sb: same ? "l" : cb < ca ? "r" : "l" };
      (side[f.from + L.sa] ||= []).push([L, "y1", R.get(f.to).m]); (side[f.to + L.sb] ||= []).push([L, "y2", R.get(f.from).m]);
      return L;
    });
    for (const [k, list] of Object.entries(side)) {
      const r = R.get([...nodes.keys()].find(id => k === id + "l" || k === id + "r")); list.sort((a, b) => a[2] - b[2]);
      list.forEach(([L, key], i) => { L[key] = r.m + (i - (list.length - 1) / 2) * 32; });
    }
    const gaps = {};
    for (const L of lines) {
      L.x1 = R.get(L.f.from)[L.sa === "l" ? "l" : "r"]; L.x2 = R.get(L.f.to)[L.sb === "l" ? "l" : "r"];
      if (Math.abs(L.y1 - L.y2) < 3) L.y2 = L.y1;
      (gaps[L.same ? "s" + L.ca : [L.ca, L.cb].sort().join("")] ||= []).push(L);
    }
    svg.replaceChildren(); chips.replaceChildren(); paths.clear();
    for (const [g, list] of Object.entries(gaps)) {
      const turn = list.filter(L => L.y1 !== L.y2).sort((a, b) => a.y1 - b.y1), n = turn.length, within = (y, L) => y > Math.min(L.y1, L.y2) - 4 && y < Math.max(L.y1, L.y2) + 4;
      // A line that starts level with the end of another would run into it, so move the start a little.
      for (const L of turn) for (const M of turn) { const gap = M.y1 - L.y2; if (L !== M && Math.abs(gap) < 14) M.y1 += (gap < 0 ? -1 : 1) * (14 - Math.abs(gap)); }
      // Lanes run from the source outwards. Swap neighbours until no swap removes a crossing.
      const cost = order => order.reduce((c, L, a) => c + order.reduce((k, M, b) => k + (a < b && within(M.y1, L) ? 1 : 0) + (a > b && within(M.y2, L) ? 1 : 0), 0), 0);
      for (let better = true, best = cost(turn); better;) {
        better = false;
        for (let a = 0; a < n; a++) for (let b = a + 1; b < n; b++) { [turn[a], turn[b]] = [turn[b], turn[a]]; const c = cost(turn); if (c < best) { best = c; better = true; } else [turn[a], turn[b]] = [turn[b], turn[a]]; }
      }
      turn.forEach((L, k) => {
        if (L.same) { L.x = L.x1 - 30 - k * Math.min(36, 60 / Math.max(1, n - 1)); return; }
        const dir = L.x1 < L.x2 ? 1 : -1, clear = columns[1].some(p => p.id === L.f.from) ? 48 : 24, room = Math.abs(L.x2 - L.x1) - clear - 80;
        L.x = L.x1 + dir * (clear + k * Math.min(20, room / Math.max(1, n - 1)));
      });
      for (const L of list) {
        const dirA = L.sa === "l" ? -1 : 1, dirB = L.sb === "l" ? 1 : -1, tip = L.x2 - dirB * 9, dy = Math.sign(L.y2 - L.y1);
        const r = Math.min(14, Math.abs(L.y2 - L.y1) / 2, Math.abs(L.x - L.x1));
        const d = !dy ? `M${L.x1} ${L.y1}H${tip}` : `M${L.x1} ${L.y1}H${L.x - dirA * r}Q${L.x} ${L.y1} ${L.x} ${L.y1 + dy * r}V${L.y2 - dy * r}Q${L.x} ${L.y2} ${L.x + dirB * r} ${L.y2}H${tip}`;
        const cls = L.f.alerts.length ? "bad" : "", path = h("path", { class: "line " + cls, d });
        const g2 = h("g", {}, h("path", { class: "halo", d }), path, h("path", { class: "tip " + cls, d: `M${L.x2 - dirB * 2} ${L.y2}l${-dirB * 13} -8v16z` }));
        L.f.alerts.length ? svg.append(g2) : svg.prepend(g2);
        const chip = h("button", { class: "chip " + cls, style: L.same && dy ? `left:${L.x}px;top:${(L.y1 + L.y2) / 2}px` : `left:${L.x2 - dirB * 42}px;top:${L.y2}px`, "aria-label": `${many(L.f.count, "file")}, ${routeText(L.f)}${L.f.alerts.length ? ", to check" : ""}`, title: `${many(L.f.count, "file")}: ${routeText(L.f)}`, onclick: () => openRoute(L.f) }, num(L.f.count));
        chips.append(chip); paths.set(L.f.from + ">" + L.f.to, { path, g: g2, chip, count: L.f.count });
      }
    }
  }
  new ResizeObserver(() => layout()).observe(box);
  return { box, strips, paths, nodes, flows, more: m.flows.length - flows.length };
}
/** Runs a file along its line. Resolves when it arrives. */
function travel(map, s) {
  const line = map.paths.get(s.from + ">" + s.to), isBad = s.alerts.length || bad(s), node = map.nodes.get(s.to ?? s.from);
  const pulse = () => { if (node) { node.classList.remove("hit", "hitbad"); void node.offsetWidth; node.classList.add(isBad ? "hitbad" : "hit"); } };
  if (!line || matchMedia("(prefers-reduced-motion: reduce)").matches) { pulse(); return Promise.resolve(); }
  const len = line.path.getTotalLength(), token = h("div", { class: "token" + (isBad ? " bad" : "") }, icon("file"), s.count > 1 ? num(s.count) : null);
  map.box.append(token);
  return new Promise(done => {
    const t0 = performance.now(), time = 1100;
    (function frame(t) {
      const k = Math.min(1, Math.max(0, t - t0) / time), at = line.path.getPointAtLength(len * (k < .5 ? 2 * k * k : 1 - (2 - 2 * k) ** 2 / 2));
      token.style.left = at.x + "px"; token.style.top = at.y + "px";
      if (k < 1 && token.isConnected) return requestAnimationFrame(frame);
      token.remove(); pulse(); done();
    })(t0);
  });
}
/** Replays the recorded events on the map, one step at a time. */
function replay(map, story, bar, done) {
  const counts = new Map(); let i = -1, playing = true, run = 0, timer;
  const text = h("p", { "aria-live": "polite" }), where = h("span", { class: "soft num" }), prog = h("i"), toggle = h("button", { class: "btn small", onclick: () => { playing = !playing; label(); clearTimeout(timer); if (playing) step(i + 1 >= story.length ? 0 : i + 1); } });
  const label = () => toggle.replaceChildren(icon(playing ? "pause" : "play"), playing ? "Pause" : "Play");
  const manual = n => { playing = false; label(); step(n); };
  function show(upTo) {
    counts.clear();
    for (const s of story.slice(0, upTo)) { const k = s.from + ">" + s.to; counts.set(k, (counts.get(k) || 0) + s.count); }
    for (const [k, l] of map.paths) { const n = counts.get(k) || 0; l.g.classList.toggle("dim", !n); l.chip.classList.toggle("dim", !n); l.chip.textContent = num(n || 0); }
  }
  async function step(n) {
    if (n < 0 || n >= story.length) return;
    const mine = ++run; clearTimeout(timer); map.box.querySelectorAll(".token").forEach(t => t.remove());
    i = n; const s = story[i];
    show(i); map.paths.get(s.from + ">" + s.to)?.g.classList.remove("dim");
    map.strips.childNodes.forEach(l => l.classList.toggle("now", l.dataset.k === s.from + ">" + s.to));
    text.replaceChildren(h("time", {}, clock(s.ts)), " ", ...h("span", {}, say(s, s.count), ". ").childNodes, verdict(s) || (s.alerts.length ? tag("To check", "bad") : ""));
    where.textContent = `Step ${i + 1} of ${story.length}`; prog.style.width = (i + 1) / story.length * 100 + "%";
    await travel(map, s);
    if (mine !== run || !map.box.isConnected) return;
    show(i + 1);
    if (playing) timer = setTimeout(() => { if (i + 1 < story.length) step(i + 1); else { playing = false; label(); } }, 1900);
  }
  function stop() { run++; map.strips.childNodes.forEach(l => l.classList.remove("now")); clearTimeout(timer); player = null; map.box.querySelectorAll(".token").forEach(t => t.remove()); for (const l of map.paths.values()) { l.g.classList.remove("dim"); l.chip.classList.remove("dim"); l.chip.textContent = num(l.count); } bar.replaceChildren(); bar.hidden = true; done(); }
  bar.hidden = false; label();
  bar.replaceChildren(h("div", { class: "track" }, prog), text, h("div", { class: "row" }, h("button", { class: "btn small", "aria-label": "Previous step", onclick: () => manual(i - 1) }, icon("back")), toggle, h("button", { class: "btn small", "aria-label": "Next step", onclick: () => manual(i + 1) }, icon("next")), where, h("button", { class: "btn small end", onclick: stop }, "End replay")));
  player = { stop }; step(0);
}
async function mapPage() {
  const m = await api("map?hours=" + hours);
  places = m.places;
  if (!places.length || (places.every(p => p.auto) && !m.total)) return firstSteps(m);
  const n = state.open_alerts, map = drawMap(m), bar = h("div", { class: "replay", hidden: true });
  const out = ["usb", "network", "cloud"].filter(k => m.left[k]), left = Object.values(m.left).reduce((a, b) => a + b, 0);
  const period = h("select", { "aria-label": "Period", onchange: e => { hours = +e.target.value; redraw(); } }, PERIODS.map(([v, t]) => h("option", { value: v, selected: v === hours }, t)));
  const play = h("button", { class: "btn", "data-tour": "replay", onclick: () => { if (player) return; play.hidden = true; replay(map, m.story, bar, () => { play.hidden = false; }); bar.scrollIntoView({ block: map.paths.size ? "end" : "center", behavior: "smooth" }); } }, icon("play"), "Replay what happened");
  const newest = m.story.at(-1);
  if (newest && seenStory != null && newest.last_id > seenStory) setTimeout(() => map.box.isConnected && travel(map, newest), 350);
  seenStory = newest ? newest.last_id : 0;
  const off = !state.running;
  return [
    h("section", { class: "board " + (off ? "off" : n ? "bad" : "ok"), "data-tour": "board" }, h("span", { class: "big" }, off ? icon("pause") : n ? num(n) : icon("ok")),
      h("div", {}, h("h1", {}, off ? "Monitoring is off" : n ? `${n === 1 ? "thing" : "things"} to check` : "Nothing to check"),
        h("p", {}, off ? "File transfers are not being recorded." : n ? "Files went somewhere, or changed, in a way your rules do not allow." : `Watching ${many(places.length, "place")}. You will be told here when something needs a look.`)),
      off ? act("Turn it on", async () => { await api("monitoring", { on: true }); await poll(); redraw(); }, "btn yellow") : n ? h("a", { class: "btn yellow", href: "#check" }, n === 1 ? "Check it" : "Check them one by one", icon("go")) : null),
    tourOffer(),
    h("section", { class: "mapbox", "data-tour": "map" }, h("div", { class: "between" }, h("p", { class: "sum" }, "In the ", period, m.total ? [" the monitor saw ", h("strong", {}, many(m.total, "file event")), ". ", left ? [h("strong", {}, many(left, "file")), " left this PC: ", list(out.map(k => `${num(m.left[k])} to ${FORM.many[k]}`)), "."] : "No file left this PC."] : " nothing happened to your files."), m.story.length ? play : null),
      map.box, map.strips, bar,
      h("div", { class: "legend" }, h("span", {}, h("i", { class: "ln" }), "Files went this way"), h("span", {}, h("i", { class: "ln bad" }), "Something here to check"), h("span", {}, h("b", { class: "chip still" }, "3"), "How many files. Click it to see them"), map.more > 0 ? h("a", { href: "#history" }, `${many(map.more, "quieter route")} in History`) : null)),
    m.story.length ? h("section", {}, h("div", { class: "between" }, h("h2", {}, "What happened last"), h("a", { href: "#history" }, "See everything")), h("ul", { class: "book" }, m.story.slice(-6).reverse().map(s => logLine(s, s.count, s.count > 1 ? () => openRoute(s) : null)))) : null,
    m.practice ? practiceEnd() : null
  ];
}

// ---------------------------------------------------------------- first steps, practice run and tour
function firstSteps(m) {
  const own = places.some(p => !p.auto);
  const step = (n, title, text, ...more) => h("li", {}, h("span", { class: "n" }, n), h("div", {}, h("h2", {}, title), h("p", {}, text), h("div", { class: "row" }, more)));
  return [h("section", { class: "board ok" }, h("span", { class: "big" }, icon("go")), h("div", {}, h("h1", {}, "Let’s set it up"), h("p", {}, "Three steps, about two minutes. Your files stay where they are."))),
    h("ol", { class: "steps" },
      step(1, "See it work first", "The program makes a small made-up file, copies it to a pretend USB drive and shows you the alert. Your own files are not touched.", practiceButton("btn primary")),
      step(2, "Choose a folder to watch", "Pick the folder with your important files, such as Documents.", act("Choose a folder", async () => addPlace(), own ? "btn" : "btn primary")),
      step(3, "Say which files are sensitive", "Files with words like “payroll” or “password” in the name are already covered. You can add your own words and folders.", h("a", { class: "btn", href: "#rules" }, "Open the rules"))),
    places.length ? h("p", { class: "soft" }, `Found by itself: ${list(places.map(p => p.label))}. These are watched already.`) : null];
}
const practiceButton = (cls = "btn") => real(act("Start a practice run", async () => {
  const r = await api("practice", { on: true });
  lastAlert = Math.max(lastAlert || 0, r.alert || 0); await poll(); hours = 24;
  toast("It worked", "The monitor noticed the practice copy by itself.");
  if (r.alert) { current = r.alert; go("check"); } else { go("map"); openEvent(r.event); }
}, cls, "Copying a practice file… about 15 seconds"));
const practiceEnd = () => h("section", { class: "strip" }, h("p", {}, h("strong", {}, "Practice folders are still on the map."), " When you have looked around, remove them. The practice events stay in the history."), act("Remove practice folders", async () => { await api("practice", { on: false }); toast("Practice folders removed"); await poll(); redraw(); }, "btn", "Removing…"));

const TOUR = [
  ["[data-tour=board]", "Start here", "This sign tells you if anything needs you. Red means there are things to check. Green means all is well."],
  ["[data-tour=map]", "The map of your files", "Your watched folders are in the middle. Lines show where files went. A line to the right means a file left this PC. Red lines are the ones to check."],
  ["[data-tour=replay]", "Watch it again", "Press this to see each file move across the map, step by step."],
  ["#nav [data-v=check]", "Check one thing at a time", "Every alert explains what happened, why it matters and what to do. You then say whether you expected it."],
  ["[data-tour=detail]", "Simple or detailed", "Simple hides the technical parts. Choose Detailed to see fingerprints, users and programs."],
  ["[data-v=help]", "Stuck?", "Help explains every word used here, and you can take this tour again."]
];
function tourOffer() {
  if (keep.get("tour")) return null;
  const el = h("section", { class: "strip" }, h("p", {}, h("strong", {}, "New here?"), " Six short steps show you how to read this page."), h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => tour() }, "Show me around"), h("button", { class: "btn", onclick: () => { keep.set("tour", "1"); el.remove(); } }, "No thanks")));
  return el;
}
async function tour() {
  keep.set("tour", "1");
  if (view !== "map" || document.querySelector(".strip")) { go("map"); await render(); }
  player?.stop();
  const steps = TOUR.filter(([s]) => { const e = document.querySelector(s); return e && e.getClientRects().length; }), hole = h("div", { class: "hole" }), pop = h("div", { class: "pop", role: "dialog", "aria-label": "Tour" }), veil = h("div", { class: "veil" }, hole, pop);
  if (!steps.length) return toast("Set up a folder first", "The tour starts once there is something on the map.");
  let i = 0; const end = () => { veil.remove(); removeEventListener("keydown", keys); removeEventListener("resize", place); removeEventListener("scroll", place); };
  const keys = e => { if (e.key === "Escape") end(); if (e.key === "ArrowRight") move(1); if (e.key === "ArrowLeft") move(-1); };
  const move = d => { if (i + d < 0) return; if (i + d >= steps.length) return end(); i += d; show(); };
  function place() {
    const el = document.querySelector(steps[i][0]); if (!el) return;
    const r = el.getBoundingClientRect(), p = 6; hole.style.cssText = `left:${r.left - p}px;top:${r.top - p}px;width:${r.width + 2 * p}px;height:${r.height + 2 * p}px`;
    const w = pop.offsetWidth, ht = pop.offsetHeight, below = r.bottom + 18 + ht < innerHeight, above = r.top - 18 - ht > 0;
    pop.style.left = Math.max(12, Math.min(r.left, innerWidth - w - 12)) + "px"; pop.style.top = (below ? r.bottom + 18 : above ? r.top - 18 - ht : innerHeight - ht - 16) + "px";
  }
  function show() {
    const [sel, title, text] = steps[i];
    document.querySelector(sel).scrollIntoView({ block: "nearest" });
    pop.replaceChildren(h("h2", {}, title), h("p", {}, text), h("div", { class: "between" }, h("span", { class: "soft num" }, `${i + 1} of ${steps.length}`), h("div", { class: "row" }, h("button", { class: "btn small", onclick: end }, "Stop"), i ? h("button", { class: "btn small", onclick: () => move(-1) }, "Back") : null, h("button", { class: "btn small primary", onclick: () => move(1) }, i + 1 < steps.length ? "Next" : "Done"))));
    place(); pop.querySelector(".primary").focus({ preventScroll: true });
  }
  document.body.append(veil); addEventListener("keydown", keys); addEventListener("resize", place); addEventListener("scroll", place, { passive: true }); show();
}

// ---------------------------------------------------------------- to check
let current = null, checkTab = "open";
const ORDER = ["critical", "high", "medium", "low"];
function openAlert(id) { current = id; checkTab = "open"; go("check"); }
async function setAlert(a, status, note) {
  await api("alerts/" + a.id, { status, note }); await poll();
}
async function check() {
  const all = (await api("alerts")).alerts.sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || b.ts - a.ts);
  const open = all.filter(a => a.status === "open"), done = all.filter(a => a.status !== "open");
  if (current && done.some(a => a.id === current)) checkTab = "done";
  const rows = checkTab === "open" ? open : done;
  const tabs = seg([["open", `To check (${open.length})`], ["done", `Finished (${done.length})`]], checkTab, v => { checkTab = v; current = null; redraw(); }, "Which alerts");
  const top = head("check", "To check", "Each one says what happened, why it matters and what you can do.", tabs);
  if (!rows.length) return [top, checkTab === "open" ? empty("Nothing to check", done.length ? "You have been through everything. Well done." : "When something needs a look, it appears here within a few seconds.", h("a", { class: "btn", href: "#map" }, "Back to the map")) : empty("Nothing finished yet", "Things you have checked are kept here.")];
  if (!rows.some(a => a.id === current)) current = rows[0].id;
  const i = rows.findIndex(a => a.id === current), a = withRole(await api("alerts/" + current)), g = guide(a), e = a.events[0];
  const note = h("input", { type: "text", id: "note", placeholder: "For example: monthly backup, done by me" }); note.value = a.note || "";
  const move = async (status, text) => {
    await setAlert(a, status, note.value);
    current = (rows[i + 1] || rows[i - 1])?.id ?? null; redraw();
    toast(text, "It is in the Finished list.", async () => { await setAlert(a, "open", note.value); openAlert(a.id); }, "Undo");
  };
  const target = g.approve && e?.dst && (placeOf(e.dst)?.path || e.dst.replace(/[\\/][^\\/]*$/, ""));
  const ai = h("div");
  const pick = id => { current = id; redraw(); scrollTo(0, 0); };
  return [top, h("div", { class: "review" },
    h("ol", { class: "queue", "aria-label": "All of them" }, rows.map((x, k) => h("li", {}, h("button", { "aria-current": k === i ? "true" : null, onclick: () => pick(x.id) }, badge(x.severity), h("span", {}, h("strong", {}, titleOf(x)), h("span", { class: "soft" }, `${LEVEL[x.severity]}, ${isToday(x.ts) ? "" : day(x.ts) + " "}${clock(x.ts)}`)))))),
    h("article", { class: "case " + a.severity },
      h("header", {}, badge(a.severity), h("div", {}, h("span", { class: "soft" }, `${LEVEL[a.severity]}. ${i + 1} of ${rows.length}`), h("h2", {}, g.title(a)))),
      e ? h("div", { class: "trip" }, h("span", {}, icon(placeOf(e.src)?.role || (e.src ? "elsewhere" : "file")), h("strong", {}, whereIs(e.src) || whereIs(e.dst)), h("small", {}, a.count > 1 ? many(a.count, "file") : base(e.src) || e.name)),
        ["MODIFY", "DELETE", "ACCESS"].includes(e.type) ? h("b", { class: "word" }, { MODIFY: "changed", DELETE: "gone", ACCESS: "opened" }[e.type]) : [h("i", { class: "ln bad" }), h("span", {}, icon(placeOf(e.dst)?.role || "elsewhere"), h("strong", {}, whereIs(e.dst)), h("small", {}, a.count > 1 ? "" : base(e.dst)))]) : null,
      h("section", {}, h("h3", {}, "What happened"), h("p", {}, e ? [`${When(a.ts)}, `, say(e, a.count), ". "] : a.detail, e && ["COPY", "MOVE", "UPLOAD"].includes(e.type) ? "The monitor only records. It did not stop the copy." : "")),
      h("section", {}, h("h3", {}, "Why it matters"), h("p", {}, g.why(a))),
      h("section", {}, h("h3", {}, "What to do"), h("ol", { class: "todo" }, g.todo(a).map(t => h("li", {}, t)))),
      h("section", { class: "answer" }, h("label", { for: "note" }, "Add a note (optional)"), note, h("div", { class: "row" }, a.status === "open"
        ? [act([icon("ok"), "This was expected"], () => move("false_positive", "Marked as expected"), "btn"), act("I have dealt with it", () => move("resolved", "Marked as dealt with"), "btn primary"), target ? real(act("Approve this place", async () => approve(a, target, note.value), "btn")) : null, rows.length > 1 ? h("button", { class: "btn quiet", onclick: () => pick(rows[(i + 1) % rows.length].id) }, "Skip for now") : null]
        : [tag(a.status === "resolved" ? "Dealt with" : "Expected", "ok"), act("Open it again", async () => { await setAlert(a, "open", note.value); openAlert(a.id); redraw(); })])),
      h("section", {}, h("div", { class: "between" }, h("h3", {}, "Want more help?"), state.ai ? act("Ask AI to explain", async () => { ai.replaceChildren(md((await api("ai/alert/" + a.id, {})).text), h("p", { class: "soft" }, "Written by AI from the events below. Check it before you act.")); }, "btn small", "Asking AI…") : h("a", { href: "#settings" }, "Connect the AI assistant")), ai),
      h("details", { open: detailed() }, h("summary", {}, `The ${many(a.events.length, "event")} behind this${a.count > a.events.length ? ` (of ${num(a.count)})` : ""}`), logbook(a.events), h("p", { class: "soft" }, `Recorded as alert ${a.id}: ${a.title}. ${a.detail}`))))];
}
function approve(a, path, note) {
  openDialog(modal, "Approve this place?", h("p", {}, "From now on, sensitive files may be copied to ", h("strong", {}, path), " without an alert. You can undo this on the Rules page."),
    h("div", { class: "row end" }, h("button", { class: "btn", onclick: () => modal.close() }, "Cancel"), act("Approve", async () => {
      const p = (await api("policy")).settings;
      if (!p.approved_destinations.includes(path)) await api("policy", { approved_destinations: [...p.approved_destinations, path] });
      await setAlert(a, "false_positive", note || "Place approved"); modal.close(); current = null; toast("Place approved", path); redraw();
    }, "btn primary")));
}

// ---------------------------------------------------------------- history
const FIRST = () => detailed() ? 200 : 500;   // the simple view folds long runs into one line
let filters = {}, shown = FIRST();
async function history_() {
  const query = extra => new URLSearchParams(Object.entries({ ...filters, ...extra }).filter(([, v]) => v)).toString();
  const body = h("div");
  async function load() {
    const d = await api("events?" + query({ limit: shown }));
    body.replaceChildren(d.events.length ? (detailed() ? table(["Time", "Event", "File", "From", "To", "By", "Contents", "Rules"], d.events.map(e => h("tr", { onclick: () => openEvent(e.id) },
      h("td", { class: "num" }, isToday(e.ts) ? "" : day(e.ts) + " ", clock(e.ts) + ":" + pad(date(e.ts).getSeconds())), h("td", {}, TYPE[e.type]), h("td", {}, h("button", { class: "link", onclick: x => { x.stopPropagation(); openEvent(e.id); } }, e.name)), h("td", {}, whereIs(e.src)), h("td", {}, whereIs(e.dst)),
      h("td", {}, e.process ? `${e.user || "Unknown"}, ${e.process}` : e.user ? `${e.user} (assumed)` : "Unknown"), h("td", {}, e.type === "MODIFY" && !e.sensitive ? "Changed" : result(e.integrity)), h("td", {}, e.authorized ? "Allowed" : tag("Not allowed", "bad"))))) : logbook(d.events))
      : empty("Nothing found", Object.values(filters).some(Boolean) ? "Try another word, or choose Everything." : "Copy or edit a file in a watched folder and it appears here."),
      d.total > d.events.length ? h("div", { class: "row pad" }, act("Show more", async () => { shown = Math.min(shown + 200, 500); await load(); }), h("span", { class: "soft" }, `Showing ${num(d.events.length)} of ${num(d.total)}.${shown >= 500 ? " Save the list to see the rest." : ""}`)) : "");
  }
  history_.load = load;
  let timer; const q = h("input", { type: "search", placeholder: "Find a file, folder, person or program", "aria-label": "Search", oninput: e => { filters.q = e.target.value; clearTimeout(timer); timer = setTimeout(load, 250); } });
  q.value = filters.q || "";
  const set = f => { filters = { q: filters.q, ...f }; redraw(); }, on = f => ["flag", "direction", "type"].every(k => (filters[k] || "") === (f[k] || "")) && !filters.place && !filters.from && !filters.to;
  const picks = [["Everything", {}], ["Against your rules", { flag: "unauthorized" }], ["Sensitive files", { flag: "sensitive" }], ["Left this PC", { direction: "outbound" }], ["Came in", { direction: "inbound" }], ["Contents changed", { flag: "integrity" }]];
  const route = filters.from || filters.to || filters.place ? [filters.place ? `Only ${whereIs(filters.place, false)}` : `Only ${filters.from ? whereIs(filters.from, false) : "the internet"} to ${filters.to ? whereIs(filters.to, false) : "places not watched"}`] : null;
  await load();
  return [head("history", "History", "Everything that happened to your files, newest first. Click a line to see the whole route of that file.", act("Save as a spreadsheet", () => download("events.csv?" + query(), "file-activity.csv"))),
    h("div", { class: "find" }, q, h("div", { class: "picks", role: "group", "aria-label": "Show" }, picks.map(([t, f]) => h("button", { class: "pick", "aria-pressed": String(on(f)), onclick: () => set(f) }, t)), route ? h("button", { class: "pick", "aria-pressed": "true", onclick: () => set({}) }, route, icon("stop")) : null,
      detailed() ? (() => { const s = h("select", { "aria-label": "Type of event", onchange: e => { filters.type = e.target.value; load(); } }, h("option", { value: "" }, "Any type"), Object.entries(TYPE).map(([v, t]) => h("option", { value: v }, t))); s.value = filters.type || ""; return s; })() : null)), body];
}

// ---------------------------------------------------------------- file checks
const whySensitive = r => r.startsWith("copy of") ? `It is a copy of ${base(r)}` : r.startsWith("inside") ? "Everything in this folder is sensitive" : `Sensitive because it ${r.replace(/^name matches rule/, "matches your rule").replace(/^listed as/, "is listed as")}`;
async function files() {
  const d = await api("integrity"), c = d.chain, changedOf = f => f.sha256 && f.baseline_sha256 && f.sha256 !== f.baseline_sha256, n = d.files.filter(changedOf).length;
  return [head("files", "File checks", "The monitor keeps a fingerprint of every sensitive file. If the contents change, the fingerprint no longer matches.",
    real(act("Check all files now", async () => { const r = await api("integrity/verify", {}), wrong = (r.results.CHANGED || 0) + (r.results.MISSING || 0); toast(`${many(r.files, "file")} checked`, wrong ? `${num(wrong)} changed or missing` : "All of them are unchanged"); redraw(); }, "btn primary", "Checking…"))),
    demoNote("These are the recorded results. Checking files again works in the installed program."),
    h("section", {}, h("h2", {}, d.files.length ? (n ? `${num(n)} of ${many(d.files.length, "sensitive file")} changed` : `All ${many(d.files.length, "sensitive file")} are unchanged`) : "Sensitive files"),
      d.files.length ? h("ul", { class: "rows" }, d.files.map(f => { const ch = changedOf(f); return h("li", { class: ch ? "bad" : "" }, h("span", { class: "lamp " + (ch ? "critical" : "fine") }, icon(ch ? "check" : "ok")),
        h("div", {}, h("strong", {}, base(f.path)), h("span", { class: "soft" }, `In ${whereIs(f.path)}. ${whySensitive(f.sens_reason)}.`), detailed() ? h("code", {}, `SHA-256 ${f.baseline_sha256 || "none"}`) : null),
        ch ? tag("Contents changed", "bad") : f.sha256 ? tag("Unchanged", "ok") : tag("Not checked"),
        real(ch ? act("Accept the new version", async () => { await api("integrity/baseline", { path: f.path }); toast("New version accepted", base(f.path)); redraw(); }, "btn small") : act("Check", async () => { const r = await api("integrity/verify", { path: f.path }), k = Object.keys(r.results)[0]; toast(k === "VERIFIED" ? "Unchanged" : RESULT[k][0], base(f.path)); redraw(); }, "btn small"))); })) : empty("No sensitive files yet", "Choose which folders or names are sensitive.", h("a", { class: "btn", href: "#rules" }, "Open the rules"))),
    h("section", { class: "seal " + (c.ok ? "" : "bad") }, h("span", { class: "pic" }, icon(c.ok ? "lock" : "check")), h("div", {}, h("h2", {}, c.ok ? "The logbook has not been altered" : `The logbook was altered at record ${c.broken_at}`),
      h("p", {}, `It has ${many(c.records, "record")}. Each one is sealed with the fingerprint of the one before, so removing or editing any of them shows up here.`),
      h("details", { open: detailed() }, h("summary", {}, "Fingerprint of the logbook"), h("code", {}, c.head), h("p", { class: "soft" }, "Keep a copy somewhere else, for example in an email to yourself. If it is ever missing from the log, the log was rewritten."), act("Copy fingerprint", async () => { await navigator.clipboard.writeText(c.head); toast("Copied"); }, "btn small")))),
    detailed() && d.checks.length ? h("section", {}, h("h2", {}, "Every check"), table(["Time", "Check", "File", "Result", "Before", "After"], d.checks.map(k => h("tr", { onclick: k.event_id ? () => openEvent(k.event_id) : null }, h("td", { class: "num" }, clock(k.ts)), h("td", {}, { transfer: "Transfer", edit: "Edit", manual: "By hand" }[k.kind]), h("td", {}, base(k.path)), h("td", {}, result(k.result)), h("td", {}, h("code", { title: k.pre_sha256 }, (k.pre_sha256 || "").slice(0, 12))), h("td", {}, h("code", { title: k.post_sha256 }, (k.post_sha256 || "").slice(0, 12))))))) : null];
}

// ---------------------------------------------------------------- reports
async function reports() {
  const d = await api("reports"); let period = "24";
  const choice = h("div", { class: "picks", role: "group", "aria-label": "Period" });
  const draw = () => choice.replaceChildren(...[["1", "Last hour"], ["24", "Last 24 hours"], ["168", "Last 7 days"], ["720", "Last 30 days"], ["", "Everything"]].map(([v, t]) => real(h("button", { class: "pick", "aria-pressed": String(v === period), onclick: () => { period = v; draw(); } }, t))));
  draw();
  const ai = h("input", { type: "checkbox", disabled: !state.ai }), WHAT = { pdf: "PDF to print or send", html: "Web page", csv: "Spreadsheet", json: "Data for other programs" };
  return [head("reports", "Reports", "A report lists what happened, the alerts and the state of the logbook. Give it to a manager, a teacher or an auditor."),
    demoNote("This is the real report from the recording. Making new ones works in the installed program."),
    h("section", { class: "make" }, h("h2", {}, "Make a report about"), choice, h("label", { class: "tick" }, ai, state.ai ? "Add a summary written by AI" : "Add a summary written by AI (connect it in Settings first)"),
      real(act("Make the report", async () => { await api("reports", { hours: period ? +period : null, ai: ai.checked }); toast("Your report is ready"); redraw(); }, "btn primary", "Making it…"))),
    h("section", {}, h("h2", {}, "Your reports"), d.reports.length ? h("ul", { class: "rows" }, d.reports.map(r => h("li", {}, h("span", { class: "lamp fine" }, icon("reports")), h("div", {}, h("strong", {}, `Made ${when(r.ts)}`), h("span", { class: "soft" }, `Covers ${r.title}${r.ai ? ". With AI summary" : ""}`)),
      h("div", { class: "row" }, Object.entries(WHAT).map(([f, t]) => { const b = act(f.toUpperCase(), () => download(`reports/${r.id}.${f}`, `${r.base}.${f}`), "btn small" + (f === "pdf" ? " primary" : "")); b.title = t; return b; }))))) : empty("No reports yet", "Choose a period above and make your first one."))];
}

// ---------------------------------------------------------------- ask
let talk = [];
function botAvatar(busy) {
  return h("svg", { class: "ai-bot" + (busy ? " thinking" : ""), viewBox: "0 0 40 40", "aria-hidden": "true" },
    h("path", { d: "M20 4v5", stroke: "currentColor", "stroke-width": "2.4", "stroke-linecap": "round" }),
    h("circle", { class: "bot-glow", cx: "20", cy: "4", r: "2.5", fill: "var(--yellow)" }),
    h("rect", { x: "7", y: "10", width: "26", height: "22", rx: "6", fill: "var(--ink)" }),
    h("rect", { x: "11", y: "15", width: "18", height: "9", rx: "3", fill: "var(--floor)" }),
    h("circle", { class: "bot-eye", cx: "16", cy: "19.5", r: "1.8", fill: "var(--yellow)" }),
    h("circle", { class: "bot-eye", cx: "24", cy: "19.5", r: "1.8", fill: "var(--yellow)" }),
    h("path", { d: "M15 27h10", stroke: "var(--yellow)", "stroke-width": "2", "stroke-linecap": "round" }));
}
async function ask() {
  if (!state.ai) return [head("ask", "Ask", "Ask questions about your files in your own words."), h("section", { class: "make" }, botAvatar(false), keyForm(() => redraw()))];
  const a = await api("ai");
  const statusEl = h("span", { class: "soft" }, `Connected: ${AI_PROVIDERS[a.provider] || a.provider || "Groq"}${a.hint ? " (" + a.hint + ")" : ""} · Ready to inspect your logbook`);
  const botEl = botAvatar(false);
  const botBar = h("div", { class: "bot-bar" },
    h("div", { class: "bot-id" }, botEl, h("div", {}, h("strong", {}, "Security Analyst Bot"), statusEl)),
    h("div", { class: "row" },
      h("button", { class: "btn small", onclick: () => openDialog(modal, "Change AI API key", keyForm(() => { modal.close(); redraw(); })) }, "Change API key"),
      act("Disconnect", async () => { await api("ai/forget", {}); await poll(); redraw(); }, "btn small")));
  const log = h("div", { class: "chat" }), input = h("input", { type: "text", placeholder: "Type your question…", "aria-label": "Question" });
  const draw = busy => {
    botEl.classList.toggle("thinking", !!busy);
    statusEl.textContent = busy ? "Analyzing your logbook…" : `Connected: ${AI_PROVIDERS[a.provider] || a.provider || "Groq"}${a.hint ? " (" + a.hint + ")" : ""} · Ready to inspect your logbook`;
    log.replaceChildren(...(talk.length ? talk.map(m => m.role === "user" ? h("div", { class: "msg me msg-in" }, m.content) : h("div", { class: "msg msg-in" + (m.error ? " error" : "") }, md(m.content))) : [h("div", { class: "msg-in" }, h("p", {}, "Try one of these:"),
      h("div", { class: "picks" }, ["What should I look at first?", "Did any sensitive file leave this PC?", "Was any file tampered with?", "Summarize today for my manager"].map(q => h("button", { class: "pick", onclick: () => send(q) }, q))), h("p", { class: "soft" }, "It sees the last 7 days of totals, the latest events and the alerts. It cannot read your files or change anything."))]),
      busy ? h("div", { class: "msg bot msg-in" }, h("span", { class: "typing", "aria-hidden": "true" }, h("i", {}), h("i", {}), h("i", {})), h("span", { class: "soft" }, "Reading the logbook…")) : "");
  };
  async function send(q) {
    q = q.trim(); if (!q || send.busy) return;
    send.busy = true; input.value = "";
    const history = talk.filter(m => !m.error).map(({ role, content }) => ({ role, content }));
    talk.push({ role: "user", content: q }); draw(true);
    try { talk.push({ role: "assistant", content: (await api("ai/chat", { question: q, history })).text }); } catch (e) { talk.push({ role: "assistant", content: e.message, error: true }); }
    send.busy = false; draw(false); log.scrollIntoView({ block: "end" });
  }
  draw(false);
  return [head("ask", "Ask", "Answers are written by AI from your own logbook. Check important ones in History.", talk.length ? h("button", { class: "btn", onclick: () => { talk = []; redraw(); } }, "Start over") : null),
    h("section", { class: "make" }, botBar, log, h("form", { class: "ask", onsubmit: e => { e.preventDefault(); send(input.value); } }, input, h("button", { class: "btn primary" }, "Ask")))];
}
const AI_PROVIDERS = { groq: "Groq", openai: "OpenAI", openrouter: "OpenRouter", gemini: "Google Gemini" };
function keyForm(done) {
  const provider = h("select", { id: "ai-provider", "aria-label": "AI provider" },
    h("option", { value: "auto" }, "Auto-detect from key"),
    ...Object.entries(AI_PROVIDERS).map(([v, t]) => h("option", { value: v }, t)));
  const key = h("input", { type: "password", id: "groq", autocomplete: "off", spellcheck: "false", placeholder: "Paste your API key (gsk_…, sk-…, AIza…)" }), msg = h("p", { class: "error", role: "alert" });
  return h("form", { class: "field", onsubmit: async e => {
    e.preventDefault(); const b = e.target.querySelector("button"); b.disabled = true; b.textContent = "Checking…"; msg.textContent = "";
    try { await api("ai/key", { key: key.value, provider: provider.value }); key.value = ""; await poll(); toast("The AI assistant is connected"); done(); } catch (x) { msg.textContent = x.message; }
    b.disabled = false; b.textContent = "Connect";
  } }, h("h2", {}, "Connect the AI assistant"),
    h("p", { class: "soft" }, "Paste any supported API key below to connect your AI assistant immediately:"),
    h("ol", { class: "todo" },
      h("li", {}, h("a", { href: "https://console.groq.com/keys", target: "_blank", rel: "noreferrer" }, "Groq"), " (", "gsk_…", ")"),
      h("li", {}, h("a", { href: "https://platform.openai.com/api-keys", target: "_blank", rel: "noreferrer" }, "OpenAI"), " (", "sk-…", ")"),
      h("li", {}, h("a", { href: "https://openrouter.ai/keys", target: "_blank", rel: "noreferrer" }, "OpenRouter"), " (", "sk-or-…", ")"),
      h("li", {}, h("a", { href: "https://aistudio.google.com/apikey", target: "_blank", rel: "noreferrer" }, "Google Gemini"), " (", "AIza…", ")")),
    h("label", { for: "ai-provider" }, "Provider"), provider,
    h("label", { for: "groq" }, "API key"), h("div", { class: "row" }, key, h("button", { class: "btn primary" }, "Connect")), msg,
    h("p", { class: "soft" }, DEMO ? "The key is checked directly with the AI provider and kept only in this browser tab (sessionStorage). It is never written to GitHub or any server." : "The key is checked with your AI provider, then kept in Windows Credential Manager or, if there is no credential store, only in memory. It is never written to a file. Everything else in this program works without it."));
}

// ---------------------------------------------------------------- set up: places, rules, settings
const setupTabs = now => h("nav", { class: "tabs", "aria-label": "Set up" }, [["places", "Places"], ["rules", "Rules"], ["settings", "Settings"]].map(([v, t]) => h("a", { href: "#" + v, "aria-current": v === now ? "page" : null }, t)));
function pickFolder() {
  const box = h("div", { class: "folders" }), where = h("input", { type: "text", "aria-label": "Folder path", placeholder: "Full path" });
  async function open(path) {
    try {
      const d = await api("browse?path=" + encodeURIComponent(path));
      where.value = d.path;
      box.replaceChildren(...(d.parent != null ? [h("button", { type: "button", onclick: () => open(d.parent) }, icon("back"), "Go back")] : []), ...d.folders.map(f => h("button", { type: "button", onclick: () => open(f.path) }, icon("watched"), f.name)), ...(d.folders.length ? [] : [h("p", { class: "soft" }, "There are no folders inside. You can use this one.")]));
    } catch (e) { toast("Cannot open folder", e.message); }
  }
  open("");
  return { where, list: box };
}
function addPlace() {
  const { where, list: box } = pickFolder();
  const kind = h("select", { "aria-label": "What kind of place" }, Object.entries(KIND).map(([v, t]) => h("option", { value: v }, t))), sensitive = h("input", { type: "checkbox" });
  openDialog(modal, "Choose a folder to watch", h("p", {}, "Open the folder you want, then press Watch this folder."), box, where,
    h("label", { class: "tick" }, sensitive, h("span", {}, "Everything in it is sensitive", h("small", {}, "You get an alert when a file leaves this folder for a place you have not approved."))),
    h("details", {}, h("summary", {}, "This is not an ordinary folder"), h("div", { class: "row" }, h("span", {}, "Treat it as"), kind)),
    h("div", { class: "row end" }, act("Watch this folder", async () => {
      await api("locations", { path: where.value, role: kind.value });
      if (sensitive.checked) { const p = (await api("policy")).settings; await api("policy", { sensitive_dirs: [...p.sensitive_dirs, where.value] }); }
      modal.close(); toast("Now watching this folder", "Saving a fingerprint of each file first."); await poll(); redraw && redraw();
    }, "btn primary")));
}
async function placesPage() {
  const d = await api("locations"), STATE = { watching: ["Watching", "ok"], scanning: ["Reading the files", ""], offline: ["Not connected", "bad"], error: ["Problem", "bad"], stopped: ["Off", ""] };
  const part = (title, text, rows) => h("section", {}, h("h2", {}, title), h("p", { class: "soft" }, text), rows.length ? h("ul", { class: "rows" }, rows.map(l => h("li", {}, h("span", { class: "pic" }, icon(l.role)), h("div", {}, h("strong", {}, l.label), h("span", { class: "soft" }, l.path), l.state === "error" ? h("span", { class: "error" }, l.detail) : null, l.auto ? h("span", { class: "soft" }, "Found by itself") : null),
    h("span", { class: "num" }, many(l.state === "scanning" ? l.files : l.indexed, "file")), tag(...STATE[l.state]),
    h("div", { class: "row" }, detailed() ? real(act("Read again", async () => { await api(`locations/${l.id}/rescan`, {}); redraw(); }, "btn small")) : null, real(l.auto && l.role === "usb" ? act("Release to eject", async () => { await api(`locations/${l.id}/release`, {}); toast("You can take the drive out now", "It is not watched until you plug it in again."); redraw(); }, "btn small") : act("Stop watching", async () => { await api(`locations/${l.id}/remove`, {}); toast("No longer watching", l.path); redraw(); }, "btn small")))))) : empty("None yet", title === "On this PC" ? "Add the folder with your important files." : "They appear by themselves when you connect them."));
  return [setupTabs("places"), head("watched", "Places", "The folders and drives that are watched.", real(act("Add a folder", async () => addPlace(), "btn primary"))),
    demoNote("These practice folders were watched during the recording. The USB, network and cloud ones stand in for real devices."),
    part("On this PC", "Files moving between these stay on your computer.", d.locations.filter(l => !OUT.includes(l.role))), part("Outside this PC", "A file that goes to one of these has left your computer.", d.locations.filter(l => OUT.includes(l.role)))];
}
async function rules() {
  const s = (await api("policy")).settings, draft = {};
  const bar = h("div", { class: "save", hidden: true }, h("strong", {}, "You have changes that are not saved"), h("div", { class: "row" }, h("button", { class: "btn", onclick: () => { rules.dirty = false; redraw(); } }, "Discard"), act("Save the rules", async () => { await api("policy", draft); rules.dirty = false; toast("Rules saved", "All known files were checked against them."); redraw(); }, "btn primary")));
  rules.dirty = false;
  const change = (k, v) => { draft[k] = v; bar.hidden = false; rules.dirty = true; }, add = {};
  /** A list the user edits one entry at a time. */
  const entries = (k, title, help, placeholder, browse) => {
    let items = [...s[k]]; const chips = h("ul", { class: "entries" }), id = "r-" + k, input = h("input", { type: "text", id, placeholder });
    const draw = () => chips.replaceChildren(...(items.length ? items.map(x => h("li", {}, h("span", {}, x), real(h("button", { "aria-label": `Remove ${x}`, title: "Remove", onclick: () => { items = items.filter(y => y !== x); change(k, items); draw(); } }, icon("stop"))))) : [h("li", { class: "soft none" }, "Nothing here yet")]));
    const put = add[k] = v => { v = v.trim(); if (v && !items.includes(v)) { items.push(v); change(k, items); draw(); } input.value = ""; };
    draw();
    return h("div", { class: "field" }, h("label", { for: id }, title), h("p", { class: "soft" }, help), chips, real(h("form", { class: "row", onsubmit: e => { e.preventDefault(); put(input.value); } }, input, h("button", { class: "btn small" }, "Add"), browse ? act("Choose a folder", async () => {
      const f = pickFolder(); openDialog(modal, "Choose a folder", f.list, f.where, h("div", { class: "row end" }, act("Use this folder", async () => { put(f.where.value); modal.close(); }, "btn primary")));
    }, "btn small") : null)));
  };
  const tick = (k, title, help) => real(h("label", { class: "tick" }, h("input", { type: "checkbox", checked: s[k], onchange: e => change(k, e.target.checked) }), h("span", {}, title, h("small", {}, help))));
  const number = (k, before, after) => { const i = h("input", { type: "number", min: 1, id: "r-" + k, oninput: e => change(k, parseInt(e.target.value, 10) || 0) }); i.value = s[k]; return real(h("label", { class: "inline" }, before, i, after)); };
  const ideas = h("div");
  const suggest = act("Let AI suggest words", async () => {
    if (!state.ai) { go("settings"); return toast("Connect the AI assistant first"); }
    const r = await api("ai/policy", {});
    ideas.replaceChildren(...(r.suggestions.length ? r.suggestions.map(x => h("div", { class: "tick" }, act("Add", async b => { add.sensitive_patterns(x.pattern); b.closest(".tick").remove(); }, "btn small"), h("span", {}, x.pattern, h("small", {}, x.why)))) : [h("p", { class: "soft" }, "No useful suggestions for these files.")]));
  }, "btn small", "Asking Groq…");
  return [setupTabs("rules"), head("setup", "Rules", "Tell the monitor what is sensitive, where it may go and when to warn you."), demoNote("These rules were used during the recording. You can change them in the installed program."),
    h("section", { class: "rule" }, h("h2", {}, "1. Which files are sensitive?"),
      entries("sensitive_dirs", "Whole folders", "Everything inside is sensitive.", "C:\\Users\\me\\Documents\\Private", true),
      entries("sensitive_patterns", "Words in the file name", "The star means “anything”, so *payroll* covers payroll-march.xlsx.", "*invoice*"), DEMO ? null : [suggest, ideas],
      entries("sensitive_files", "Single files", "One exact file.", "C:\\Users\\me\\Desktop\\contract.docx")),
    h("section", { class: "rule" }, h("h2", {}, "2. Where may they go?"), entries("approved_destinations", "Approved places", "Sensitive files may go here without an alert, for example your backup folder.", "E:\\Backup", true),
      h("details", { open: detailed() }, h("summary", {}, "Trusted programs and people"), entries("trusted_processes", "Trusted programs", "For example backup.exe. Counts only when the program was seen handling the file.", "backup.exe"), entries("authorized_users", "Trusted people", "Windows user names. Counts only when the user was seen through a program, not assumed.", "asha"))),
    h("section", { class: "rule" }, h("h2", {}, "3. When should I be told?"), tick("alert_outbound_normal", "Any file leaves this PC", "Ordinary files give a quiet notice, not an urgent one."), tick("alert_sensitive_modify", "A sensitive file is changed", "Turn this off if you edit those files every day."), tick("watch_access", "A program opens a sensitive file", "Checked every few seconds, so a very quick look can be missed."),
      h("p", {}, number("bulk_threshold", "Warn me when", "files"), " ", number("bulk_window", "are copied, changed or deleted within", "seconds."))),
    h("section", { class: "rule" }, h("h2", {}, "4. What should be watched by itself?"), tick("auto_usb", "USB drives", "Also external hard disks and memory cards."), tick("auto_network", "Network drives", "Turn this off if a shared drive is slow."), tick("auto_cloud", "Cloud folders", "OneDrive, Google Drive, Dropbox, iCloud Drive, Box and MEGA."),
      h("details", { open: detailed() }, h("summary", {}, "More options"), entries("ignore_patterns", "Files to ignore", "Matching files are not recorded at all.", "*.tmp"), h("p", {}, number("max_hash_mb", "Do not fingerprint files bigger than", "MB. They are still listed.")))), bar];
}
async function settings() {
  const a = await api("ai");
  const model = h("select", { "aria-label": "Model", onchange: async e => { await api("ai/options", { model: e.target.value }); toast("Model changed"); } }, h("option", { value: a.model }, a.model));
  if (a.configured) api("ai/models").then(r => { model.replaceChildren(...r.models.map(m => h("option", { value: m }, m))); model.value = a.model; }).catch(e => toast("Could not list models", e.message));
  return [setupTabs("settings"), head("setup", "Settings"),
    h("section", { class: "rule" }, h("h2", {}, "How this page looks"), h("div", { class: "row" }, h("span", { class: "lab" }, "Amount of detail"), seg([["", "Simple"], ["1", "Detailed"]], detailed() ? "1" : "", setDetail, "Amount of detail")),
      h("div", { class: "row" }, h("span", { class: "lab" }, "Colours"), seg([["light", "Light"], ["dark", "Dark"], ["", "Same as my PC"]], keep.get("theme") || "", v => { keep.set("theme", v); theme(); redraw(); }, "Theme"))),
    DEMO ? null : [h("section", { class: "rule" }, h("h2", {}, "Monitoring"), h("div", { class: "row" }, h("span", {}, state.running ? "The monitor is on and recording." : "The monitor is off."), state.running ? act("Turn it off", async () => confirmOff()) : act("Turn it on", async () => { await api("monitoring", { on: true }); await poll(); redraw(); }, "btn primary"))),
      h("section", { class: "rule" }, h("h2", {}, "Pop-up messages"), h("div", { class: "row" }, h("span", {}, "Tell me on the desktop when something urgent or important happens"), !("Notification" in window) ? "Not supported" : Notification.permission === "granted" ? tag("On", "ok") : Notification.permission === "denied" ? h("span", { class: "soft" }, "Blocked in this browser’s site settings") : act("Turn on", async () => { await Notification.requestPermission(); redraw(); })))],
    h("section", { class: "rule" }, a.configured ? [h("h2", {}, "AI assistant"), h("p", {}, `Connected to ${AI_PROVIDERS[a.provider] || a.provider || "Groq"} with the key ending ${a.hint || "hidden"}, kept in ${a.stored_in}.`), h("div", { class: "row" }, h("span", {}, "Model"), model, h("button", { class: "btn", onclick: () => openDialog(modal, "Change AI API key", keyForm(() => { modal.close(); redraw(); })) }, "Change API key"), act("Remove the key", async () => { await api("ai/forget", {}); await poll(); redraw(); }))] : keyForm(() => redraw()),
      h("label", { class: "tick" }, h("input", { type: "checkbox", checked: a.redact, onchange: e => api("ai/options", { redact: e.target.checked }).catch(x => toast("That did not work", x.message)) }), h("span", {}, "Hide user names before sending", h("small", {}, "File names, paths and times go to your connected AI provider when you ask for something. The contents of your files never do.")))),
    h("p", { class: "soft" }, `Version ${state.version}`)];
}
function setDetail(v) { keep.set("detail", v); tools(); redraw && redraw(); }

// ---------------------------------------------------------------- help
async function help() {
  const WORDS = [["Sensitive file", "A file you want to protect. You decide which ones on the Rules page."], ["Watched place", "A folder or drive the monitor looks at. It cannot see anything else."], ["Left this PC", "The file was copied or moved to a USB drive, a shared network folder or a cloud folder."], ["Approved place", "Somewhere sensitive files may go without an alert."], ["Fingerprint", "A long code worked out from the contents of a file. Two files have the same fingerprint only if they are exactly the same. Its technical names are hash, SHA-256 and MD5."], ["Not the same as the original", "The fingerprint of the copy is different, so its contents were changed."], ["Logbook", "The record of everything the monitor saw. It is sealed, so later changes to it can be noticed."]];
  return [head("help", "Help", "How to use this, in plain words.", h("button", { class: "btn primary", onclick: () => tour() }, "Show me around")),
    h("section", { class: "rule" }, h("h2", {}, "What does it do?"), h("p", {}, "It watches the folders you choose and writes down every time a file is copied, moved, changed or deleted. If a sensitive file goes somewhere it should not, it tells you. It does not block anything and it never sends your files anywhere.")),
    h("section", { class: "rule" }, h("h2", {}, "Every day, do this"), h("ol", { class: "todo" }, h("li", {}, "Open the ", h("a", { href: "#map" }, "map"), ". If the sign is green, you are done."), h("li", {}, "If it is red, press the yellow button."), h("li", {}, "For each one, choose “This was expected” or “I have dealt with it”."))),
    h("section", { class: "rule" }, h("h2", {}, "Practise safely"), h("p", {}, "The program makes a small made-up file and copies it to a pretend USB drive, so you can see a real alert. Your own files are not touched."), h("div", { class: "row" }, practiceButton()), demoNote("The practice run works in the installed program.")),
    h("section", { class: "rule" }, h("h2", {}, "What the words mean"), h("dl", { class: "words" }, WORDS.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))),
    h("section", { class: "rule" }, h("h2", {}, "What it cannot see"), h("ul", { class: "todo" }, ["Files you upload inside a web page. They show only as a sensitive file opened by the browser.", "Who did it, when a program lets go of the file too quickly. The person logged in is then assumed.", "Folders and drives that are not on the Places page.", "What happens while the program is closed. Changed and missing files are found at the next start, without a name or time."].map(t => h("li", {}, t))))];
}

// ---------------------------------------------------------------- shell
const NAV = { map: "Map", check: "To check", history: "History", files: "File checks", reports: "Reports", ask: "Ask" };
const VIEWS = { map: mapPage, check, history: history_, files, reports, ask, places: placesPage, rules, settings, help };
const OLD = { overview: "map", activity: "history", alerts: "check", integrity: "files", locations: "places", policy: "rules", assistant: "ask", setup: "places" };
const go = v => location.hash === "#" + v ? render() : void (location.hash = v);
const navLink = (v, t, glyph = v) => h("a", { href: "#" + v, "data-v": v }, icon(glyph), h("span", {}, t), v === "check" ? h("b", { class: "count", hidden: true }) : null);
$("#nav").append(...Object.entries(NAV).map(([v, t]) => navLink(v, t)), h("button", { class: "more", "aria-label": "More pages", onclick: () => openDialog(modal, "More", h("div", { class: "menu" }, [["files", "File checks"], ["reports", "Reports"], ["ask", "Ask"], ["places", "Set up", "setup"], ["help", "Help"], ...(DEMO ? DEMO.menu : [])].map(x => navLink(...x))), h("div", { class: "row" }, h("span", {}, "Amount of detail"), seg([["", "Simple"], ["1", "Detailed"]], detailed() ? "1" : "", v => { modal.close(); setDetail(v); }, "Amount of detail"))) }, icon("more"), h("span", {}, "More")));
function tools() {
  $("#tools").replaceChildren(h("div", { "data-tour": "detail" }, seg([["", "Simple"], ["1", "Detailed"]], detailed() ? "1" : "", setDetail, "Amount of detail")), navLink("places", "Set up", "setup"), navLink("help", "Help"));
  mark();
}
function mark() {
  const at = ["rules", "settings"].includes(view) ? "places" : view;
  document.querySelectorAll(".top a[data-v]").forEach(a => a.dataset.v === at ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
}
let turn = 0;
async function render(quiet) {
  const raw = location.hash.slice(1), mine = ++turn, name = VIEWS[raw] ? raw : OLD[raw] || "map", fresh = name !== view;
  view = name;
  if (fresh) { drawer.close(); modal.close(); }
  mark(); player?.stop();
  try {
    if (!places.length && ["check", "history", "places"].includes(name)) places = (await api("locations")).locations;
    const parts = (await VIEWS[name]()).flat(9).filter(Boolean);
    if (mine !== turn) return;
    main.className = "at-" + name; main.replaceChildren(...parts);
    if (fresh) { scrollTo(0, 0); shown = FIRST(); }
    if (name !== "check") current = null;
  } catch (e) { if (mine === turn && !quiet) main.replaceChildren(head("help", "This page did not load"), empty(e.message, "", act("Try again", async () => render()))); }
  redraw = () => render(true);
}
async function poll() {
  const before = state, link = document.querySelector(".top .brand");
  try { state = await api("status"); } catch { link.dataset.off = "Not connected"; return; }
  if (state.running) delete link.dataset.off; else link.dataset.off = "Monitoring is off";
  const n = $("#nav .count"); n.textContent = state.open_alerts; n.hidden = !state.open_alerts;
  document.title = (state.open_alerts ? `(${state.open_alerts}) ` : "") + "File Transfer Monitor";
  const a = state.latest_alert;
  if (lastAlert !== null && a && a.id > lastAlert) {
    if (!(view === "check" && current === a.id)) toast(titleOf({ ...a, rule: a.rule }), "", () => openAlert(a.id), "Check it");
    if ("Notification" in window && Notification.permission === "granted" && ["high", "critical"].includes(a.severity)) new Notification(titleOf(a), { body: a.detail, tag: "alert" + a.id });
  }
  lastAlert = Math.max(lastAlert || 0, a ? a.id : 0);
  if (before.change !== undefined && (before.change !== state.change || before.scanning !== state.scanning || state.scanning)) {
    if (view === "history") history_.load && history_.load().catch(() => {});
    else if (["map", "check", "places", "files"].includes(view) && !player && !main.contains(document.activeElement?.closest("input,select,textarea")) && !main.querySelector("#note:not(:placeholder-shown)")) redraw && redraw();
  }
}
function confirmOff() {
  openDialog(modal, "Turn monitoring off?", h("p", {}, "File transfers will not be recorded until you turn it on again. Changed files are found at the next start, but without a name or time."),
    h("div", { class: "row end" }, h("button", { class: "btn", onclick: () => modal.close() }, "Keep it on"), act("Turn it off", async () => { await api("monitoring", { on: false }); modal.close(); await poll(); redraw && redraw(); }, "btn primary")));
}
function theme() { document.documentElement.dataset.theme = keep.get("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"); }
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", theme);
theme(); tools();
addEventListener("hashchange", () => {
  if (rules.dirty && view === "rules") {
    if (location.hash !== "#rules") { history.replaceState(null, "", "#rules"); toast("Save or discard your changes first"); }
    return;
  }
  render();
});
addEventListener("beforeunload", e => { if (rules.dirty) e.preventDefault(); });
poll().then(() => render());
setInterval(poll, 2000);
