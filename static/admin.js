/* Campus Admin: Manage Issues, Escalation Settings, QR codes. */
const manage = { page: 1 };
const FILTERS = { q: "#aq", status: "#as", category: "#ac", department: "#ad", priority: "#ap", escalation: "#ae", sort: "#ao" };
const filterParams = () => {
  const p = new URLSearchParams();
  Object.entries(FILTERS).forEach(([k, s]) => $(s).value && p.set(k, $(s).value));
  if ($("#manage").dataset.overdue) p.set("overdue", "1");
  return p;
};
const option = (value, label, selected) => `<option value="${esc(value)}" ${String(value) === String(selected ?? "") ? "selected" : ""}>${esc(label)}</option>`;
const alertsHtml = (rows) => rows.length ? `<div class="insight"><h3>${icon("alert")}${t("Recurring problems")}</h3><div>${rows.map((a) =>
  `<button data-recurring="${esc(a.category)}|${esc(a.location)}"><b>${a.count}×</b><span><strong>${esc(t(a.category))} · ${esc(a.location)}</strong>${esc(a.message)}</span></button>`).join("")}</div></div>` : "";

function adminCard(i, open = false) {
  const closed = !!i.merged_ticket;
  return `<article class="card admin-card ${slug(i.status)}" id="adm-${i.id}">
    <div class="admin-main">
      <div class="admin-info">
        <div class="badges">${statusBadges(i)}${i.esc_level ? badge(`${t(LEVELS[i.esc_level])}: ${i.esc_assignee || t("Post vacant")}`, "soft") : ""}</div>
        <h3><button class="titlelink" data-open="${i.id}">${esc(i.title)}</button></h3>
        <span class="ticket">${esc(i.ticket)}</span>
        <div class="metas">${meta("pin", i.location)}${meta("tag", t(i.category))}${meta("user", i.author === "Anonymous" ? t("Anonymous") : i.author)}${meta("up", `${i.upvotes} ${t("upvotes")}`)}
          ${meta("activity", `${t("priority score")}: ${Math.max(i.priority, 0)}`)}${meta("timer", `${t("Target")}: ${fmtDate(i.due_at)}`)}</div>
      </div>
      <form class="controls" data-id="${i.id}" data-dept="${esc(i.department)}">
        <label><span>${t("Status")}</span><select name="status" ${closed ? "disabled" : ""}>${STATUSES.map((s) => option(s, t(s), i.status)).join("")}</select></label>
        <label><span>${t("Department")}</span><select name="department">${i.department ? "" : option("", "–", "")}${departments.map((d) => option(d, d, i.department)).join("")}</select></label>
        <label><span>${t("Estimated days")}</span><input name="due_days" type="number" min="1" max="60" inputmode="numeric" placeholder="1–60"></label>
        <label class="wide"><span>${t("Administrative remarks")}</span><textarea name="remark" rows="2" maxlength="300">${esc(i.remark)}</textarea></label>
        <label class="wide handnote" hidden><span>${t("Handover note for the new department (optional)")}</span><textarea name="handover_note" rows="2" maxlength="1000"></textarea></label>
        <p class="msg wide" role="status"></p>
        <div class="row wide"><button class="btn primary">${icon("save")}${t("Save")}</button><button type="button" class="btn" data-dups="${i.id}">${icon("copy")}${t("Find duplicates")}</button></div>
      </form>
    </div>
    <div class="dup-list" id="dup-${i.id}" aria-live="polite"></div>
    <details class="more-info" ${open ? "open" : ""}><summary>${icon("down")}<span>${t("More details")}</span></summary>
      <div class="more-body"><p>${esc(i.description)}</p>${i.photo ? `<a href="${esc(i.photo)}" target="_blank" rel="noopener"><img class="thumb" src="${esc(i.photo)}" alt="${t("Photo")}" loading="lazy"></a>` : ""}
        <div class="metas">${meta("calendar", `${t("Reported on")}: ${fmtDate(i.created_at, true)}`)}${i.esc_deadline ? `<span>${icon("clock")}${t("Deadline")}: ${fmtDate(i.esc_deadline, true)} ${i.intervention ? "" : countdown(i.esc_deadline)}</span>` : ""}
          ${i.resolved_at ? meta("checkc", `${t("Resolved")}: ${fmtDate(i.resolved_at, true)}`) : ""}${i.rating ? `<span><span class="stars">${stars(i.rating)}</span> ${esc(i.feedback)}</span>` : ""}</div>
        <button type="button" class="btn sm" data-open="${i.id}">${icon("history")}${t("Full history")}</button></div>
    </details>
  </article>`;
}

