import os, re, io, csv, sys, json, math, time, hmac, secrets, sqlite3, smtplib, threading, logging, difflib
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
from urllib.parse import quote
from flask import Flask, g, jsonify, request, render_template, session, Response, send_from_directory, abort
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash, check_password_hash
import analytics as insights
import escalation as esc
import workflow

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("CAMPUSCARE_DB", os.path.join(BASE, "campuscare.db"))
UPLOADS = os.environ.get("CAMPUSCARE_UPLOADS", os.path.join(BASE, "uploads"))
os.makedirs(UPLOADS, exist_ok=True)
log = logging.getLogger("campuscare")

CATEGORIES = ["Hostel", "Wi-Fi", "Classroom", "Library", "Canteen", "Transport", "Other"]
STATUSES = ["Open", "In Progress", "Resolved"]
DEPARTMENTS = {"Hostel": "Hostel Warden", "Wi-Fi": "IT Cell", "Classroom": "Maintenance", "Library": "Library Office",
               "Canteen": "Estate Office", "Transport": "Transport Office", "Other": "Admin Office"}
# first-run department list; Campus Admin can add more and change routing in Escalation settings
DEFAULT_DEPARTMENTS = list(dict.fromkeys(DEPARTMENTS.values())) + ["Security Office", "Canteen Office"]
PRIORITY_LEVELS = ["critical", "high", "medium", "low"]
LOCATIONS = ["Hostel A, ground floor", "Hostel A, main gate", "Hostel B, 2nd floor", "Block C", "Computer Lab 2", "Room 204",
             "Library reading hall", "Issue desk", "Main canteen", "Bus stop, gate 2", "Admin block"]
# keywords decide which zone of the campus map an issue belongs to
ZONES = [("Hostel A", ["hostel a"]), ("Hostel B", ["hostel b"]), ("Block C", ["block c"]),
         ("Labs", ["lab"]), ("Classrooms", ["room", "classroom"]), ("Library", ["library", "reading hall", "issue desk"]),
         ("Canteen", ["canteen"]), ("Bus stop", ["bus", "gate 2"]), ("Admin block", ["admin"])]
SLA_DAYS = {"high": 2, "normal": 7, "low": 10}   # target days to resolve, by urgency
BOOST = {"high": 15, "normal": 0, "low": 0}      # added to the priority score
LIMITS = dict(title=80, description=1000, location=80, remark=300, feedback=300, reason=300, name=60, email=120)
MAX_PHOTO = 3 * 1024 * 1024
MAX_ATTACHMENTS = 3
ADMIN_EMAIL = "admin@campus.edu"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
DEMO_STUDENTS = [("Aarav Sharma", "aarav@student.edu"), ("Diya Patel", "diya@student.edu"), ("Rohan Verma", "rohan@student.edu"),
                 ("Meera Singh", "meera@student.edu"), ("Demo Student", "student@campus.edu")]

# (ticket,title,description,category,location,status,upvotes,remark,age_days,owner,resolved_after_days,boost,anonymous,rating,feedback)
SEED = [
    ("CC-A1F203", "Wi-Fi drops every evening in Block C", "Connection fails between 7 and 10 pm. Labs and hostel both affected.", "Wi-Fi", "Block C", "Open", 41, "", 9, 0, 0, 0, 0, None, ""),
    ("CC-F1A329", "College bus 3 runs 20 minutes late", "Morning route reaches after the first lecture starts.", "Transport", "Bus stop, gate 2", "In Progress", 31, "Route timing under review with the transport office.", 8, 1, 0, 0, 0, None, ""),
    ("CC-B7C914", "Water cooler not working on 2nd floor", "No cold water since Monday.", "Hostel", "Hostel B, 2nd floor", "In Progress", 23, "Technician assigned, part ordered.", 6, 2, 0, 0, 0, None, ""),
    ("CC-B3C068", "Power sockets dead in Lab 2", "6 of 20 benches have no power.", "Classroom", "Computer Lab 2", "Open", 19, "", 2, 3, 0, 0, 0, None, ""),
    ("CC-C2D850", "Projector flickers in Room 204", "Slides become unreadable after 10 minutes.", "Classroom", "Room 204", "Open", 17, "", 4, 0, 0, 0, 0, None, ""),
    ("CC-D9E417", "Library reading hall gets too hot", "AC is weak after noon.", "Library", "Library reading hall", "Open", 14, "", 12, 1, 0, 0, 0, None, ""),
    ("CC-A8B752", "Tube light broken in hostel corridor", "Corridor is dark at night, safety concern.", "Hostel", "Hostel A, ground floor", "Resolved", 12, "Replaced by maintenance.", 10, 4, 3, 15, 0, None, ""),
    ("CC-E5F681", "Canteen prices not displayed", "Prices change daily and there is no board.", "Canteen", "Main canteen", "Resolved", 9, "Price board installed.", 15, 3, 4, 0, 0, 5, "Board is clear and updated daily."),
    ("CC-C6D195", "Catalog shows books that are not on the shelf", "Several DSA titles show available but are missing.", "Library", "Issue desk", "Open", 8, "", 1, 2, 0, 0, 0, None, ""),
    ("CC-D4E873", "Wi-Fi password reset not announced", "Students get locked out after the weekly reset.", "Wi-Fi", "Admin block", "In Progress", 6, "IT team will circulate a notice.", 3, 0, 0, 0, 0, None, ""),
    ("CC-G1H204", "Wi-Fi extremely slow in Block C seminar hall", "Video calls and downloads crawl during seminars.", "Wi-Fi", "Block C", "Resolved", 7, "Access point replaced.", 20, 1, 5, 0, 0, 4, "Better now, still slow at peak."),
    ("CC-H2J581", "Wi-Fi access point offline in Block C, 1st floor", "The access point light is off since morning.", "Wi-Fi", "Block C", "In Progress", 11, "Vendor visit scheduled.", 5, 2, 0, 0, 0, None, ""),
    ("CC-J3K692", "Wi-Fi keeps disconnecting in Block C lab", "Network drops every few minutes during practicals.", "Wi-Fi", "Block C", "Open", 3, "", 1, 4, 0, 0, 0, None, ""),
    ("CC-K4L703", "No security guard at Hostel A entrance at night", "The gate stays unattended after 11 pm, this is a safety concern.", "Hostel", "Hostel A, main gate", "Open", 15, "", 3, 2, 0, 15, 1, None, ""),
    ("CC-M6N925", "Bus 5 air conditioning not working", "The bus is unbearably hot in the afternoon trip.", "Transport", "Bus stop, gate 2", "Resolved", 5, "Compressor repaired.", 6, 0, 2, 0, 0, 3, "Fixed, but it took a while."),
    ("CC-L5M814", "Broken bench in Room 101", "Two benches are cracked and unsafe to sit on.", "Classroom", "Room 101", "Resolved", 4, "Benches replaced.", 8, 3, 2, 0, 0, 5, "Quick fix, thank you."),
]

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=MAX_ATTACHMENTS * MAX_PHOTO + 512 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1", PERMANENT_SESSION_LIFETIME=timedelta(days=7))


