/* Issue detail dialog: resolution status, escalation tracker, handover timeline, authority actions, feedback. */
const STATE = { awaiting: ["Awaiting Response", "orange"], responded: ["Responded", "green"], forwarded: ["Forwarded", "green"], escalated: ["Escalated", "red"],
  completed: ["Completed", "green"], overdue: ["Overdue response", "red"], upcoming: ["Upcoming", "gray"], not_needed: ["Not needed", "gray"],
  reassigned: ["Reassigned", "gray"], replaced: ["Reassigned", "gray"], merged: ["Merged", "gray"] };
const stars = (n) => "★".repeat(n) + "☆".repeat(5 - n);
let openId = null;

function resolutionSteps(i) {
  const started = i.started || i.status === "In Progress" || i.events.some((e) => e.status === "In Progress");
  const done = [true, !!i.department, started && i.status !== "Open", i.status === "Resolved"];
  const last = done.lastIndexOf(true);
  const labels = [t("Reported"), `${t("Assigned")}${i.department ? `: ${i.department}` : ""}`, t("In Progress"), t("Resolved")];
  return `<ol class="steps">${labels.map((l, n) => {
    const ok = done[n] || (n < 3 && i.status === "Resolved");
    return `<li class="${ok ? "done" : ""} ${n === last && i.status !== "Resolved" ? "now" : ""}"><i>${n === 2 && n === last && i.status !== "Resolved" ? icon("activity") : ok ? icon("check") : n + 1}</i><span>${esc(l)}</span></li>`;
  }).join("")}</ol>`;
}

function authorityCard(a, next) {
  const [label, tone] = STATE[a.state] || [a.state, "gray"];
  const open = a.current && !a.intervention;
  let note = "";
  if (a.state === "escalated") note = lang === "hi" ? `${a.days} दिन की अवधि बीत गई। ${t(LEVELS[a.level + 1])} को स्वतः भेजा गया।` : `${a.days}-day response period exceeded. Automatically escalated to ${LEVELS[a.level + 1]}.`;
  else if (a.intervention) note = lang === "hi" ? `${a.days} दिन की अवधि बीत गई। कैंपस एडमिन के हस्तक्षेप के लिए चिह्नित।` : `${a.days}-day response period exceeded. Flagged for Campus Admin intervention.`;
  const row = (k, v) => `<div><dt>${t(k)}</dt><dd>${v}</dd></div>`;
  return `<li class="auth-step ${tone}">
    <i class="node">${icon(tone === "green" ? "check" : tone === "red" ? "alert" : tone === "orange" ? "clock" : "user")}</i>
    <div class="auth-box"><small>${esc(a.label)}</small><b>${esc(a.name || t("Post vacant"))}</b><span class="pill ${tone}">${t(label)}</span>
    <dl>${row("Department", esc(a.department || "–"))}
      ${a.assigned_at ? row("Assigned on", fmtDate(a.assigned_at, true)) + row("Deadline", fmtDate(a.deadline_at, true)) : row("Response window", `${a.days} ${t("days")}`)}
      ${open ? row("Time remaining", countdown(a.deadline_at)) : ""}
      ${a.responded_at ? row("Last response", fmtDate(a.responded_at, true)) : ""}</dl>
    ${note ? `<p class="note">${esc(note)}</p>` : ""}</div></li>`;
}

const HANDOVER_VIEW = [["previous_summary", "What the Coordinator previously did"], ["actions_taken", "Actions taken so far"], ["current_situation", "Current situation"],
  ["reason", "Reason for forwarding"], ["pending_work", "Work still pending"], ["observations", "Important observations (optional)"]];
function handoverBody(h) {
  const parts = h.kind === "manual"
    ? HANDOVER_VIEW.filter(([k]) => h[k]).map(([k, l]) => `<div><dt>${t(k === "previous_summary" ? "What the Coordinator previously did" : k === "pending_work" && h.to_level === 3 ? "Decision or intervention required" : l.replace(" (optional)", ""))}</dt><dd>${esc(h[k])}</dd></div>`).join("")
    : "";
  const files = h.attachments.length ? `<div class="files">${h.attachments.map((a) => `<a href="${esc(a.url)}" target="_blank" rel="noopener">${icon("paperclip")}${esc(a.name)}</a>`).join("")}</div>` : "";
  const body = (parts ? `<dl class="handover">${parts}</dl>` : `<p>${esc(h.message)}</p>`) + files;
  const length = HANDOVER_VIEW.reduce((n, [k]) => n + (h[k] || "").length, 0);
  return length > 220 ? `<p class="clip">${esc(h.message)}</p><details><summary>${t("Show full message")}</summary>${body}</details>` : body;
}

