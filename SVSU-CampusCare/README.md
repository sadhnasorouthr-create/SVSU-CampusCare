# CampusCare

Campus issue reporting and tracking portal for Shri Vishwakarma Skill University. Students report problems (Wi-Fi, hostel, library, canteen), upvote shared issues and follow every fix on a timeline. Departments answer within fixed deadlines (Coordinator, then HOD, then DN) and admins assign, resolve and analyse.

**Problem:** campus complaints get lost in WhatsApp groups and paper registers, with no visibility on what is fixed.

## Run it (one click)
Windows: double-click `run.bat`. Mac/Linux: `bash run.sh`. It makes a virtual environment, installs the requirements and starts the site.

## Run it manually
```bash
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000. The SQLite database is created on first run. If you have a database from an older version it is upgraded automatically, so nothing needs deleting.

**Demo logins** (change the admin password with `ADMIN_PASSWORD=yourpass python app.py`)
| Role | Email | Password |
|---|---|---|
| Admin | `admin@campus.edu` | `admin123` |
| Student | `student@campus.edu` | `student123` |

New students can also sign up on the first screen.

### Department staff logins
Choose **Department staff** on the first screen.

- **Local demo:** `run.bat` and `run.sh` set `DEMO_STAFF=1`, which creates one Coordinator and one HOD per department plus one DN. Emails are `coordinator.<key>@campus.edu`, `hod.<key>@campus.edu` and `dn@campus.edu`, where `<key>` is `hostel`, `it`, `maintenance`, `library`, `estate`, `transport`, `admin`, `security` or `canteen`. Password: `staff123` (or `STAFF_PASSWORD`).
- **Running `python app.py` yourself:** set `DEMO_STAFF=1` for the same demo accounts.
- **Production:** leave `DEMO_STAFF` unset. Sign in as admin, open **Escalation settings**, create the authority accounts and assign them to departments. Until a post is filled, the admin is notified about it.

## Features
**For students**
- Report issues with an optional photo, or anonymously (your name is hidden from everyone)
- Category and urgency are suggested as you type; urgent reports (safety, fire, no water) jump the queue and get a 2-day target
- Duplicate detection while typing (TF-IDF cosine similarity plus text matching), with an Upvote button on the match
- Timeline per issue: Reported, Assigned, In Progress, Resolved, with every update and who made it
- Notifications (bell icon) when an issue you reported or upvoted changes. Optional email too
- Rate a fix 1 to 5 stars, or reopen it if the problem is not solved
- Campus hotspot map, top reporters with badges, ticket search, pagination
- QR codes: scanning one opens the report form with the location filled in
- Dark mode, English and Hindi, installable on a phone (PWA) and usable offline for the shell

**For admins**
- Auto-routing to a department by category, reassign, set a target number of days
- Overdue flag based on each issue's target date
- Find duplicates and merge them into one ticket (votes and followers move across)
- Recurring-problem alerts, for example "4 Wi-Fi reports at Block C in 30 days"
- Insights: average fix time, SLA met, trend chart, workload by department, overdue by category, ratings, reopen count
- Printable QR sheet for every campus location, CSV export

## Department escalation (Coordinator, HOD, DN)
- Every department has its own hierarchy and response window (default 7 calendar days per level, in the university timezone).
- The timer starts when an issue is assigned. An acknowledgement, a remark or a progress update by the current authority restarts it. Repeated or filler messages do not count.
- No response by the deadline moves the issue to the next level, with a system message that says so. No actions are invented for the previous authority.
- Manual forwarding needs a structured handover message, with optional attachments (up to 3 images or PDFs, 3 MB each). Every later authority can read all earlier handovers.
- If DN does not respond, the Campus Admin is notified and the issue is flagged for intervention. It is never closed automatically.
- Resolving stops the timers. Reassigning or reopening starts a new window and keeps the old history.
- Handovers, issue events and the configuration audit log are protected from edits and deletion by database triggers.
- The checks run in a background thread on the server (every 60 seconds), not in the browser. A sleeping free-tier host runs them when it wakes. You can also run one pass from cron: `flask --app app run-escalations`.
- On upgrade, issues that were already open get a fresh Coordinator window.

| Who | Can see | Can do |
|---|---|---|
| Coordinator | Own departments | Acknowledge, remark, update status, forward to HOD, resolve |
| HOD | Own departments and incoming escalations | Same, forward to DN |
| DN | Issues escalated to DN | Acknowledge, remark, update status, resolve |
| Admin | Everything | Assign, reassign, forward, merge, configure |
| Student | Own issues show the tracker, without handover notes | Report, upvote, rate, reopen |

## How priority works
`priority = upvotes x 2 + days open + urgency boost (15 for safety issues, +10 each time it is reopened)`. Resolved issues drop to the bottom.

## Stack
Flask, SQLite, vanilla JS and CSS. No build step. Optional: `qrcode` (QR images) and `gunicorn` (deployment) are in `requirements.txt`.

## Tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q tests
```
81 tests cover login and rate limiting, CSRF, role-based access, reporting and validation, upvotes, suggestions, duplicates and merge, timeline, notifications, rating and reopen, anonymity, upload checks, escalation timers, handovers, settings, analytics, database upgrade, QR and CSV export. The QR test is skipped if `qrcode` is not installed. GitHub Actions runs them on every push (`.github/workflows/ci.yml`).

