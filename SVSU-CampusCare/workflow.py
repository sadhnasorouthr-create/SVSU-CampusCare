"""Web layer of the escalation system: staff actions, authority dashboards, settings, access rules, scheduler."""
import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import timedelta

from flask import g, jsonify, request, send_from_directory, abort
from werkzeug.security import generate_password_hash

import escalation as esc

log = logging.getLogger("campuscare.workflow")

# issues a staff member may open: everything in a department they coordinate or head, plus anything ever assigned to them
SCOPE = ("(i.department IN (SELECT d.name FROM departments d WHERE (d.coordinator_id=:me AND d.coordinator_active=1) "
         "OR (d.hod_id=:me AND d.hod_active=1)) "
         "OR EXISTS(SELECT 1 FROM escalations s WHERE s.issue_id=i.id AND s.assignee_id=:me))")
ESCALATION_EVENTS = ("authority", "escalated", "intervention")


# ---------- first run ----------
def setup(conn, default_departments, routing):
    conn.execute("INSERT OR IGNORE INTO settings (key,value) VALUES ('timezone',?)", (os.environ.get("UNIVERSITY_TZ", esc.DEFAULT_TZ),))
    conn.execute("INSERT OR IGNORE INTO settings (key,value) VALUES ('default_days',?)", (str(esc.DEFAULT_DAYS),))
    conn.execute("INSERT OR IGNORE INTO settings (key,value) VALUES ('warn_hours',?)", (str(esc.DEFAULT_WARN_HOURS),))
    if not conn.execute("SELECT 1 FROM departments").fetchone():
        conn.executemany("INSERT INTO departments (name) VALUES (?)", [(n,) for n in default_departments])
    # any department already used by existing issues must be configurable
    conn.execute("INSERT OR IGNORE INTO departments (name) SELECT DISTINCT department FROM issues WHERE department!=''")
    for category, dept in routing.items():
        conn.execute("INSERT OR IGNORE INTO departments (name) VALUES (?)", (dept,))
        conn.execute("INSERT OR IGNORE INTO category_routing (category,department) VALUES (?,?)", (category, dept))
    if os.environ.get("DEMO_STAFF") == "1":
        demo_staff(conn)
    esc.ensure_tracking(conn)


def slug(name):
    return re.sub(r"[^a-z0-9]+", "", name.lower().replace(" office", "").replace(" warden", "").replace(" cell", ""))


def demo_staff(conn):
    """Local demo logins only (DEMO_STAFF=1). Never replaces a post that already has a person."""
    password = os.environ.get("STAFF_PASSWORD", "staff123")

    def account(name, email, role):
        row = conn.execute("SELECT id,role FROM users WHERE email=?", (email,)).fetchone()
        if row:
            return row["id"] if row["role"] == role else None
        return conn.execute("INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
                            (name, email, generate_password_hash(password), role)).lastrowid

    dn = None
    for d in conn.execute("SELECT * FROM departments ORDER BY rowid").fetchall():
        key = slug(d["name"])
        if not d["coordinator_id"]:
            uid = account(f"{d['name']} Coordinator", f"coordinator.{key}@campus.edu", "coordinator")
            conn.execute("UPDATE departments SET coordinator_id=? WHERE name=?", (uid, d["name"]))
        if not d["hod_id"]:
            uid = account(f"{d['name']} HOD", f"hod.{key}@campus.edu", "hod")
            conn.execute("UPDATE departments SET hod_id=? WHERE name=?", (uid, d["name"]))
        if not d["dn_id"]:
            dn = dn or account("DN Office", "dn@campus.edu", "dn")
            conn.execute("UPDATE departments SET dn_id=? WHERE name=?", (dn, d["name"]))


# ---------- access and views ----------
def posts(conn, uid):
    out = []
    for d in conn.execute("SELECT * FROM departments ORDER BY rowid"):
        for level in esc.LEVELS:
            key = esc.LEVEL_KEY[level]
            if d[f"{key}_id"] == uid:
                out.append(dict(department=d["name"], level=level, active=bool(d[f"{key}_active"])))
    return out