def load_secret():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(os.path.dirname(DB), ".secret_key")
    try:
        if os.path.exists(path):
            return open(path).read().strip()
        key = secrets.token_hex(32)
        with open(path, "w") as f:
            f.write(key)
        return key
    except OSError:
        return secrets.token_hex(32)  # sessions reset on restart, still safe


app.secret_key = load_secret()


# ---------- database ----------
def connect():
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


NEW_COLS = {"photo": "TEXT NOT NULL DEFAULT ''", "department": "TEXT NOT NULL DEFAULT ''", "due_at": "TEXT",
            "boost": "INTEGER NOT NULL DEFAULT 0", "anonymous": "INTEGER NOT NULL DEFAULT 0", "resolved_at": "TEXT",
            "rating": "INTEGER", "feedback": "TEXT NOT NULL DEFAULT ''", "merged_into": "INTEGER", "reopened": "INTEGER NOT NULL DEFAULT 0",
            "submit_key": "TEXT", "overdue_notified_for": "TEXT"}
EVENT_COLS = {"visibility": "TEXT NOT NULL DEFAULT 'public'", "actor_id": "INTEGER"}


def migrate(conn):
    """Upgrade a database created by an older version, so nobody has to delete campuscare.db."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(issues)")}
    for col, ddl in NEW_COLS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE issues ADD COLUMN {col} {ddl}")
    have = {r[1] for r in conn.execute("PRAGMA table_info(issue_events)")}
    for col, ddl in EVENT_COLS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE issue_events ADD COLUMN {col} {ddl}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_issues_submit ON issues(user_id, submit_key) WHERE submit_key IS NOT NULL")
    conn.execute("UPDATE issues SET due_at=datetime(created_at,'+7 days') WHERE due_at IS NULL")
    conn.execute("UPDATE issues SET resolved_at=datetime(created_at,'+3 days') WHERE status='Resolved' AND resolved_at IS NULL")
    for cat, dept in DEPARTMENTS.items():
        conn.execute("UPDATE issues SET department=? WHERE department='' AND category=?", (dept, cat))


def seed(conn):
    for name, email in DEMO_STUDENTS:
        conn.execute("INSERT OR IGNORE INTO users (name,email,password_hash) VALUES (?,?,?)", (name, email, generate_password_hash("student123")))
    owners = [conn.execute("SELECT id,name FROM users WHERE email=?", (e,)).fetchone() for _, e in DEMO_STUDENTS]
    for (ticket, title, desc, cat, loc, status, votes, remark, age, o, res_after, boost, anon, rating, fb) in SEED:
        created = f"-{age} days"
        owner = owners[o]
        cur = conn.execute(
            "INSERT INTO issues (ticket,title,description,category,location,status,upvotes,remark,created_at,user_id,department,due_at,boost,anonymous,rating,feedback) "
            "VALUES (?,?,?,?,?,?,?,?,datetime('now',?),?,?,datetime('now',?,?),?,?,?,?)",
            (ticket, title, desc, cat, loc, status, votes, remark, created, owner["id"], DEPARTMENTS[cat], created, "+2 days" if boost else "+7 days", boost, anon, rating, fb))
        iid = cur.lastrowid

        def ev(kind, st, note, actor, offset="+0 days"):
            conn.execute("INSERT INTO issue_events (issue_id,kind,status,note,actor,created_at) VALUES (?,?,?,?,?,datetime('now',?,?))",
                         (iid, kind, st, note, actor, created, offset))
        ev("reported", "Open", "", "Anonymous" if anon else owner["name"])
        ev("assigned", "", DEPARTMENTS[cat], "System")
        if status != "Open":
            ev("status", "In Progress", remark if status == "In Progress" else "Work started.", "Campus Admin", "+1 days")
        if status == "Resolved":
            conn.execute("UPDATE issues SET resolved_at=datetime('now',?,?) WHERE id=?", (created, f"+{res_after} days", iid))
            ev("status", "Resolved", remark, "Campus Admin", f"+{res_after} days")


def init_db():
    conn = connect()
    try:
        with conn:
            conn.executescript(open(os.path.join(BASE, "schema.sql"), encoding="utf-8").read())
            migrate(conn)
            if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
                conn.execute("INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,'admin')",
                             ("Campus Admin", ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD)))
            if conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 0:
                seed(conn)
            workflow.setup(conn, DEFAULT_DEPARTMENTS, DEPARTMENTS)
    finally:
        conn.close()


# ---------- auth, security ----------
def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    return db().execute("SELECT id,name,email,role FROM users WHERE id=?", (uid,)).fetchone()


def require(admin=False, roles=None):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **k):
            user = current_user()
            if not user:
                return jsonify(error="Please log in."), 401
            if admin and user["role"] != "admin":
                return jsonify(error="Admin access only."), 403
            if roles and user["role"] not in roles:
                return jsonify(error="You do not have access to this."), 403
            g.user = user
            return f(*a, **k)
        return wrapper
    return deco


def is_staff(user):
    return user["role"] in esc.STAFF_ROLES


@app.before_request
def csrf_guard():
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and request.path.startswith("/api/"):
        token = session.get("csrf")
        if not token or not hmac.compare_digest(token, request.headers.get("X-CSRF-Token", "")):
            return jsonify(error="Session expired. Refresh the page and try again."), 403


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                            "font-src https://fonts.gstatic.com; img-src 'self' data: blob:; script-src 'self'; frame-ancestors 'none'")
    return resp


@app.errorhandler(HTTPException)
def http_error(e):
    if request.path.startswith("/api/"):
        msg = "Upload is too large (max 3 MB per file)." if e.code == 413 else e.description
        return jsonify(error=msg), e.code
    return e


FAILS = defaultdict(list)  # (ip, email) -> timestamps of failed logins
MAX_FAILS, WINDOW = 5, 300


def throttled(key):
    now = time.time()
    FAILS[key] = [t for t in FAILS[key] if now - t < WINDOW]
    return len(FAILS[key]) >= MAX_FAILS


def clean(d, key, default=""):
    v = d.get(key, default)
    return v.strip() if isinstance(v, str) else default


def too_long(d, *keys):
    return next((k for k in keys if len(clean(d, k)) > LIMITS[k]), None)


# ---------- email + notifications ----------
def send_email(to, subject, body):
    """Sends in the background and returns the thread (None when email is switched off)."""
    host = os.environ.get("SMTP_HOST")
    if not host or not to:
        return None

    def run():
        try:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = subject, os.environ.get("SMTP_FROM", "campuscare@localhost"), ", ".join(to)
            msg.set_content(body)
            with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587)), timeout=10) as s:
                s.starttls()
                if os.environ.get("SMTP_USER"):
                    s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
                s.send_message(msg)
        except Exception as exc:  # never let email break a request
            log.warning("email failed: %s", exc)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def outbox():
    if "outbox" not in g:
        g.outbox = []
    return g.outbox


def notify(user_ids, issue_id, message, skip=None):
    esc.notify(db(), outbox(), user_ids, issue_id, message, skip=skip)


@app.after_request
def deliver_email(resp):
    queued = g.pop("outbox", None)
    if queued and resp.status_code < 400:  # only after the change was committed
        send_outbox(queued)
    return resp


def send_outbox(queued):
    threads = [send_email(to, "CampusCare update", message) for to, message in queued]
    return [t for t in threads if t]


def stakeholders(iid):
    d = db()
    ids = {r[0] for r in d.execute("SELECT user_id FROM votes WHERE issue_id=?", (iid,))}
    row = d.execute("SELECT user_id FROM issues WHERE id=?", (iid,)).fetchone()
    if row and row["user_id"]:
        ids.add(row["user_id"])
    return ids


def admin_ids():
    return set(esc.admin_ids(db()))


def add_event(iid, kind, status="", note="", actor="", visibility="public"):
    uid = g.user["id"] if "user" in g and actor not in ("System", "Anonymous") else None
    esc.add_event(db(), iid, kind, status, note, actor, visibility, uid)


def department_names(conn=None):
    return [r[0] for r in (conn or db()).execute("SELECT name FROM departments ORDER BY rowid")]


def route_department(category):
    row = db().execute("SELECT department FROM category_routing WHERE category=?", (category,)).fetchone()
    return row[0] if row else DEPARTMENTS[category]


# ---------- text smarts: category and urgency suggestions, duplicate matching ----------
KEYWORDS = {
    "Wi-Fi": ["wifi", "internet", "network", "router", "bandwidth", "disconnect", "access point", "password reset", "lan cable"],
    "Hostel": ["hostel", "warden", "geyser", "water cooler", "corridor", "laundry", "washroom", "bathroom", "toilet", "room fan", "security guard"],
    "Classroom": ["classroom", "projector", "lab", "bench", "whiteboard", "smart board", "lecture", "socket", "podium", "desk"],
    "Library": ["library", "book", "catalog", "reading hall", "journal", "librarian"],
    "Canteen": ["canteen", "food", "mess", "price", "hygiene", "tea", "snack", "menu", "lunch", "meal"],
    "Transport": ["bus", "transport", "route", "driver", "shuttle", "vehicle", "parking"],
}
URGENT = ["safety", "unsafe", "dark at night", "fire", "spark", "short circuit", "electric shock", "shock", "leak", "flood", "harass",
          "ragging", "theft", "stolen", "injur", "accident", "emergency", "broken glass", "gas", "smoke", "snake", "no water",
          "security guard", "unattended", "exposed wire", "fell", "collapse"]
LOW = ["paint", "colour", "color", "decor", "suggestion", "would be nice", "poster", "cosmetic", "aesthetic"]
STOP = set("a an the is are was were in on at of to for and or not no with from by it its this that be been has have had very too".split())


def norm(text):
    return re.sub(r"wi[\s-]?fi", "wifi", text.lower())


def toks(text):
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", norm(text)) if w not in STOP]


def tfidf_rank(query, docs):
    """Cosine similarity of query against docs [(key, text)] using TF-IDF. Pure Python, no dependencies."""
    corpus = [toks(t) for _, t in docs]
    q = toks(query)
    df = Counter()
    for doc in corpus + [q]:
        df.update(set(doc))
    n = len(corpus) + 1
    idf = lambda w: math.log((1 + n) / (1 + df[w])) + 1
    vec = lambda ts: {w: c * idf(w) for w, c in Counter(ts).items()}
    qv = vec(q)
    qn = math.sqrt(sum(v * v for v in qv.values()))
    out = []
    for (key, _), doc in zip(docs, corpus):
        dv = vec(doc)
        dn = math.sqrt(sum(v * v for v in dv.values()))
        score = sum(v * dv.get(w, 0) for w, v in qv.items()) / (qn * dn) if qn and dn else 0
        out.append((score, key))
    return sorted(out, key=lambda x: -x[0])


def has(text, word):
    return re.search(r"\b" + re.escape(word), text) is not None


def suggest_text(title, desc=""):
    text = norm((title + " ") * 2 + desc)
    scores = {c: [k for k in kws if has(text, k)] for c, kws in KEYWORDS.items()}
    best = max(scores, key=lambda c: len(scores[c]))
    reasons = scores[best]
    category, confidence = (best, "high" if len(reasons) > 1 else "medium") if reasons else ("Other", "low")
    if not reasons and len(title.strip()) >= 6:  # fall back to the closest existing issue
        rows = db().execute("SELECT category,title,description FROM issues WHERE merged_into IS NULL").fetchall()
        ranked = tfidf_rank(title + " " + desc, [(i, r["title"] + " " + r["description"]) for i, r in enumerate(rows)])
        if ranked and ranked[0][0] > 0.25:
            category, confidence, reasons = rows[ranked[0][1]]["category"], "low", ["similar to an existing report"]
    hits = [w for w in URGENT if has(text, w)]
    urgency = "high" if hits else "low" if any(has(text, w) for w in LOW) else "normal"
    return dict(category=category, confidence=confidence, urgency=urgency, reasons=reasons[:4], urgent_reasons=hits[:3])


def find_similar(title, desc="", exclude=None, limit=3, threshold=0.3):
    rows = db().execute("SELECT id,ticket,title,description,upvotes,status FROM issues WHERE status!='Resolved' AND merged_into IS NULL").fetchall()
    rows = [r for r in rows if r["id"] != exclude]
    ranked = tfidf_rank(title + " " + desc, [(i, r["title"] + " " + r["description"]) for i, r in enumerate(rows)])
    out = []
    for cos, i in ranked:
        r = rows[i]
        score = 0.7 * cos + 0.3 * difflib.SequenceMatcher(None, title.lower(), r["title"].lower()).ratio()
        if score > threshold:
            out.append(dict(id=r["id"], ticket=r["ticket"], title=r["title"], upvotes=r["upvotes"], status=r["status"], score=round(score, 2)))
    return sorted(out, key=lambda x: -x["score"])[:limit]


# ---------- issue queries ----------
DUE = "COALESCE(i.due_at,datetime(i.created_at,'+7 days'))"
AGE = "CAST(julianday('now')-julianday(i.created_at) AS INTEGER)"
SCORE = f"CASE WHEN i.status!='Resolved' AND i.merged_into IS NULL THEN i.upvotes*2+{AGE}+i.boost ELSE -1 END"
# readable bands over the existing priority score
LEVEL = (f"CASE WHEN i.status='Resolved' OR i.merged_into IS NOT NULL THEN 'closed' "
         f"WHEN i.boost>=15 OR ({SCORE})>=40 THEN 'critical' WHEN ({SCORE})>=25 THEN 'high' "
         f"WHEN ({SCORE})>=12 THEN 'medium' ELSE 'low' END")
OVERDUE = f"(i.status!='Resolved' AND i.merged_into IS NULL AND julianday('now')>julianday({DUE}))"
ISSUE_FROM = ("FROM issues i LEFT JOIN users u ON u.id=i.user_id LEFT JOIN issues m ON m.id=i.merged_into "
              "LEFT JOIN escalations e ON e.issue_id=i.id AND e.ended_at IS NULL")
ISSUE_SQL = (
    "SELECT i.id,i.ticket,i.title,i.description,i.category,i.location,i.status,i.upvotes,i.remark,i.created_at,i.photo,i.department,"
    f"{DUE} AS due_at,i.boost,i.anonymous,i.resolved_at,i.rating,i.feedback,i.reopened,"
    "CASE WHEN i.anonymous=1 THEN NULL ELSE u.name END AS author,"
    "(i.user_id IS NOT NULL AND i.user_id=:me) AS mine, m.ticket AS merged_ticket,"
    f"{AGE} AS age,"
    "EXISTS(SELECT 1 FROM votes v WHERE v.issue_id=i.id AND v.user_id=:me) AS voted,"
    f"{OVERDUE} AS overdue, {SCORE} AS priority, {LEVEL} AS priority_level,"
    "(i.status!='Resolved' AND EXISTS(SELECT 1 FROM issue_events s WHERE s.issue_id=i.id AND s.kind='status' AND s.status='In Progress')) AS started,"
    "e.level AS esc_level, e.status AS esc_status, e.assignee_name AS esc_assignee, e.assignee_id AS esc_assignee_id,"
    "e.deadline_at AS esc_deadline, e.origin AS esc_origin, e.assigned_at AS esc_assigned, (e.intervention_at IS NOT NULL) AS intervention "
    f"{ISSUE_FROM}")
PRIVATE_FIELDS = ("esc_level", "esc_status", "esc_assignee", "esc_deadline", "esc_origin", "esc_assigned", "intervention")


def shape(r, user=None):
    user = user or g.user
    d = dict(r)
    for k in ("voted", "overdue", "mine", "anonymous", "started", "intervention"):
        d[k] = bool(d[k])
    d["urgent"] = d["boost"] >= 15
    d["photo"] = "/uploads/" + d["photo"] if d["photo"] else ""
    d["author"] = d["author"] or "Anonymous"
    d["can_vote"] = user["role"] == "student" and not d["voted"] and d["status"] != "Resolved" and not d["merged_ticket"]
    d["mine_to_answer"] = d.pop("esc_assignee_id") == user["id"]
    if user["role"] == "student" and not d["mine"]:  # escalation details belong to the reporter and the staff
        for k in PRIVATE_FIELDS:
            d.pop(k)
    return d


def fetch_issue(where, arg):
    row = db().execute(f"{ISSUE_SQL} WHERE {where}", {"me": g.user["id"], "a": arg}).fetchone()
    return shape(row) if row else None


def issue_with_events(where, arg):
    issue = fetch_issue(where, arg)
    if not issue:
        return jsonify(error="Issue not found."), 404
    if is_staff(g.user) and not workflow.can_view(db(), g.user, issue["id"]):
        return jsonify(error="This issue is not assigned to your authority."), 403
    return jsonify(workflow.detail(db(), g.user, issue))


def save_upload(f, folder, allow_pdf=False):
    """Store an upload after checking its size and file signature. Returns the random file name."""
    data = f.read(MAX_PHOTO + 1)
    if not data:
        return ""
    what = "Attachment" if allow_pdf else "Photo"
    if len(data) > MAX_PHOTO:
        raise ValueError(f"{what} is too large (max 3 MB).")
    kinds = [(b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif")] + ([(b"%PDF-", "pdf")] if allow_pdf else [])
    ext = next((e for sig, e in kinds if data.startswith(sig)), "webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None)
    if not ext:
        raise ValueError(f"{what} must be a PNG, JPG, GIF or WebP image" + (" or a PDF." if allow_pdf else "."))
    os.makedirs(folder, exist_ok=True)
    name = f"{secrets.token_hex(12)}.{ext}"
    with open(os.path.join(folder, name), "wb") as out:
        out.write(data)
    return name


def save_photo(f):
    return save_upload(f, UPLOADS)


# ---------- pages ----------
@app.route("/")
def index():
    return render_template("index.html", categories=CATEGORIES, statuses=STATUSES, departments=department_names(), locations=LOCATIONS,
                           demo_staff=os.environ.get("DEMO_STAFF") == "1")


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/uploads/<name>")
@require()
def uploaded(name):
    if not re.fullmatch(r"[0-9a-f]{24}\.(png|jpg|gif|webp)", name):
        abort(404)
    if is_staff(g.user):
        row = db().execute("SELECT id FROM issues WHERE photo=?", (name,)).fetchone()
        if not row or not workflow.can_view(db(), g.user, row["id"]):
            abort(404)
    resp = send_from_directory(UPLOADS, name, max_age=3600)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@app.get("/healthz")
def healthz():
    return jsonify(ok=True)


# ---------- accounts ----------
@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw = clean(d, "name"), clean(d, "email").lower(), d.get("password") or ""
    if not name or "@" not in email or len(pw) < 6:
        return jsonify(error="Enter your name, a valid email and a password of 6+ characters."), 400
    if len(name) > LIMITS["name"] or len(email) > LIMITS["email"]:
        return jsonify(error="Name or email is too long."), 400
    if db().execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        return jsonify(error="This email is already registered. Log in instead."), 409
    cur = db().execute("INSERT INTO users (name,email,password_hash) VALUES (?,?,?)", (name, email, generate_password_hash(pw)))
    db().commit()
    session["uid"] = cur.lastrowid
    session.permanent = True
    return jsonify(ok=True), 201


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    email = clean(d, "email").lower()
    key = (request.remote_addr, email)
    if throttled(key):
        return jsonify(error="Too many failed attempts. Please wait a few minutes and try again."), 429
    row = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], d.get("password") or ""):
        FAILS[key].append(time.time())
        return jsonify(error="Wrong email or password."), 401
    wanted = d.get("role")
    if wanted and wanted != row["role"] and not (wanted == "staff" and row["role"] in esc.STAFF_ROLES):
        if row["role"] in esc.STAFF_ROLES:
            return jsonify(error="This is a department staff account. Go back and choose Department staff."), 403
        return jsonify(error=f"This is a {row['role']} account. Go back and choose {row['role'].title()}."), 403
    FAILS.pop(key, None)
    session["uid"] = row["id"]
    session.permanent = True
    return jsonify(ok=True)


@app.post("/api/logout")
def logout():
    session.pop("uid", None)  # keep the CSRF token so the login screen keeps working
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    u = current_user()
    cfg = esc.settings(db())
    return jsonify(user=dict(u) if u else None, csrf=session["csrf"], departments=department_names(), timezone=cfg["timezone"],
                   posts=workflow.posts(db(), u["id"]) if u and is_staff(u) else [])


# ---------- issues ----------
def issue_filters(args_in, user):
    """WHERE clause shared by the issue list and the CSV export, so an export matches what is on screen."""
    where, args = ["1=1"], {"me": user["id"]}
    if args_in.get("mine"):
        where.append("i.user_id=:me")
    else:
        where.append("i.merged_into IS NULL")
    if is_staff(user):
        where.append(workflow.SCOPE)
    for key in ("category", "status", "department"):
        if args_in.get(key):
            where.append(f"i.{key}=:{key}")
            args[key] = args_in[key]
    q = (args_in.get("q") or "").strip()
    if q:
        where.append("(i.title LIKE :q ESCAPE '!' OR i.description LIKE :q ESCAPE '!' OR i.ticket LIKE :q ESCAPE '!' OR i.location LIKE :q ESCAPE '!')")
        args["q"] = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    if args_in.get("priority") in PRIORITY_LEVELS:
        where.append(f"({LEVEL})=:priority")
        args["priority"] = args_in["priority"]
    if args_in.get("overdue"):
        where.append(OVERDUE)
    stage = args_in.get("escalation")
    if stage in ("1", "2", "3") and user["role"] != "student":
        where.append("e.level=:stage")
        args["stage"] = int(stage)
    elif stage == "intervention" and user["role"] != "student":
        where.append("e.intervention_at IS NOT NULL")
    return " AND ".join(where), args


SORTS = {"priority": "priority DESC, i.id DESC", "votes": "i.upvotes DESC, i.id DESC", "new": "i.created_at DESC, i.id DESC"}


@app.get("/api/issues")
@require()
def list_issues():
    cond, args = issue_filters(request.args, g.user)
    total = db().execute(f"SELECT COUNT(*) {ISSUE_FROM} WHERE {cond}", args).fetchone()[0]
    per = request.args.get("per_page", type=int) or 10
    per = min(max(per, 1), 50)
    page = max(request.args.get("page", type=int) or 1, 1)
    order = SORTS.get(request.args.get("sort", "priority"), SORTS["new"])
    rows = db().execute(f"{ISSUE_SQL} WHERE {cond} ORDER BY {order} LIMIT :lim OFFSET :off", {**args, "lim": per, "off": (page - 1) * per}).fetchall()
    return jsonify(items=[shape(r) for r in rows], total=total, page=page, pages=max(1, math.ceil(total / per)))


@app.get("/api/issues/<int:iid>")
@require()
def issue_detail(iid):
    return issue_with_events("i.id=:a", iid)


@app.get("/api/track/<ticket>")
@require()
def track(ticket):
    return issue_with_events("i.ticket=:a", ticket.upper())


@app.post("/api/issues")
@require()
def create_issue():
    if is_staff(g.user):
        return jsonify(error="Department staff accounts cannot file reports."), 403
    if request.mimetype == "multipart/form-data":
        d, photo = request.form, request.files.get("photo")
    else:
        d, photo = request.get_json(silent=True) or {}, None
    f = {k: clean(d, k) for k in ("title", "description", "category", "location")}
    if not all(f.values()) or f["category"] not in CATEGORIES:
        return jsonify(error="Fill every field and pick a valid category."), 400
    if bad := too_long(f, "title", "description", "location"):
        return jsonify(error=f"The {bad} is too long (max {LIMITS[bad]} characters)."), 400
    anonymous = str(d.get("anonymous", "")).lower() in ("1", "true", "on", "yes")
    key = clean(d, "submit_key")[:64] or None
    if key and (again := resubmission(key)):  # a double click or a retry after a lost response
        return again
    # Same problem already reported? Add +1 to it instead of creating a duplicate ticket.
    if str(d.get("force", "")).lower() not in ("1", "true", "on", "yes"):
        twin = next(iter(find_similar(f["title"], f["description"], limit=1, threshold=0.55)), None)
        if twin:
            added = 0
            if g.user["role"] == "student":
                added = db().execute("INSERT OR IGNORE INTO votes (user_id,issue_id) VALUES (?,?)", (g.user["id"], twin["id"])).rowcount
            if added:
                db().execute("UPDATE issues SET upvotes=upvotes+1 WHERE id=?", (twin["id"],))
            db().commit()
            return jsonify(merged=True, already_voted=not added, id=twin["id"], ticket=twin["ticket"], title=twin["title"],
                           upvotes=twin["upvotes"] + added, status=twin["status"]), 200
    try:
        photo_name = save_photo(photo) if photo and photo.filename else ""
    except ValueError as e:
        return jsonify(error=str(e)), 400
    s = suggest_text(f["title"], f["description"])
    urgency, dept = s["urgency"], route_department(f["category"])
    for attempt in range(5):
        ticket = "CC-" + secrets.token_hex(3).upper()
        try:
            cur = db().execute(
                "INSERT INTO issues (ticket,title,description,category,location,user_id,photo,department,due_at,boost,anonymous,submit_key) "
                "VALUES (?,?,?,?,?,?,?,?,datetime('now',?),?,?,?)",
                (ticket, f["title"], f["description"], f["category"], f["location"], g.user["id"], photo_name, dept,
                 f"+{SLA_DAYS[urgency]} days", BOOST[urgency], int(anonymous), key))
            break
        except sqlite3.IntegrityError:
            db().rollback()
            if key and (again := resubmission(key)):  # the same form arrived twice at the same moment
                if photo_name:
                    os.remove(os.path.join(UPLOADS, photo_name))
                return again
            if attempt == 4:
                raise
    iid = cur.lastrowid
    add_event(iid, "reported", "Open", "", "Anonymous" if anonymous else g.user["name"])
    add_event(iid, "assigned", "", dept, "System")
    esc.start(db(), db().execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone(), 1, "new", outbox())
    notify([g.user["id"]], iid, f"We received your issue {ticket}: {f['title']}. It was sent to {dept}.")
    if urgency == "high":
        notify(admin_ids(), iid, f"Urgent issue {ticket}: {f['title']} ({f['location']})", skip=g.user["id"])
    db().commit()
    return jsonify(ticket=ticket, id=iid, urgency=urgency, department=dept, due_days=SLA_DAYS[urgency]), 201


def resubmission(key):
    row = db().execute("SELECT id,ticket,department,boost,CAST(round(julianday(due_at)-julianday(created_at)) AS INTEGER) days "
                       "FROM issues WHERE user_id=? AND submit_key=?", (g.user["id"], key)).fetchone()
    if not row:
        return None
    return jsonify(ticket=row["ticket"], id=row["id"], urgency="high" if row["boost"] >= 15 else "normal",
                   department=row["department"], due_days=row["days"], repeated=True), 200


@app.post("/api/issues/<int:iid>/upvote")
@require()
def upvote(iid):
    row = db().execute("SELECT status,merged_into FROM issues WHERE id=?", (iid,)).fetchone()
    if not row:
        return jsonify(error="Issue not found."), 404
    if g.user["role"] != "student":
        return jsonify(error="Admins cannot upvote." if g.user["role"] == "admin" else "Only students can upvote."), 403
    if row["status"] == "Resolved" or row["merged_into"]:
        return jsonify(error="This issue is closed for voting."), 400
    cur = db().execute("INSERT OR IGNORE INTO votes (user_id,issue_id) VALUES (?,?)", (g.user["id"], iid))
    if cur.rowcount:  # the (user, issue) primary key makes a second vote impossible
        db().execute("UPDATE issues SET upvotes=upvotes+1 WHERE id=?", (iid,))
    db().commit()
    total = db().execute("SELECT upvotes FROM issues WHERE id=?", (iid,)).fetchone()[0]
    return jsonify(ok=True, added=bool(cur.rowcount), upvotes=total)


@app.patch("/api/issues/<int:iid>")
@require(admin=True)
def update_issue(iid):
    d = request.get_json(silent=True) or {}
    d_ = db()
    d_.execute("BEGIN IMMEDIATE")
    row = d_.execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    if not row:
        return jsonify(error="Issue not found."), 404
    status = d.get("status", row["status"])
    remark = clean(d, "remark", row["remark"]) if "remark" in d else row["remark"]
    dept = d.get("department", row["department"])
    if status not in STATUSES:
        return jsonify(error="Invalid status."), 400
    if dept != row["department"] and dept not in department_names():
        return jsonify(error="Unknown department."), 400
    if remark != row["remark"] and len(remark) > LIMITS["remark"]:
        return jsonify(error=f"Remark is too long (max {LIMITS['remark']} characters)."), 400
    due_days = d.get("due_days")
    if due_days not in (None, "") and not (str(due_days).isdigit() and 1 <= int(due_days) <= 60):
        return jsonify(error="Target days must be between 1 and 60."), 400
    if row["merged_into"] and status != row["status"]:
        return jsonify(error="This ticket was merged. Update the ticket it was merged into."), 400
    d_.execute("UPDATE issues SET status=?, remark=?, department=? WHERE id=?", (status, remark, dept, iid))
    if status == "Resolved" and not row["resolved_at"]:
        d_.execute("UPDATE issues SET resolved_at=datetime('now') WHERE id=?", (iid,))
    elif status != "Resolved" and row["resolved_at"]:
        d_.execute("UPDATE issues SET resolved_at=NULL WHERE id=?", (iid,))
    actor = g.user["name"]
    if dept != row["department"]:
        add_event(iid, "assigned", "", dept, actor)
    if due_days not in (None, ""):
        d_.execute("UPDATE issues SET due_at=datetime('now',?) WHERE id=?", (f"+{int(due_days)} days", iid))
        add_event(iid, "update", "", f"Target date set to {int(due_days)} days from now.", actor)
    if status != row["status"]:
        add_event(iid, "status", status, remark, actor)
    elif remark != row["remark"]:
        add_event(iid, "update", "", remark, actor)
    # escalation timers follow the issue
    fresh = d_.execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    if status == "Resolved":
        esc.stop(d_, iid)
    elif dept != row["department"]:
        esc.reassign(d_, fresh, row["department"], g.user, clean(d, "handover_note")[:esc.HANDOVER_LIMIT], outbox())
    elif row["status"] == "Resolved" and not row["merged_into"] and not esc.current(d_, iid):
        esc.start(d_, fresh, 1, "reopen", outbox(), actor=actor)
    if status != row["status"] or remark != row["remark"]:
        notify(stakeholders(iid), iid, workflow.update_message(row, status, remark), skip=g.user["id"])
    if status == "Resolved" and row["status"] != "Resolved":
        workflow.notify_past_authorities(d_, outbox(), row, g.user["id"])
    d_.commit()
    return jsonify(ok=True)


@app.post("/api/issues/<int:iid>/rate")
@require()
def rate(iid):
    d = request.get_json(silent=True) or {}
    row = db().execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    if not row:
        return jsonify(error="Issue not found."), 404
    if row["user_id"] != g.user["id"]:
        return jsonify(error="Only the student who reported this can rate it."), 403
    if row["status"] != "Resolved":
        return jsonify(error="You can rate an issue once it is resolved."), 400
    if row["rating"]:
        return jsonify(error="You already rated this issue."), 409
    rating, fb = d.get("rating"), clean(d, "feedback")
    if not (isinstance(rating, int) and 1 <= rating <= 5) or len(fb) > LIMITS["feedback"]:
        return jsonify(error="Pick 1 to 5 stars and keep feedback under 300 characters."), 400
    db().execute("UPDATE issues SET rating=?, feedback=? WHERE id=?", (rating, fb, iid))
    add_event(iid, "rated", "", f"{rating}/5" + (f": {fb}" if fb else ""), "Anonymous" if row["anonymous"] else g.user["name"])
    if rating <= 2:
        notify(admin_ids(), iid, f"Low rating ({rating}/5) on {row['ticket']}: {row['title']}")
    db().commit()
    return jsonify(ok=True)


@app.post("/api/issues/<int:iid>/reopen")
@require()
def reopen(iid):
    d = request.get_json(silent=True) or {}
    row = db().execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    if not row:
        return jsonify(error="Issue not found."), 404
    if row["user_id"] != g.user["id"]:
        return jsonify(error="Only the student who reported this can reopen it."), 403
    if row["status"] != "Resolved":
        return jsonify(error="Only resolved issues can be reopened."), 400
    reason = clean(d, "reason")
    if len(reason) > LIMITS["reason"]:
        return jsonify(error="Reason is too long."), 400
    db().execute("UPDATE issues SET status='Open', resolved_at=NULL, rating=NULL, feedback='', reopened=reopened+1, boost=boost+10, "
                 "due_at=datetime('now','+3 days') WHERE id=?", (iid,))
    add_event(iid, "reopened", "Open", reason or "Problem is not fixed.", "Anonymous" if row["anonymous"] else g.user["name"])
    fresh = db().execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    if fresh["department"] and not fresh["merged_into"] and not esc.current(db(), iid):
        esc.start(db(), fresh, 1, "reopen", outbox())
    notify(admin_ids(), iid, f"{row['ticket']} was reopened: {reason or 'problem is not fixed'}")
    db().commit()
    return jsonify(ok=True)


@app.get("/api/issues/<int:iid>/duplicates")
@require(admin=True)
def duplicates(iid):
    row = db().execute("SELECT title,description FROM issues WHERE id=?", (iid,)).fetchone()
    if not row:
        return jsonify(error="Issue not found."), 404
    return jsonify(find_similar(row["title"], row["description"], exclude=iid, limit=3, threshold=0.35))


@app.post("/api/issues/<int:iid>/merge")
@require(admin=True)
def merge(iid):
    into = (request.get_json(silent=True) or {}).get("into")
    d = db()
    src = d.execute("SELECT * FROM issues WHERE id=?", (iid,)).fetchone()
    dst = d.execute("SELECT * FROM issues WHERE id=?", (into,)).fetchone() if isinstance(into, int) else None
    if not src or not dst or src["id"] == dst["id"]:
        return jsonify(error="Pick a different, existing issue to merge into."), 400
    if src["merged_into"] or dst["merged_into"] or dst["status"] == "Resolved":
        return jsonify(error="The target must be an open issue that has not been merged."), 400
    voters = [r[0] for r in d.execute("SELECT user_id FROM votes WHERE issue_id=?", (iid,))]
    if src["user_id"]:
        voters.append(src["user_id"])
    gained = 0
    for uid in set(voters):
        gained += d.execute("INSERT OR IGNORE INTO votes (user_id,issue_id) VALUES (?,?)", (uid, dst["id"])).rowcount
    anonymous_votes = max(src["upvotes"] - len(voters), 0)  # seeded or legacy votes with no voter record
    d.execute("UPDATE issues SET upvotes=upvotes+? WHERE id=?", (gained + anonymous_votes, dst["id"]))
    d.execute("UPDATE issues SET merged_into=?, remark=? WHERE id=?", (dst["id"], f"Merged into {dst['ticket']}", iid))
    esc.stop(d, iid, "merged")
    add_event(iid, "merged", "", f"Merged into {dst['ticket']}", g.user["name"])
    add_event(dst["id"], "update", "", f"{src['ticket']} was merged into this issue.", g.user["name"])
    notify(set(voters), dst["id"], f"{src['ticket']} was a duplicate and is now tracked as {dst['ticket']}. You will get updates there.", skip=g.user["id"])
    d.commit()
    return jsonify(ok=True)


@app.get("/api/similar")
@require(roles=("student", "admin"))
def similar():
    t = request.args.get("title", "").strip()
    if len(t) < 6:
        return jsonify([])
    return jsonify(find_similar(t, request.args.get("description", "")))


@app.get("/api/suggest")
@require()
def suggest():
    t = request.args.get("title", "").strip()
    if len(t) < 6:
        return jsonify(None)
    return jsonify(suggest_text(t, request.args.get("description", "")))


@app.get("/api/locations")
@require()
def locations():
    return jsonify(LOCATIONS)


# ---------- insight ----------
LIVE = "status!='Resolved' AND merged_into IS NULL"
LATE = f"{LIVE} AND julianday('now')>julianday(COALESCE(due_at,datetime(created_at,'+7 days')))"


@app.get("/api/stats")
@require(roles=("student", "admin"))
def stats():
    d = db()
    by_status = {r["status"]: r["n"] for r in d.execute("SELECT status, COUNT(*) n FROM issues WHERE merged_into IS NULL GROUP BY status")}
    by_cat = {r["category"]: r["n"] for r in d.execute("SELECT category, COUNT(*) n FROM issues WHERE merged_into IS NULL GROUP BY category")}
    late = d.execute(f"SELECT COUNT(*) FROM issues WHERE {LATE}").fetchone()[0]
    avg = d.execute("SELECT AVG(julianday(resolved_at)-julianday(created_at)) FROM issues WHERE status='Resolved' AND resolved_at IS NOT NULL AND merged_into IS NULL").fetchone()[0]
    week = d.execute("SELECT COUNT(*) FROM issues WHERE status='Resolved' AND resolved_at>=datetime('now','-7 days')").fetchone()[0]
    top = d.execute(f"{ISSUE_SQL} WHERE i.status!='Resolved' AND i.merged_into IS NULL ORDER BY priority DESC, i.id DESC LIMIT 1", {"me": g.user["id"]}).fetchone()
    return jsonify(status=by_status, category=by_cat, overdue=late, total=sum(by_status.values()), top=shape(top) if top else None,
                   merged_reports=d.execute("SELECT COUNT(*) FROM issues WHERE merged_into=?", (top["id"],)).fetchone()[0] if top else 0,
                   avg_resolution_days=round(avg, 1) if avg is not None else None, resolved_week=week)


@app.get("/api/analytics")
@require(admin=True)
def analytics():
    d = db()
    q = lambda sql, *a: d.execute(sql, a).fetchall()
    resolved = "status='Resolved' AND resolved_at IS NOT NULL AND merged_into IS NULL"
    today = datetime.now(timezone.utc).date()
    days = [(today - timedelta(days=n)).isoformat() for n in range(13, -1, -1)]
    created = {r[0]: r[1] for r in q("SELECT date(created_at), COUNT(*) FROM issues WHERE merged_into IS NULL GROUP BY 1")}
    solved = {r[0]: r[1] for r in q(f"SELECT date(resolved_at), COUNT(*) FROM issues WHERE {resolved} GROUP BY 1")}
    avg = d.execute(f"SELECT AVG(julianday(resolved_at)-julianday(created_at)) FROM issues WHERE {resolved}").fetchone()[0]
    sla = d.execute(f"SELECT AVG(julianday(resolved_at)<=julianday(COALESCE(due_at,datetime(created_at,'+7 days')))) FROM issues WHERE {resolved}").fetchone()[0]
    rt = d.execute("SELECT AVG(rating), COUNT(rating) FROM issues WHERE rating IS NOT NULL").fetchone()
    try:
        report = insights.report(d, request.args.get("range"), request.args.get("from"), request.args.get("to"), ZONES)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jsonify(
        report=report,
        avg_resolution_days=round(avg, 1) if avg is not None else None,
        sla_met_pct=round(sla * 100) if sla is not None else None,
        resolved_week=d.execute("SELECT COUNT(*) FROM issues WHERE status='Resolved' AND resolved_at>=datetime('now','-7 days')").fetchone()[0],
        created_week=d.execute("SELECT COUNT(*) FROM issues WHERE created_at>=datetime('now','-7 days') AND merged_into IS NULL").fetchone()[0],
        trend=[dict(date=x, created=created.get(x, 0), resolved=solved.get(x, 0)) for x in days],
        resolution_by_category=[dict(category=r[0], days=round(r[1], 1)) for r in q(f"SELECT category, AVG(julianday(resolved_at)-julianday(created_at)) FROM issues WHERE {resolved} GROUP BY category")],
        overdue_by_category=[dict(category=r[0], n=r[1]) for r in q(f"SELECT category, COUNT(*) FROM issues WHERE {LATE} GROUP BY category ORDER BY 2 DESC")],
        by_department=[dict(department=r[0], open=r[1], total=r[2]) for r in q("SELECT department, SUM(status!='Resolved'), COUNT(*) FROM issues WHERE merged_into IS NULL AND department!='' GROUP BY department ORDER BY 2 DESC")],
        avg_rating=round(rt[0], 1) if rt[0] else None, rating_count=rt[1],
        reopened=d.execute("SELECT COALESCE(SUM(reopened),0) FROM issues").fetchone()[0])


@app.get("/api/recurring")
@require(admin=True)
def recurring():
    rows = db().execute("SELECT category,location,status FROM issues WHERE merged_into IS NULL AND julianday('now')-julianday(created_at)<=30").fetchall()
    groups = defaultdict(list)
    for r in rows:
        groups[(r["category"], r["location"].split(",")[0].strip().lower())].append(r)
    out = []
    for (cat, _), items in groups.items():
        if len(items) >= 3:
            place = items[0]["location"].split(",")[0].strip()
            live = sum(1 for i in items if i["status"] != "Resolved")
            out.append(dict(category=cat, location=place, count=len(items), open=live,
                            message=f"{len(items)} {cat} reports at {place} in the last 30 days ({live} still open). This looks like a root cause, not a one-off."))
    return jsonify(sorted(out, key=lambda x: -x["count"]))


@app.get("/api/hotspots")
@require(roles=("student", "admin"))
def hotspots():
    rows = db().execute("SELECT location,status FROM issues WHERE merged_into IS NULL").fetchall()
    return jsonify(insights.hotspots(rows, ZONES))


BADGES = [("First report", lambda s: s["reports"] >= 1), ("Campus hero", lambda s: s["reports"] >= 3),
          ("Voice of campus", lambda s: s["upvotes"] >= 40), ("Problem solver", lambda s: s["resolved"] >= 2)]


@app.get("/api/leaderboard")
@require(roles=("student", "admin"))
def leaderboard():
    rows = db().execute(
        "SELECT u.id,u.name,COUNT(i.id) reports,COALESCE(SUM(i.upvotes),0) upvotes,COALESCE(SUM(i.status='Resolved'),0) resolved "
        "FROM users u JOIN issues i ON i.user_id=u.id AND i.anonymous=0 AND i.merged_into IS NULL WHERE u.role='student' GROUP BY u.id").fetchall()
    people = []
    for r in rows:
        s = dict(r)
        s["points"] = s["reports"] * 10 + s["upvotes"] + s["resolved"] * 5
        s["badges"] = [b for b, ok in BADGES if ok(s)]
        people.append(s)
    people.sort(key=lambda s: -s["points"])
    mine = next(((i + 1, s) for i, s in enumerate(people) if s["id"] == g.user["id"]), None)
    top = [{k: v for k, v in s.items() if k != "id"} | {"rank": i + 1} for i, s in enumerate(people[:5])]
    return jsonify(top=top, me=dict(rank=mine[0], points=mine[1]["points"], badges=mine[1]["badges"]) if mine else None)


# ---------- notifications ----------
@app.get("/api/notifications")
@require()
def notifications():
    rows = db().execute("SELECT id,issue_id,message,is_read,created_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 30", (g.user["id"],)).fetchall()
    unread = db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (g.user["id"],)).fetchone()[0]
    return jsonify(items=[dict(r) for r in rows], unread=unread)


@app.post("/api/notifications/read")
@require()
def notifications_read():
    db().execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (g.user["id"],))
    db().commit()
    return jsonify(ok=True)


# ---------- QR codes and export ----------
@app.get("/api/qr")
@require()
def qr():
    try:
        import qrcode, qrcode.image.svg
    except ImportError:
        return jsonify(error="QR codes need the 'qrcode' package. Run: pip install -r requirements.txt"), 503
    loc = request.args.get("location", "").strip()[:LIMITS["location"]]
    base = os.environ.get("PUBLIC_URL", request.host_url).rstrip("/")
    img = qrcode.make(f"{base}/?loc={quote(loc)}" if loc else base, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "max-age=3600"})


def safe_cell(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s  # stop spreadsheet formula injection


@app.get("/api/export.csv")
@require(admin=True)
def export_csv():
    out = io.StringIO()
    out.write("\ufeff")  # lets Excel read Hindi text correctly
    w = csv.writer(out)
    cols = ["ticket", "title", "category", "location", "department", "status", "upvotes", "created_at", "due_at", "resolved_at", "rating", "remark",
            "reporter", "priority_score", "priority_level", "overdue", "escalation_level", "current_authority", "response_deadline"]
    w.writerow(cols)
    cond, args = issue_filters(request.args, g.user)
    order = SORTS.get(request.args.get("sort", "new"), SORTS["new"])
    for r in db().execute(f"{ISSUE_SQL} WHERE {cond} ORDER BY {order}", args):
        row = dict(r, reporter=r["author"] or "Anonymous", priority_score=max(r["priority"], 0), overdue="yes" if r["overdue"] else "no",
                   escalation_level=esc.LEVEL_NAME.get(r["esc_level"], ""), current_authority=r["esc_assignee"], response_deadline=r["esc_deadline"])
        w.writerow([safe_cell(row[c]) for c in cols])
    name = f"campuscare-issues-{datetime.now(timezone.utc):%Y%m%d}.csv"
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={name}"})


workflow.register(app, sys.modules[__name__])
init_db()
if ADMIN_PASSWORD == "admin123":
    log.warning("Using the default admin password. Set ADMIN_PASSWORD before deploying.")


@app.cli.command("run-escalations")
def run_escalations_command():
    """One escalation pass, for cron: flask --app app run-escalations"""
    print(json.dumps(workflow.run_job(sys.modules[__name__])))


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG") == "1"
    if not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        workflow.start_scheduler(sys.modules[__name__])
    app.run(debug=debug)
