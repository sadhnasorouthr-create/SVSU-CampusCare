/* Insights dashboard and the small SVG chart kit it uses (no third-party chart library). */
const insights = { preset: "30", data: null };

/* ---------- charts ---------- */
function hbars(rows, { unit = "", tone = "" } = {}) {
  if (!rows.length) return emptyState(t("No data yet."), "", "", "chart");
  const max = Math.max(1, ...rows.map((r) => r.value));
  return `<ul class="hbars ${tone}">${rows.map((r) => `<li data-tip="${esc(r.tip || `${r.label}: ${r.value}${unit}`)}"><span title="${esc(r.label)}">${esc(r.label)}</span><i><em style="width:${(r.value / max) * 100}%"></em>${r.part ? `<em class="part" style="width:${(r.part / max) * 100}%"></em>` : ""}</i><b>${esc(r.value)}${unit}</b></li>`).join("")}</ul>`;
}
function donut(segments) {
  const total = segments.reduce((n, s) => n + s.value, 0);
  if (!total) return emptyState(t("No data yet."), "", "", "chart");
  let at = 25; // start at twelve o'clock
  const rings = segments.filter((s) => s.value).map((s) => {
    const share = (s.value / total) * 100;
    const ring = `<circle r="15.915" cx="21" cy="21" class="${s.cls}" stroke-dasharray="${share} ${100 - share}" stroke-dashoffset="${at}" data-tip="${esc(`${s.label}: ${s.value} (${Math.round(share)}%)`)}"/>`;
    at = (at - share + 100) % 100;
    return ring;
  }).join("");
  const done = segments.filter((s) => s.done).reduce((n, s) => n + s.value, 0);
  return `<div class="donut"><svg viewBox="0 0 42 42" role="img" aria-label="${t("Resolution performance")}">${rings}<text x="21" y="21.5">${Math.round((done / total) * 100)}%</text><text class="sub" x="21" y="26.5">${t("Resolved")}</text></svg>
    <ul>${segments.map((s) => `<li><i class="${s.cls}"></i><span>${esc(s.label)}</span><b>${s.value}</b></li>`).join("")}</ul></div>`;
}
/* line / column chart drawn at the real width of its box, so labels stay readable on phones */
function plot(el, labels, series, { columns = false, tips } = {}) {
  const W = Math.max(260, el.clientWidth), H = 240, L = 34, R = 10, T = 12, B = 28, n = labels.length;
  const max = Math.max(4, ...series.flatMap((s) => s.values)), top = Math.ceil(max / 4) * 4;
  const slot = (W - L - R) / n;
  const x = (i) => (columns || n === 1 ? L + slot * (i + 0.5) : L + (i * (W - L - R - 6)) / (n - 1) + 3);
  const y = (v) => T + (1 - v / top) * (H - T - B);
  const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(top * f)}" y2="${y(top * f)}"/><text x="${L - 6}" y="${y(top * f) + 4}" text-anchor="end">${top * f}</text>`).join("");
  const every = Math.max(1, Math.ceil(n / Math.floor((W - L) / 54)));
  const ticks = labels.map((l, i) => ((n - 1 - i) % every === 0 ? `<text x="${Math.min(x(i), W - 20)}" y="${H - 8}" text-anchor="middle">${esc(l)}</text>` : "")).join("");
  const marks = series.map((s, k) => {
    if (columns) {
      const w = Math.max(3, Math.min(18, (slot * 0.7) / series.length));
      return s.values.map((v, i) => `<rect class="${s.cls}" x="${x(i) - (w * series.length) / 2 + k * w}" y="${y(v)}" width="${w - 1}" height="${y(0) - y(v)}" rx="3"/>`).join("");
    }
    const path = s.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
    return `${k === 0 ? `<path class="area ${s.cls}" d="${path} L${x(n - 1)} ${y(0)} L${x(0)} ${y(0)}Z"/>` : ""}<path class="line ${s.cls}" d="${path}"/>${n <= 31 ? s.values.map((v, i) => `<circle class="${s.cls}" cx="${x(i)}" cy="${y(v)}" r="3.5"/>`).join("") : ""}`;
  }).join("");
  const hits = labels.map((l, i) => `<rect class="hit" x="${x(i) - slot / 2}" y="${T}" width="${slot}" height="${H - T - B}" data-tip="${esc(tips ? tips[i] : `${l} · ${series.map((s) => `${s.name}: ${s.values[i]}`).join(" · ")}`)}"/>`).join("");
  el.innerHTML = `<div class="keys">${series.map((s) => `<span><i class="${s.cls}"></i>${esc(s.name)}</span>`).join("")}</div>
    <svg class="plot" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(series.map((s) => s.name).join(", "))}">${grid}${ticks}${marks}${hits}</svg>
    <details><summary>${t("Show table")}</summary><div class="table-wrap"><table class="data"><thead><tr><th>${t("Date")}</th>${series.map((s) => `<th>${esc(s.name)}</th>`).join("")}</tr></thead><tbody>${labels.map((l, i) => `<tr><td>${esc(l)}</td>${series.map((s) => `<td>${s.values[i]}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;
}
["pointermove", "click"].forEach((type) => document.addEventListener(type, (e) => {
  const tip = $("#tip"), target = e.target.closest?.("[data-tip]");
  if (!target) { tip.hidden = true; return; }
  tip.textContent = target.dataset.tip; tip.hidden = false;
  tip.style.left = `${Math.max(8, Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${Math.max(8, e.clientY - tip.offsetHeight - 12)}px`;
}));
addEventListener("scroll", () => ($("#tip").hidden = true), { passive: true });

/* ---------- dashboard ---------- */
const shortDate = (iso, opt = { day: "numeric", month: "short" }) => new Date(iso + "T00:00:00Z").toLocaleDateString(lang === "hi" ? "hi-IN" : "en-IN", { ...opt, timeZone: "UTC" });
const orDash = (v, unit) => (v == null ? "–" : `${v} ${unit}`);
function drawPlots() {
  const r = insights.data;
  if (!r || $("#insights").hidden || !$("#ch-trend")) return;
  plot($("#ch-trend"), r.trend.map((d) => shortDate(d.date)), [{ name: t("Reported"), cls: "c1", values: r.trend.map((d) => d.created) }, { name: t("Resolved"), cls: "c3", values: r.trend.map((d) => d.resolved) }]);
  const months = r.monthly.map((m) => shortDate(m.month + "-01", { month: "short", year: "2-digit" }));
  plot($("#ch-month"), months, [{ name: t("Reported"), cls: "c1", values: r.monthly.map((m) => m.reported) }, { name: t("Resolved"), cls: "c3", values: r.monthly.map((m) => m.resolved) }],
    { columns: true, tips: r.monthly.map((m, i) => `${months[i]} · ${t("Reported")}: ${m.reported} · ${t("Resolved")}: ${m.resolved} · ${t("Avg fix time")}: ${orDash(m.avg_days, t("days"))}`) });
}
addEventListener("resize", debounce(drawPlots, 200));

async function loadInsights(quiet = false) {
  const current = latest("insights"), root = $("#insights-body");
  const p = new URLSearchParams({ range: insights.preset });
  if (insights.preset === "custom") {
    p.set("from", $("#d-from").value); p.set("to", $("#d-to").value);
    if (!$("#d-from").value || !$("#d-to").value) return;
  }
  if (!quiet) root.innerHTML = skeleton(6, "card");
  try {
    const [a, s, rec] = await Promise.all([api("/api/analytics?" + p), api("/api/stats"), api("/api/recurring")]);
    if (!current()) return;
    const r = (insights.data = a.report), k = r.kpis, x = r.escalation, top = s.top;
    $("#range-label").textContent = `${shortDate(r.range.start, { day: "numeric", month: "short", year: "numeric" })} – ${shortDate(r.range.end, { day: "numeric", month: "short", year: "numeric" })} · ${r.range.timezone}`;
    const box = (title, body, cls = "", note = "") => `<div class="card chart ${cls}"><h3>${t(title)}</h3>${note ? `<p class="muted">${esc(note)}</p>` : ""}${body}</div>`;
    const maxOpen = Math.max(1, ...r.hotspots.map((z) => z.open));
    const order = ["Hostel A", "Hostel B", "Block C", "Labs", "Classrooms", "Library", "Admin block", "Canteen", "Bus stop", "Other"];
    const spots = r.hotspots.filter((z) => order.indexOf(z.zone) < 7 || z.total).sort((m, n) => order.indexOf(m.zone) - order.indexOf(n.zone));
    const resp = x.departments.filter((d) => d.avg_response_hours != null), solved = x.departments.filter((d) => d.avg_resolution_days != null);
    const moved = x.departments.filter((d) => d.auto_escalations + d.manual_forwards);
    root.innerHTML = `
      ${top ? `<button class="hero-issue" data-open="${top.id}"><span class="tag">${icon("flame")}${t("Most urgent right now")}</span><b>${esc(top.title)}</b><span class="where">${icon("pin")}${esc(top.location)} · ${esc(top.ticket)}</span>
        <span class="nums"><span><strong>${1 + s.merged_reports}</strong>${t("reports")}</span><span><strong>${top.upvotes}</strong>${t("upvotes")}</span><span><strong>${top.age}</strong>${t("days unresolved")}</span></span></button>`
        : emptyState(t("No open issues. Campus is running smoothly."), "", "", "checkc")}
      <div class="kpis seven">${kpi("Total issues", k.total, "list")}${kpi("Open", k.open, "inbox", "danger")}${kpi("In Progress", k.in_progress, "activity", "warn")}${kpi("Resolved", k.resolved, "checkc", "ok")}
        ${kpi("Overdue", k.overdue, "alert", "danger")}${kpi("Average resolution time", orDash(k.avg_resolution_days, t("days")), "timer")}${kpi("Issues fixed this week", k.resolved_week, "trend", "ok")}</div>
      ${alertsHtml(rec)}
      <div class="charts">
        ${box("Issues reported over time", `<div id="ch-trend"></div>`, "wide", r.range.bucket_days > 1 ? "Weekly totals" : "")}
        ${box("Issues by category", hbars(r.by_category.map((c) => ({ label: t(c.category), value: c.total, tip: `${t(c.category)}: ${c.total}, ${c.unresolved} ${t("unresolved")}` }))))}
        ${box("Resolution performance", donut([{ label: t("Resolved on time"), value: r.performance.on_time, cls: "c3", done: true }, { label: t("Resolved late"), value: r.performance.late, cls: "c4", done: true },
          { label: t("Open, within target"), value: r.performance.pending, cls: "c1" }, { label: t("Open, overdue"), value: r.performance.overdue, cls: "c5" }]))}
        ${box("Department-wise distribution", hbars(r.by_department.map((d) => ({ label: d.department, value: d.total, part: 0, tip: `${d.department}: ${d.open} ${t("Open")}, ${d.in_progress} ${t("In Progress")}, ${d.resolved} ${t("Resolved")}` }))))}
        ${box("Monthly resolution trends", `<div id="ch-month"></div>`, "", "Twelve months up to the end of the selected range")}
      </div>
      <div class="section-head"><h2>${t("Campus hotspots")}</h2></div>
      <div class="spots">${spots.map((z) => `<div class="card spot level${z.open ? Math.ceil((z.open / maxOpen) * 3) : 0}">${icon("pin")}<b>${esc(t(z.zone))}</b><div><span><strong>${z.total}</strong>${t("Total")}</span><span><strong>${z.open}</strong>${t("unresolved")}</span></div><i><em style="width:${z.total ? (z.open / z.total) * 100 : 0}%"></em></i></div>`).join("")}</div>
      <div class="section-head"><h2>${t("Departmental accountability")}</h2></div>
      <div class="kpis six">${kpi("Awaiting Coordinator", x.awaiting["1"], "user", "warn")}${kpi("Awaiting HOD", x.awaiting["2"], "users", "warn")}${kpi("Awaiting DN", x.awaiting["3"], "building", "warn")}
        ${kpi("Automatically escalated", x.auto_escalated, "shield", "danger")}${kpi("Exceeded response deadline", x.exceeded, "alert", "danger")}${kpi("Needs intervention", x.intervention, "flame", "danger")}</div>
      <div class="charts">
        ${box("Average response time (hours)", hbars(resp.map((d) => ({ label: d.department, value: d.avg_response_hours, tip: `${d.department}: ${d.avg_response_hours} h from ${d.responses} response(s)` }))), "", "From assignment to first response")}
        ${box("Average resolution time (days)", hbars(solved.map((d) => ({ label: d.department, value: d.avg_resolution_days, tip: `${d.department}: ${d.avg_resolution_days} (${d.resolved} resolved)` })), { tone: "green" }))}
        ${box("Escalation frequency", hbars(moved.map((d) => ({ label: d.department, value: d.auto_escalations + d.manual_forwards, part: d.auto_escalations, tip: `${d.department}: ${d.auto_escalations} ${t("Automatic")}, ${d.manual_forwards} ${t("Manual")}` })), { tone: "stack" }), "", "Red part is automatic")}
        <div class="card chart wide table-wrap"><h3>${t("Department")}</h3><table class="data"><thead><tr><th>${t("Department")}</th><th>Assignments</th><th>${t("Responded")}</th><th>Missed</th><th>Awaiting</th><th>${t("Automatic")}</th><th>${t("Manual")}</th></tr></thead>
          <tbody>${x.departments.map((d) => `<tr><td>${esc(d.department)}</td><td>${d.assignments}</td><td>${d.responses}</td><td>${d.missed}</td><td>${d.awaiting}</td><td>${d.auto_escalations}</td><td>${d.manual_forwards}</td></tr>`).join("")}</tbody></table></div>
      </div>
      <div class="section-head"><h2>Quality</h2><span class="muted">All time</span></div>
      <div class="kpis six">${kpi("SLA met", a.sla_met_pct == null ? "–" : `${a.sla_met_pct}%`, "checkc", "ok")}${kpi("New this week", a.created_week, "plus")}${kpi("Avg rating", a.avg_rating == null ? "–" : `${a.avg_rating} ★`, "star", "warn")}${kpi("Reopened issues", a.reopened, "refresh")}</div>
      <div class="charts">${box("Overdue by category", a.overdue_by_category.length ? hbars(a.overdue_by_category.map((d) => ({ label: t(d.category), value: d.n })), { tone: "red" }) : emptyState(t("Nothing overdue."), "", "", "checkc"))}
        ${box("Average days to fix, by category", hbars(a.resolution_by_category.map((d) => ({ label: t(d.category), value: d.days })), { tone: "green" }))}</div>`;
    drawPlots();
  } catch (err) { if (current()) root.innerHTML = errorState(err.message, "insights"); }
}
PAGES.insights = (quiet) => loadInsights(quiet);
$("#ranges").addEventListener("click", (e) => {
  const b = e.target.closest("[data-range]");
  if (!b) return;
  insights.preset = b.dataset.range;
  $$("#ranges [data-range]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); });
  $("#custom").hidden = insights.preset !== "custom";
  if (insights.preset !== "custom") loadInsights();
});
$("#custom").addEventListener("submit", (e) => { e.preventDefault(); loadInsights(); });