const EVENT = { reported: ["Reported", "plus"], assigned: ["Assigned to", "building"], authority: ["Assigned", "user"], status: ["Status", "activity"], update: ["Update", "message"],
  ack: ["Acknowledge issue", "checkc"], escalated: ["Automatically escalated", "shield"], intervention: ["Needs intervention", "alert"], reopened: ["Reopened", "refresh"],
  rated: ["Rated", "star"], merged: ["Merged", "merge"] };
const longText = (s) => (s.length > 180 ? `<details><summary>${esc(s.slice(0, 140))}… <u>${t("Show full message")}</u></summary><p>${esc(s)}</p></details>` : `<p>${esc(s)}</p>`);
function timeline(i) {
  const items = i.events.filter((e) => e.kind !== "handover").map((e, n) => {
    const [label, name] = EVENT[e.kind] || [e.kind, "info"];
    const resolved = e.kind === "status" && e.status === "Resolved";
    const title = e.kind === "assigned" ? `${t("Assigned to")} ${e.note}` : e.kind === "status" ? (resolved ? t("Resolved") : `${t("Status")}: ${t(e.status)}`) : e.kind === "rated" ? `${t("Rated")} ${e.note}` : t(label);
    const message = ["assigned", "rated", "reported"].includes(e.kind) ? "" : e.note;
    return { at: e.created_at, order: e.kind === "authority" ? 2 : 0, n, tone: resolved ? "green" : ["escalated", "intervention"].includes(e.kind) ? "red" : "",
      html: `<i>${icon(resolved ? "checkc" : name)}</i><div><b>${esc(title)}</b>${message ? longText(message) : ""}<small>${esc(e.actor === "Anonymous" ? t("Anonymous") : e.actor)} · ${fmtDate(e.created_at, true)}</small></div>` };
  });
  i.handovers.forEach((h, n) => items.push({ at: h.created_at, order: 3, n, tone: h.kind === "auto" ? "red" : "blue",
    html: `<i>${icon("forward")}</i><div><b>${t("Handover message")}: ${esc(t(LEVELS[h.from_level]))} → ${esc(t(LEVELS[h.to_level]))}</b>${handoverBody(h)}<small>${esc(h.from_name)} · ${fmtDate(h.created_at, true)}</small></div>` }));
  items.sort((a, b) => a.at.localeCompare(b.at) || a.order - b.order || a.n - b.n);
  return `<ol class="timeline">${items.map((x) => `<li class="${x.tone}">${x.html}</li>`).join("")}</ol>`;
}

function forwardForm(i) {
  const level = i.can.level, next = LEVELS[level + 1];
  const field = (name, label, required = true) => `<label class="field"><span>${t(label)}${required ? " *" : ""}</span><textarea name="${name}" rows="2" maxlength="1000" ${required ? 'required minlength="10"' : ""}></textarea></label>`;
  return `<form id="forward-form" class="panel-form" hidden data-id="${i.id}">
    <h4>${t("Handover message")} → ${esc(t(next))}</h4><p class="hint">${icon("shield")}${t("Internal. Students cannot see this.")}</p>
    <input type="hidden" name="assignment_id" value="${i.can.assignment_id}">
    ${level >= 2 ? field("previous_summary", "What the Coordinator previously did") : ""}
    ${field("actions_taken", "Actions taken so far")}${field("current_situation", "Current situation")}${field("reason", "Reason for forwarding")}
    ${field("pending_work", level === 2 ? "Decision or intervention required" : "Work still pending")}${field("observations", "Important observations (optional)", false)}
    <label class="field"><span>${t("Supporting attachments (optional, up to 3)")}</span><input type="file" name="attachments" multiple accept="image/png,image/jpeg,image/gif,image/webp,application/pdf"></label>
    <p class="msg" role="alert"></p>
    <div class="row"><button class="btn primary">${icon("forward")}${t("Send handover and forward")}</button><button type="button" class="btn" data-cancel-forward>${t("Cancel")}</button></div>
  </form>`;
}
function actionPanel(i) {
  const c = i.can;
  if (!c.acknowledge && !c.respond && !c.forward) return "";
  const last = i.handovers[i.handovers.length - 1];
  return `<section class="block actions">
    ${last ? `<div class="incoming"><h4>${icon("inbox")}${t("Handover from the previous authority")}</h4>${handoverBody(last)}<small>${esc(last.from_name)} · ${fmtDate(last.created_at, true)}</small></div>` : ""}
    <h3>${t("Your actions")}</h3>
    ${c.respond ? `<form id="respond-form" class="panel-form" data-id="${i.id}">
      <label class="field"><span>${t("Add remarks / update progress")}</span><textarea name="note" rows="3" maxlength="300" required minlength="10"></textarea><small>${t("Visible to the reporting student.")}</small></label>
      <div class="row"><label class="inline">${t("Status")}<select name="status">${STATUSES.map((s) => `<option value="${s}" ${s === i.status ? "selected" : ""}>${esc(t(s))}</option>`).join("")}</select></label>
      <button class="btn primary">${icon("send")}${t("Post update")}</button><button class="btn" data-resolve>${icon("checkc")}${t("Mark as resolved")}</button></div><p class="msg" role="alert"></p></form>` : ""}
    <div class="row">${c.acknowledge ? `<button class="btn" data-ack="${i.id}">${icon("checkc")}${t("Acknowledge issue")}</button>` : ""}
      ${c.forward ? `<button class="btn" data-show-forward>${icon("forward")}${t("Forward to next authority")}</button>` : ""}</div>
    ${c.forward ? forwardForm(i) : ""}
  </section>`;
}

