"""Department-wise escalation engine: Coordinator -> HOD -> DN -> Campus Admin.

Every function works on a plain sqlite3 connection, so the web requests, the background scheduler
and the command line share exactly the same rules. The caller owns the transaction. Emails are
collected in an "outbox" and sent by the caller only after the commit succeeds.

All timestamps are stored in UTC ("YYYY-MM-DD HH:MM:SS"). Response windows are calendar days
counted in the university timezone.
"""
import json
import re
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None

LEVELS = (1, 2, 3)
LEVEL_NAME = {1: "Department Coordinator", 2: "HOD", 3: "DN"}
LEVEL_KEY = {1: "coordinator", 2: "hod", 3: "dn"}
STAFF_ROLES = ("coordinator", "hod", "dn")
DEFAULT_DAYS = 7
DEFAULT_WARN_HOURS = 48
DEFAULT_TZ = "Asia/Kolkata"
FMT = "%Y-%m-%d %H:%M:%S"
HANDOVER_LIMIT = 1000

AUTO_MESSAGE = ("Automatically escalated because no acknowledgement or meaningful progress update was received "
                "within the configured {days}-day response window.")


class WorkflowError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


# ---------- time ----------
def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)


def stamp(dt):
    return dt.strftime(FMT)


def parse(text):
    return datetime.strptime(text[:19].replace("T", " "), FMT)


def zone(name):
    """The configured timezone. Falls back to IST if the system has no timezone database."""
    if ZoneInfo:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return timezone(timedelta(hours=5, minutes=30)) if name in ("Asia/Kolkata", "Asia/Calcutta") else timezone.utc


def valid_zone(name):
    if name in ("Asia/Kolkata", "Asia/Calcutta", "UTC"):
        return True
    if not ZoneInfo:
        return False
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def to_local(utc_naive, tz_name):
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(zone(tz_name))


def add_days(utc_naive, days, tz_name):
    """Same wall-clock time, `days` calendar days later in the university timezone."""
    local = to_local(utc_naive, tz_name) + timedelta(days=days)
    return local.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)


# ---------- configuration ----------
def settings(conn):
    stored = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM settings")}
    return {
        "timezone": stored.get("timezone") or DEFAULT_TZ,
        "default_days": int(stored.get("default_days") or DEFAULT_DAYS),
        "warn_hours": int(stored.get("warn_hours") or DEFAULT_WARN_HOURS),
    }


def department(conn, name):
    return conn.execute("SELECT * FROM departments WHERE name=?", (name,)).fetchone()


def level_days(conn, dept, level):
    row = department(conn, dept)
    value = row[f"{LEVEL_KEY[level]}_days"] if row else None
    return value or settings(conn)["default_days"]


def authority(conn, dept, level):
    """The active person configured for a level, or None when the post is vacant or switched off."""
    row = department(conn, dept)
    if not row:
        return None
    key = LEVEL_KEY[level]
    if not row[f"{key}_active"] or not row[f"{key}_id"]:
        return None
    return conn.execute("SELECT id,name,email,role FROM users WHERE id=? AND role=?", (row[f"{key}_id"], key)).fetchone()


def level_label(dept, level):
    return f"{dept} {'Coordinator' if level == 1 else LEVEL_NAME[level]}"


# ---------- events and notifications ----------
def add_event(conn, iid, kind, status="", note="", actor="", visibility="public", actor_id=None, now=None):
    conn.execute(
        "INSERT INTO issue_events (issue_id,kind,status,note,actor,visibility,actor_id,created_at) VALUES (?,?,?,?,?,?,?,?)",
        (iid, kind, status, note, actor, visibility, actor_id, stamp(now or utcnow())))


def notify(conn, outbox, user_ids, iid, message, skip=None, email=True):
    ids = {u for u in user_ids if u and u != skip}
    if not ids:
        return
    conn.executemany("INSERT INTO notifications (user_id,issue_id,message) VALUES (?,?,?)", [(u, iid, message) for u in sorted(ids)])
    if email and outbox is not None:
        marks = ",".join("?" * len(ids))
        to = [r["email"] for r in conn.execute(f"SELECT email FROM users WHERE id IN ({marks})", sorted(ids))]
        outbox.append((to, message))


def admin_ids(conn):
    return [r["id"] for r in conn.execute("SELECT id FROM users WHERE role='admin'")]


def wants_email(conn, dept):
    row = department(conn, dept)
    return bool(row["notify_email"]) if row else True


# ---------- assignments ----------
def current(conn, iid):
    return conn.execute("SELECT * FROM escalations WHERE issue_id=? AND ended_at IS NULL", (iid,)).fetchone()