async function loadManageHead() {
  const current = latest("manage-head");
  try {
    const [s, rec] = await Promise.all([api("/api/stats"), api("/api/recurring")]);
    if (!current()) return;
    const tile = (label, value, name, tone, filter) => kpi(label, value, name, tone, `data-kpi="${filter}"`);
    $("#a-kpis").innerHTML = tile("Total issues", s.total, "list", "", "") + tile("Open", s.status.Open || 0, "inbox", "danger", "Open") +
      tile("In Progress", s.status["In Progress"] || 0, "activity", "warn", "In Progress") + tile("Resolved", s.status.Resolved || 0, "checkc", "ok", "Resolved") +
      tile("Overdue", s.overdue, "alert", "danger", "overdue");
    $("#a-alerts").innerHTML = alertsHtml(rec);
  } catch (err) { if (current()) toast(err.message, "error"); }
}
async function loadManageList(quiet = false) {
  const current = latest("manage"), list = $("#a-panel"), p = filterParams();
  manage.q = $("#aq").value;
  if (!quiet) list.innerHTML = skeleton(3, "card");
  $("#export").href = "/api/export.csv?" + p;
  p.set("page", manage.page); p.set("per_page", 10);
  try {
    const r = await api("/api/issues?" + p);
    if (!current()) return;
    if (manage.page > r.pages) { manage.page = r.pages; return loadManageList(true); }
    // keep cards that were expanded open after a refresh
    const open = new Set($$(".more-info[open]", list).map((d) => d.closest("article").id));
    list.innerHTML = r.items.map((i) => adminCard(i, open.has(`adm-${i.id}`))).join("") || emptyState(t("No issues match your filters."), "", "", "search");
    $("#a-count").textContent = plural(r.total, "issue") + ($("#manage").dataset.overdue ? ` · ${t("Overdue")}` : "");
    pager($("#a-pager"), r.page, r.pages, "manage");
  } catch (err) { if (current()) list.innerHTML = errorState(err.message, "manage"); }
}
PAGES.manage = (quiet) => {
  const select = $("#ad"), chosen = select.value;
  select.innerHTML = `<option value="">${t("All departments")}</option>` + departments.map((d) => option(d, d, chosen)).join("");
  loadManageHead(); loadManageList(quiet);
};
const refilter = () => { manage.page = 1; loadManageList(); };
$("#aq").addEventListener("input", debounce(() => $("#aq").value !== manage.q && refilter()));
Object.values(FILTERS).slice(1).forEach((s) => $(s).addEventListener("change", () => { if (s === "#as") delete $("#manage").dataset.overdue; refilter(); }));
$("#a-clear").onclick = () => { Object.values(FILTERS).forEach((s) => ($(s).value = s === "#ao" ? "priority" : "")); delete $("#manage").dataset.overdue; refilter(); };

$("#a-panel").addEventListener("change", (e) => {
  const form = e.target.closest(".controls");
  if (form && e.target.name === "department") $(".handnote", form).hidden = e.target.value === form.dataset.dept;
});
$("#a-panel").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target, id = form.dataset.id, msg = $(".msg", form), data = Object.fromEntries(new FormData(form));
  if (!data.due_days) delete data.due_days; else data.due_days = +data.due_days;
  if (!data.department) delete data.department;
  await busy(e.submitter || $(".primary", form), "Saving", async () => {
    try {
      await api("/api/issues/" + id, "PATCH", data);
      const fresh = await api("/api/issues/" + id);
      const el = $("#adm-" + id), expanded = $(".more-info", el).open;
      el.outerHTML = adminCard(fresh, expanded);
      $(`#adm-${id} .controls .msg`).className = "msg wide ok";
      $(`#adm-${id} .controls .msg`).textContent = `${t("Changes saved.")}`;
      toast(`${fresh.ticket}: ${t("Changes saved.")}`, "success");
      loadManageHead(); pollNotifications();
    } catch (err) { msg.className = "msg wide err"; msg.textContent = err.message; toast(err.message, "error"); }
  });
});