function renderIssue(i) {
  const updates = i.events.filter((e) => ["update", "status", "ack"].includes(e.kind) && e.note);
  const fact = (name, label, value) => `<div>${icon(name)}<span><small>${t(label)}</small><b>${value}</b></span></div>`;
  return `<header class="dlg-head"><div><h2>${esc(i.title)}</h2>
      <div class="row"><button class="ticket" data-copy="${esc(i.ticket)}" aria-label="${t("Copy ticket ID")}">${esc(i.ticket)}${icon("copy")}</button>${statusBadges(i)}</div></div>
      <button class="iconbtn" data-close aria-label="${t("Close")}">${icon("x")}</button></header>
    <div class="dlg-body">
      <section class="block"><h3>${t("Issue resolution status")}</h3>${resolutionSteps(i)}</section>
      ${i.escalation ? `<section class="block"><h3>${t("Departmental escalation tracker")}</h3><ol class="authorities">${i.escalation.levels.map(authorityCard).join("")}</ol></section>` : ""}
      ${actionPanel(i)}
      <section class="block"><h3>${t("Details")}</h3><p class="full">${esc(i.description)}</p>
        ${i.photo ? `<a href="${esc(i.photo)}" target="_blank" rel="noopener"><img class="photo" src="${esc(i.photo)}" alt="${esc(i.title)}"></a>` : ""}
        <div class="facts">${fact("pin", "Location", esc(i.location))}${fact("tag", "Category", esc(t(i.category)))}${fact("user", "Reporter", esc(i.author === "Anonymous" ? t("Anonymous") : i.author))}
          ${fact("calendar", "Reported on", fmtDate(i.created_at, true))}${fact("building", "Department", esc(i.department || "–"))}${fact("timer", "Target", fmtDate(i.due_at))}
          ${fact("up", "upvotes", i.upvotes)}${fact("activity", "priority score", Math.max(i.priority, 0))}</div></section>
      <section class="block"><h3>${t("Administrative remarks")}</h3>${i.remark ? `<p class="remark">${icon("message")}<span>${esc(i.remark)}</span></p>` : `<p class="muted">${t("No remarks yet.")}</p>`}
        ${updates.length > 1 ? `<details><summary>${t("Resolution updates")} (${updates.length})</summary><ul class="updates">${updates.slice().reverse().map((e) => `<li>${esc(e.note)}<small>${esc(e.actor)} · ${fmtDate(e.created_at, true)}</small></li>`).join("")}</ul></details>` : ""}</section>
      <section class="block"><h3>${t("Activity timeline")}</h3>${timeline(i)}</section>
      ${i.rating ? `<section class="block"><h3>${t("Rate this fix")}</h3><p><span class="stars">${stars(i.rating)}</span> ${esc(i.feedback)}</p></section>` : ""}
      ${i.can.rate ? `<form class="block panel-form" id="rate-form" data-id="${i.id}"><h3>${t("Rate this fix")}</h3>
        <div class="rate-row" role="radiogroup">${[1, 2, 3, 4, 5].map((n) => `<button type="button" role="radio" aria-checked="false" data-star="${n}" aria-label="${n}">★</button>`).join("")}</div>
        <textarea name="feedback" rows="2" maxlength="300" placeholder="${t("Optional feedback")}" aria-label="${t("Optional feedback")}"></textarea><p class="msg" role="alert"></p><button class="btn primary">${t("Submit rating")}</button></form>` : ""}
      ${i.can.reopen ? `<form class="block panel-form" id="reopen-form" data-id="${i.id}"><h3>${t("Not fixed? Reopen it")}</h3>
        <textarea name="reason" rows="2" maxlength="300" placeholder="${t("What is still wrong?")}" aria-label="${t("What is still wrong?")}"></textarea><p class="msg" role="alert"></p><button class="btn">${icon("refresh")}${t("Reopen")}</button></form>` : ""}
    </div><div id="dlg-toasts" class="toasts" aria-live="polite"></div>`;
}

