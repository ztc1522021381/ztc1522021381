-- 万新电气生产运营报表：运行库表结构（契约第 15 章）
CREATE TABLE IF NOT EXISTS import_batches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  imported_at TEXT NOT NULL,
  sources_json TEXT NOT NULL,
  report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mes_raw (
  raw_row INTEGER PRIMARY KEY,
  row_json TEXT NOT NULL,
  row_sha256 TEXT NOT NULL,
  is_duplicate INTEGER NOT NULL DEFAULT 0,
  report_id TEXT
);
CREATE TABLE IF NOT EXISTS calendar (
  date TEXT NOT NULL,
  line_id TEXT NOT NULL,
  required INTEGER NOT NULL,
  PRIMARY KEY (date, line_id)
);
CREATE TABLE IF NOT EXISTS daily_reports (
  report_id TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  line_id TEXT NOT NULL,
  planned_qty INTEGER,
  completed_qty INTEGER,
  inspected_qty INTEGER,
  qualified_qty INTEGER,
  note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('draft','submitted','returned','approved')),
  review_flag TEXT NOT NULL DEFAULT 'none',
  return_reason TEXT,
  revision INTEGER NOT NULL DEFAULT 1,
  source TEXT NOT NULL DEFAULT 'mes_import',
  created_by TEXT,
  submitted_at TEXT,
  reviewed_at TEXT,
  reviewed_by TEXT,
  updated_at TEXT NOT NULL,
  UNIQUE (date, line_id)
);
CREATE TABLE IF NOT EXISTS erp_orders (
  order_id TEXT PRIMARY KEY,
  line_id TEXT NOT NULL,
  due_date TEXT NOT NULL,
  order_qty INTEGER NOT NULL,
  status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oa_routes (
  action TEXT NOT NULL,
  actor_role TEXT NOT NULL,
  object_type TEXT NOT NULL,
  PRIMARY KEY (action, actor_role, object_type)
);
CREATE TABLE IF NOT EXISTS oa_records (
  oa_id TEXT PRIMARY KEY,
  action TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  actor_role TEXT NOT NULL,
  actor_line TEXT,
  object_type TEXT NOT NULL,
  object_id TEXT NOT NULL,
  object_line TEXT,
  from_status TEXT,
  to_status TEXT,
  report_version TEXT,
  reason TEXT,
  result TEXT NOT NULL,
  result_code TEXT,
  effective INTEGER NOT NULL,
  message TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  trace_id TEXT
);
CREATE TRIGGER IF NOT EXISTS oa_records_no_update BEFORE UPDATE ON oa_records
BEGIN SELECT RAISE(ABORT, 'oa_records is append-only'); END;
CREATE TRIGGER IF NOT EXISTS oa_records_no_delete BEFORE DELETE ON oa_records
BEGIN SELECT RAISE(ABORT, 'oa_records is append-only'); END;
CREATE TABLE IF NOT EXISTS published_reports (
  report_no TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  period_key TEXT NOT NULL,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  scope TEXT NOT NULL,
  version TEXT NOT NULL,
  version_num INTEGER NOT NULL,
  publisher_id TEXT NOT NULL,
  publisher_name TEXT NOT NULL,
  published_at TEXT NOT NULL,
  oa_record_id TEXT NOT NULL,
  snapshot_sha256 TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  UNIQUE (type, period_key, scope, version)
);
CREATE TRIGGER IF NOT EXISTS published_reports_no_update BEFORE UPDATE ON published_reports
BEGIN SELECT RAISE(ABORT, 'published_reports is immutable'); END;
CREATE TRIGGER IF NOT EXISTS published_reports_no_delete BEFORE DELETE ON published_reports
BEGIN SELECT RAISE(ABORT, 'published_reports is immutable'); END;
CREATE TABLE IF NOT EXISTS kb_docs (
  doc_id TEXT NOT NULL,
  version TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  audience TEXT NOT NULL,
  file TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  PRIMARY KEY (doc_id, version)
);
CREATE TABLE IF NOT EXISTS kb_clauses (
  doc_id TEXT NOT NULL,
  version TEXT NOT NULL,
  clause_no TEXT NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  status TEXT NOT NULL,
  audience TEXT NOT NULL,
  PRIMARY KEY (doc_id, version, clause_no)
);
CREATE TABLE IF NOT EXISTS sessions (
  token_sha256 TEXT PRIMARY KEY,
  identity_id TEXT NOT NULL,
  role TEXT NOT NULL,
  line_id TEXT,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  client_ip TEXT
);
CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY,
  session_sha256 TEXT NOT NULL,
  identity_id TEXT NOT NULL,
  state_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_actions (
  confirm_token_sha256 TEXT PRIMARY KEY,
  session_sha256 TEXT NOT NULL,
  identity_id TEXT NOT NULL,
  conversation_id TEXT,
  action TEXT NOT NULL,
  object_type TEXT NOT NULL,
  object_id TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  preview_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT
);
CREATE TABLE IF NOT EXISTS traces (
  trace_id TEXT PRIMARY KEY,
  identity_id TEXT,
  role TEXT,
  line_id TEXT,
  conversation_id TEXT,
  entry TEXT NOT NULL,
  intent TEXT,
  outcome TEXT,
  mode TEXT,
  started_at TEXT NOT NULL,
  trace_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  request_id TEXT,
  trace_id TEXT,
  identity_id TEXT,
  role TEXT,
  line_id TEXT,
  action TEXT NOT NULL,
  object_type TEXT,
  object_id TEXT,
  result TEXT NOT NULL,
  code TEXT,
  summary TEXT NOT NULL DEFAULT '',
  client_ip TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('filler','supervisor','manager')),
  line_id TEXT,
  pw_hash TEXT NOT NULL DEFAULT '',
  must_change INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_date ON daily_reports (date, line_id, status);
CREATE INDEX IF NOT EXISTS idx_oa_object ON oa_records (object_type, object_id);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (ts);