document.addEventListener("click", async (e) => {
  const tile = e.target.closest("[data-kpi]");
  if (tile) {
    const v = tile.dataset.kpi;
    $("#a-clear").click();
    if (v === "overdue") $("#manage").dataset.overdue = "1"; else $("#as").value = v;
    refilter();
  }
  const rec = e.target.closest("#manage [data-recurring]");
  if (rec) { const [category, place] = rec.dataset.recurring.split("|"); $("#a-clear").click(); $("#ac").value = category; $("#aq").value = place; refilter(); }
  const page = e.target.closest("[data-page]");
  if (page) {
    const [name, n] = page.dataset.page.split(":");
    if (name === "manage") { manage.page = +n; loadManageList(); } else { queue.page = +n; loadQueue(); }
    scrollTo({ top: 0, behavior: "smooth" });
  }
  const dups = e.target.closest("[data-dups]");
  if (dups) {
    const id = dups.dataset.dups, box = $("#dup-" + id);
    await busy(dups, "Search", async () => {
      try {
        const r = await api(`/api/issues/${id}/duplicates`);
        box.innerHTML = r.length ? r.map((x) => `<div><span><button class="titlelink" data-open="${x.id}">${esc(x.title)}</button> <small>${esc(x.ticket)} · ${t(x.status)} · ${x.upvotes} ${t("upvotes")} · ${Math.round(x.score * 100)}% match</small></span>
          <button class="btn sm" data-merge-src="${id}" data-merge-dst="${x.id}" data-ticket="${esc(x.ticket)}">${icon("merge")}${t("Merge this issue into")} ${esc(x.ticket)}</button></div>`).join("")
          : `<div class="none">${icon("checkc")}${t("No likely duplicates found.")}</div>`;
      } catch (err) { toast(err.message, "error"); }
    });
  }
  const merge = e.target.closest("[data-merge-src]");
  if (merge && confirm(`${t("Merge duplicate issues into one ticket?")} (${merge.dataset.ticket})`)) {
    await busy(merge, "Saving", async () => {
      try { await api(`/api/issues/${merge.dataset.mergeSrc}/merge`, "POST", { into: +merge.dataset.mergeDst }); toast(t("Merged."), "success"); PAGES.manage(); }
      catch (err) { toast(err.message, "error"); }
    });
  }
});

