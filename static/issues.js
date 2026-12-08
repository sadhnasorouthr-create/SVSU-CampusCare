/* Student pages: Issues, My Issues, Report Issue. */
const browse = { page: 1, pages: 1 }, mine = { page: 1, pages: 1 };

const progress = (i) => {
  const at = i.status === "Resolved" ? 2 : i.status === "In Progress" ? 1 : 0;
  return `<ol class="progress" aria-label="${t("Status")}: ${t(i.status)}">${STATUSES.map((s, n) =>
    `<li class="${n < at || at === 2 ? "done" : n === at ? "now" : ""}"><i>${n < at || at === 2 ? icon("check") : n + 1}</i><span>${t(s)}</span></li>`).join("")}</ol>`;
};
const voteButton = (i) => `<button class="vote ${i.voted ? "voted" : ""}" data-vote="${i.id}" ${i.can_vote ? "" : "disabled"}
  aria-label="${t("Upvote")} (${i.upvotes})" aria-pressed="${i.voted}">${icon("up")}<b>${i.upvotes}</b></button>`;

function card(i) {
  return `<article class="card issue ${slug(i.status)}">
    <div class="issue-top"><div class="badges">${statusBadges(i)}</div>${voteButton(i)}</div>
    <button class="issue-open" data-open="${i.id}">
      <h3>${esc(i.title)}</h3>
      <span class="ticket">${esc(i.ticket)}</span>
      <span class="metas">${meta("pin", i.location)}${meta("tag", t(i.category))}${meta("user", i.author === "Anonymous" ? t("Anonymous") : i.author)}${meta("calendar", fmtDate(i.created_at))}</span>
      <span class="desc">${esc(i.description)}</span>
      ${i.photo ? `<img class="thumb" src="${esc(i.photo)}" alt="" loading="lazy">` : ""}
      ${i.remark ? `<span class="remark">${icon("message")}<span>${esc(i.remark)}</span></span>` : ""}
    </button>
    ${progress(i)}
  </article>`;
}

/* ---------- Issues ---------- */
async function loadIssues(reset = true, quiet = false) {
  if (reset) browse.page = 1;
  const current = latest("browse"), list = $("#list");
  browse.q = $("#q").value;
  if (reset && !quiet) list.innerHTML = skeleton(4, "card");
  const p = new URLSearchParams({ q: $("#q").value, category: $("#fc").value, status: $("#fs").value, sort: $("#fo").value, page: browse.page, per_page: 10 });
  try {
    const r = await api("/api/issues?" + p);
    if (!current()) return;
    browse.pages = r.pages;
    const html = r.items.map(card).join("");
    const filtered = $("#q").value || $("#fc").value || $("#fs").value;
    if (reset) list.innerHTML = html || emptyState(t("No issues match your filters."), "", filtered ? `<button class="btn" id="clear-filters">${t("Clear filters")}</button>` : "", "search");
    else list.insertAdjacentHTML("beforeend", html);
    $("#count").textContent = plural(r.total, "issue");
    $("#more").hidden = browse.page >= browse.pages;
  } catch (err) { if (current()) { list.innerHTML = errorState(err.message, "browse"); $("#more").hidden = true; } }
}
PAGES.browse = (quiet) => { loadIssues(true, quiet); if ($("#overview").open) loadOverview(); };
$("#more").onclick = () => busy($("#more"), "Load more", async () => { browse.page++; await loadIssues(false); });
// skip the delayed search if a filter change has already loaded this exact text
$("#q").addEventListener("input", debounce(() => $("#q").value !== browse.q && loadIssues()));
["#fc", "#fs", "#fo"].forEach((s) => $(s).addEventListener("change", () => loadIssues()));

/* ---------- campus overview: most urgent, totals, map, categories, leaderboard ---------- */
const ZONE_POS = { "Hostel A": [20, 20, 150, 90], "Hostel B": [190, 20, 150, 90], "Block C": [360, 20, 220, 90], "Labs": [20, 135, 150, 80], "Classrooms": [190, 135, 150, 80],
  "Library": [360, 135, 100, 80], "Admin block": [480, 135, 100, 80], "Canteen": [20, 240, 170, 70], "Bus stop": [210, 240, 130, 70], "Other": [360, 240, 220, 70] };