def close(conn, assignment_id, status, now=None):
    """Close an open assignment. Returns False if somebody else already closed it (idempotency guard)."""
    return conn.execute("UPDATE escalations SET status=?, ended_at=? WHERE id=? AND ended_at IS NULL",
                        (status, stamp(now or utcnow()), assignment_id)).rowcount == 1


def start(conn, issue, level, origin, outbox=None, now=None, actor="System", announce=True):
    """Give an issue to `level` of its department and start a fresh response window."""
    now = now or utcnow()
    cfg = settings(conn)
    dept = issue["department"]
    person = authority(conn, dept, level)
    days = level_days(conn, dept, level)
    deadline = add_days(now, days, cfg["timezone"])
    name = person["name"] if person else ""
    cur = conn.execute(
        "INSERT INTO escalations (issue_id,department,level,assignee_id,assignee_name,origin,assigned_at,deadline_at,days,status) "
        "VALUES (?,?,?,?,?,?,?,?,?,'awaiting')",
        (issue["id"], dept, level, person["id"] if person else None, name, origin, stamp(now), stamp(deadline), days))
    label = level_label(dept, level)
    add_event(conn, issue["id"], "authority", "", f"Assigned to {label}{f' ({name})' if name else ' (post vacant)'}. "
              f"Response due in {days} day{'s' if days != 1 else ''}.", actor, "public", now=now)
    if announce:
        local = to_local(deadline, cfg["timezone"]).strftime("%d %b, %I:%M %p")
        if person:
            verb = {"new": "New issue assigned to you", "auto": "Issue automatically escalated to you",
                    "manual": "Issue forwarded to you with a handover message", "reassign": "Issue reassigned to your department",
                    "reopen": "Reopened issue assigned to you", "replaced": "You are now responsible for an issue"}.get(origin, "Issue assigned to you")
            if level == 3:
                verb += " (final escalation level)"
            notify(conn, outbox, [person["id"]], issue["id"], f"{verb}: {issue['ticket']} {issue['title']}. Respond by {local}.",
                   email=wants_email(conn, dept))
        else:
            notify(conn, outbox, admin_ids(conn), issue["id"],
                   f"No active {LEVEL_NAME[level]} is configured for {dept}. {issue['ticket']} needs your attention.")
    return cur.lastrowid


def ensure_tracking(conn, now=None):
    """Start tracking for open issues that have never had an assignment (records from before this feature)."""
    rows = conn.execute(
        "SELECT i.* FROM issues i WHERE i.status!='Resolved' AND i.merged_into IS NULL AND i.department!='' "
        "AND NOT EXISTS(SELECT 1 FROM escalations e WHERE e.issue_id=i.id)").fetchall()
    for issue in rows:
        start(conn, issue, 1, "new", None, now, announce=False)
    return len(rows)


def respond(conn, assignment, now=None):
    """A meaningful response by the responsible person restarts the inactivity window."""
    now = now or utcnow()
    cfg = settings(conn)
    days = level_days(conn, assignment["department"], assignment["level"])
    conn.execute(
        "UPDATE escalations SET status='responded', first_response_at=COALESCE(first_response_at,?), last_response_at=?, "
        "deadline_at=?, days=?, intervention_at=NULL WHERE id=? AND ended_at IS NULL",
        (stamp(now), stamp(now), stamp(add_days(now, days, cfg["timezone"])), days, assignment["id"]))


def meaningful(text):
    """Filters out empty or filler replies such as "ok" or "......" that would only reset the timer."""
    text = (text or "").strip()
    words = [w for w in re.split(r"\s+", text) if any(c.isalnum() for c in w)]
    distinct = {c for c in text.lower() if c.isalnum()}
    return len(text) >= 10 and len(words) >= 2 and len(distinct) >= 5


HANDOVER_FIELDS = ("previous_summary", "actions_taken", "current_situation", "reason", "pending_work", "observations")
HANDOVER_LABELS = {
    "previous_summary": "What the previous authority did",
    "actions_taken": "Actions taken so far",
    "current_situation": "Current situation",
    "reason": "Reason for forwarding",
    "pending_work": "Pending work / intervention required",
    "observations": "Important observations",
}


def validate_handover(data, level):
    """Mandatory handover note for manual forwarding. An HOD must also summarise the earlier work."""
    required = ["actions_taken", "current_situation", "reason", "pending_work"]
    if level >= 2:
        required.insert(0, "previous_summary")
    clean = {k: str(data.get(k) or "").strip() for k in HANDOVER_FIELDS}
    for key in required:
        if not meaningful(clean[key]):
            raise WorkflowError(f"Handover note: '{HANDOVER_LABELS[key]}' needs a meaningful answer (at least 10 characters and two words).")
    for key, value in clean.items():
        if len(value) > HANDOVER_LIMIT:
            raise WorkflowError(f"Handover note: '{HANDOVER_LABELS[key]}' is too long (max {HANDOVER_LIMIT} characters).")
    return clean


