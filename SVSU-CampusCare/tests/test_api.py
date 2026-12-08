import io
import pytest
from conftest import Client, report, campus

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# ---------- auth and security ----------
def test_login_required():
    assert Client().get("/api/issues").status_code == 401


def test_csrf_blocks_requests_without_token(student):
    r = student.c.post("/api/issues", json={"title": "x"})  # no X-CSRF-Token header
    assert r.status_code == 403


def test_student_cannot_use_admin_routes(student):
    assert student.get("/api/analytics").status_code == 403
    assert student.get("/api/export.csv").status_code == 403
    assert student.patch("/api/issues/1", {"status": "Resolved"}).status_code == 403


def test_login_rate_limit():
    c = Client()
    for _ in range(5):
        assert c.post("/api/login", {"email": "admin@campus.edu", "password": "nope"}).status_code == 401
    assert c.post("/api/login", {"email": "admin@campus.edu", "password": "nope"}).status_code == 429


def test_role_mismatch_is_rejected(student):
    c = Client()
    r = c.post("/api/login", {"email": student.email, "password": "secret1", "role": "admin"})
    assert r.status_code == 403


def test_security_headers():
    r = Client().get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]


# ---------- reporting ----------
def test_create_and_validation(student):
    out = report(student)
    assert out["ticket"].startswith("CC-") and out["department"] == "Hostel Warden"
    assert student.post("/api/issues", {"title": "", "description": "d", "category": "Hostel", "location": "x"}).status_code == 400
    assert student.post("/api/issues", {"title": "t" * 81, "description": "d", "category": "Hostel", "location": "x"}).status_code == 400
    assert student.post("/api/issues", {"title": "ok title", "description": "d", "category": "Nope", "location": "x"}).status_code == 400


def test_upvote_once_and_missing_issue(student):
    iid = report(student, title="Unique zebra crossing paint faded")["id"]
    other = Client(); other.post("/api/register", {"name": "Voter", "email": "voter1@x.edu", "password": "secret1"})
    assert other.post(f"/api/issues/{iid}/upvote").status_code == 200
    other.post(f"/api/issues/{iid}/upvote")
    assert student.get(f"/api/issues/{iid}").get_json()["upvotes"] == 1
    assert other.post("/api/issues/99999/upvote").status_code == 404


def test_admin_cannot_upvote(admin):
    assert admin.post("/api/issues/1/upvote").status_code == 403


def test_pagination(student):
    r = student.get("/api/issues?per_page=5&page=2").get_json()
    assert len(r["items"]) == 5 and r["page"] == 2 and r["pages"] >= 3
    assert student.get("/api/issues?q=CC-A1F203").get_json()["total"] == 1


def test_csv_export_neutralises_formulas(student, admin):
    report(student, title="=HYPERLINK(1) bad title")
    body = admin.get("/api/export.csv").get_data(as_text=True)
    assert "'=HYPERLINK" in body and ",=HYPERLINK" not in body


# ---------- smart features ----------
def test_suggest_category_and_urgency(student):
    s = student.get("/api/suggest?title=Wifi router keeps disconnecting").get_json()
    assert s["category"] == "Wi-Fi" and s["urgency"] == "normal"
    s = student.get("/api/suggest?title=Corridor light broken&description=Very dark at night, safety risk").get_json()
    assert s["category"] == "Hostel" and s["urgency"] == "high"


def test_urgent_report_gets_boost_and_short_sla(student, admin):
    r = report(student, title="Exposed wire near the lab door", desc="Sparks seen, safety risk", cat="Classroom", loc="Computer Lab 2")
    assert r["urgency"] == "high" and r["due_days"] == 2
    issue = student.get(f"/api/issues/{r['id']}").get_json()
    assert issue["urgent"] and issue["priority"] >= 15
    assert any("Urgent" in n["message"] for n in admin.get("/api/notifications").get_json()["items"])


def test_duplicate_detection_finds_seed_issue(student):
    sim = student.get("/api/similar?title=Wi-Fi not working in Block C").get_json()
    assert sim and sim[0]["ticket"] in {"CC-A1F203", "CC-H2J581", "CC-J3K692"}
    assert student.get("/api/similar?title=Completely unrelated astronomy club telescope").get_json() == []


def test_merge_duplicates(student, admin):
    a = report(student, title="Printer jammed in library office", cat="Library", loc="Issue desk")
    b = report(student, title="Library office printer is jammed again", cat="Library", loc="Issue desk")
    dups = admin.get(f"/api/issues/{b['id']}/duplicates").get_json()
    assert any(d["id"] == a["id"] for d in dups)
    assert admin.post(f"/api/issues/{b['id']}/merge", {"into": a["id"]}).status_code == 200
    ids = [i["id"] for i in student.get("/api/issues?per_page=50").get_json()["items"]]
    assert b["id"] not in ids and a["id"] in ids
    assert student.get(f"/api/issues/{b['id']}").get_json()["merged_ticket"] == a["ticket"]
    assert admin.post(f"/api/issues/{b['id']}/merge", {"into": a["id"]}).status_code == 400


def test_recurring_alert_for_block_c_wifi(admin):
    alerts = admin.get("/api/recurring").get_json()
    assert any(a["category"] == "Wi-Fi" and a["location"] == "Block C" and a["count"] >= 3 for a in alerts)


def test_hotspots(student):
    zones = {z["zone"]: z for z in student.get("/api/hotspots").get_json()}
    assert zones["Block C"]["total"] >= 3