def can_view(conn, user, iid):
    if user["role"] not in esc.STAFF_ROLES:
        return True
    return bool(conn.execute(f"SELECT 1 FROM issues i WHERE i.id=:iid AND {SCOPE}", {"iid": iid, "me": user["id"]}).fetchone())


def is_responsible(conn, user, assignment):
    if not assignment or assignment["assignee_id"] != user["id"]:
        return False
    person = esc.authority(conn, assignment["department"], assignment["level"])
    return bool(person) and person["id"] == user["id"]


def assignment_state(a, now_stamp):
    if a["ended_at"]:
        return a["status"]
    if a["intervention_at"] or a["deadline_at"] <= now_stamp:
        return "overdue"
    return a["status"]


def tracker(conn, issue_row):
    """The three authority levels of the current cycle, plus every earlier assignment."""
    now = esc.stamp(esc.utcnow())
    rows = [dict(r) for r in conn.execute("SELECT * FROM escalations WHERE issue_id=? ORDER BY id", (issue_row["id"],))]
    starts = [n for n, a in enumerate(rows) if a["origin"] in ("new", "reassign", "reopen")]
    cycle = rows[starts[-1]:] if starts else rows

    def view(a):
        return dict(id=a["id"], level=a["level"], title=esc.LEVEL_NAME[a["level"]], label=esc.level_label(a["department"], a["level"]),
                    department=a["department"], name=a["assignee_name"], assigned_at=a["assigned_at"], deadline_at=a["deadline_at"],
                    days=a["days"], responded_at=a["last_response_at"], first_response_at=a["first_response_at"],
                    acknowledged_at=a["acknowledged_at"], ended_at=a["ended_at"], missed=bool(a["missed"]),
                    intervention=bool(a["intervention_at"]), origin=a["origin"], state=assignment_state(a, now),
                    current=not a["ended_at"])

    dept = cycle[-1]["department"] if cycle else issue_row["department"]
    reached = max((a["level"] for a in cycle), default=0)
    levels = []
    for level in esc.LEVELS:
        at_level = [a for a in cycle if a["level"] == level]
        if at_level:
            levels.append(view(at_level[-1]))
            continue
        person = esc.authority(conn, dept, level) if dept else None
        finished = issue_row["status"] == "Resolved" or bool(issue_row["merged_into"])
        levels.append(dict(level=level, title=esc.LEVEL_NAME[level], label=esc.level_label(dept, level), department=dept,
                           name=person["name"] if person else "", days=esc.level_days(conn, dept, level),
                           state="not_needed" if finished or level < reached else "upcoming", current=False))
    return dict(levels=levels, history=[view(a) for a in rows])


def handovers(conn, iid):
    out = []
    for r in conn.execute("SELECT * FROM handovers WHERE issue_id=? ORDER BY id", (iid,)):
        h = dict(r)
        h["attachments"] = [dict(url="/api/attachments/" + a["file"], name=a["name"]) for a in json.loads(h["attachments"])]
        h["from_title"] = esc.LEVEL_NAME[h["from_level"]]
        h["to_title"] = esc.LEVEL_NAME[h["to_level"]]
        for k in ("from_user_id", "from_assignment_id", "to_assignment_id"):
            h.pop(k)
        out.append(h)
    return out


def detail(conn, user, issue):
    """Issue plus the history and actions this particular user is allowed to see."""
    iid = issue["id"]
    internal = user["role"] == "admin" or user["role"] in esc.STAFF_ROLES
    involved = internal or issue["mine"]
    events = []
    for e in conn.execute("SELECT kind,status,note,actor,created_at,visibility FROM issue_events WHERE issue_id=? ORDER BY id", (iid,)):
        if (e["visibility"] != "public" and not internal) or (e["kind"] in ESCALATION_EVENTS and not involved):
            continue
        events.append({k: e[k] for k in ("kind", "status", "note", "actor", "created_at")})
    issue["events"] = events
    row = conn.execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    a = esc.current(conn, iid)
    mine = is_responsible(conn, user, a)
    open_issue = row["status"] != "Resolved" and not row["merged_into"]
    issue["escalation"] = tracker(conn, row) if involved else None
    issue["handovers"] = handovers(conn, iid) if internal else []
    issue["reports"] = 1 + conn.execute("SELECT COUNT(*) FROM issues WHERE merged_into=?", (iid,)).fetchone()[0]
    issue["can"] = dict(
        acknowledge=bool(open_issue and mine and not a["acknowledged_at"]),
        respond=bool(open_issue and mine),
        forward=bool(open_issue and a and a["level"] < 3 and (mine or user["role"] == "admin")),
        assignment_id=a["id"] if a and internal else None,
        level=a["level"] if a else None,
        rate=bool(issue["mine"] and row["status"] == "Resolved" and not row["rating"]),
        reopen=bool(issue["mine"] and row["status"] == "Resolved" and not row["merged_into"]))
    return issue


