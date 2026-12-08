"""Admin Insights, computed from live database rows. Dates are grouped in the university timezone."""
from collections import defaultdict
from datetime import date, datetime, timedelta

import escalation as esc

MAX_SPAN = 731  # days


def hotspots(rows, zones):
    """Total and unresolved issues per campus zone. `rows` need `location` and `status`."""
    out = {z: dict(zone=z, open=0, total=0) for z, _ in zones}
    out["Other"] = dict(zone="Other", open=0, total=0)
    for r in rows:
        loc = r["location"].lower()
        z = next((name for name, words in zones if any(w in loc for w in words)), "Other")
        out[z]["total"] += 1
        out[z]["open"] += r["status"] != "Resolved"
    return list(out.values())


def period(tz_name, preset, start, end, now=None):
    today = esc.to_local(now or esc.utcnow(), tz_name).date()
    if preset == "custom" or (not preset and (start or end)):
        try:
            first, last = date.fromisoformat(start or ""), date.fromisoformat(end or "")
        except ValueError:
            raise ValueError("Pick both a start date and an end date.")
        if first > last:
            raise ValueError("The start date must be on or before the end date.")
        if (last - first).days >= MAX_SPAN:
            raise ValueError("Pick a range of two years or less.")
        return "custom", first, last
    preset = preset or "30"
    if preset not in ("7", "14", "30", "90"):
        raise ValueError("Unknown date range.")
    return preset, today - timedelta(days=int(preset) - 1), today


def _avg(values, digits=1):
    return round(sum(values) / len(values), digits) if values else None


