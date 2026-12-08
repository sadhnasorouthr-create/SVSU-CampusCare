CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'student'
);
CREATE TABLE IF NOT EXISTS issues (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  category TEXT NOT NULL,
  location TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Open',
  upvotes INTEGER NOT NULL DEFAULT 0,
  remark TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  user_id INTEGER REFERENCES users(id),
  photo TEXT NOT NULL DEFAULT '',
  department TEXT NOT NULL DEFAULT '',
  due_at TEXT,
  boost INTEGER NOT NULL DEFAULT 0,
  anonymous INTEGER NOT NULL DEFAULT 0,
  resolved_at TEXT,
  rating INTEGER,
  feedback TEXT NOT NULL DEFAULT '',
  merged_into INTEGER,
  reopened INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS votes (
  user_id INTEGER NOT NULL,
  issue_id INTEGER NOT NULL,
  PRIMARY KEY (user_id, issue_id)
);
CREATE TABLE IF NOT EXISTS issue_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL REFERENCES issues(id),
  kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  issue_id INTEGER,
  message TEXT NOT NULL,
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_issues_status ON issues(status);
CREATE INDEX IF NOT EXISTS idx_issues_user ON issues(user_id);
CREATE INDEX IF NOT EXISTS idx_votes_issue ON votes(issue_id);
CREATE INDEX IF NOT EXISTS idx_events_issue ON issue_events(issue_id);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);

-- ---------- department escalation and accountability (additive; existing tables are untouched) ----------
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS departments (
  name TEXT PRIMARY KEY,
  coordinator_id INTEGER REFERENCES users(id),
  hod_id INTEGER REFERENCES users(id),
  dn_id INTEGER REFERENCES users(id),
  coordinator_active INTEGER NOT NULL DEFAULT 1,
  hod_active INTEGER NOT NULL DEFAULT 1,
  dn_active INTEGER NOT NULL DEFAULT 1,
  coordinator_days INTEGER,          -- NULL means "use the default duration"
  hod_days INTEGER,
  dn_days INTEGER,
  notify_email INTEGER NOT NULL DEFAULT 1,
  notify_warnings INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS category_routing (
  category TEXT PRIMARY KEY,
  department TEXT NOT NULL REFERENCES departments(name)
);
CREATE TABLE IF NOT EXISTS escalations (   -- one row per period of responsibility
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL REFERENCES issues(id),
  department TEXT NOT NULL,
  level INTEGER NOT NULL,
  assignee_id INTEGER REFERENCES users(id),
  assignee_name TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'new',
  status TEXT NOT NULL DEFAULT 'awaiting',
  assigned_at TEXT NOT NULL,
  deadline_at TEXT NOT NULL,
  days INTEGER NOT NULL,
  acknowledged_at TEXT,
  first_response_at TEXT,
  last_response_at TEXT,
  ended_at TEXT,
  missed INTEGER NOT NULL DEFAULT 0,
  intervention_at TEXT,
  warned_for TEXT
);
-- only one open assignment per issue, so an escalation can never be created twice
CREATE UNIQUE INDEX IF NOT EXISTS idx_esc_open ON escalations(issue_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_esc_issue ON escalations(issue_id);
CREATE INDEX IF NOT EXISTS idx_esc_assignee ON escalations(assignee_id, ended_at);
CREATE INDEX IF NOT EXISTS idx_esc_due ON escalations(deadline_at) WHERE ended_at IS NULL;
CREATE TABLE IF NOT EXISTS handovers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL REFERENCES issues(id),
  kind TEXT NOT NULL,
  from_assignment_id INTEGER NOT NULL,
  to_assignment_id INTEGER NOT NULL UNIQUE,
  from_level INTEGER NOT NULL,
  to_level INTEGER NOT NULL,
  from_department TEXT NOT NULL,
  to_department TEXT NOT NULL,
  from_user_id INTEGER,
  from_name TEXT NOT NULL DEFAULT '',
  to_name TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL,
  previous_summary TEXT NOT NULL DEFAULT '',
  actions_taken TEXT NOT NULL DEFAULT '',
  current_situation TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  pending_work TEXT NOT NULL DEFAULT '',
  observations TEXT NOT NULL DEFAULT '',
  attachments TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_handover_issue ON handovers(issue_id);
CREATE TABLE IF NOT EXISTS config_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor TEXT NOT NULL,
  target TEXT NOT NULL,
  change TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- history is permanent: these tables only accept new rows
CREATE TRIGGER IF NOT EXISTS handovers_no_update BEFORE UPDATE ON handovers BEGIN SELECT RAISE(ABORT, 'handover history is permanent'); END;
CREATE TRIGGER IF NOT EXISTS handovers_no_delete BEFORE DELETE ON handovers BEGIN SELECT RAISE(ABORT, 'handover history is permanent'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON issue_events BEGIN SELECT RAISE(ABORT, 'issue history is permanent'); END;
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE OF kind, status, note, actor, issue_id, created_at ON issue_events BEGIN SELECT RAISE(ABORT, 'issue history is permanent'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON config_audit BEGIN SELECT RAISE(ABORT, 'audit log is permanent'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON config_audit BEGIN SELECT RAISE(ABORT, 'audit log is permanent'); END;
