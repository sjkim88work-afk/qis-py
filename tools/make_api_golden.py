"""조회 API 기준값 만들기 — v6.1 (qis-desktop) 의 qis/query.py 로 기준 DB(tests/golden/write_base.sql)를 읽어
tests/golden/api_v1.json 에 적는다. qis-desktop 폴더 안에서 실행한다:

  cd qis-desktop && python ../qis-py/tools/make_api_golden.py ../qis-py
"""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from qis.query import NotFound, Query  # noqa: E402  (v6.1 의 코드)

# 시험할 요청: (이름, 메서드, 인자)
CASES = [
    ("suppliers", "suppliers", {}), ("suppliers_q", "suppliers", {"q": "nord"}),
    ("supplier_s3", "supplier", "s3"), ("supplier_none", "supplier", "zz"),
    ("ppm", "supplier_ppm", {}), ("ppm_range", "supplier_ppm", {"from": "2026-10", "to": "2026-10"}),
    ("ppm_sup", "supplier_ppm", {"supplier_id": "s1"}), ("ppm_bad", "supplier_ppm", {"from": "2026-1"}),
    ("parts", "parts", {}), ("parts_sup", "parts", {"supplier_id": "s3"}),
    ("defects", "defects", {}), ("defects_range", "defects", {"from": "2026-10-10", "to": "2026-10-20"}),
    ("defects_sup", "defects", {"supplier_id": "s3", "resp": "협력사"}), ("defects_q", "defects", {"q": "hinge"}),
    ("defects_page", "defects", {"limit": "2", "offset": "1"}), ("defects_ncr", "defects", {"ncr_id": "n1"}),
    ("defects_bad_date", "defects", {"from": "2026-13-01"}), ("defects_bad_limit", "defects", {"limit": "1001"}),
    ("defects_bad_num", "defects", {"offset": "x"}),
    ("defect_d3", "defect", "d3"), ("defect_none", "defect", "zz"),
    ("ncrs", "ncrs", {}), ("ncrs_range", "ncrs", {"from": "2026-10-10"}), ("ncrs_q", "ncrs", {"q": "치수"}),
    ("ncrs_req", "ncrs", {"req_type": "8D 보고서"}),
    ("ncr_n2", "ncr", "n2"), ("ncr_none", "ncr", "zz"),
    ("receipts", "receipts", {}), ("receipts_sup", "receipts", {"supplier_id": "s2", "from": "2026-10"}),
]


class _DB:
    def __init__(self, con):
        self.con = con

    def q(self, sql, args=()):
        return self.con.execute(sql, tuple(args)).fetchall()

    def q1(self, sql, args=()):
        return self.con.execute(sql, tuple(args)).fetchone()


def main(qis_py: Path) -> None:
    sql = (qis_py / "tests" / "golden" / "write_base.sql").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "qis.db"
        con = sqlite3.connect(p)
        con.executescript(sql)
        con.row_factory = sqlite3.Row
        q = Query(_DB(con))
        out = {}
        for name, meth, arg in CASES:
            try:
                out[name] = {"meth": meth, "arg": arg, "ok": getattr(q, meth)(arg)}
            except NotFound as e:
                out[name] = {"meth": meth, "arg": arg, "not_found": str(e)}
            except ValueError as e:
                out[name] = {"meth": meth, "arg": arg, "invalid": str(e)}
        con.close()
    (qis_py / "tests" / "golden" / "api_v1.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(len(out), "cases")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
