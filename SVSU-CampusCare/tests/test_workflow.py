"""Escalation, handover, access control, analytics, export and migration tests."""
import csv
import io
import itertools
import sqlite3
import threading
from datetime import timedelta

import pytest

from conftest import Client, campus, report
import escalation as esc

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
_n = itertools.count(1)

HANDOVER = dict(actions_taken="Inspected the network switches in Block C.",
                current_situation="Connection still drops every evening.",
                reason="Needs a budget decision beyond my authority.",
                pending_work="Approve replacement of two access points.",
                previous_summary="Coordinator inspected the equipment on site.")


def login(email, password="staff123"):
    c = Client()
    r = c.post("/api/login", {"email": email, "password": password, "role": "staff"})
    assert r.status_code == 200, r.get_json()
    return c


@pytest.fixture
def coord():
    return login("coordinator.it@campus.edu")


@pytest.fixture
def hod():
    return login("hod.it@campus.edu")


@pytest.fixture
def dn():
    return login("dn@campus.edu")


def wifi(student, **kw):
    n = next(_n)
    return report(student, title=f"Router fault number {n} in seminar block", desc="The wireless network is down.",
                  cat="Wi-Fi", loc="Block C", **kw)["id"]


def sql(query, *args):
    conn = campus.connect()
    try:
        with conn:
            return conn.execute(query, args).fetchall()
    finally:
        conn.close()


def open_row(iid):
    rows = sql("SELECT * FROM escalations WHERE issue_id=? AND ended_at IS NULL", iid)
    return rows[0] if rows else None


def run(days_ahead, only=None):
    """Run the scheduled job as if `days_ahead` days had passed, limited to one issue so tests stay independent."""
    conn = campus.connect()
    try:
        return esc.run_due(conn, now=esc.utcnow() + timedelta(days=days_ahead), only_issue=only)[0]
    finally:
        conn.close()


def notes(client):
    return [n["message"] for n in client.get("/api/notifications").get_json()["items"]]