def add_handover(conn, iid, kind, from_assignment, to_assignment_id, from_name, from_user_id, message, fields=None,
                 attachments=None, now=None):
    to = conn.execute("SELECT * FROM escalations WHERE id=?", (to_assignment_id,)).fetchone()
    fields = fields or {}
    conn.execute(
        "INSERT INTO handovers (issue_id,kind,from_assignment_id,to_assignment_id,from_level,to_level,from_department,to_department,"
        "from_user_id,from_name,to_name,message,previous_summary,actions_taken,current_situation,reason,pending_work,observations,"
        "attachments,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (iid, kind, from_assignment["id"], to_assignment_id, from_assignment["level"], to["level"], from_assignment["department"],
         to["department"], from_user_id, from_name, to["assignee_name"], message,
         *[fields.get(k, "") for k in HANDOVER_FIELDS], json.dumps(attachments or []), stamp(now or utcnow())))


def forward(conn, issue, assignment, data, actor, attachments=None, outbox=None, now=None):
    """Manual forwarding to the next level, before or after the deadline. `actor` is a user row."""
    now = now or utcnow()
    if assignment["level"] >= 3:
        raise WorkflowError("DN is the final authority. There is no further level to forward to.")
    fields = validate_handover(data, assignment["level"])
    if not close(conn, assignment["id"], "forwarded", now):
        raise WorkflowError("This issue has already moved to another authority. Reload to see the latest state.", 409)
    if actor["id"] == assignment["assignee_id"]:  # forwarding by the responsible person counts as their response
        conn.execute("UPDATE escalations SET first_response_at=COALESCE(first_response_at,?), last_response_at=? WHERE id=?",
                     (stamp(now), stamp(now), assignment["id"]))
    level = assignment["level"] + 1
    new_id = start(conn, issue, level, "manual", outbox, now, actor["name"])
    add_handover(conn, issue["id"], "manual", assignment, new_id, actor["name"], actor["id"], fields["reason"], fields, attachments, now)
    add_event(conn, issue["id"], "handover", "", f"{actor['name']} left a handover message for {LEVEL_NAME[level]}.", actor["name"],
              "staff", actor["id"], now)
    return new_id


def stop(conn, iid, status="completed", actor_id=None, now=None):
    """Resolved or merged issues stop every timer."""
    now = now or utcnow()
    a = current(conn, iid)
    if not a:
        return
    if actor_id and actor_id == a["assignee_id"]:
        conn.execute("UPDATE escalations SET first_response_at=COALESCE(first_response_at,?), last_response_at=? WHERE id=?",
                     (stamp(now), stamp(now), a["id"]))
    close(conn, a["id"], status, now)


def reassign(conn, issue, old_dept, actor, note="", outbox=None, now=None):
    """Move to another department. Its own hierarchy starts at level 1 and all history is kept."""
    now = now or utcnow()
    old = current(conn, issue["id"])
    if old:
        close(conn, old["id"], "reassigned", now)
    if issue["status"] == "Resolved" or issue["merged_into"] or not issue["department"]:
        return
    new_id = start(conn, issue, 1, "reassign", outbox, now, actor["name"])
    if old:
        message = f"Reassigned from {old_dept} to {issue['department']} by {actor['name']}."
        if note:
            message += f" Note: {note}"
        add_handover(conn, issue["id"], "reassign", old, new_id, actor["name"], actor["id"], message, now=now)


# ---------- scheduled job ----------
def _escalate_one(conn, a, outbox, now):
    """Handle one expired assignment. Returns what happened, or None."""
    issue = conn.execute("SELECT * FROM issues WHERE id=?", (a["issue_id"],)).fetchone()
    if issue["status"] == "Resolved" or issue["merged_into"]:
        close(conn, a["id"], "merged" if issue["merged_into"] else "completed", now)
        return None
    email = wants_email(conn, a["department"])
    if a["level"] >= 3:
        # Final level: never close silently. Flag it and ask the Campus Admin to step in, once per missed window.
        changed = conn.execute("UPDATE escalations SET intervention_at=?, missed=1 WHERE id=? AND ended_at IS NULL AND intervention_at IS NULL",
                               (stamp(now), a["id"])).rowcount
        if not changed:
            return None
        text = (f"DN did not respond within the configured {a['days']}-day response window. "
                "Flagged for central Campus Admin intervention. The issue remains open.")
        add_event(conn, issue["id"], "intervention", "", text, "System", "public", now=now)
        notify(conn, outbox, admin_ids(conn), issue["id"], f"Intervention required: {issue['ticket']} {issue['title']}. DN has not responded.")
        notify(conn, outbox, [a["assignee_id"]], issue["id"], f"Overdue: {issue['ticket']} passed your response deadline.", email=email)
        return "intervention"
    if not close(conn, a["id"], "escalated", now):
        return None
    conn.execute("UPDATE escalations SET missed=1 WHERE id=?", (a["id"],))
    level = a["level"] + 1
    new_id = start(conn, issue, level, "auto", outbox, now)
    message = AUTO_MESSAGE.format(days=a["days"])
    add_handover(conn, issue["id"], "auto", a, new_id, "System", None, message, now=now)
    add_event(conn, issue["id"], "escalated", "", f"{a['days']}-day response period exceeded. Automatically escalated to {LEVEL_NAME[level]}.",
              "System", "public", now=now)
    notify(conn, outbox, [a["assignee_id"]], issue["id"],
           f"Overdue: {issue['ticket']} was escalated to {LEVEL_NAME[level]} because the response window passed.", email=email)
    return "escalated"


