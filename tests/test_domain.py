"""규칙 도구 · 경계값 시험 — 골든 데이터가 우연히 덮지 못하는 경계를 따로 확인."""
from conftest import make_db
from qis.db import Store
from qis.domain import Db, progress as P
from qis.domain.js import add_months, js_round, locale_num, mkey, num, or_, truthy
from qis.paths import db_path


def test_js_values():
    assert [num(v) for v in (None, "", " 4 ", "x", "2.50", True, [], ["7"], {})] == [0, 0, 4, 0, 2.5, 1, 0, 7, 0]
    assert truthy({}) and truthy([]) and not truthy("") and not truthy(0) and not truthy(None)
    assert or_("", 0, None, "기본") == "기본" and or_("", 0) == 0
    assert js_round(2.5) == 3 and js_round(-2.5) == -2
    assert locale_num(1234567) == "1,234,567" and locale_num(2.5) == "2.5" and locale_num(0.0004) == "0"
    assert add_months("2026-01-31", 1) == "2026-02-28" and add_months("2024-01-31", 1) == "2024-02-29"
    assert mkey(" qp－1. a ") == "QP1A"


def _insp_db(last_date: str) -> Db:
    recs = [{"coll": "parts", "id": "p1", "data": {"id": "p1", "partNo": "QP-1", "inspCycle": 1}},
            {"coll": "inspections", "id": "r1", "data": {"id": "r1", "partNo": "QP-1", "date": last_date, "result": "합격"}}]
    return Db.from_records(recs, today="2026-12-15")


def test_insp_soon_boundary():
    # 예정일 = 검사일 + 1개월. 오늘부터 30일 안이면 '도래', 31일이면 '정상', 지났으면 '지연'
    assert P.insp_state(_insp_db("2026-12-14"), {"partNo": "QP-1", "inspCycle": 1}) == "soon"    # 예정 01-14 (30일)
    assert P.insp_state(_insp_db("2026-12-15"), {"partNo": "QP-1", "inspCycle": 1}) == "ok"      # 예정 01-15 (31일)
    assert P.insp_state(_insp_db("2026-11-14"), {"partNo": "QP-1", "inspCycle": 1}) == "late"    # 예정 12-14


def test_db_from_store(data_dir):
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today="2026-12-15")
    s.close()
    assert len(db.defects) == 5 and len(db.ncrs) == 2
    assert db.settings["sevA"] == 12 and db.bom == {"updatedAt": "", "rows": [], "fg": {}}
    assert isinstance(P.prog_cases(db), list)


def test_store_reads_bom(tmp_path):
    recs = [{"coll": "doc", "id": "bom", "rev": 1, "seq": 1,
             "data": {"updatedAt": "2026-12-01", "fg": {"FG-1": {"model": "A1"}}, "rows": [{"fgNo": "FG-1", "partNo": "qp 1"}]}},
            {"coll": "parts", "id": "p1", "rev": 1, "seq": 2, "data": {"id": "p1", "partNo": "QP-1"}}]
    make_db(tmp_path / "d", records=recs)
    s = Store(db_path(tmp_path / "d"))
    db = Db.from_store(s, today="2026-12-15")
    s.close()
    assert P.insp_models_of(db, db.c["parts"][0]) == ["A1"]      # 품번 표기가 달라도 BOM 에서 찾음
