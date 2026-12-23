"""빈 qis.db 의 표 · 색인 · 트리거 · 보기 (스키마 4) — v6.1.0 이 처음 켤 때 만드는 DB 에서 그대로 꺼냄.

바꾸지 않음: v6.1 과 같은 파일을 쓰기 때문 (tests/golden/schema_v61.json 과 비교 — tests/test_firstrun.py).
"""

SCHEMA_4 = """
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE records (
  coll TEXT NOT NULL, id TEXT NOT NULL,
  rev INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL, data TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, updated_at TEXT, updated_by TEXT,
  PRIMARY KEY (coll, id)
);
CREATE INDEX ix_records_seq ON records(seq);
CREATE TABLE record_versions (
  coll TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL,
  data TEXT, saved_at TEXT, saved_by TEXT,
  PRIMARY KEY (coll, id, rev)
);
CREATE TABLE audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, user_id INTEGER, username TEXT, name TEXT,
  action TEXT NOT NULL, coll TEXT, rec_id TEXT, label TEXT,
  detail TEXT, ip TEXT
);
CREATE INDEX ix_audit_rec ON audit(coll, rec_id);
CREATE INDEX ix_audit_ts ON audit(ts);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TABLE files (
  id TEXT PRIMARY KEY, name TEXT, mime TEXT, size INTEGER, kind TEXT,
  created_at TEXT, created_by TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT, deleted_by TEXT
);
CREATE TABLE suppliers (
  id TEXT PRIMARY KEY, code TEXT, name TEXT, items TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
CREATE INDEX ix_suppliers_name ON suppliers(name);
CREATE TABLE parts (
  id TEXT PRIMARY KEY, part_no TEXT, name TEXT, model TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
CREATE INDEX ix_parts_no ON parts(part_no);
CREATE INDEX ix_parts_sref ON parts(supplier_ref);
CREATE TABLE ncrs (
  id TEXT PRIMARY KEY, no TEXT, title TEXT, basis TEXT, req_type TEXT, owner TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  part_no TEXT, part_name TEXT, part_id TEXT REFERENCES parts(id),
  issue_date TEXT, notify_date TEXT, request_date TEXT, due_date TEXT, d3_due TEXT, d3_date TEXT,
  reply_date TEXT, verify_due TEXT, verify_date TEXT,
  validity TEXT, verify_result TEXT, concession TEXT, repeat_of TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
CREATE INDEX ix_ncrs_no ON ncrs(no);
CREATE INDEX ix_ncrs_sup ON ncrs(supplier_id, issue_date);
CREATE INDEX ix_ncrs_sref ON ncrs(supplier_ref);
CREATE INDEX ix_ncrs_pno ON ncrs(part_no);
CREATE TABLE defects (
  id TEXT PRIMARY KEY, date TEXT, source TEXT, type TEXT, model TEXT, lot TEXT,
  part_no TEXT, part_name TEXT, part_id TEXT REFERENCES parts(id),
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  qty DOUBLE PRECISION, insp_qty DOUBLE PRECISION, fg_qty DOUBLE PRECISION,
  disposition TEXT, resp TEXT, share DOUBLE PRECISION, owner TEXT,
  ncr_ref TEXT, ncr_id TEXT REFERENCES ncrs(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
CREATE INDEX ix_defects_sup ON defects(supplier_id, date);
CREATE INDEX ix_defects_sref ON defects(supplier_ref);
CREATE INDEX ix_defects_pno ON defects(part_no);
CREATE INDEX ix_defects_nref ON defects(ncr_ref);
CREATE INDEX ix_defects_date ON defects(date);
CREATE TABLE ncr_defects (
  ncr_id TEXT NOT NULL REFERENCES ncrs(id), defect_ref TEXT NOT NULL,
  defect_id TEXT REFERENCES defects(id),
  PRIMARY KEY (ncr_id, defect_ref)
);
CREATE INDEX ix_ncr_defects_ref ON ncr_defects(defect_ref);
CREATE TABLE receipts (
  id TEXT PRIMARY KEY, kind TEXT, month TEXT, date TEXT, qty DOUBLE PRECISION, src TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  part_no TEXT, part_id TEXT REFERENCES parts(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
CREATE INDEX ix_receipts_sup ON receipts(supplier_id, month);
CREATE INDEX ix_receipts_sref ON receipts(supplier_ref);
CREATE INDEX ix_receipts_pno ON receipts(part_no);
CREATE VIEW v_supplier_month AS
SELECT s.id AS supplier_id, s.code AS supplier_code, s.name AS supplier_name, m.month AS month,
       COALESCE(r.qty, 0) AS receipt_qty,
       COALESCE(d.n, 0) AS defect_count, COALESCE(d.qty, 0) AS defect_qty, COALESCE(d.ppm_qty, 0) AS ppm_defect_qty,
       CASE WHEN COALESCE(r.qty, 0) > 0 THEN COALESCE(d.ppm_qty, 0) * 1000000.0 / r.qty END AS ppm
FROM (SELECT supplier_id, month FROM receipts WHERE deleted = 0 AND supplier_id IS NOT NULL AND month IS NOT NULL
      UNION
      SELECT supplier_id, substr(date, 1, 7) FROM defects WHERE deleted = 0 AND supplier_id IS NOT NULL AND date IS NOT NULL) m
JOIN suppliers s ON s.id = m.supplier_id
LEFT JOIN (SELECT supplier_id, month,
                  CASE WHEN SUM(CASE WHEN kind = 'line' THEN 1 ELSE 0 END) > 0
                       THEN SUM(CASE WHEN kind = 'line' THEN COALESCE(qty, 0) ELSE 0 END)
                       ELSE SUM(COALESCE(qty, 0)) END AS qty
           FROM receipts WHERE deleted = 0 GROUP BY supplier_id, month) r
       ON r.supplier_id = m.supplier_id AND r.month = m.month
LEFT JOIN (SELECT supplier_id, substr(date, 1, 7) AS month, COUNT(*) AS n, SUM(COALESCE(qty, 0)) AS qty,
                  SUM(CASE WHEN resp IS NULL OR resp = '' OR resp = '협력사' THEN COALESCE(qty, 0)
                           WHEN resp = '공동' THEN COALESCE(qty, 0) * CASE WHEN share IS NULL THEN 1.0 WHEN share < 0 THEN 0.0
                                                                          WHEN share > 100 THEN 1.0 ELSE share / 100.0 END
                           ELSE 0 END) AS ppm_qty
           FROM defects WHERE deleted = 0 AND date IS NOT NULL GROUP BY supplier_id, substr(date, 1, 7)) d
       ON d.supplier_id = m.supplier_id AND d.month = m.month;
CREATE VIEW v_ncr AS
SELECT n.*, s.code AS supplier_code, s.name AS supplier_name,
       (SELECT COUNT(*) FROM ncr_defects x WHERE x.ncr_id = n.id) AS defect_links
FROM ncrs n LEFT JOIN suppliers s ON s.id = n.supplier_id;
CREATE TABLE "users" (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name TEXT NOT NULL,
  created_at TEXT
);
"""
