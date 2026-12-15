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


def test_today_follows_clock_across_midnight(monkeypatch):
    """고정하지 않은 Db 는 부를 때마다 오늘 — 켜 둔 채 자정이 지나도 새 날짜로 판정 · 저장."""
    import qis.domain.model as M
    from qis.domain import defect_form as F, rules as R
    day = ["2026-12-15"]
    monkeypatch.setattr(M, "_clock", lambda: day[0])
    recs = [{"coll": "ncrs", "id": "n1", "data": {"id": "n1", "issueDate": "2026-12-14", "reqType": "8D 보고서", "notifyDate": "",
                                                     "requestDate": "", "replyDate": ""}}]
    db = Db.from_records(recs)
    assert db.today == "2026-12-15" and not R.notify_late(db, db.ncrs[0])
    assert F.open_form(db).values["date"] == "2026-12-15"
    day[0] = "2026-12-16"                      # 자정이 지남
    assert db.today == "2026-12-16" and R.notify_late(db, db.ncrs[0])
    f = F.open_form(db)
    assert f.values["date"] == "2026-12-16"
    f.values["date"] = "2026-12-16"
    assert not F.build(db, f, now="2026-12-16T00:00:01.000Z").error   # 어제 기준이면 '미래 날짜' 로 막혔을 값
    assert Db.from_records(recs, today="2026-12-01").today == "2026-12-01"   # 시험용 고정은 그대로


def test_js_trim_and_number_fields():
    from qis.domain import defect_form as F
    from qis.domain.js import js_trim
    assert js_trim("﻿ a 　") == "a" and js_trim("\x1cA\x85") == "\x1cA\x85"   # JS 와 같은 공백만 지움
    recs = [{"coll": "parts", "id": "p1", "data": {"id": "p1", "partNo": "QP-1"}}]
    db = Db.from_records(recs, today="2026-12-15")
    f = F.open_form(db)
    for k, v in (("qty", "-"), ("inspQty", "1,200"), ("fgQty", " 3 ")):
        f.values[k] = v
    b = F.build(db, f, now="2026-12-15T00:00:00.000Z", new_id="x1")
    assert not b.error and (b.record["qty"], b.record["inspQty"], b.record["fgQty"]) == ("", "", 3)
