BEGIN TRANSACTION;
CREATE TABLE audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, user_id INTEGER, username TEXT, name TEXT,
  action TEXT NOT NULL, coll TEXT, rec_id TEXT, label TEXT,
  detail TEXT, ip TEXT
);
INSERT INTO "audit" VALUES(1,'2026-12-15T11:03:24.503Z',1,'local','시험자','create','suppliers','s1','E1 한빛정밀','{"changes": {"code": [null, "E1"], "id": [null, "s1"], "items": [null, "힌지"], "name": [null, "한빛정밀"]}}',NULL);
INSERT INTO "audit" VALUES(2,'2026-12-15T11:03:24.503Z',1,'local','시험자','create','suppliers','s2','AH Nordwind Automotive GmbH','{"changes": {"code": [null, "AH"], "id": [null, "s2"], "items": [null, "힌지 어셈블리"], "name": [null, "Nordwind Automotive GmbH"]}}',NULL);
INSERT INTO "audit" VALUES(3,'2026-12-15T11:03:24.503Z',1,'local','시험자','create','suppliers','s3','SG 대성스프링','{"changes": {"code": [null, "SG"], "id": [null, "s3"], "items": [null, "스프링"], "name": [null, "대성스프링"]}}',NULL);
INSERT INTO "audit" VALUES(4,'2026-12-15T11:03:24.504Z',1,'local','시험자','create','parts','p1','QP-10299 SPRING CLIP','{"changes": {"id": [null, "p1"], "model": [null, "C/O"], "name": [null, "SPRING CLIP"], "partNo": [null, "QP-10299"], "supplierId": [null, "s3"]}}',NULL);
INSERT INTO "audit" VALUES(5,'2026-12-15T11:03:24.504Z',1,'local','시험자','create','defects','d1','2026-10-21 QP-20305','{"changes": {"date": [null, "2026-10-21"], "disposition": [null, "선별"], "id": [null, "d1"], "inspQty": [null, 100], "model": [null, "RX"], "owner": [null, "홍길동"], "partName": [null, "HINGE ASSY-RR DR LWR LH"], "partNo": [null, "QP-20305"], "qty": [null, 10], "resp": [null, "협력사"], "source": [null, "수입검사"], "supplierId": [null, "s1"], "type": [null, "외관(스크래치)"]}}',NULL);
INSERT INTO "audit" VALUES(6,'2026-12-15T11:03:24.504Z',1,'local','시험자','create','defects','d2','2026-10-20','{"changes": {"date": [null, "2026-10-20"], "id": [null, "d2"], "inspQty": [null, 100], "owner": [null, "홍길동"], "qty": [null, 0], "resp": [null, "협력사"], "source": [null, "수입검사"], "type": [null, "치수"]}}',NULL);
INSERT INTO "audit" VALUES(7,'2026-12-15T11:03:24.504Z',1,'local','시험자','create','defects','d3','2026-10-15 QP-20410','{"changes": {"date": [null, "2026-10-15"], "disposition": [null, "선별"], "fgNo": [null, "QF-55017"], "id": [null, "d3"], "inspQty": [null, 100], "model": [null, "MX1"], "ncrId": [null, "n1"], "owner": [null, "홍길동"], "partName": [null, "HINGE ASSY-RR DR LWR RH"], "partNo": [null, "QP-20410"], "qty": [null, 0], "resp": [null, "협력사"], "source": [null, "출하검사"], "supplierId": [null, "s2"], "type": [null, "외관(스크래치)"]}}',NULL);
INSERT INTO "audit" VALUES(8,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','defects','d4','2026-10-02 QP-10299','{"changes": {"claim": [null, {"reqDate": "2026-10-05", "reqAmt": 610000, "recvDate": "2026-10-20", "recvAmt": 610000}], "costs": [null, [{"id": "c1", "date": "2026-10-03", "cat": "선별", "amt": 610000}]], "date": [null, "2026-10-02"], "disposition": [null, "반품"], "fgNo": [null, "QF-55020"], "id": [null, "d4"], "inspQty": [null, 100], "model": [null, "C/O"], "ncrId": [null, "n2"], "owner": [null, "홍길동"], "partName": [null, "SPRING CLIP"], "partNo": [null, "QP-10299"], "qty": [null, 12], "resp": [null, "협력사"], "source": [null, "공정"], "supplierId": [null, "s3"], "type": [null, "치수"]}}',NULL);
INSERT INTO "audit" VALUES(9,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','defects','d5','2026-10-12 P-77','{"changes": {"date": [null, "2026-10-12"], "id": [null, "d5"], "inspQty": [null, 100], "owner": [null, "홍길동"], "partName": [null, "도어 체커"], "partNo": [null, "P-77"], "qty": [null, 3], "resp": [null, "미정"], "source": [null, "고객(클레임)"], "supplierId": [null, "s3"], "type": [null, "소음/NVH"]}}',NULL);
INSERT INTO "audit" VALUES(10,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','ncrs','n1','QNCN-2026-002 외관 스크래치','{"changes": {"defectIds": [null, ["d3"]], "id": [null, "n1"], "issueDate": [null, "2026-10-15"], "no": [null, "QNCN-2026-002"], "owner": [null, "홍길동"], "partName": [null, "HINGE ASSY-RR DR LWR RH"], "partNo": [null, "QP-20410"], "reqType": [null, "단순 통보"], "supplierId": [null, "s2"], "title": [null, "외관 스크래치"], "verifyDue": [null, "2026-11-15"]}}',NULL);
INSERT INTO "audit" VALUES(11,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','ncrs','n2','QNCN-2026-001 치수 불량','{"changes": {"d3Due": [null, "2026-10-03"], "defectIds": [null, ["d4"]], "dueDate": [null, "2026-10-09"], "id": [null, "n2"], "issueDate": [null, "2026-10-02"], "no": [null, "QNCN-2026-001"], "owner": [null, "홍길동"], "partName": [null, "SPRING CLIP"], "partNo": [null, "QP-10299"], "reqType": [null, "8D 보고서"], "requestDate": [null, "2026-10-02"], "supplierId": [null, "s3"], "title": [null, "치수 불량"], "verifyDue": [null, "2026-10-23"]}}',NULL);
INSERT INTO "audit" VALUES(12,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','receipts','rs1','2026-10','{"changes": {"id": [null, "rs1"], "month": [null, "2026-10"], "qty": [null, 5000], "supplierId": [null, "s1"]}}',NULL);
INSERT INTO "audit" VALUES(13,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','receipts','rs2','2026-10','{"changes": {"id": [null, "rs2"], "month": [null, "2026-10"], "qty": [null, 5000], "supplierId": [null, "s2"]}}',NULL);
INSERT INTO "audit" VALUES(14,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','receipts','rs3','2026-10','{"changes": {"id": [null, "rs3"], "month": [null, "2026-10"], "qty": [null, 5000], "supplierId": [null, "s3"]}}',NULL);
INSERT INTO "audit" VALUES(15,'2026-12-15T11:03:24.505Z',1,'local','시험자','create','doc','settings','설정','{"changes": {"owners": [null, ["홍길동"]]}}',NULL);
CREATE TABLE defects (
  id TEXT PRIMARY KEY, date TEXT, source TEXT, type TEXT, model TEXT, lot TEXT,
  part_no TEXT, part_name TEXT, part_id TEXT REFERENCES parts(id),
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  qty DOUBLE PRECISION, insp_qty DOUBLE PRECISION, fg_qty DOUBLE PRECISION,
  disposition TEXT, resp TEXT, share DOUBLE PRECISION, owner TEXT,
  ncr_ref TEXT, ncr_id TEXT REFERENCES ncrs(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
INSERT INTO "defects" VALUES('d1','2026-10-21','수입검사','외관(스크래치)','RX',NULL,'QP-20305','HINGE ASSY-RR DR LWR LH',NULL,'s1','s1',10.0,100.0,NULL,'선별','협력사',NULL,'홍길동',NULL,NULL,0,1,'2026-12-15T11:03:24.504Z');
INSERT INTO "defects" VALUES('d2','2026-10-20','수입검사','치수',NULL,NULL,NULL,NULL,NULL,NULL,NULL,0.0,100.0,NULL,NULL,'협력사',NULL,'홍길동',NULL,NULL,0,1,'2026-12-15T11:03:24.504Z');
INSERT INTO "defects" VALUES('d3','2026-10-15','출하검사','외관(스크래치)','MX1',NULL,'QP-20410','HINGE ASSY-RR DR LWR RH',NULL,'s2','s2',0.0,100.0,NULL,'선별','협력사',NULL,'홍길동','n1','n1',0,1,'2026-12-15T11:03:24.504Z');
INSERT INTO "defects" VALUES('d4','2026-10-02','공정','치수','C/O',NULL,'QP-10299','SPRING CLIP','p1','s3','s3',12.0,100.0,NULL,'반품','협력사',NULL,'홍길동','n2','n2',0,1,'2026-12-15T11:03:24.505Z');
INSERT INTO "defects" VALUES('d5','2026-10-12','고객(클레임)','소음/NVH',NULL,NULL,'P-77','도어 체커',NULL,'s3','s3',3.0,100.0,NULL,NULL,'미정',NULL,'홍길동',NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
CREATE TABLE files (
  id TEXT PRIMARY KEY, name TEXT, mime TEXT, size INTEGER, kind TEXT,
  created_at TEXT, created_by TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT, deleted_by TEXT
);
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
INSERT INTO "meta" VALUES('schema','4');
INSERT INTO "meta" VALUES('seq','15');
INSERT INTO "meta" VALUES('created','2026-12-15T11:03:24.502Z');
INSERT INTO "meta" VALUES('rel','1');
CREATE TABLE ncr_defects (
  ncr_id TEXT NOT NULL REFERENCES ncrs(id), defect_ref TEXT NOT NULL,
  defect_id TEXT REFERENCES defects(id),
  PRIMARY KEY (ncr_id, defect_ref)
);
INSERT INTO "ncr_defects" VALUES('n1','d3','d3');
INSERT INTO "ncr_defects" VALUES('n2','d4','d4');
CREATE TABLE ncrs (
  id TEXT PRIMARY KEY, no TEXT, title TEXT, basis TEXT, req_type TEXT, owner TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  part_no TEXT, part_name TEXT, part_id TEXT REFERENCES parts(id),
  issue_date TEXT, notify_date TEXT, request_date TEXT, due_date TEXT, d3_due TEXT, d3_date TEXT,
  reply_date TEXT, verify_due TEXT, verify_date TEXT,
  validity TEXT, verify_result TEXT, concession TEXT, repeat_of TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
INSERT INTO "ncrs" VALUES('n1','QNCN-2026-002','외관 스크래치','불량','단순 통보','홍길동','s2','s2','QP-20410','HINGE ASSY-RR DR LWR RH',NULL,'2026-10-15',NULL,NULL,NULL,NULL,NULL,NULL,'2026-11-15',NULL,NULL,NULL,NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
INSERT INTO "ncrs" VALUES('n2','QNCN-2026-001','치수 불량','불량','8D 보고서','홍길동','s3','s3','QP-10299','SPRING CLIP','p1','2026-10-02',NULL,'2026-10-02','2026-10-09','2026-10-03',NULL,NULL,'2026-10-23',NULL,NULL,NULL,NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
CREATE TABLE parts (
  id TEXT PRIMARY KEY, part_no TEXT, name TEXT, model TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
INSERT INTO "parts" VALUES('p1','QP-10299','SPRING CLIP','C/O','s3','s3',0,1,'2026-12-15T11:03:24.503Z');
CREATE TABLE receipts (
  id TEXT PRIMARY KEY, kind TEXT, month TEXT, date TEXT, qty DOUBLE PRECISION, src TEXT,
  supplier_ref TEXT, supplier_id TEXT REFERENCES suppliers(id),
  part_no TEXT, part_id TEXT REFERENCES parts(id),
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
INSERT INTO "receipts" VALUES('rs1',NULL,'2026-10',NULL,5000.0,NULL,'s1','s1',NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
INSERT INTO "receipts" VALUES('rs2',NULL,'2026-10',NULL,5000.0,NULL,'s2','s2',NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
INSERT INTO "receipts" VALUES('rs3',NULL,'2026-10',NULL,5000.0,NULL,'s3','s3',NULL,NULL,0,1,'2026-12-15T11:03:24.505Z');
CREATE TABLE record_versions (
  coll TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL,
  data TEXT, saved_at TEXT, saved_by TEXT,
  PRIMARY KEY (coll, id, rev)
);
CREATE TABLE records (
  coll TEXT NOT NULL, id TEXT NOT NULL,
  rev INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL, data TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, updated_at TEXT, updated_by TEXT,
  PRIMARY KEY (coll, id)
);
INSERT INTO "records" VALUES('suppliers','s1',1,1,'{"id":"s1","name":"한빛정밀","code":"E1","items":"힌지"}',0,'2026-12-15T11:03:24.503Z','시험자');
INSERT INTO "records" VALUES('suppliers','s2',1,2,'{"id":"s2","name":"Nordwind Automotive GmbH","code":"AH","items":"힌지 어셈블리"}',0,'2026-12-15T11:03:24.503Z','시험자');
INSERT INTO "records" VALUES('suppliers','s3',1,3,'{"id":"s3","name":"대성스프링","code":"SG","items":"스프링"}',0,'2026-12-15T11:03:24.503Z','시험자');
INSERT INTO "records" VALUES('parts','p1',1,4,'{"id":"p1","partNo":"QP-10299","name":"SPRING CLIP","supplierId":"s3","model":"C/O"}',0,'2026-12-15T11:03:24.503Z','시험자');
INSERT INTO "records" VALUES('defects','d1',1,5,'{"photos":[],"owner":"홍길동","inspQty":100,"id":"d1","date":"2026-10-21","source":"수입검사","partNo":"QP-20305","partName":"HINGE ASSY-RR DR LWR LH","model":"RX","supplierId":"s1","type":"외관(스크래치)","qty":10,"disposition":"선별","resp":"협력사"}',0,'2026-12-15T11:03:24.504Z','시험자');
INSERT INTO "records" VALUES('defects','d2',1,6,'{"photos":[],"owner":"홍길동","inspQty":100,"id":"d2","date":"2026-10-20","source":"수입검사","type":"치수","qty":0,"resp":"협력사"}',0,'2026-12-15T11:03:24.504Z','시험자');
INSERT INTO "records" VALUES('defects','d3',1,7,'{"photos":[],"owner":"홍길동","inspQty":100,"id":"d3","date":"2026-10-15","source":"출하검사","partNo":"QP-20410","partName":"HINGE ASSY-RR DR LWR RH","fgNo":"QF-55017","model":"MX1","supplierId":"s2","type":"외관(스크래치)","qty":0,"disposition":"선별","resp":"협력사","ncrId":"n1"}',0,'2026-12-15T11:03:24.504Z','시험자');
INSERT INTO "records" VALUES('defects','d4',1,8,'{"photos":[],"owner":"홍길동","inspQty":100,"id":"d4","date":"2026-10-02","source":"공정","partNo":"QP-10299","partName":"SPRING CLIP","fgNo":"QF-55020","model":"C/O","supplierId":"s3","type":"치수","qty":12,"disposition":"반품","resp":"협력사","ncrId":"n2","costs":[{"id":"c1","date":"2026-10-03","cat":"선별","amt":610000}],"claim":{"reqDate":"2026-10-05","reqAmt":610000,"recvDate":"2026-10-20","recvAmt":610000}}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('defects','d5',1,9,'{"photos":[],"owner":"홍길동","inspQty":100,"id":"d5","date":"2026-10-12","source":"고객(클레임)","partNo":"P-77","partName":"도어 체커","supplierId":"s3","type":"소음/NVH","qty":3,"resp":"미정"}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('ncrs','n1',1,10,'{"id":"n1","no":"QNCN-2026-002","issueDate":"2026-10-15","supplierId":"s2","partNo":"QP-20410","partName":"HINGE ASSY-RR DR LWR RH","title":"외관 스크래치","reqType":"단순 통보","owner":"홍길동","verifyDue":"2026-11-15","defectIds":["d3"]}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('ncrs','n2',1,11,'{"id":"n2","no":"QNCN-2026-001","issueDate":"2026-10-02","supplierId":"s3","partNo":"QP-10299","partName":"SPRING CLIP","title":"치수 불량","reqType":"8D 보고서","requestDate":"2026-10-02","dueDate":"2026-10-09","d3Due":"2026-10-03","owner":"홍길동","verifyDue":"2026-10-23","defectIds":["d4"]}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('receipts','rs1',1,12,'{"id":"rs1","supplierId":"s1","month":"2026-10","qty":5000}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('receipts','rs2',1,13,'{"id":"rs2","supplierId":"s2","month":"2026-10","qty":5000}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('receipts','rs3',1,14,'{"id":"rs3","supplierId":"s3","month":"2026-10","qty":5000}',0,'2026-12-15T11:03:24.505Z','시험자');
INSERT INTO "records" VALUES('doc','settings',1,15,'{"owners":["홍길동"]}',0,'2026-12-15T11:03:24.505Z','시험자');
CREATE TABLE suppliers (
  id TEXT PRIMARY KEY, code TEXT, name TEXT, items TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL, updated_at TEXT
);
INSERT INTO "suppliers" VALUES('s1','E1','한빛정밀','힌지',0,1,'2026-12-15T11:03:24.503Z');
INSERT INTO "suppliers" VALUES('s2','AH','Nordwind Automotive GmbH','힌지 어셈블리',0,1,'2026-12-15T11:03:24.503Z');
INSERT INTO "suppliers" VALUES('s3','SG','대성스프링','스프링',0,1,'2026-12-15T11:03:24.503Z');
CREATE TABLE "users" (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name TEXT NOT NULL,
  created_at TEXT
);
INSERT INTO "users" VALUES(1,'local','시험자','2026-12-15T11:03:24.502Z');
CREATE INDEX ix_records_seq ON records(seq);
CREATE INDEX ix_audit_rec ON audit(coll, rec_id);
CREATE INDEX ix_audit_ts ON audit(ts);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE INDEX ix_suppliers_name ON suppliers(name);
CREATE INDEX ix_parts_no ON parts(part_no);
CREATE INDEX ix_parts_sref ON parts(supplier_ref);
CREATE INDEX ix_ncrs_no ON ncrs(no);
CREATE INDEX ix_ncrs_sup ON ncrs(supplier_id, issue_date);
CREATE INDEX ix_ncrs_sref ON ncrs(supplier_ref);
CREATE INDEX ix_ncrs_pno ON ncrs(part_no);
CREATE INDEX ix_defects_sup ON defects(supplier_id, date);
CREATE INDEX ix_defects_sref ON defects(supplier_ref);
CREATE INDEX ix_defects_pno ON defects(part_no);
CREATE INDEX ix_defects_nref ON defects(ncr_ref);
CREATE INDEX ix_defects_date ON defects(date);
CREATE INDEX ix_ncr_defects_ref ON ncr_defects(defect_ref);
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
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('users',1);
INSERT INTO "sqlite_sequence" VALUES('audit',15);
COMMIT;
