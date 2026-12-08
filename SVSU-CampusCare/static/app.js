/* Core: helpers, API, authentication, navigation, notifications. Page modules register themselves in PAGES. */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const slug = (s) => String(s).replace(/[ _]/g, "-");
const STATUSES = ["Open", "In Progress", "Resolved"];
const LEVELS = { 1: "Coordinator", 2: "HOD", 3: "DN" };
const PRIORITY = { critical: "Critical", high: "High", medium: "Medium", low: "Low", closed: "Closed" };
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};
const keep = (key) => ({
  get: () => { try { return sessionStorage.getItem(key); } catch { return null; } },
  set: (v) => { try { v ? sessionStorage.setItem(key, v) : sessionStorage.removeItem(key); } catch { /* ignore */ } },
});
const pendingLoc = keep("cc_loc"), pendingTicket = keep("cc_ticket");

let user = null, csrf = "", departments = [], posts = [], timeZone = "Asia/Kolkata", signup = false, role = "student";
let lang = store.get("cc_lang") === "hi" ? "hi" : "en";
let tab = "", pollTimer = null, bellItems = [], seenNote = null;
const PAGES = {}; // tab name -> load function

/* ---------- text and dates ---------- */
const t = (s) => (lang === "hi" && HI[s]) || s;
const plural = (n, word) => (lang === "hi" ? `${n} ${t(word + "s")}` : `${n} ${word}${n === 1 ? "" : "s"}`);
const ago = (n) => (n === 0 ? t("today") : lang === "hi" ? `${n} दिन पहले` : `${plural(n, "day")} ago`);
const utc = (s) => new Date(s.replace(" ", "T") + "Z");
const fmtDate = (s, time = false) => {
  if (!s) return "–";
  const opt = time ? { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", year: "numeric" };
  return utc(s).toLocaleString(lang === "hi" ? "hi-IN" : "en-IN", { ...opt, timeZone });
};
function remaining(deadline) {
  const ms = utc(deadline) - Date.now();
  if (ms <= 0) return t("Deadline passed");
  const s = Math.floor(ms / 1000), d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h ${m}m` : `${h}h ${m}m ${s % 60}s`;
}
const countdown = (deadline) => `<span class="countdown ${utc(deadline) - Date.now() < 86400000 ? "soon" : ""}" data-deadline="${esc(deadline)}">${remaining(deadline)}</span>`;
setInterval(() => $$("[data-deadline]").forEach((el) => {
  el.textContent = remaining(el.dataset.deadline);
  el.classList.toggle("soon", utc(el.dataset.deadline) - Date.now() < 86400000);
}), 1000);

function applyI18n() {
  document.documentElement.lang = lang;
  $$("[data-i18n]").forEach((el) => { el.dataset.en ??= el.textContent.trim(); el.textContent = t(el.dataset.en); });
  $$("[data-i18n-ph]").forEach((el) => { el.dataset.enPh ??= el.placeholder; el.placeholder = t(el.dataset.enPh); });
  $$("[data-icon]").forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
  $$(".t-lang").forEach((b) => (b.textContent = lang === "en" ? "हिं" : "EN"));
  applyTheme();
}

/* ---------- theme ---------- */
const isDark = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
function applyTheme() { $$(".t-theme").forEach((b) => (b.innerHTML = icon(isDark() ? "sun" : "moon"))); }
if (store.get("cc_theme")) document.documentElement.dataset.theme = store.get("cc_theme");

/* ---------- shared UI pieces ---------- */
function toast(message, kind = "info") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = `${icon(kind === "error" ? "alert" : kind === "success" ? "checkc" : "bell")}<span>${esc(message)}</span>`;
  // a toast must stay visible above an open modal dialog
  ($("#dlg").open ? $("#dlg-toasts") || $("#toasts") : $("#toasts")).appendChild(el);
  setTimeout(() => el.remove(), kind === "error" ? 6000 : 3500);
}
const skeleton = (n = 4, cls = "") => Array.from({ length: n }, () => `<div class="skel ${cls}" aria-hidden="true"><i></i><i></i><i></i></div>`).join("");
const emptyState = (title, hint = "", action = "", name = "folder") =>
  `<div class="empty">${icon(name)}<b>${esc(title)}</b>${hint ? `<span>${esc(hint)}</span>` : ""}${action}</div>`;
const errorState = (message, retry) => emptyState(message, "", `<button class="btn" data-retry="${retry}">${icon("refresh")}${t("Try again")}</button>`, "alert");
const badge = (text, cls) => `<span class="badge ${cls}">${esc(text)}</span>`;
const statusBadges = (i) => [
  badge(t(i.status), slug(i.status)),
  i.priority_level !== "closed" ? badge(`${t(PRIORITY[i.priority_level])}`, `p-${i.priority_level}`) : "",
  i.urgent ? badge(t("Urgent"), "urgent") : "", i.overdue ? badge(t("Overdue"), "late") : "",
  i.intervention ? badge(t("Needs intervention"), "late") : "",
  i.merged_ticket ? badge(`${t("Merged into")} ${i.merged_ticket}`, "soft") : "",
].join("");
const meta = (name, text) => `<span>${icon(name)}${esc(text)}</span>`;
const kpi = (label, value, name, tone = "", attrs = "") =>
  `<${attrs ? "button" : "div"} class="kpi ${tone}" ${attrs}><span class="kpi-ico">${icon(name)}</span><span><b>${esc(value)}</b><small>${esc(t(label))}</small></span></${attrs ? "button" : "div"}>`;
async function busy(button, label, work) {
  if (button.disabled) return;
  const html = button.innerHTML;
  button.disabled = true;
  button.classList.add("loading");
  button.innerHTML = `<i class="spin"></i>${esc(t(label))}`;
  try { return await work(); } finally { button.disabled = false; button.classList.remove("loading"); button.innerHTML = html; }
}
/* only the newest request of a kind may update the screen */
const seq = {};
const latest = (key) => { const n = (seq[key] = (seq[key] || 0) + 1); return () => seq[key] === n; };
const debounce = (fn, ms = 300) => { let timer; return (...a) => { clearTimeout(timer); timer = setTimeout(() => fn(...a), ms); }; };

async function api(url, method = "GET", body) {
  const opt = { method, headers: { "X-CSRF-Token": csrf } };
  if (body instanceof FormData) opt.body = body;
  else if (body) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(url, opt); } catch { throw new Error(t("Network error. Check your connection.")); }
  const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : null;
  if (r.status === 401 && !url.includes("/api/login") && !url.includes("/api/me")) showAuth();
  if (!r.ok) throw Object.assign(new Error(data?.error || t("Something went wrong.")), { status: r.status });
  return data;
}
async function loadMe() {
  const d = await api("/api/me");
  csrf = d.csrf; departments = d.departments || []; posts = d.posts || []; timeZone = d.timezone || timeZone;
  return d.user;
}

/* ---------- auth ---------- */
const isStaff = () => user && ["coordinator", "hod", "dn"].includes(user.role);
const roleName = () => t({ admin: "Campus Admin", student: "Student", coordinator: "Coordinator", hod: "HOD", dn: "DN" }[user.role]);
function showAuth() {
  user = null; tab = ""; clearInterval(pollTimer); bellItems = []; seenNote = null;
  if ($("#dlg").open) $("#dlg").close();
  $$("main section").forEach((s) => (s.hidden = true));
  $("#app").hidden = true; $("#auth").hidden = false; $("#roles").hidden = false; $("#auth-form").hidden = true;
  const loc = pendingLoc.get(), ticket = pendingTicket.get();
  $("#loc-note").hidden = !(loc || ticket);
  if (loc || ticket) $("#loc-note").textContent = `${loc ? `${t("Reporting at")}: ${loc}` : `${t("Ticket ID")}: ${ticket}`}, ${t("log in to continue")}`;
}
function showApp() {
  $("#auth").hidden = true; $("#app").hidden = false;
  $("#u-name").textContent = user.name; $("#u-role").textContent = roleName();
  $("#avatar").textContent = user.name[0].toUpperCase();
  $("#avatar").title = `${user.name} · ${roleName()}`;
  const group = isStaff() ? "staff" : user.role;
  $$("#nav [data-roles]").forEach((b) => (b.hidden = !b.dataset.roles.split(" ").includes(group)));
  const home = { student: "browse", admin: "manage", staff: "queue" }[group];
  const loc = pendingLoc.get(), ticket = pendingTicket.get();
  const hash = location.hash.slice(1);
  const allowed = $(`#nav [data-tab="${CSS.escape(hash || "-")}"]:not([hidden])`);
  if (loc && group === "student") { pendingLoc.set(null); goTo("report"); $("#r-loc").value = loc; }
  else goTo(allowed ? hash : home);
  if (ticket) { pendingTicket.set(null); openTicket(ticket); }
  clearInterval(pollTimer); pollNotifications(); pollTimer = setInterval(pollNotifications, 30000);
}
async function boot() {
  const params = new URLSearchParams(location.search);
  if (params.get("loc")) pendingLoc.set(params.get("loc").slice(0, 80));
  if (params.get("ticket")) pendingTicket.set(params.get("ticket").slice(0, 20));
  if (location.search) history.replaceState(null, "", location.pathname + location.hash);
  applyI18n();
  try { const u = await loadMe(); u ? ((user = u), showApp()) : showAuth(); } catch { showAuth(); }
}
function setMode(on) {
  signup = on && role === "student";
  const adm = role === "admin", staff = role === "staff";
  $("#name-wrap").hidden = !signup;
  $("#auth-title").textContent = t(adm ? "Admin login" : staff ? "Staff login" : signup ? "Create student account" : "Student login");
  $("#auth-sub").textContent = t(adm || staff ? "Only authorised staff can sign in here." : signup ? "Sign up with your college email." : "Log in to report and track issues.");
  $("#auth-go").textContent = t(signup ? "Sign up" : "Log in");
  $("#sw-row").hidden = adm || staff;
  const demo = $("#demo").dataset;
  $("#demo").hidden = signup || (staff && !demo.staff);
  $("#demo").textContent = adm ? `${t("Demo admin")}: admin@campus.edu / admin123` : staff ? `${t("Demo staff")}: coordinator.it@campus.edu, hod.it@campus.edu, dn@campus.edu / staff123`
    : `${t("Demo student")}: student@campus.edu / student123`;
  $("#sw-text").textContent = t(signup ? "Already registered?" : "New student?");
  $("#sw-btn").textContent = t(signup ? "Log in" : "Create an account");
  $("#auth-msg").textContent = "";
}
$$(".role").forEach((b) => (b.onclick = () => { role = b.dataset.role; setMode(false); $("#roles").hidden = true; $("#auth-form").hidden = false; $("#a-email").focus(); }));
$("#back").onclick = showAuth;
$("#sw-btn").onclick = () => setMode(!signup);
$("#auth-form").onsubmit = async (e) => {
  e.preventDefault();
  await busy($("#auth-go"), "Log in", async () => {
    try {
      await api(signup ? "/api/register" : "/api/login", "POST", { role, name: $("#a-name").value, email: $("#a-email").value, password: $("#a-pw").value });
      $("#a-pw").value = ""; user = await loadMe(); showApp();
    } catch (err) { $("#auth-msg").className = "msg err"; $("#auth-msg").textContent = err.message; }
  });
};
$("#logout").onclick = async () => {
  try { await api("/api/logout", "POST"); history.replaceState(null, "", location.pathname); showAuth(); } catch (err) { toast(err.message, "error"); }
};

/* ---------- navigation ---------- */
function goTo(next) {
  tab = next;
  $$("#nav [data-tab]").forEach((x) => { const on = x.dataset.tab === tab; x.classList.toggle("on", on); on ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current"); });
  $$("main section").forEach((s) => (s.hidden = s.id !== tab));
  $("#topbar").classList.remove("open"); $("#menu").setAttribute("aria-expanded", "false");
  if (location.hash.slice(1) !== tab) history.replaceState(null, "", "#" + tab);
  scrollTo(0, 0);
  PAGES[tab]?.();
}
function refreshPage() { if (user && tab !== "report") PAGES[tab]?.(true); pollNotifications(); }
$$("#nav [data-tab]").forEach((b) => b.addEventListener("click", () => goTo(b.dataset.tab)));
$("#home").onclick = () => goTo($("#nav [data-tab]:not([hidden])").dataset.tab);
$("#menu").onclick = () => { const open = $("#topbar").classList.toggle("open"); $("#menu").setAttribute("aria-expanded", String(open)); };
addEventListener("hashchange", () => { const h = location.hash.slice(1); if (user && h !== tab && $(`#nav [data-tab="${CSS.escape(h || "-")}"]:not([hidden])`)) goTo(h); });

document.addEventListener("click", (e) => {
  if (e.target.closest(".t-lang")) {
    lang = lang === "en" ? "hi" : "en"; store.set("cc_lang", lang); applyI18n();
    if (!user) { if (!$("#auth-form").hidden) setMode(signup); else showAuth(); return; }
    $("#u-role").textContent = roleName(); renderBell(); if (tab !== "report") PAGES[tab]?.();
  }
  if (e.target.closest(".t-theme")) { const n = isDark() ? "light" : "dark"; document.documentElement.dataset.theme = n; store.set("cc_theme", n); applyTheme(); }
  const retry = e.target.closest("[data-retry]");
  if (retry) PAGES[retry.dataset.retry]?.();
  if (!e.target.closest("#notif, #bell")) $("#notif").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { $("#notif").hidden = true; $("#topbar").classList.remove("open"); }
  if (e.key !== "Enter" && e.key !== " ") return;
  const el = e.target.closest?.(".zone, [data-open]");
  if (el && e.target === el && el.tagName !== "BUTTON") { e.preventDefault(); el.dispatchEvent(new MouseEvent("click", { bubbles: true })); }
});

/* ---------- notifications ---------- */
function renderBell() {
  const unread = bellItems.filter((n) => !n.is_read).length;
  $("#bell-n").hidden = !unread; $("#bell-n").textContent = unread > 9 ? "9+" : unread;
  $("#bell").setAttribute("aria-label", `${t("Notifications")} (${unread})`);
  $("#notif-list").innerHTML = bellItems.length ? bellItems.map((n) => `<li class="${n.is_read ? "" : "new"}"><button data-open="${n.issue_id || ""}">${esc(n.message)}<small>${fmtDate(n.created_at, true)}</small></button></li>`).join("")
    : `<li class="none">${t("Nothing new.")}</li>`;
}
async function pollNotifications() {
  if (!user) return;
  try {
    const items = (await api("/api/notifications")).items;
    const newest = items[0]?.id || 0;
    if (seenNote !== null && newest > seenNote) toast(items[0].message);
    seenNote = newest; bellItems = items; renderBell();
  } catch { /* offline: try again on the next tick */ }
}
$("#bell").onclick = () => { $("#notif").hidden = !$("#notif").hidden; };
$("#notif-read").onclick = async () => {
  try { await api("/api/notifications/read", "POST"); bellItems.forEach((n) => (n.is_read = 1)); renderBell(); } catch (err) { toast(err.message, "error"); }
};
$("#notif").addEventListener("click", (e) => { if (e.target.closest("[data-open]")) $("#notif").hidden = true; });

/* ---------- offline + service worker ---------- */
const net = () => ($("#offline").hidden = navigator.onLine);
addEventListener("online", net); addEventListener("offline", net); net();
if ("serviceWorker" in navigator) addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));

addEventListener("DOMContentLoaded", boot); // after every page module has registered itself
