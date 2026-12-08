/* Authority dashboard for Department Coordinator, HOD and DN. */
const QUEUE_VIEWS = [["assigned", "Assigned to me", "inbox"], ["incoming", "New escalations", "shield"], ["awaiting", "Awaiting my response", "clock"],
  ["overdue", "Overdue", "alert"], ["handled", "Previously handled", "history"], ["department", "My departments", "building"]];
const queue = { view: "assigned", page: 1 };

function queueCard(i) {
  const h = i.last_handover;
  return `<article class="card qcard ${i.intervention ? "late" : ""}">
    <div class="badges">${statusBadges(i)}${i.esc_level ? badge(`${t(LEVELS[i.esc_level])}: ${i.esc_assignee || t("Post vacant")}`, "soft") : ""}</div>
    <h3>${esc(i.title)}</h3><span class="ticket">${esc(i.ticket)}</span>
    <div class="metas">${meta("building", i.department)}${meta("pin", i.location)}${meta("user", i.author === "Anonymous" ? t("Anonymous") : i.author)}${meta("up", `${i.upvotes} ${t("upvotes")}`)}${meta("timer", `${t("Target")}: ${fmtDate(i.due_at)}`)}</div>
    ${i.esc_deadline ? `<div class="clock ${i.mine_to_answer ? "mine" : ""}">${icon("clock")}<span>${t("Deadline")}: <b>${fmtDate(i.esc_deadline, true)}</b></span>${i.intervention ? badge(t("Deadline passed"), "late") : countdown(i.esc_deadline)}</div>` : ""}
    ${h ? `<div class="excerpt">${icon("forward")}<span><b>${esc(h.from_name)} → ${esc(h.to_name || t("Post vacant"))}</b>${esc(h.message)}</span></div>` : ""}
    <div class="row"><button class="btn ${i.mine_to_answer ? "primary" : ""}" data-open="${i.id}">${t(i.mine_to_answer ? "Open and respond" : "Full history")}${icon("right")}</button></div>
  </article>`;
}
async function loadQueue(quiet = false) {
  const current = latest("queue"), list = $("#queue-list");
  if (!quiet) list.innerHTML = skeleton(3, "card");
  $("#queue-sub").textContent = posts.filter((p) => p.active).map((p) => `${p.department} (${t(LEVELS[p.level])})`).slice(0, 4).join(" · ") + (posts.length > 4 ? ` +${posts.length - 4}` : "") || t("Post vacant");
  try {
    const r = await api("/api/staff/queue?" + new URLSearchParams({ view: queue.view, page: queue.page, q: $("#sq").value }));
    if (!current()) return;
    if (queue.page > r.pages) { queue.page = r.pages; return loadQueue(true); }
    $("#queue-tabs").innerHTML = QUEUE_VIEWS.map(([k, label, name]) => kpi(label, r.counts[k], name, `${k === "overdue" && r.counts[k] ? "danger" : ""} ${k === queue.view ? "on" : ""}`, `data-view="${k}" aria-pressed="${k === queue.view}"`)).join("");
    list.innerHTML = r.items.map(queueCard).join("") || emptyState(t("Nothing in this list."), "", "", "checkc");
    pager($("#queue-pager"), r.page, r.pages, "queue");
  } catch (err) { if (current()) list.innerHTML = errorState(err.message, "queue"); }
}
function pager(el, page, pages, name) {
  el.innerHTML = pages > 1 ? `<button class="btn sm" data-page="${name}:${page - 1}" ${page <= 1 ? "disabled" : ""}>${t("Previous")}</button><span>${t("Page")} ${page} / ${pages}</span><button class="btn sm" data-page="${name}:${page + 1}" ${page >= pages ? "disabled" : ""}>${t("Next")}</button>` : "";
}
PAGES.queue = (quiet) => loadQueue(quiet);
$("#sq").addEventListener("input", debounce(() => { queue.page = 1; loadQueue(); }));
document.addEventListener("click", (e) => {
  const view = e.target.closest("[data-view]");
  if (view) { queue.view = view.dataset.view; queue.page = 1; loadQueue(); }
});