async function showIssue(url, keepScroll = false) {
  const dlg = $("#dlg"), current = latest("detail"), scroll = keepScroll ? $(".dlg-body", dlg)?.scrollTop : 0;
  if (!keepScroll) dlg.innerHTML = `<div class="dlg-body">${skeleton(3)}</div>`;
  if (!dlg.open) dlg.showModal();
  try {
    const i = await api(url);
    if (!current() || !dlg.open) return;
    openId = i.id;
    dlg.innerHTML = renderIssue(i);
    if (scroll) $(".dlg-body", dlg).scrollTop = scroll;
  } catch (err) {
    if (!current()) return;
    if (dlg.open) dlg.close();
    if (user) toast(err.message, "error");
  }
}
const openIssue = (id, keepScroll) => showIssue("/api/issues/" + encodeURIComponent(id), keepScroll);
const openTicket = (ticket) => showIssue("/api/track/" + encodeURIComponent(ticket));

async function act(button, work, done) {
  const form = button.closest("form"), msg = form && $(".msg", form);
  await busy(button, "Saving", async () => {
    try {
      await work();
      await openIssue(openId, true); toast(t(done), "success"); refreshPage(); // toast after the redraw, or it is wiped
    } catch (err) {
      if (msg) { msg.className = "msg err"; msg.textContent = err.message; }
      const moved = err.status === 409 || err.status === 403; // someone else changed the issue
      if (moved) { await openIssue(openId, true); refreshPage(); }
      toast(err.message, "error");
    }
  });
}
document.addEventListener("click", (e) => {
  const dlg = $("#dlg");
  if (e.target === dlg || e.target.closest("[data-close]")) return dlg.close();
  const opener = e.target.closest("[data-open]");
  if (opener && opener.dataset.open) { e.preventDefault(); return openIssue(opener.dataset.open); }
  const star = e.target.closest("[data-star]");
  if (star) {
    const n = +star.dataset.star; $("#rate-form").dataset.v = n;
    $$("[data-star]").forEach((b) => { b.classList.toggle("on", +b.dataset.star <= n); b.setAttribute("aria-checked", String(+b.dataset.star === n)); });
  }
  if (e.target.closest("[data-show-forward]")) { $("#forward-form").hidden = false; $("#forward-form textarea").focus(); }
  if (e.target.closest("[data-cancel-forward]")) $("#forward-form").hidden = true;
  const ack = e.target.closest("[data-ack]");
  if (ack) act(ack, () => api(`/api/issues/${ack.dataset.ack}/acknowledge`, "POST", {}), "Changes saved.");
});
$("#dlg").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target, id = form.dataset.id, data = new FormData(form), button = e.submitter || $("button:not([type=button])", form);
  if (form.id === "respond-form") act(button, () => api(`/api/issues/${id}/respond`, "POST", { ...Object.fromEntries(data), ...(button.hasAttribute("data-resolve") ? { status: "Resolved" } : {}) }), "Changes saved.");
  else if (form.id === "forward-form") act(button, () => api(`/api/issues/${id}/forward`, "POST", data), "Changes saved.");
  else if (form.id === "reopen-form") act(button, () => api(`/api/issues/${id}/reopen`, "POST", Object.fromEntries(data)), "Reopened");
  else if (form.id === "rate-form") {
    const rating = +form.dataset.v;
    if (!rating) { $(".msg", form).className = "msg err"; $(".msg", form).textContent = t("Pick a star rating first."); return; }
    act(button, () => api(`/api/issues/${id}/rate`, "POST", { rating, feedback: data.get("feedback") }), "Thanks for your feedback.");
  }
});