const ZONE_Q = { "Hostel A": "hostel a", "Hostel B": "hostel b", "Block C": "block c", "Labs": "lab", "Classrooms": "room", "Library": "library", "Canteen": "canteen", "Bus stop": "bus", "Admin block": "admin", "Other": "" };
function renderMap(zones) {
  const shown = zones.filter((z) => z.zone !== "Other" || z.total);
  const max = Math.max(1, ...shown.map((z) => z.open));
  const rects = shown.map((z) => {
    const [x, y, w, h] = ZONE_POS[z.zone], b = z.open === 0 ? 0 : Math.min(4, Math.ceil((z.open / max) * 4));
    return `<g class="zone heat${b + 1}" data-zone="${esc(z.zone)}" tabindex="0" role="button" aria-label="${esc(t(z.zone))}: ${z.open} ${t("Open issues")}">
      <title>${esc(t(z.zone))}: ${z.open} / ${z.total}</title><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="12"/>
      <text x="${x + 12}" y="${y + 26}">${esc(t(z.zone))}</text><text class="n" x="${x + 12}" y="${y + 48}">${z.open} ${t("Open").toLowerCase()} · ${z.total}</text></g>`;
  }).join("");
  $("#map").innerHTML = `<svg class="map" viewBox="0 0 600 330" role="group" aria-label="${t("Campus hotspots")}"><path class="road" d="M10 122 H590 M10 227 H590"/>${rects}</svg>`;
}
async function loadOverview() {
  const current = latest("overview");
  try {
    const [s, zones, lb] = await Promise.all([api("/api/stats"), api("/api/hotspots"), api("/api/leaderboard")]);
    if (!current()) return;
    $("#stats").innerHTML = [kpi("Total", s.total, "list"), kpi("Open", s.status.Open || 0, "inbox", "danger"), kpi("In Progress", s.status["In Progress"] || 0, "activity", "warn"),
      kpi("Resolved", s.status.Resolved || 0, "checkc", "ok"), kpi("Overdue", s.overdue, "alert", "danger"),
      kpi("Avg fix time", s.avg_resolution_days == null ? "–" : `${s.avg_resolution_days} ${t("days")}`, "timer"), kpi("Fixed this week", s.resolved_week, "trend", "ok")].join("");
    const top = s.top;
    $("#top").innerHTML = top
      ? `<button class="spotlight" data-open="${top.id}"><small>${icon("flame")}${t("Most urgent right now")}</small><b>${esc(top.title)}</b><span>${top.upvotes} ${t("upvotes")} · ${plural(top.age, "day")} · ${esc(top.location)}</span></button>`
      : emptyState(t("No open issues. Campus is running smoothly."), "", "", "checkc");
    renderMap(zones);
    $("#chart").innerHTML = hbars(Object.entries(s.category).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: t(k), value: v })));
    $("#lb").innerHTML = lb.top.map((p) => `<li><span class="rank">${p.rank}</span><div><b>${esc(p.name)}</b><small>${p.reports} ${t("reports")}</small>${p.badges.map((b) => `<span class="chip">${esc(b)}</span>`).join("")}</div><b>${p.points} ${t("pts")}</b></li>`).join("")
      || `<li>${t("No data yet.")}</li>`;
    $("#me-badges").innerHTML = lb.me ? `<span class="chip">${t("You")}: #${lb.me.rank} · ${lb.me.points} ${t("pts")}</span>${lb.me.badges.map((b) => `<span class="chip">${esc(b)}</span>`).join("")}` : "";
  } catch (err) { if (current()) toast(err.message, "error"); }
}
$("#overview").addEventListener("toggle", () => { if ($("#overview").open) loadOverview(); });

/* ---------- My Issues ---------- */
async function loadMine(reset = true, quiet = false) {
  if (reset) mine.page = 1;
  const current = latest("mine"), list = $("#mine-list");
  if (reset && !quiet) list.innerHTML = skeleton(2, "card");
  try {
    const p = new URLSearchParams({ mine: 1, sort: "new", page: mine.page, per_page: 10, status: $("#ms").value });
    const r = await api("/api/issues?" + p);
    if (!current()) return;
    mine.pages = r.pages;
    const html = r.items.map(card).join("");
    if (reset) list.innerHTML = html || ($("#ms").value ? emptyState(t("No issues match your filters."), "", "", "search")
      : emptyState(t("You have not reported anything yet. Use Report issue to start."), "", `<button class="btn primary" data-go="report">${icon("plus")}${t("Report issue")}</button>`));
    else list.insertAdjacentHTML("beforeend", html);
    $("#mine-count").textContent = plural(r.total, "issue");
    $("#mine-more").hidden = mine.page >= mine.pages;
  } catch (err) { if (current()) list.innerHTML = errorState(err.message, "mine"); }
}
PAGES.mine = (quiet) => loadMine(true, quiet);
$("#ms").addEventListener("change", () => loadMine());
$("#mine-more").onclick = () => busy($("#mine-more"), "Load more", async () => { mine.page++; await loadMine(false); });