def update_message(row, status, remark):
    if status != row["status"]:
        text = f"{row['ticket']} is now {status}." + (f" {remark}" if remark else "")
        return text + (" Please rate the fix." if status == "Resolved" else "")
    return f"New remark on {row['ticket']} ({status}): {remark}" if remark else f"The remark on {row['ticket']} was cleared."


def notify_past_authorities(conn, outbox, issue, skip):
    ids = [r[0] for r in conn.execute("SELECT DISTINCT assignee_id FROM escalations WHERE issue_id=?", (issue["id"],))]
    esc.notify(conn, outbox, ids, issue["id"], f"{issue['ticket']} {issue['title']} has been resolved.", skip=skip)


# ---------- scheduler ----------
_started = set()
_lock = threading.Lock()


def run_job(core):
    conn = core.connect()
    try:
        summary, queued = esc.run_due(conn)
    finally:
        conn.close()
    for thread in core.send_outbox(queued):
        thread.join(timeout=15)
    return summary


def start_scheduler(core):
    """One background thread per server process. Running several is safe (see escalation.run_due)."""
    if os.environ.get("SCHEDULER", "1") == "0" or os.getpid() in _started:
        return
    with _lock:
        if os.getpid() in _started:
            return
        _started.add(os.getpid())
    interval = max(int(os.environ.get("ESCALATION_INTERVAL", "60")), 5)

    def loop():
        while True:
            try:
                summary = run_job(core)
                if any(summary.values()):
                    log.info("escalation run: %s", summary)
            except Exception:  # the next run retries; a failed run is rolled back
                log.exception("escalation run failed")
            time.sleep(interval)

    threading.Thread(target=loop, name="escalation-scheduler", daemon=True).start()