## Deploy
- **Docker:** `docker build -t campuscare . && docker run -p 8000:8000 -v campus-data:/data -e ADMIN_PASSWORD=choose-one campuscare`
- **Render:** New > Blueprint and pick this repo (`render.yaml`). The free plan has no disk, so data resets on redeploy. Enable the disk lines in `render.yaml` on a paid plan to keep it.
- Set `ADMIN_PASSWORD` and `COOKIE_SECURE=1` (HTTPS) in production. `SECRET_KEY` is generated and stored automatically if you do not set it.

## Settings (environment variables)
| Variable | Purpose |
|---|---|
| `ADMIN_PASSWORD` | Admin password for a new database |
| `UNIVERSITY_TZ` | Starting timezone for deadlines (default `Asia/Kolkata`; changeable in Escalation settings) |
| `DEMO_STAFF=1`, `STAFF_PASSWORD` | Create demo authority accounts (never in production) |
| `SCHEDULER=0` | Turn off the background escalation thread (for cron use) |
| `ESCALATION_INTERVAL` | Seconds between escalation checks (default 60) |
| `SECRET_KEY` | Session signing key (auto-generated if missing) |
| `COOKIE_SECURE=1` | Send the session cookie over HTTPS only |
| `PUBLIC_URL` | Base address printed in QR codes, for example `https://campuscare.example.edu` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | Turn on email notifications |
| `CAMPUSCARE_DB`, `CAMPUSCARE_UPLOADS` | Where the database and photos are stored |

## Security
CSRF token on every change request, login rate limiting (5 failures in 5 minutes), password hashing, HttpOnly SameSite cookies, strict Content-Security-Policy, uploads checked by file signature and size and served only to logged-in users, input length limits, and CSV export that neutralises spreadsheet formulas.

## API
Every route except register, login and me needs a logged-in session. Changing requests need the `X-CSRF-Token` header from `/api/me`.
| Method | Route | Purpose |
|---|---|---|
| GET | `/api/issues` | List with `q`, `category`, `status`, `department`, `priority`, `overdue`, `escalation`, `mine`, `sort`, `page`, `per_page` |
| POST | `/api/issues` | Create (JSON or multipart with `photo`, `anonymous`) |
| GET | `/api/issues/<id>` · `/api/track/<ticket>` | One issue with its timeline |
| POST | `/api/issues/<id>/upvote` · `/rate` · `/reopen` | Student actions |
| PATCH | `/api/issues/<id>` | Admin: status, remark, department, `due_days` |
| GET | `/api/issues/<id>/duplicates` · POST `/merge` | Admin: find and merge duplicates |
| GET | `/api/suggest` · `/api/similar` | Category and urgency suggestion, duplicate check |
| GET | `/api/stats` · `/api/hotspots` · `/api/leaderboard` | Dashboard data |
| GET | `/api/analytics` (`range`, `from`, `to`) · `/api/recurring` · `/api/export.csv` (same filters as the list) | Admin only |
| POST | `/api/issues/<id>/acknowledge` · `/respond` | Current authority |
| POST | `/api/issues/<id>/forward` | Current authority or admin, with handover |
| GET | `/api/staff/queue` (`view`, `q`, `page`) | Authority dashboard |
| GET/PUT | `/api/escalation/settings` | Admin: timers, timezone, audit log |
| POST/PUT | `/api/escalation/departments` · `/departments/<name>` · `/routing` | Admin: hierarchy and routing |
| POST/PATCH | `/api/escalation/staff` · `/staff/<id>` | Admin: authority accounts |
| POST | `/api/escalation/run` | Admin: run one escalation check |
| GET/POST | `/api/notifications` · `/api/notifications/read` | Bell |
| GET | `/api/qr?location=` · `/api/locations` | QR codes |

## Team and ownership
| Member | Role | Files |
|---|---|---|
| Member 1 | Frontend | `templates/`, `static/` |
| Member 2 | Backend and API | `app.py` |
| Member 3 | Database, testing, docs | `schema.sql`, `tests/`, `README.md` |

## College background
Save a photo of the university as `static/campus.jpg` and it appears behind the first screen automatically. Without it, a built-in campus illustration (`static/campus.svg`) is shown.