/* ---------- voting and shared clicks ---------- */
async function castVote(button) {
  const id = button.dataset.vote || button.dataset.up;
  if (button.disabled) return;
  button.disabled = true;
  try {
    const r = await api(`/api/issues/${id}/upvote`, "POST");
    // update every copy of this button in place, without reloading the list
    $$(`[data-vote="${id}"]`).forEach((b) => { b.classList.add("voted", "pop"); b.disabled = true; b.setAttribute("aria-pressed", "true"); $("b", b).textContent = r.upvotes; });
    toast(r.added ? t("Upvote") + " ✓" : t("You already backed this issue"), "success");
  } catch (err) { button.disabled = false; toast(err.message, "error"); }
}
document.addEventListener("click", (e) => {
  const vote = e.target.closest("[data-vote], [data-up]");
  if (vote) return castVote(vote);
  const go = e.target.closest("[data-go]");
  if (go) { if ($("#dlg").open) $("#dlg").close(); return goTo(go.dataset.go); }
  const zone = e.target.closest(".zone");
  if (zone) { $("#q").value = ZONE_Q[zone.dataset.zone] ?? ""; loadIssues(); $("#list").scrollIntoView({ behavior: "smooth", block: "start" }); }
  if (e.target.closest("#clear-filters")) { ["#q", "#fc", "#fs"].forEach((s) => ($(s).value = "")); loadIssues(); }
});

/* ---------- Report Issue ---------- */
const FIELDS = ["#r-title", "#r-desc", "#r-cat", "#r-loc"];
let catTouched = false, lastSuggest = null, submitKey = null, sending = false, forceNew = false, previewUrl = "";
const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);
const reportMsg = (html, cls = "") => { $("#r-msg").className = `msg ${cls}`; $("#r-msg").innerHTML = html; };

function invalid(selector, message = "") {
  const field = $(selector).closest(".field");
  field.classList.toggle("bad", !!message);
  $(".field-err", field).textContent = message;
  $(selector).setAttribute("aria-invalid", String(!!message));
}
const runSuggest = debounce(async () => {
  const title = $("#r-title").value.trim(), description = $("#r-desc").value.trim(), current = latest("suggest");
  if (title.length < 6) { $("#suggest").innerHTML = ""; $("#dupes").innerHTML = ""; return; }
  try {
    const qs = new URLSearchParams({ title, description });
    const [s, d] = await Promise.all([api("/api/suggest?" + qs), api("/api/similar?" + qs)]);
    if (!current()) return;
    lastSuggest = s;
    if (s && !catTouched) $("#r-cat").value = s.category;
    $("#suggest").innerHTML = s ? `<span>${t("Suggested category")}: <b>${esc(t(s.category))}</b>${s.urgency === "high" ? ` · <b>${t("Urgent")}</b> (${t("Looks urgent because of")} ${esc(s.urgent_reasons.join(", "))})` : ""}</span>
      ${$("#r-cat").value !== s.category ? `<button type="button" class="btn sm" id="sug-apply">${t("Apply")}</button>` : ""}` : "";
    $("#dupes").innerHTML = d.length ? `<b>${t("Already reported? Upvote it from Issues instead:")}</b>` + d.map((x) =>
      `<div><span>${esc(x.title)} <small>(${esc(x.ticket)}, ${x.upvotes} ${t("upvotes")})</small></span>${user.role === "student" ? `<button type="button" class="btn sm" data-up="${x.id}">${icon("up")}${t("Upvote")}</button>` : ""}</div>`).join("") : "";
  } catch { /* suggestions are optional */ }
}, 350);
FIELDS.forEach((s) => $(s).addEventListener("input", () => { submitKey = null; forceNew = false; invalid(s); if (s === "#r-title" || s === "#r-desc") runSuggest(); }));
$("#r-cat").addEventListener("change", () => (catTouched = true));

function setPhoto(file) {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = "";
  invalid("#r-photo");
  if (file && (file.size > 3 * 1024 * 1024 || !/^image\/(png|jpe?g|gif|webp)$/.test(file.type))) {
    invalid("#r-photo", file.size > 3 * 1024 * 1024 ? t("Photo must be under 3 MB.") : t("PNG, JPG, GIF or WebP up to 3 MB"));
    file = null;
  }
  if (!file) $("#r-photo").value = "";
  else { previewUrl = URL.createObjectURL(file); $("#r-prev").src = previewUrl; $("#r-file").textContent = `${file.name} · ${(file.size / 1024).toFixed(0)} KB`; }
  $("#r-prevbox").hidden = !file; $("#drop").hidden = !!file;
}
$("#r-photo").addEventListener("change", () => { submitKey = null; setPhoto($("#r-photo").files[0]); });
$("#r-remove").onclick = () => { submitKey = null; setPhoto(null); };
["dragover", "dragleave", "drop"].forEach((type) => $("#drop").addEventListener(type, (e) => {
  e.preventDefault(); $("#drop").classList.toggle("over", type === "dragover");
  if (type === "drop" && e.dataTransfer.files[0]) { $("#r-photo").files = e.dataTransfer.files; submitKey = null; setPhoto(e.dataTransfer.files[0]); }
}));