/* ---------- escalation settings ---------- */
const POSTS = [["coordinator", "Department Coordinator"], ["hod", "HOD"], ["dn", "DN"]];
function departmentForm(d, s, open) {
  const posts_ = POSTS.map(([key, label]) => `<fieldset><legend>${t(label)}</legend>
    <label><span>Person</span><select name="${key}_id"><option value="">— ${t("Post vacant")} —</option>${s.staff.filter((u) => u.role === key).map((u) => option(u.id, `${u.name} (${u.email})`, d[`${key}_id`])).join("")}</select></label>
    <label><span>Escalation duration (days)</span><input type="number" min="1" max="60" name="${key}_days" value="${d[`${key}_days`] ?? ""}" placeholder="Default: ${s.settings.default_days}"></label>
    <label class="switchline"><input type="checkbox" name="${key}_active" ${d[`${key}_active`] ? "checked" : ""}><span>Active assignment</span></label></fieldset>`).join("");
  const warn = POSTS.some(([k]) => !d[`${k}_id`] || !d[`${k}_active`]);
  return `<details class="card dept" data-dept="${esc(d.name)}" ${open ? "open" : ""}><summary><span>${icon("building")}<b>${esc(d.name)}</b></span><span>${warn ? badge("Incomplete hierarchy", "late") : badge("Configured", "Resolved")} ${badge(`${d.open_count} open`, "soft")} ${icon("down")}</span></summary>
    <form class="dept-form"><div class="posts">${posts_}</div>
      <div class="row"><label class="switchline"><input type="checkbox" name="notify_email" ${d.notify_email ? "checked" : ""}><span>Email notifications (needs SMTP)</span></label>
        <label class="switchline"><input type="checkbox" name="notify_warnings" ${d.notify_warnings ? "checked" : ""}><span>Deadline reminders</span></label>
        <label class="switchline"><input type="checkbox" name="apply_open"><span>Also apply new durations to open timers</span></label></div>
      <p class="msg" role="status"></p><button class="btn primary">${icon("save")}${t("Save")}</button></form></details>`;
}
async function loadSettings(quiet = false) {
  const current = latest("settings"), root = $("#settings-body");
  if (!quiet) root.innerHTML = skeleton(4, "card");
  try {
    const s = await api("/api/escalation/settings");
    if (!current()) return;
    departments = s.departments.map((d) => d.name);
    const open = new Set($$("details.dept[open]", root).map((d) => d.dataset.dept));
    root.innerHTML = `
      <div class="cols">
        <form class="card" id="global-form"><h3>${icon("timer")}Timers and timezone</h3>
          <div class="fields"><label><span>Default duration (calendar days)</span><input type="number" name="default_days" min="1" max="60" required value="${s.settings.default_days}"></label>
          <label><span>Reminder before deadline (hours)</span><input type="number" name="warn_hours" min="1" max="168" required value="${s.settings.warn_hours}"></label>
          <label class="wide"><span>University timezone</span><input name="timezone" required value="${esc(s.settings.timezone)}"></label></div>
          <label class="switchline"><input type="checkbox" name="apply_open"><span>Also apply to open timers (never less than 24 hours from now)</span></label>
          <p class="msg" role="status"></p><div class="row"><button class="btn primary">${icon("save")}${t("Save")}</button><button type="button" class="btn" id="run-now">${icon("refresh")}Run escalation check now</button></div></form>
        <form class="card" id="routing-form"><h3>${icon("route")}Category routing</h3><p class="muted">New reports go to this department's coordinator.</p>
          <div class="fields">${s.categories.map((c) => `<label><span>${esc(t(c))}</span><select name="${esc(c)}">${departments.map((d) => option(d, d, s.routing[c])).join("")}</select></label>`).join("")}</div>
          <p class="msg" role="status"></p><button class="btn primary">${icon("save")}${t("Save")}</button></form>
      </div>
      <div class="section-head"><h2>Department hierarchy</h2><form id="dept-add" class="row"><input name="name" maxlength="40" required placeholder="New department name" aria-label="New department name"><button class="btn">${icon("plus")}Add department</button></form></div>
      <div class="dept-list">${s.departments.map((d) => departmentForm(d, s, open.has(d.name))).join("")}</div>
      <div class="section-head"><h2>Authority accounts</h2></div>
      <form class="card" id="staff-form"><h3>${icon("users")}Add an account</h3><div class="fields four">
        <label><span>${t("Full name")}</span><input name="name" maxlength="60" required></label><label><span>${t("Email")}</span><input name="email" type="email" maxlength="120" required></label>
        <label><span>${t("Password")} (8+)</span><input name="password" type="password" minlength="8" required autocomplete="new-password"></label>
        <label><span>Role</span><select name="role">${POSTS.map(([k, l]) => option(k, t(l))).join("")}</select></label></div><p class="msg" role="status"></p><button class="btn primary">${icon("plus")}Create account</button></form>
      <div class="card table-wrap">${s.staff.length ? `<table class="data"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Reset password</th></tr></thead><tbody>${s.staff.map((u) =>
        `<tr><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td>${esc(t(POSTS.find((p) => p[0] === u.role)[1]))}</td><td><form class="reset row" data-id="${u.id}"><input type="password" name="password" minlength="8" required placeholder="New password" aria-label="New password for ${esc(u.name)}" autocomplete="new-password"><button class="btn sm">Reset</button></form></td></tr>`).join("")}</tbody></table>`
        : emptyState("No authority accounts yet.", "Create accounts above, then assign them to departments.", "", "users")}</div>
      <div class="section-head"><h2>Configuration audit log</h2></div>
      <div class="card table-wrap">${s.audit.length ? `<table class="data"><thead><tr><th>When</th><th>By</th><th>What</th><th>Change</th></tr></thead><tbody>${s.audit.map((a) => `<tr><td>${fmtDate(a.created_at, true)}</td><td>${esc(a.actor)}</td><td>${esc(a.target)}</td><td>${esc(a.change)}</td></tr>`).join("")}</tbody></table>` : emptyState("No changes recorded yet.", "", "", "history")}</div>`;
  } catch (err) { if (current()) root.innerHTML = errorState(err.message, "settings"); }
}
PAGES.settings = (quiet) => loadSettings(quiet);
async function saveSettings(form, button, work) {
  const msg = $(".msg", form);
  await busy(button, "Saving", async () => {
    try {
      const r = await work();
      await loadSettings(true); // redraw first, so nothing typed after the confirmation can be wiped
      toast(`${t("Changes saved.")}${r?.rescheduled ? ` ${r.rescheduled} timer(s) updated.` : ""}`, "success");
    }
    catch (err) { if (msg) { msg.className = "msg err"; msg.textContent = err.message; } toast(err.message, "error"); }
  });
}
$("#settings-body").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target, button = e.submitter || $("button", form), data = Object.fromEntries(new FormData(form));
  if (form.id === "global-form") saveSettings(form, button, () => api("/api/escalation/settings", "PUT", { ...data, apply_open: "apply_open" in data }));
  else if (form.id === "routing-form") saveSettings(form, button, () => api("/api/escalation/routing", "PUT", data));
  else if (form.id === "dept-add") saveSettings(form, button, () => api("/api/escalation/departments", "POST", data));
  else if (form.id === "staff-form") saveSettings(form, button, () => api("/api/escalation/staff", "POST", data));
  else if (form.classList.contains("reset")) saveSettings(form, button, () => api("/api/escalation/staff/" + form.dataset.id, "PATCH", data));
  else if (form.classList.contains("dept-form")) {
    $$("input[type=checkbox]", form).forEach((c) => (data[c.name] = c.checked));
    saveSettings(form, button, () => api("/api/escalation/departments/" + encodeURIComponent(form.closest("[data-dept]").dataset.dept), "PUT", data));
  }
});
$("#settings-body").addEventListener("click", (e) => {
  const button = e.target.closest("#run-now");
  if (!button) return;
  busy(button, "Saving", async () => {
    try { const r = await api("/api/escalation/run", "POST"); toast(`Escalated: ${r.escalated} · Intervention: ${r.intervention} · Reminders: ${r.warnings}`, "success"); pollNotifications(); }
    catch (err) { toast(err.message, "error"); }
  });
});

/* ---------- QR codes ---------- */
let qrLocations = null;
async function renderQr() {
  try {
    qrLocations ??= await api("/api/locations");
    $("#qr-grid").innerHTML = qrLocations.map((l) => `<div class="qr"><img src="/api/qr?location=${encodeURIComponent(l)}" alt="QR code for ${esc(l)}" loading="lazy"><b>${esc(l)}</b><small>${t("Scan to report an issue")}</small></div>`).join("");
  } catch (err) { $("#qr-grid").innerHTML = errorState(err.message, "qr"); }
}
PAGES.qr = renderQr;
$("#qr-grid").addEventListener("error", (e) => { if (e.target.tagName === "IMG") e.target.alt = "QR unavailable: install the 'qrcode' package"; }, true);
$("#qr-add").onclick = () => { const v = $("#qr-custom").value.trim(); if (v && qrLocations) { qrLocations.push(v); $("#qr-custom").value = ""; renderQr(); } };
$("#qr-print").onclick = () => window.print();