# ---------- timeline, notifications, assignment ----------
def test_timeline_notifications_and_assignment(student, admin):
    iid = report(student)["id"]
    voter = Client(); voter.post("/api/register", {"name": "V", "email": "voter2@x.edu", "password": "secret1"})
    voter.post(f"/api/issues/{iid}/upvote")
    r = admin.patch(f"/api/issues/{iid}", {"status": "In Progress", "remark": "Electrician called", "department": "Maintenance", "due_days": 3})
    assert r.status_code == 200
    events = student.get(f"/api/issues/{iid}").get_json()["events"]
    kinds = [e["kind"] for e in events]
    assert kinds[:2] == ["reported", "assigned"] and "status" in kinds and kinds.count("assigned") == 2
    for who in (student, voter):  # reporter and upvoter are both notified
        n = who.get("/api/notifications").get_json()
        assert n["unread"] >= 1 and "In Progress" in n["items"][0]["message"]
    student.post("/api/notifications/read")
    assert student.get("/api/notifications").get_json()["unread"] == 0
    assert admin.patch(f"/api/issues/{iid}", {"status": "Bogus"}).status_code == 400
    assert admin.patch(f"/api/issues/{iid}", {"status": "Open", "department": "Nowhere"}).status_code == 400


# ---------- rating, reopen, anonymous ----------
def test_rate_and_reopen_flow(student, admin):
    iid = report(student)["id"]
    assert student.post(f"/api/issues/{iid}/rate", {"rating": 5}).status_code == 400  # not resolved yet
    admin.patch(f"/api/issues/{iid}", {"status": "Resolved", "remark": "Fan replaced"})
    stranger = Client(); stranger.post("/api/register", {"name": "S", "email": "stranger@x.edu", "password": "secret1"})
    assert stranger.post(f"/api/issues/{iid}/rate", {"rating": 5}).status_code == 403
    assert student.post(f"/api/issues/{iid}/rate", {"rating": 9}).status_code == 400
    assert student.post(f"/api/issues/{iid}/rate", {"rating": 2, "feedback": "Still noisy"}).status_code == 200
    assert student.post(f"/api/issues/{iid}/rate", {"rating": 3}).status_code == 409
    assert any("Low rating" in n["message"] for n in admin.get("/api/notifications").get_json()["items"])
    assert student.post(f"/api/issues/{iid}/reopen", {"reason": "Noise is back"}).status_code == 200
    issue = student.get(f"/api/issues/{iid}").get_json()
    assert issue["status"] == "Open" and issue["reopened"] == 1 and issue["rating"] is None
    assert student.post(f"/api/issues/{iid}/reopen", {}).status_code == 400  # already open


def test_anonymous_hides_author_but_owner_still_sees_it(student):
    iid = report(student, title="Harassment near the back gate", anonymous=True)["id"]
    other = Client(); other.post("/api/register", {"name": "O", "email": "other3@x.edu", "password": "secret1"})
    assert other.get(f"/api/issues/{iid}").get_json()["author"] == "Anonymous"
    assert student.get(f"/api/issues/{iid}").get_json()["mine"] is True
    assert iid in [i["id"] for i in student.get("/api/issues?mine=1&per_page=50").get_json()["items"]]


# ---------- photos ----------
def test_photo_upload(student):
    data = {"title": "Cracked wall tile in canteen", "description": "Sharp edges near the counter", "category": "Canteen",
            "location": "Main canteen", "photo": (io.BytesIO(PNG), "evidence.png")}
    r = student.post("/api/issues", data=data, content_type="multipart/form-data")
    assert r.status_code == 201
    issue = student.get(f"/api/issues/{r.get_json()['id']}").get_json()
    assert issue["photo"].startswith("/uploads/") and issue["photo"].endswith(".png")
    got = student.get(issue["photo"])
    assert got.status_code == 200 and got.data == PNG
    assert Client().get(issue["photo"]).status_code == 401


def test_photo_rejects_non_images(student):
    data = {"title": "Bad file upload attempt", "description": "d", "category": "Other", "location": "x",
            "photo": (io.BytesIO(b"<script>alert(1)</script>"), "x.png")}
    assert student.post("/api/issues", data=data, content_type="multipart/form-data").status_code == 400


def test_uploads_path_traversal_blocked(student):
    assert student.get("/uploads/..%2Fapp.py").status_code == 404


# ---------- analytics, QR, leaderboard ----------
def test_analytics(admin):
    a = admin.get("/api/analytics").get_json()
    assert len(a["trend"]) == 14 and a["avg_resolution_days"] is not None
    assert a["avg_rating"] is not None and a["by_department"]


def test_qr_code_and_locations(student):
    pytest.importorskip("qrcode")
    r = student.get("/api/qr?location=Block%20C")
    assert r.status_code == 200 and r.mimetype == "image/svg+xml" and b"<svg" in r.data
    assert "Block C" in student.get("/api/locations").get_json()


def test_leaderboard_ranks_and_hides_anonymous(student):
    lb = student.get("/api/leaderboard").get_json()
    assert lb["top"] and lb["top"][0]["points"] >= lb["top"][-1]["points"]
    assert all("id" not in p for p in lb["top"])


def test_track_by_ticket(student):
    assert student.get("/api/track/cc-a1f203").get_json()["title"].startswith("Wi-Fi drops")
    assert student.get("/api/track/CC-NOPE00").status_code == 404


def test_stats_shape(student):
    s = student.get("/api/stats").get_json()
    assert s["total"] == sum(s["status"].values()) and s["top"]["status"] != "Resolved"


def test_api_errors_are_json(student):
    r = student.get("/api/nope")
    assert r.status_code == 404 and r.is_json