def report(conn, preset, start, end, zones, now=None):
    now = now or esc.utcnow()
    tz = esc.settings(conn)["timezone"]
    preset, first, last = period(tz, preset, start, end, now)
    day = lambda text: esc.to_local(esc.parse(text), tz).date() if text else None
    inside = lambda d: d is not None and first <= d <= last
    hours = lambda a, b: (esc.parse(b) - esc.parse(a)).total_seconds() / 3600

    issues = []
    for r in conn.execute("SELECT id,category,department,location,status,created_at,resolved_at,due_at FROM issues WHERE merged_into IS NULL"):
        i = dict(r)
        i["created_day"] = day(i["created_at"])
        i["resolved_day"] = day(i["resolved_at"]) if i["status"] == "Resolved" else None
        due = esc.parse(i["due_at"]) if i["due_at"] else esc.parse(i["created_at"]) + timedelta(days=7)
        finished = esc.parse(i["resolved_at"]) if i["status"] == "Resolved" and i["resolved_at"] else now
        i["late"] = finished > due
        i["days"] = hours(i["created_at"], i["resolved_at"]) / 24 if i["resolved_day"] else None
        issues.append(i)
    cohort = [i for i in issues if inside(i["created_day"])]
    count = lambda rows, status: sum(1 for i in rows if i["status"] == status)
    week_ago = now - timedelta(days=7)

    kpis = dict(
        total=len(cohort), open=count(cohort, "Open"), in_progress=count(cohort, "In Progress"), resolved=count(cohort, "Resolved"),
        overdue=sum(1 for i in cohort if i["status"] != "Resolved" and i["late"]),
        avg_resolution_days=_avg([i["days"] for i in cohort if i["days"] is not None]),
        resolved_week=sum(1 for i in issues if i["resolved_day"] and esc.parse(i["resolved_at"]) >= week_ago))

    # trend: daily buckets for short ranges, weekly for long ones
    span = (last - first).days + 1
    step = 1 if span <= 92 else 7
    trend = []
    for offset in range(0, span, step):
        a = first + timedelta(days=offset)
        b = min(a + timedelta(days=step - 1), last)
        trend.append(dict(date=a.isoformat(), end=b.isoformat(),
                          created=sum(1 for i in issues if a <= i["created_day"] <= b),
                          resolved=sum(1 for i in issues if i["resolved_day"] and a <= i["resolved_day"] <= b)))

    def grouped(key):
        out = defaultdict(list)
        for i in cohort:
            if i[key]:
                out[i[key]].append(i)
        return out

    by_category = sorted((dict(category=k, total=len(v), unresolved=sum(x["status"] != "Resolved" for x in v))
                          for k, v in grouped("category").items()), key=lambda x: -x["total"])
    by_department = sorted((dict(department=k, total=len(v), open=count(v, "Open"), in_progress=count(v, "In Progress"), resolved=count(v, "Resolved"))
                            for k, v in grouped("department").items()), key=lambda x: -x["total"])
    performance = dict(
        on_time=sum(1 for i in cohort if i["status"] == "Resolved" and not i["late"]),
        late=sum(1 for i in cohort if i["status"] == "Resolved" and i["late"]),
        pending=sum(1 for i in cohort if i["status"] != "Resolved" and not i["late"]),
        overdue=sum(1 for i in cohort if i["status"] != "Resolved" and i["late"]))

    # monthly resolution trend: the twelve months ending with the selected range
    months = []
    y, m = last.year, last.month
    for _ in range(12):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    monthly = []
    for key in reversed(months):
        done = [i for i in issues if i["resolved_day"] and i["resolved_day"].strftime("%Y-%m") == key]
        monthly.append(dict(month=key, reported=sum(1 for i in issues if i["created_day"].strftime("%Y-%m") == key),
                            resolved=len(done), avg_days=_avg([i["days"] for i in done])))

    # ---------- departmental responsiveness ----------
    rows = [dict(r) for r in conn.execute(
        "SELECT e.* FROM escalations e JOIN issues i ON i.id=e.issue_id WHERE i.merged_into IS NULL")]
    stamp = esc.stamp(now)
    open_rows = [a for a in rows if not a["ended_at"]]
    exceeded = lambda a: a["missed"] or (not a["ended_at"] and a["deadline_at"] <= stamp)
    in_period = [a for a in rows if inside(day(a["assigned_at"]))]
    moves = [dict(r) for r in conn.execute("SELECT issue_id,kind,from_department,created_at FROM handovers WHERE kind IN ('auto','manual')")]
    moves = [h for h in moves if inside(day(h["created_at"]))]
    names = [r[0] for r in conn.execute("SELECT name FROM departments ORDER BY rowid")]
    departments = []
    for name in names:
        mine = [a for a in in_period if a["department"] == name]
        replies = [hours(a["assigned_at"], a["first_response_at"]) for a in mine if a["first_response_at"]]
        solved = [i["days"] for i in cohort if i["department"] == name and i["days"] is not None]
        departments.append(dict(
            department=name, assignments=len(mine), responses=len(replies), avg_response_hours=_avg(replies),
            avg_resolution_days=_avg(solved), resolved=len(solved),
            auto_escalations=sum(1 for h in moves if h["from_department"] == name and h["kind"] == "auto"),
            manual_forwards=sum(1 for h in moves if h["from_department"] == name and h["kind"] == "manual"),
            missed=sum(1 for a in mine if exceeded(a)),
            awaiting=sum(1 for a in open_rows if a["department"] == name and a["status"] == "awaiting")))
    escalation = dict(
        awaiting={str(n): len({a["issue_id"] for a in open_rows if a["level"] == n and a["status"] == "awaiting"}) for n in esc.LEVELS},
        intervention=sum(1 for a in open_rows if a["intervention_at"]),
        auto_escalated=len({h["issue_id"] for h in moves if h["kind"] == "auto"}),
        exceeded=len({a["issue_id"] for a in in_period if exceeded(a)}),
        departments=departments)

    spots = hotspots(cohort, zones)
    return dict(range=dict(preset=preset, start=first.isoformat(), end=last.isoformat(), timezone=tz, bucket_days=step),
                generated_at=datetime.strftime(now, esc.FMT), kpis=kpis, trend=trend, by_category=by_category,
                by_department=by_department, performance=performance, monthly=monthly, hotspots=spots, escalation=escalation)