/* XMLHttpRequest, because fetch cannot report upload progress */
function upload(url, data, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url); x.setRequestHeader("X-CSRF-Token", csrf); x.timeout = 120000;
    x.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    x.onload = () => {
      let body = null;
      try { body = JSON.parse(x.responseText); } catch { /* not JSON */ }
      if (x.status === 401) showAuth();
      x.status < 300 && body ? resolve(body) : reject(new Error(body?.error || t("Something went wrong.")));
    };
    x.onerror = x.ontimeout = () => reject(new Error(t("Network error. Check your connection.")));
    x.send(data);
  });
}
function resetReport() {
  $("#report-form").reset(); setPhoto(null); FIELDS.forEach((s) => invalid(s));
  catTouched = false; submitKey = null; forceNew = false; $("#dupes").innerHTML = ""; $("#suggest").innerHTML = ""; reportMsg("");
  $("#success").hidden = true; $("#report-body").hidden = false;
}
$("#report-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (sending) return; // one submission at a time
  const missing = FIELDS.filter((s) => !$(s).value.trim());
  FIELDS.forEach((s) => invalid(s, missing.includes(s) ? t("This field is required.") : ""));
  if (missing.length) return $(missing[0]).focus();
  sending = true; submitKey ??= newKey();
  const fd = new FormData();
  [["title", "#r-title"], ["category", "#r-cat"], ["location", "#r-loc"], ["description", "#r-desc"]].forEach(([k, s]) => fd.append(k, $(s).value));
  fd.append("anonymous", $("#r-anon").checked ? "1" : ""); fd.append("submit_key", submitKey);
  if (forceNew) fd.append("force", "1");
  const file = $("#r-photo").files[0];
  if (file) fd.append("photo", file);
  $("#upload").hidden = false; $("#upload i").style.width = "0%"; reportMsg("");
  try {
    await busy($("#r-go"), "Submitting", async () => {
      const r = await upload("/api/issues", fd, (p) => { $("#upload i").style.width = p + "%"; $("#upload span").textContent = `${t(p < 100 ? "Uploading" : "Submitting")} ${p}%`; });
      if (r.merged) {
        reportMsg(`<b>${t(r.already_voted ? "You already backed this issue" : "Already reported, your +1 is added")}</b><br>${esc(r.title)} <small>(${esc(r.ticket)} · ${r.upvotes} ${t("upvotes")} · ${esc(t(r.status))})</small>
          <div class="row"><button type="button" class="btn sm primary" data-open="${r.id}">${t("Track this issue")}</button><button type="button" class="btn sm" id="r-force">${t("This is a different issue, report separately")}</button></div>`, "merged");
        return;
      }
      resetReport();
      $("#report-body").hidden = true; $("#success").hidden = false;
      $("#success").innerHTML = `<div class="tick">${icon("check")}</div><h2>${t("Issue submitted")}</h2>
        <p>${t("Ticket ID")}</p><button class="ticket big" data-copy="${esc(r.ticket)}" aria-label="${t("Copy ticket ID")}">${esc(r.ticket)}${icon("copy")}</button>
        <p>${t("Sent to")}: <b>${esc(r.department)}</b> · ${t("Target fix")}: <b>${r.due_days} ${t("days")}</b>${r.urgency === "high" ? ` · ${badge(t("Urgent"), "urgent")}` : ""}</p>
        <div class="row center"><a class="btn primary" href="/?ticket=${esc(r.ticket)}" data-open="${r.id}">${icon("route")}${t("Track this issue")}</a><button class="btn" id="r-again">${t("Report another")}</button></div>`;
      $("#success").scrollIntoView({ block: "center" });
      pollNotifications();
    });
  } catch (err) { reportMsg(esc(err.message), "err"); toast(err.message, "error"); }
  finally { sending = false; $("#upload").hidden = true; }
});
PAGES.report = () => { if (!$("#success").hidden) resetReport(); };
document.addEventListener("click", (e) => {
  if (e.target.closest("#sug-apply") && lastSuggest) { $("#r-cat").value = lastSuggest.category; catTouched = true; submitKey = null; runSuggest(); }
  if (e.target.closest("#r-force")) { forceNew = true; submitKey = null; $("#report-form").requestSubmit(); }
  if (e.target.closest("#r-again")) resetReport();
  const copy = e.target.closest("[data-copy]");
  if (copy) navigator.clipboard?.writeText(copy.dataset.copy).then(() => toast(t("Copied"), "success"), () => {});
});