def _warn(conn, outbox, now):
    cfg = settings(conn)
    limit = stamp(now + timedelta(hours=cfg["warn_hours"]))
    rows = conn.execute(
        "SELECT e.*, i.ticket, i.title FROM escalations e JOIN issues i ON i.id=e.issue_id "
        "JOIN departments d ON d.name=e.department "
        "WHERE e.ended_at IS NULL AND d.notify_warnings=1 AND e.assignee_id IS NOT NULL AND e.deadline_at>? AND e.deadline_at<=? "
        "AND (e.warned_for IS NULL OR e.warned_for!=e.deadline_at)", (stamp(now), limit)).fetchall()
    sent = 0
    for a in rows:
        # A short window (for example 1 day) must not warn the moment it starts.
        span = parse(a["deadline_at"]) - parse(a["last_response_at"] or a["assigned_at"])
        if parse(a["deadline_at"]) - now > span / 2:
            continue
        if conn.execute("UPDATE escalations SET warned_for=deadline_at WHERE id=? AND (warned_for IS NULL OR warned_for!=deadline_at)", (a["id"],)).rowcount:
            local = to_local(parse(a["deadline_at"]), cfg["timezone"]).strftime("%d %b, %I:%M %p")
            notify(conn, outbox, [a["assignee_id"]], a["issue_id"], f"Deadline approaching: respond to {a['ticket']} by {local}.",
                   email=wants_email(conn, a["department"]))
            sent += 1
    return sent


def _target_overdue(conn, outbox, now):
    """Tell the responsible authority (or admins) once when an issue passes its target resolution date."""
    rows = conn.execute(
        "SELECT i.id,i.ticket,i.title,e.assignee_id FROM issues i LEFT JOIN escalations e ON e.issue_id=i.id AND e.ended_at IS NULL "
        "WHERE i.status!='Resolved' AND i.merged_into IS NULL AND i.due_at IS NOT NULL AND i.due_at<? "
        "AND (i.overdue_notified_for IS NULL OR i.overdue_notified_for!=i.due_at)", (stamp(now),)).fetchall()
    for r in rows:
        if conn.execute("UPDATE issues SET overdue_notified_for=due_at WHERE id=? AND (overdue_notified_for IS NULL OR overdue_notified_for!=due_at)",
                        (r["id"],)).rowcount:
            notify(conn, outbox, [r["assignee_id"]] if r["assignee_id"] else admin_ids(conn), r["id"],
                   f"Overdue: {r['ticket']} {r['title']} passed its target resolution date.")
    return len(rows)


def run_due(conn, now=None, only_issue=None):
    """Process every expired response window. Safe to run repeatedly and from several processes at once.

    The write lock taken by BEGIN IMMEDIATE serialises concurrent runs, every transition is guarded by a
    conditional UPDATE, and a unique index allows only one open assignment per issue.
    Each issue moves at most one level per run, so downtime never skips a level's response window.
    Returns (summary, outbox).
    """
    now = now or utcnow()
    outbox = []
    summary = {"escalated": 0, "intervention": 0, "warnings": 0, "target_overdue": 0}
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        sql = "SELECT * FROM escalations WHERE ended_at IS NULL AND deadline_at<=? AND intervention_at IS NULL"
        args = [stamp(now)]
        if only_issue is not None:
            sql += " AND issue_id=?"
            args.append(only_issue)
        for a in conn.execute(sql + " ORDER BY deadline_at", args).fetchall():
            result = _escalate_one(conn, a, outbox, now)
            if result:
                summary[result] += 1
        if only_issue is None:
            summary["warnings"] = _warn(conn, outbox, now)
            summary["target_overdue"] = _target_overdue(conn, outbox, now)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return summary, outbox