# ---------- routes ----------
def register(app, core):
    db, require, clean = core.db, core.require, core.clean
    staff_roles = esc.STAFF_ROLES

    @app.before_request
    def ensure_scheduler():
        if not app.testing:
            start_scheduler(core)

    def attachments_dir():
        return os.path.join(core.UPLOADS, "handover")

    def locked_issue(iid):
        """Apply any expired deadline first, then lock the database for this action."""
        _, queued = esc.run_due(db(), only_issue=iid)
        core.send_outbox(queued)  # already committed
        db().execute("BEGIN IMMEDIATE")
        issue = db().execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
        if not issue:
            raise esc.WorkflowError("Issue not found.", 404)
        if issue["status"] == "Resolved" or issue["merged_into"]:
            raise esc.WorkflowError("This issue is already closed.", 409)
        return issue, esc.current(db(), iid)

    def my_turn(iid):
        issue, a = locked_issue(iid)
        if not is_responsible(db(), g.user, a):
            raise esc.WorkflowError("You are not the authority currently responsible for this issue. It may have been escalated.", 403)
        return issue, a

    @app.errorhandler(esc.WorkflowError)
    def workflow_error(e):
        db().rollback()
        return jsonify(error=str(e)), e.code

    def who(a):
        return f"{g.user['name']} ({esc.LEVEL_NAME[a['level']]})"

    @app.post("/api/issues/<int:iid>/acknowledge")
    @require(roles=staff_roles)
    def acknowledge(iid):
        note = clean(request.get_json(silent=True) or {}, "note")
        if len(note) > core.LIMITS["remark"]:
            raise esc.WorkflowError(f"Note is too long (max {core.LIMITS['remark']} characters).")
        issue, a = my_turn(iid)
        if a["acknowledged_at"]:
            raise esc.WorkflowError("Already acknowledged. Add a progress update instead.", 409)
        db().execute("UPDATE escalations SET acknowledged_at=? WHERE id=?", (esc.stamp(esc.utcnow()), a["id"]))
        esc.respond(db(), a)
        text = f"{who(a)} acknowledged the issue." + (f" {note}" if note else "")
        core.add_event(iid, "ack", "", text, g.user["name"])
        core.notify(core.stakeholders(iid), iid, f"{issue['ticket']} was acknowledged by the {esc.level_label(a['department'], a['level'])}.",
                    skip=g.user["id"])
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/issues/<int:iid>/respond")
    @require(roles=staff_roles)
    def respond(iid):
        d = request.get_json(silent=True) or {}
        note = clean(d, "note")
        if not esc.meaningful(note):
            raise esc.WorkflowError("Write a meaningful remark or progress update (at least 10 characters and two words).")
        if len(note) > core.LIMITS["remark"]:
            raise esc.WorkflowError(f"Remark is too long (max {core.LIMITS['remark']} characters).")
        issue, a = my_turn(iid)
        status = d.get("status") or issue["status"]
        if status not in core.STATUSES:
            raise esc.WorkflowError("Invalid status.")
        repeated = db().execute("SELECT 1 FROM issue_events WHERE issue_id=? AND actor_id=? AND kind IN ('update','status') AND lower(note)=lower(?)",
                                (iid, g.user["id"], note)).fetchone()
        if repeated and status == issue["status"]:
            raise esc.WorkflowError("You already posted this exact update. Describe what has changed.")
        db().execute("UPDATE issues SET remark=?, status=?, resolved_at=CASE WHEN ?='Resolved' THEN datetime('now') ELSE NULL END WHERE id=?",
                     (note, status, status, iid))
        if status != issue["status"]:
            core.add_event(iid, "status", status, note, g.user["name"])
        else:
            core.add_event(iid, "update", "", note, g.user["name"])
        core.notify(core.stakeholders(iid), iid, update_message(issue, status, note), skip=g.user["id"])
        if status == "Resolved":
            esc.stop(db(), iid, actor_id=g.user["id"])
            notify_past_authorities(db(), core.outbox(), issue, g.user["id"])
        else:
            esc.respond(db(), a)
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/issues/<int:iid>/forward")
    @require(roles=staff_roles + ("admin",))
    def forward(iid):
        multipart = request.mimetype == "multipart/form-data"
        d = request.form if multipart else (request.get_json(silent=True) or {})
        files = [f for f in request.files.getlist("attachments") if f and f.filename] if multipart else []
        if len(files) > core.MAX_ATTACHMENTS:
            raise esc.WorkflowError(f"Attach at most {core.MAX_ATTACHMENTS} files.")
        issue, a = locked_issue(iid)
        if not a or not (g.user["role"] == "admin" or is_responsible(db(), g.user, a)):
            raise esc.WorkflowError("You are not the authority currently responsible for this issue. It may have been escalated.", 403)
        if str(d.get("assignment_id") or a["id"]) != str(a["id"]):
            raise esc.WorkflowError("This issue moved to another authority while you were writing. Reload and check again.", 409)
        if a["level"] < 3:
            esc.validate_handover(d, a["level"])
        saved = []
        try:
            for f in files:
                try:
                    name = core.save_upload(f, attachments_dir(), allow_pdf=True)
                except ValueError as e:
                    raise esc.WorkflowError(str(e))
                if name:
                    saved.append(dict(file=name, name=os.path.basename(f.filename)[:80]))
            esc.forward(db(), issue, a, d, g.user, saved, core.outbox())
            db().commit()
        except (esc.WorkflowError, sqlite3.Error):
            for item in saved:
                os.remove(os.path.join(attachments_dir(), item["file"]))
            raise
        return jsonify(ok=True)

    @app.get("/api/attachments/<name>")
    @require(roles=staff_roles + ("admin",))
    def attachment(name):
        if not re.fullmatch(r"[0-9a-f]{24}\.(png|jpg|gif|webp|pdf)", name):
            abort(404)
        row = db().execute("SELECT issue_id FROM handovers WHERE instr(attachments, ?)>0", (f'"{name}"',)).fetchone()
        if not row or not can_view(db(), g.user, row["issue_id"]):
            abort(404)
        resp = send_from_directory(attachments_dir(), name, as_attachment=name.endswith(".pdf"))
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    # ---------- authority dashboards ----------
    mine = "e.assignee_id=:me"
    VIEWS = {
        "assigned": mine,
        "incoming": f"{mine} AND e.origin IN ('auto','manual','reassign','replaced') AND e.status='awaiting'",
        "awaiting": f"{mine} AND e.status='awaiting'",
        "overdue": f"{mine} AND (e.deadline_at<=datetime('now') OR e.intervention_at IS NOT NULL OR {core.OVERDUE})",
        "handled": ("EXISTS(SELECT 1 FROM escalations p WHERE p.issue_id=i.id AND p.assignee_id=:me AND p.ended_at IS NOT NULL) "
                    "AND (e.assignee_id IS NULL OR e.assignee_id!=:me)"),
        "department": SCOPE,
    }

    @app.get("/api/staff/queue")
    @require(roles=staff_roles)
    def queue():
        view = request.args.get("view", "assigned")
        if view not in VIEWS:
            return jsonify(error="Unknown view."), 400
        _, queued = esc.run_due(db())
        if queued:
            core.send_outbox(queued)
        args = {"me": g.user["id"]}
        extra = ""
        q = request.args.get("q", "").strip()
        if q:
            extra = " AND (i.title LIKE :q OR i.ticket LIKE :q)"
            args["q"] = f"%{q}%"
        base = "i.merged_into IS NULL"
        counts = {k: db().execute(f"SELECT COUNT(*) {core.ISSUE_FROM} WHERE {base} AND {cond}", {"me": g.user["id"]}).fetchone()[0]
                  for k, cond in VIEWS.items()}
        where = f"{base} AND {VIEWS[view]}{extra}"
        total = db().execute(f"SELECT COUNT(*) {core.ISSUE_FROM} WHERE {where}", args).fetchone()[0]
        per = 10
        page = max(request.args.get("page", type=int) or 1, 1)
        order = "e.deadline_at IS NULL, e.deadline_at, i.id DESC" if view != "handled" else "i.id DESC"
        rows = db().execute(f"{core.ISSUE_SQL} WHERE {where} ORDER BY {order} LIMIT :lim OFFSET :off",
                            {**args, "lim": per, "off": (page - 1) * per}).fetchall()
        items = []
        for r in rows:
            item = core.shape(r)
            last = db().execute("SELECT from_name,to_name,message,kind,created_at FROM handovers WHERE issue_id=? ORDER BY id DESC LIMIT 1",
                                (r["id"],)).fetchone()
            item["last_handover"] = dict(last) if last else None
            items.append(item)
        return jsonify(items=items, counts=counts, total=total, page=page, pages=max(1, -(-total // per)))

    # ---------- Campus Admin: escalation settings ----------
    def audit(target, change):
        db().execute("INSERT INTO config_audit (actor,target,change) VALUES (?,?,?)", (g.user["name"], target, change))

    def whole(value, low, high, label):
        if isinstance(value, bool) or not str(value).isdigit() or not low <= int(value) <= high:
            raise esc.WorkflowError(f"{label} must be a whole number from {low} to {high}.")
        return int(value)

    def reschedule(where="", args=()):
        """Apply new durations to timers that are already running. Never expires a timer in under 24 hours."""
        cfg = esc.settings(db())
        floor = esc.utcnow() + timedelta(hours=24)
        changed = 0
        for a in db().execute(f"SELECT * FROM escalations WHERE ended_at IS NULL AND intervention_at IS NULL {where}", args).fetchall():
            days = esc.level_days(db(), a["department"], a["level"])
            if days == a["days"]:
                continue
            base = esc.parse(a["last_response_at"] or a["assigned_at"])
            deadline = max(esc.add_days(base, days, cfg["timezone"]), floor)
            db().execute("UPDATE escalations SET days=?, deadline_at=? WHERE id=?", (days, esc.stamp(deadline), a["id"]))
            core.add_event(a["issue_id"], "update", "", f"Response window changed to {days} days by Campus Admin.", g.user["name"], "staff")
            changed += 1
        return changed

    @app.get("/api/escalation/settings")
    @require(admin=True)
    def get_settings():
        departments = [dict(r) for r in db().execute(
            "SELECT d.*, (SELECT COUNT(*) FROM escalations e WHERE e.department=d.name AND e.ended_at IS NULL) AS open_count "
            "FROM departments d ORDER BY d.rowid")]
        marks = ",".join("?" * len(staff_roles))
        staff = [dict(r) for r in db().execute(f"SELECT id,name,email,role FROM users WHERE role IN ({marks}) ORDER BY role,name", staff_roles)]
        return jsonify(settings=esc.settings(db()), departments=departments, staff=staff, categories=core.CATEGORIES,
                       routing={r["category"]: r["department"] for r in db().execute("SELECT * FROM category_routing")},
                       audit=[dict(r) for r in db().execute("SELECT * FROM config_audit ORDER BY id DESC LIMIT 50")])

    @app.put("/api/escalation/settings")
    @require(admin=True)
    def put_settings():
        d = request.get_json(silent=True) or {}
        old = esc.settings(db())
        new = dict(old)
        if "default_days" in d:
            new["default_days"] = whole(d["default_days"], 1, 60, "Default duration")
        if "warn_hours" in d:
            new["warn_hours"] = whole(d["warn_hours"], 1, 168, "Reminder hours")
        if "timezone" in d:
            new["timezone"] = clean(d, "timezone")
            if not esc.valid_zone(new["timezone"]):
                raise esc.WorkflowError("Unknown timezone. Use a name such as Asia/Kolkata.")
        for key, value in new.items():
            if value != old[key]:
                db().execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (key, str(value)))
                audit("Global settings", f"{key.replace('_', ' ')}: {old[key]} -> {value}")
        changed = reschedule() if d.get("apply_open") else 0
        db().commit()
        return jsonify(ok=True, rescheduled=changed)

    @app.post("/api/escalation/departments")
    @require(admin=True)
    def add_department():
        name = " ".join(clean(request.get_json(silent=True) or {}, "name").split())
        if not 2 <= len(name) <= 40:
            raise esc.WorkflowError("Department name needs 2 to 40 characters.")
        if db().execute("SELECT 1 FROM departments WHERE lower(name)=lower(?)", (name,)).fetchone():
            raise esc.WorkflowError("That department already exists.", 409)
        db().execute("INSERT INTO departments (name) VALUES (?)", (name,))
        audit(name, "Department created")
        db().commit()
        return jsonify(ok=True), 201

    @app.put("/api/escalation/departments/<name>")
    @require(admin=True)
    def put_department(name):
        d = request.get_json(silent=True) or {}
        db().execute("BEGIN IMMEDIATE")
        row = esc.department(db(), name)
        if not row:
            raise esc.WorkflowError("Unknown department.", 404)
        before = {level: esc.authority(db(), name, level) for level in esc.LEVELS}
        changes = {}
        for level in esc.LEVELS:
            key = esc.LEVEL_KEY[level]
            if f"{key}_id" in d:
                value = d[f"{key}_id"] or None
                if value is not None:
                    value = whole(value, 1, 10**12, "Person")
                    person = db().execute("SELECT role FROM users WHERE id=?", (value,)).fetchone()
                    if not person or person["role"] != key:
                        raise esc.WorkflowError(f"Pick a {esc.LEVEL_NAME[level]} account for that post.")
                changes[f"{key}_id"] = value
            if f"{key}_days" in d:
                value = d[f"{key}_days"]
                changes[f"{key}_days"] = None if value in (None, "") else whole(value, 1, 60, "Duration")
            if f"{key}_active" in d:
                changes[f"{key}_active"] = int(bool(d[f"{key}_active"]))
        for key in ("notify_email", "notify_warnings"):
            if key in d:
                changes[key] = int(bool(d[key]))
        label = lambda k, v: (db().execute("SELECT name FROM users WHERE id=?", (v,)).fetchone() or ["none"])[0] if k.endswith("_id") else (
            "default" if v is None else v)
        for key, value in changes.items():
            if value != row[key]:
                db().execute(f"UPDATE departments SET {key}=? WHERE name=?", (value, name))  # key comes from the fixed list above
                audit(name, f"{key.replace('_id', '').replace('_', ' ')}: {label(key, row[key])} -> {label(key, value)}")
        # hand running work to the new office holder, keeping the previous assignment in history
        for level in esc.LEVELS:
            after = esc.authority(db(), name, level)
            if (after["id"] if after else None) == (before[level]["id"] if before[level] else None):
                continue
            for a in db().execute("SELECT * FROM escalations WHERE department=? AND level=? AND ended_at IS NULL", (name, level)).fetchall():
                if a["assignee_id"] == (after["id"] if after else None):
                    continue
                issue = db().execute("SELECT * FROM issues WHERE id=?", (a["issue_id"],)).fetchone()
                esc.close(db(), a["id"], "replaced")
                new_id = esc.start(db(), issue, level, "replaced", core.outbox(), actor=g.user["name"])
                esc.add_handover(db(), issue["id"], "replaced", a, new_id, g.user["name"], g.user["id"],
                                 f"{esc.LEVEL_NAME[level]} changed from {a['assignee_name'] or 'vacant'} to "
                                 f"{after['name'] if after else 'vacant'} by Campus Admin.")
        changed = reschedule("AND department=?", (name,)) if d.get("apply_open") else 0
        db().commit()
        return jsonify(ok=True, rescheduled=changed)

    @app.put("/api/escalation/routing")
    @require(admin=True)
    def put_routing():
        d = request.get_json(silent=True) or {}
        names = core.department_names()
        for category, dept in d.items():
            if category not in core.CATEGORIES or dept not in names:
                raise esc.WorkflowError("Unknown category or department.")
            old = core.route_department(category)
            if old != dept:
                db().execute("INSERT OR REPLACE INTO category_routing (category,department) VALUES (?,?)", (category, dept))
                audit("Routing", f"{category}: {old} -> {dept}")
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/escalation/staff")
    @require(admin=True)
    def add_staff():
        d = request.get_json(silent=True) or {}
        name, email, role = clean(d, "name"), clean(d, "email").lower(), d.get("role")
        password = d.get("password") if isinstance(d.get("password"), str) else ""
        if not name or "@" not in email or len(password) < 8 or role not in staff_roles:
            raise esc.WorkflowError("Enter a name, valid email, role and a password of 8+ characters.")
        if len(name) > core.LIMITS["name"] or len(email) > core.LIMITS["email"]:
            raise esc.WorkflowError("Name or email is too long.")
        if db().execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise esc.WorkflowError("This email already has an account.", 409)
        cur = db().execute("INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
                           (name, email, generate_password_hash(password), role))
        audit("Staff accounts", f"Created {role} account for {name} ({email})")
        db().commit()
        return jsonify(ok=True, id=cur.lastrowid), 201

    @app.patch("/api/escalation/staff/<int:uid>")
    @require(admin=True)
    def reset_staff_password(uid):
        password = (request.get_json(silent=True) or {}).get("password")
        row = db().execute("SELECT name,role FROM users WHERE id=?", (uid,)).fetchone()
        if not row or row["role"] not in staff_roles:
            raise esc.WorkflowError("Staff account not found.", 404)
        if not isinstance(password, str) or len(password) < 8:
            raise esc.WorkflowError("The new password needs 8+ characters.")
        db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), uid))
        audit("Staff accounts", f"Password reset for {row['name']}")
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/escalation/run")
    @require(admin=True)
    def run_now():
        summary, queued = esc.run_due(db())
        core.send_outbox(queued)
        return jsonify(summary)