def get(client, iid):
    r = client.get(f"/api/issues/{iid}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


# ---------- assignment and timers ----------
def test_new_issue_goes_to_coordinator_with_seven_days(student, coord):
    iid = wifi(student)
    a = open_row(iid)
    assert a["level"] == 1 and a["department"] == "IT Cell" and a["days"] == 7
    assert esc.parse(a["deadline_at"]) - esc.parse(a["assigned_at"]) == timedelta(days=7)
    assert any("New issue assigned to you" in m for m in notes(coord))
    assert any("We received your issue" in m for m in notes(student))


@pytest.mark.parametrize("dept", ["Hostel Warden", "IT Cell", "Maintenance", "Library Office", "Estate Office",
                                  "Transport Office", "Admin Office", "Security Office", "Canteen Office"])
def test_every_department_escalates_through_all_levels(student, admin, dept):
    iid = wifi(student)
    if dept != "IT Cell":
        assert admin.patch(f"/api/issues/{iid}", {"department": dept}).status_code == 200
    assert open_row(iid)["department"] == dept and open_row(iid)["level"] == 1
    assert run(8, iid)["escalated"] == 1 and open_row(iid)["level"] == 2
    assert run(16, iid)["escalated"] == 1 and open_row(iid)["level"] == 3
    assert run(24, iid)["intervention"] == 1
    a = open_row(iid)
    assert a["level"] == 3 and a["intervention_at"] and get(admin, iid)["status"] == "Open"


def test_no_escalation_before_deadline(student):
    iid = wifi(student)
    assert run(6.9, iid)["escalated"] == 0 and open_row(iid)["level"] == 1


def test_auto_escalation_handover_notifications_and_no_duplicates(student, coord, hod, dn, admin):
    iid = wifi(student)
    assert run(8, iid)["escalated"] == 1
    assert run(8, iid)["escalated"] == 0  # running the job again changes nothing
    d = get(admin, iid)
    assert len(d["handovers"]) == 1
    h = d["handovers"][0]
    assert h["kind"] == "auto" and h["message"] == (
        "Automatically escalated because no acknowledgement or meaningful progress update was received within the configured 7-day response window.")
    assert h["actions_taken"] == "" and h["from_name"] == "System"  # nothing is invented for the silent authority
    assert [x["state"] for x in d["escalation"]["levels"]] == ["escalated", "awaiting", "upcoming"]
    assert any("automatically escalated" in m for m in notes(hod))
    assert any("Overdue" in m for m in notes(coord))
    assert esc.parse(open_row(iid)["deadline_at"]) - esc.parse(open_row(iid)["assigned_at"]) == timedelta(days=7)
    run(16, iid)
    assert any("final escalation level" in m for m in notes(dn))
    assert run(24, iid)["intervention"] == 1 and run(25, iid)["intervention"] == 0
    assert sum("Intervention required" in m and get(admin, iid)["ticket"] in m for m in notes(admin)) == 1


def test_concurrent_scheduler_runs_escalate_once(student):
    iid = wifi(student)
    results = []
    threads = [threading.Thread(target=lambda: results.append(run(8, iid)["escalated"])) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(results) == 1 and open_row(iid)["level"] == 2
    assert sql("SELECT COUNT(*) FROM handovers WHERE issue_id=?", iid)[0][0] == 1


def test_database_allows_only_one_open_assignment(student):
    iid = wifi(student)
    with pytest.raises(sqlite3.IntegrityError):
        sql("INSERT INTO escalations (issue_id,department,level,assigned_at,deadline_at,days) VALUES (?,?,?,?,?,?)",
            iid, "IT Cell", 2, "2026-01-01 00:00:00", "2026-01-08 00:00:00", 7)


def test_downtime_moves_only_one_level_per_run(student):
    iid = wifi(student)
    run(100, iid)
    assert open_row(iid)["level"] == 2


def test_response_restarts_timer_and_filler_is_rejected(student, coord):
    iid = wifi(student)
    sql("UPDATE escalations SET deadline_at=datetime('now','+1 day') WHERE issue_id=?", iid)
    for filler in ("", "ok", "..........", "aaaaaaaaaaaa"):
        assert coord.post(f"/api/issues/{iid}/respond", {"note": filler}).status_code == 400
    r = coord.post(f"/api/issues/{iid}/respond", {"note": "Technician is checking the switch today.", "status": "In Progress"})
    assert r.status_code == 200
    a = open_row(iid)
    assert a["status"] == "responded" and a["first_response_at"]
    assert esc.parse(a["deadline_at"]) - esc.utcnow() > timedelta(days=6, hours=23)
    # the same text again cannot be used to keep the timer alive
    assert coord.post(f"/api/issues/{iid}/respond", {"note": "Technician is checking the switch today."}).status_code == 400
    issue = get(student, iid)
    assert issue["status"] == "In Progress" and issue["remark"].startswith("Technician")
    assert any("In Progress" in m for m in notes(student))
    assert run(6, iid)["escalated"] == 0
    assert run(8, iid)["escalated"] == 1  # silence after a response escalates again


def test_acknowledge_only_once(student, coord):
    iid = wifi(student)
    assert coord.post(f"/api/issues/{iid}/acknowledge", {}).status_code == 200
    assert coord.post(f"/api/issues/{iid}/acknowledge", {}).status_code == 409
    assert any("acknowledged" in m for m in notes(student))


def test_late_response_after_deadline_is_escalated_first(student, coord):
    iid = wifi(student)
    sql("UPDATE escalations SET deadline_at=datetime('now','-1 minute') WHERE issue_id=?", iid)
    r = coord.post(f"/api/issues/{iid}/respond", {"note": "Sorry, looking at this now."})
    assert r.status_code == 403 and open_row(iid)["level"] == 2


# ---------- handover ----------
def test_manual_forwarding_requires_handover_and_keeps_all_messages(student, coord, hod, dn, admin):
    iid = wifi(student)
    assert coord.post(f"/api/issues/{iid}/forward", {}).status_code == 400
    assert coord.post(f"/api/issues/{iid}/forward", {**HANDOVER, "reason": "no"}).status_code == 400
    assert open_row(iid)["level"] == 1
    first = {k: v for k, v in HANDOVER.items() if k != "previous_summary"}
    assert coord.post(f"/api/issues/{iid}/forward", first).status_code == 200
    assert any("handover message" in m for m in notes(hod))
    seen = get(hod, iid)["handovers"]
    assert seen[0]["actions_taken"] == HANDOVER["actions_taken"] and seen[0]["to_level"] == 2
    # the HOD has to say what the coordinator did
    assert hod.post(f"/api/issues/{iid}/forward", first).status_code == 400
    assert hod.post(f"/api/issues/{iid}/forward", HANDOVER).status_code == 200
    d = get(dn, iid)
    assert [h["to_level"] for h in d["handovers"]] == [2, 3]
    assert [x["state"] for x in d["escalation"]["levels"]] == ["forwarded", "forwarded", "awaiting"]
    assert d["can"]["forward"] is False
    assert dn.post(f"/api/issues/{iid}/forward", HANDOVER).status_code == 400
    # the earlier authority can still read but no longer act
    assert get(coord, iid)["can"]["respond"] is False
    assert coord.post(f"/api/issues/{iid}/respond", {"note": "Trying to respond after forwarding."}).status_code == 403
    assert admin.get(f"/api/issues/{iid}").get_json()["handovers"][1]["previous_summary"]


def test_stale_forward_form_is_rejected(student, coord, admin):
    iid = wifi(student)
    stale = get(admin, iid)["can"]["assignment_id"]
    run(8, iid)
    assert admin.post(f"/api/issues/{iid}/forward", {**HANDOVER, "assignment_id": stale}).status_code == 409
    assert open_row(iid)["level"] == 2


def test_handover_attachments_are_validated_and_private(student, coord, hod):
    iid = wifi(student)
    bad = {**HANDOVER, "attachments": (io.BytesIO(b"<script>"), "x.pdf")}
    assert coord.post(f"/api/issues/{iid}/forward", data=bad, content_type="multipart/form-data").status_code == 400
    assert open_row(iid)["level"] == 1
    good = {**HANDOVER, "attachments": [(io.BytesIO(PNG), "switch.png"), (io.BytesIO(b"%PDF-1.4 test"), "quote.pdf")]}
    assert coord.post(f"/api/issues/{iid}/forward", data=good, content_type="multipart/form-data").status_code == 200
    files = get(hod, iid)["handovers"][0]["attachments"]
    assert [f["name"] for f in files] == ["switch.png", "quote.pdf"]
    assert hod.get(files[0]["url"]).data == PNG
    assert student.get(files[0]["url"]).status_code == 403
    assert Client().get(files[0]["url"]).status_code == 401
    assert login("coordinator.library@campus.edu").get(files[0]["url"]).status_code == 404
    assert student.get("/uploads/" + files[0]["url"].rsplit("/", 1)[1]).status_code == 404


@pytest.mark.parametrize("statement", ["UPDATE handovers SET message='changed'", "DELETE FROM handovers",
                                       "DELETE FROM issue_events", "UPDATE issue_events SET note='changed'"])
def test_history_is_permanent(student, statement):
    iid = wifi(student)
    run(8, iid)
    with pytest.raises(sqlite3.DatabaseError):
        sql(statement)


# ---------- resolution, reassignment, reopen, merge ----------
def test_resolve_stops_timers_and_reopen_restarts_at_level_one(student, coord):
    iid = wifi(student)
    assert coord.post(f"/api/issues/{iid}/respond", {"note": "Replaced the faulty access point.", "status": "Resolved"}).status_code == 200
    assert open_row(iid) is None and run(60, iid)["escalated"] == 0
    assert any("Resolved" in m for m in notes(student))
    assert coord.post(f"/api/issues/{iid}/respond", {"note": "Another note after closing."}).status_code == 409
    assert student.post(f"/api/issues/{iid}/rate", {"rating": 4, "feedback": "Good"}).status_code == 200
    assert student.post(f"/api/issues/{iid}/reopen", {"reason": "Dropping again"}).status_code == 200
    a = open_row(iid)
    assert a["level"] == 1 and a["origin"] == "reopen"
    assert [x["state"] for x in get(student, iid)["escalation"]["levels"]] == ["awaiting", "upcoming", "upcoming"]


def test_admin_resolve_and_reopen_via_patch(student, admin):
    iid = wifi(student)
    admin.patch(f"/api/issues/{iid}", {"status": "Resolved", "remark": "Fixed by vendor"})
    assert open_row(iid) is None
    admin.patch(f"/api/issues/{iid}", {"status": "In Progress", "remark": "Problem returned"})
    assert open_row(iid)["level"] == 1


def test_reassignment_uses_new_hierarchy_and_keeps_history(student, admin, hod):
    iid = wifi(student)
    run(8, iid)
    assert admin.patch(f"/api/issues/{iid}", {"department": "Maintenance", "handover_note": "Cable damage"}).status_code == 200
    d = get(admin, iid)
    assert open_row(iid)["department"] == "Maintenance" and open_row(iid)["level"] == 1
    assert [h["kind"] for h in d["handovers"]] == ["auto", "reassign"] and "Cable damage" in d["handovers"][1]["message"]
    assert len(d["escalation"]["history"]) == 3
    assert [x["department"] for x in d["escalation"]["levels"]] == ["Maintenance"] * 3
    assert any("reassigned" in m for m in notes(login("coordinator.maintenance@campus.edu")))
    assert get(hod, iid)  # earlier authority keeps read access to what they handled


def test_merge_stops_source_timer(student, admin):
    a, b = wifi(student), wifi(student)
    assert admin.post(f"/api/issues/{b}/merge", {"into": a}).status_code == 200
    assert open_row(b) is None and open_row(a)


# ---------- access control ----------
def test_staff_see_only_their_own_scope(student, coord, dn):
    iid = wifi(student)
    other = login("coordinator.library@campus.edu")
    assert other.get(f"/api/issues/{iid}").status_code == 403
    assert other.get(f"/api/track/{get(coord, iid)['ticket']}").status_code == 403
    assert iid not in [i["id"] for i in other.get("/api/issues?per_page=50&sort=new").get_json()["items"]]
    assert dn.get(f"/api/issues/{iid}").status_code == 403  # not escalated to DN yet
    run(8, iid)
    run(16, iid)
    assert dn.get(f"/api/issues/{iid}").status_code == 200


@pytest.mark.parametrize("method,url", [
    ("get", "/api/escalation/settings"), ("put", "/api/escalation/settings"), ("get", "/api/analytics"),
    ("get", "/api/export.csv"), ("post", "/api/escalation/staff"), ("post", "/api/escalation/run"),
    ("put", "/api/escalation/departments/IT Cell"), ("put", "/api/escalation/routing"), ("post", "/api/escalation/departments")])
def test_admin_only_endpoints(student, coord, method, url):
    for who in (student, coord):
        assert getattr(who, method)(url).status_code == 403


def test_staff_cannot_use_student_or_admin_actions(student, coord):
    iid = wifi(student)
    assert coord.patch(f"/api/issues/{iid}", {"status": "Resolved"}).status_code == 403
    assert coord.post(f"/api/issues/{iid}/upvote").status_code == 403
    assert coord.post("/api/issues", {"title": "Staff report", "description": "d", "category": "Other", "location": "x"}).status_code == 403
    assert coord.post(f"/api/issues/{iid}/merge", {"into": 1}).status_code == 403
    assert student.post(f"/api/issues/{iid}/acknowledge", {}).status_code == 403
    assert student.post(f"/api/issues/{iid}/forward", HANDOVER).status_code == 403
    assert student.get("/api/staff/queue").status_code == 403


def test_students_never_see_internal_handover_notes(student, coord):
    iid = wifi(student)
    coord.post(f"/api/issues/{iid}/forward", HANDOVER)
    owner = get(student, iid)
    assert owner["handovers"] == [] and owner["escalation"]["levels"][1]["state"] == "awaiting"
    assert "handover" not in [e["kind"] for e in owner["events"]]
    assert HANDOVER["reason"] not in str(owner) + str(notes(student))
    stranger = Client()
    stranger.post("/api/register", {"name": "Z", "email": f"z{next(_n)}@x.edu", "password": "secret1"})
    other = get(stranger, iid)
    assert other["escalation"] is None and "esc_level" not in other
    assert not {"authority", "escalated"} & {e["kind"] for e in other["events"]}


def test_wrong_role_login_message():
    r = Client().post("/api/login", {"email": "coordinator.it@campus.edu", "password": "staff123", "role": "student"})
    assert r.status_code == 403 and "Department staff" in r.get_json()["error"]


# ---------- dashboards ----------
def test_staff_queue_views(student, coord, hod):
    iid = wifi(student)
    ids = lambda c, v: [i["id"] for i in c.get(f"/api/staff/queue?view={v}&q=Router").get_json()["items"]]
    q = coord.get("/api/staff/queue").get_json()
    assert q["counts"]["assigned"] >= 1 and set(q["counts"]) == {"assigned", "incoming", "awaiting", "overdue", "handled", "department"}
    run(8, iid)
    for view in ("assigned", "incoming", "awaiting"):
        data = hod.get(f"/api/staff/queue?view={view}&q={get(hod, iid)['ticket']}").get_json()
        assert [i["id"] for i in data["items"]] == [iid] and data["items"][0]["last_handover"]["kind"] == "auto"
    handled = coord.get(f"/api/staff/queue?view=handled&q={get(coord, iid)['ticket']}").get_json()
    assert [i["id"] for i in handled["items"]] == [iid]
    assert coord.get("/api/staff/queue?view=nope").status_code == 400


# ---------- configuration ----------
def test_settings_change_durations_vacancies_and_audit(student, admin):
    name = f"Sports Office {next(_n)}"
    assert admin.post("/api/escalation/departments", {"name": name}).status_code == 201
    assert admin.post("/api/escalation/departments", {"name": name}).status_code == 409
    iid = wifi(student)
    assert admin.patch(f"/api/issues/{iid}", {"department": name}).status_code == 200
    assert open_row(iid)["assignee_id"] is None
    assert any("No active Department Coordinator" in m for m in notes(admin))
    email = f"sports{next(_n)}@campus.edu"
    uid = admin.post("/api/escalation/staff", {"name": "Coach", "email": email, "password": "longpass1", "role": "coordinator"}).get_json()["id"]
    url = f"/api/escalation/departments/{name}"
    assert admin.put(url, {"hod_id": uid}).status_code == 400  # role must match the post
    assert admin.put(url, {"coordinator_days": 0}).status_code == 400
    assert admin.put(url, {"coordinator_id": uid, "coordinator_days": 3}).status_code == 200
    a = open_row(iid)
    assert a["assignee_id"] == uid and a["days"] == 3 and a["origin"] == "replaced"
    coach = login(email, "longpass1")
    assert get(coach, iid)["can"]["respond"]
    assert admin.put(url, {"coordinator_days": 10, "apply_open": True}).get_json()["rescheduled"] == 1
    assert open_row(iid)["days"] == 10
    assert admin.put(url, {"coordinator_active": False}).status_code == 200
    assert coach.post(f"/api/issues/{iid}/respond", {"note": "I should not be able to do this."}).status_code == 403
    audit = admin.get("/api/escalation/settings").get_json()["audit"]
    assert any(x["target"] == name and "coordinator days" in x["change"] for x in audit)
    with pytest.raises(sqlite3.DatabaseError):
        sql("DELETE FROM config_audit")


def test_global_settings_validation_and_routing(student, admin):
    assert admin.put("/api/escalation/settings", {"timezone": "Mars/Base"}).status_code == 400
    assert admin.put("/api/escalation/settings", {"default_days": 99}).status_code == 400
    try:
        assert admin.put("/api/escalation/settings", {"default_days": 5}).status_code == 200
        assert open_row(wifi(student))["days"] == 5
        assert admin.put("/api/escalation/routing", {"Wi-Fi": "Maintenance"}).status_code == 200
        assert open_row(wifi(student))["department"] == "Maintenance"
        assert admin.put("/api/escalation/routing", {"Wi-Fi": "Nowhere"}).status_code == 400
    finally:
        admin.put("/api/escalation/settings", {"default_days": 7})
        admin.put("/api/escalation/routing", {"Wi-Fi": "IT Cell"})


def test_calendar_days_follow_university_timezone():
    start = esc.parse("2026-03-05 10:00:00")
    assert esc.add_days(start, 7, "Asia/Kolkata") == esc.parse("2026-03-12 10:00:00")
    # across a daylight-saving change the local wall-clock time is kept
    assert esc.add_days(start, 7, "America/New_York") == esc.parse("2026-03-12 09:00:00")


def test_deadline_warning_sent_once(student, coord):
    iid = wifi(student)
    ticket = get(coord, iid)["ticket"]
    conn = campus.connect()
    later = esc.utcnow() + timedelta(days=6)
    esc.run_due(conn, now=later)
    esc.run_due(conn, now=later)
    conn.close()
    assert sum(m.startswith("Deadline approaching") and ticket in m for m in notes(coord)) == 1


# ---------- submission, voting, filters, export, analytics ----------
def test_submit_key_prevents_double_submission(student):
    body = dict(title="Water leak near stairs block", description="Water is dripping all day.", category="Other",
                location="Block C", force="1", submit_key="abc-123")
    first = student.post("/api/issues", body)
    again = student.post("/api/issues", body)
    assert first.status_code == 201 and again.status_code == 200
    assert again.get_json()["ticket"] == first.get_json()["ticket"] and again.get_json()["repeated"]


def test_upvote_returns_live_count(student):
    iid = wifi(student)
    assert student.post(f"/api/issues/{iid}/upvote").get_json() == {"ok": True, "added": True, "upvotes": 1}
    assert student.post(f"/api/issues/{iid}/upvote").get_json() == {"ok": True, "added": False, "upvotes": 1}


def test_filters_sorting_and_filtered_export(student, admin):
    iid = wifi(student)
    ticket = get(admin, iid)["ticket"]
    base = "/api/issues?per_page=50&"
    items = admin.get(base + "department=IT Cell&status=Open&category=Wi-Fi").get_json()["items"]
    assert items and all(i["department"] == "IT Cell" and i["status"] == "Open" and i["category"] == "Wi-Fi" for i in items)
    for level in ("critical", "high", "medium", "low"):
        assert all(i["priority_level"] == level for i in admin.get(base + f"priority={level}").get_json()["items"])
    votes = [i["upvotes"] for i in admin.get(base + "sort=votes").get_json()["items"]]
    assert votes == sorted(votes, reverse=True)
    newest = [i["created_at"] for i in admin.get(base + "sort=new").get_json()["items"]]
    assert newest == sorted(newest, reverse=True)
    assert admin.get(base + "q=%25").get_json()["total"] == 0  # a % is searched literally
    text = admin.get(f"/api/export.csv?q={ticket}").get_data(as_text=True).lstrip("﻿")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 1 and rows[0]["ticket"] == ticket and rows[0]["escalation_level"] == "Department Coordinator"
    filtered = admin.get("/api/export.csv?status=Resolved").get_data(as_text=True).lstrip("﻿")
    rows = list(csv.DictReader(io.StringIO(filtered)))
    assert len(rows) == admin.get(base + "status=Resolved").get_json()["total"] and {r["status"] for r in rows} == {"Resolved"}


def test_analytics_numbers_match_database(student, admin):
    wifi(student)
    r = admin.get("/api/analytics?range=90").get_json()["report"]
    where = "merged_into IS NULL AND date(created_at,'+330 minutes')>=date('now','+330 minutes','-89 days')"
    count = lambda extra="1": sql(f"SELECT COUNT(*) FROM issues WHERE {where} AND {extra}")[0][0]
    k = r["kpis"]
    assert k["total"] == count() and k["open"] == count("status='Open'") and k["in_progress"] == count("status='In Progress'")
    assert k["resolved"] == count("status='Resolved'")
    assert k["overdue"] == count("status!='Resolved' AND julianday('now')>julianday(due_at)")
    assert sum(r["performance"].values()) == k["total"] == sum(x["total"] for x in r["by_category"])
    assert sum(x["created"] for x in r["trend"]) == k["total"] and len(r["trend"]) == 90
    assert len(r["monthly"]) == 12 and sum(z["total"] for z in r["hotspots"]) == k["total"]
    awaiting = sql("SELECT COUNT(*) FROM escalations WHERE ended_at IS NULL AND level=1 AND status='awaiting'")[0][0]
    assert r["escalation"]["awaiting"]["1"] == awaiting
    assert admin.get("/api/analytics?range=7").get_json()["report"]["kpis"]["total"] <= k["total"]
    empty = admin.get("/api/analytics?range=custom&from=2001-01-01&to=2001-01-31").get_json()["report"]
    assert empty["kpis"]["total"] == 0 and empty["kpis"]["avg_resolution_days"] is None
    for bad in ("range=custom&from=2026-02-01&to=2026-01-01", "range=custom", "range=5"):
        assert admin.get("/api/analytics?" + bad).status_code == 400


# ---------- upgrade of an existing database ----------
def test_upgrading_old_database_keeps_every_record(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    schema = open(campus.os.path.join(campus.BASE, "schema.sql"), encoding="utf-8").read()
    conn.executescript(schema.split("-- ---------- department escalation")[0])
    conn.execute("INSERT INTO users (name,email,password_hash,role) VALUES ('Old Admin','admin@campus.edu','x','admin')")
    conn.execute("INSERT INTO issues (ticket,title,description,category,location,status,upvotes,department,created_at) "
                 "VALUES ('CC-OLD001','Old open','d','Wi-Fi','Block C','Open',9,'IT Cell','2025-01-01 00:00:00')")
    conn.execute("INSERT INTO issue_events (issue_id,kind) VALUES (1,'reported')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(campus, "DB", str(path))
    campus.init_db()
    campus.init_db()  # safe to run on every start
    conn = campus.connect()
    assert conn.execute("SELECT ticket,upvotes,status FROM issues").fetchall()[0][:] == ("CC-OLD001", 9, "Open")
    assert conn.execute("SELECT COUNT(*) FROM issue_events WHERE kind='reported'").fetchone()[0] == 1
    rows = conn.execute("SELECT level,missed,deadline_at FROM escalations").fetchall()
    # old complaints get a fresh window from the upgrade; they are not escalated retroactively
    assert len(rows) == 1 and rows[0]["level"] == 1 and rows[0]["deadline_at"] > esc.stamp(esc.utcnow() + timedelta(days=6))
    conn.close()
