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


def test_read_cleanup_lot_and_legacy_costs():
    """v6 migrate: LOT 칸의 날짜 → 납품일자, 예전 비용 칸 → costs, 예전 회수액 → claim."""
    recs = [{"coll": "defects", "id": i, "data": {"id": i, "date": "2026-10-01", **x}} for i, x in (
        ("a", {"lot": " 2026.3.5 "}), ("b", {"lot": "20260412"}), ("c", {"lot": "2026-02-30"}), ("d", {"lot": "LOT-7"}),
        ("e", {"lot": "2026-01-02", "delivDate": "2025-12-31"}), ("f", {"lot": 20260101}),
        ("g", {"c_sort": "1000", "c_scrap": 0, "c_other": 50, "hours": 2.0, "recovered": "300"}),
        ("h", {"c_rework": 70, "hours": "1.5", "claim": {"reqAmt": 9}, "recovered": 5}))]
    db = Db.from_records(recs, today="2026-12-15")
    by = {d["id"]: d for d in db.defects}
    assert [by[k].get("delivDate") for k in "abcdef"] == ["2026-03-05", "2026-04-12", None, None, "2025-12-31", "2026-01-01"]
    g = by["g"]
    assert [(c["cat"], c["amt"], c["basis"]) for c in g["costs"]] == [("선별", 1000, "2h × 인건비"), ("기타", 50, "")]
    assert all(c["memo"] == "이전 입력분" and c["date"] == "2026-10-01" for c in g["costs"])
    assert "c_sort" not in g and "recovered" not in g
    assert g["claim"] == {"reqDate": "2026-10-01", "reqAmt": 300, "recvDate": "2026-10-01", "recvAmt": 300, "method": "입금", "memo": "이전 입력분"}
    h = by["h"]
    assert h["costs"][0]["basis"] == "1.5h × 인건비" and h["claim"] == {"reqAmt": 9} and "recovered" not in h


def test_now_min_follows_pinned_today(monkeypatch):
    """검토 (PR #29): 새 창 · 기록의 '지금' 은 Db 의 오늘을 따름 — 시험은 오늘 한 곳만 고정하면 됨. 고정하지 않으면 이 PC 의 오늘."""
    import re
    from qis.domain import issue_form as IF, logs as LG, model
    db = Db({"issues": [], "qrqcs": []}, {}, today="2026-12-15")
    assert re.fullmatch(r"2026-12-15T\d\d:\d\d", db.now_min())
    assert IF.open_form(db, None).values["date"] == "2026-12-15"
    assert LG.draft_defaults(db, "issue")["date"] == "2026-12-15"
    monkeypatch.setattr(model, "_clock", lambda: "2027-01-02")
    assert Db({}, {}).now_min().startswith("2027-01-02T")


def test_saves_use_db_clock(monkeypatch):
    """검토 (PR #29): 이슈 · 신속대응 저장, 이슈로 RCA 만들기, 기록 칸의 '지금' 이 모두 Db 의 시계 (now_min) 를 씀 — 실제 시계 (now_local_min) 를 따로 부르지 않음."""
    import json
    from pathlib import Path
    from qis.domain import issue_form as IF, logs as LG, qrqc_form as QF, rca_new as N
    G = json.loads((Path(__file__).parent / "golden" / "issueform_v61.json").read_text(encoding="utf-8"))
    colls, settings = {}, {}
    for r in G["base"]:
        settings.update(r["data"]) if r["coll"] == "settings" else colls.setdefault(r["coll"], []).append(r["data"])
    for m in (LG, IF):
        monkeypatch.setattr(m, "now_local_min", lambda: "1999-01-01T10:00", raising=False)   # 실제 시계 쪽을 부르면 1999 가 나옴
    db = Db(colls, settings, today="2026-12-15")
    out = []
    f = IF.open_form(db, None)
    f.values.update(title="소음", shareTo="생산팀장")
    f.contain = True                                                   # 격리 · 공유 기록 (기록 시각 = 지금)
    out.append(IF.save_issue(db, f).changes)
    q = QF.open_form(db, None)
    q.values.update(part="품명", issue="현상", line="1라인", date="2026-12-15")
    b = QF.save_qrqc(db, q)
    assert not b.error and b.changes
    out.append(b.changes)
    out.append(N.from_issue(db, colls["issues"][0]["id"]).changes)
    out.append(LG.draft_defaults(db, "issue"))
    text = json.dumps(out, ensure_ascii=False, default=str)
    assert "2026-12-15T" in text and "1999" not in text
