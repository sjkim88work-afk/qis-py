"""불량 관리의 기간 고르기 — 연도 · 월 · 직접 지정."""
import pytest

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui import period as U
from qis.ui.pages.defects import DefectsPage


@pytest.fixture()
def page(qapp, data_dir):
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today="2026-12-15")
    db.defects[0]["date"] = "2024-02-29"
    yield DefectsPage(db)
    s.close()


def _pick(cb, v):
    i = cb.findData(v)
    assert i >= 0, v
    cb.setCurrentIndex(i)


def _dates(p):
    return sorted(d["date"] for d in p.model.rows)


def _state(p):
    w = p.period
    return w.year.currentData(), w.month.currentData(), w.d_from.iso(), w.d_to.iso()


def test_span_and_match():
    assert U.span(2024, 2) == ("2024-02-01", "2024-02-29") and U.span(2026) == ("2026-01-01", "2026-12-31")
    assert U.match("2026-02-01", "2026-02-28") == (2026, 2) and U.match("2026-01-01", "2026-12-31") == (2026, 0)
    for a, b in (("", ""), ("2026-01-01", ""), ("", "2026-01-31"), ("2026-01-02", "2026-01-31"), ("2025-01-01", "2026-12-31")):
        assert U.match(a, b) is None


def test_year_and_month(page):
    p, w = page, page.period
    everything = _dates(p)
    assert [w.year.itemData(i) for i in range(w.year.count())] == [U.ALL, 2026, 2024, U.CUSTOM]     # 기록이 있는 해 + 올해
    assert _state(p) == (U.ALL, 0, "", "") and w.d_from.isHidden() and not w.month.isHidden()
    _pick(w.year, 2024)
    assert _dates(p) == ["2024-02-29"] and _state(p) == (2024, 0, "2024-01-01", "2024-12-31")
    _pick(w.month, 2)
    assert _dates(p) == ["2024-02-29"] and _state(p)[2:] == ("2024-02-01", "2024-02-29")
    _pick(w.year, 2026)                                     # 해를 바꿔도 고른 달은 그대로
    assert _dates(p) == [] and _state(p) == (2026, 2, "2026-02-01", "2026-02-28")
    _pick(w.month, 10)
    assert _dates(p) == [d for d in everything if d.startswith("2026-10")] != []
    _pick(w.year, U.ALL)
    assert _dates(p) == everything and _state(p) == (U.ALL, 0, "", "")
    _pick(w.month, 10)                                      # 전체 기간에서 월만 고르면 올해
    assert _state(p) == (2026, 10, "2026-10-01", "2026-10-31")


def test_custom_dates(page):
    p, w = page, page.period
    _pick(w.year, 2026)
    _pick(w.month, 10)
    _pick(w.year, U.CUSTOM)                                 # 고르고 있던 기간에서 시작
    assert _state(p)[2:] == ("2026-10-01", "2026-10-31") and not w.d_from.isHidden() and w.month.isHidden()
    w.d_from.set_iso("2026-10-15")
    assert _dates(p) and min(_dates(p)) >= "2026-10-15" and w.year.currentData() == U.CUSTOM
    w.d_from.set_iso("2026-10-01")                          # 손으로 맞춘 한 달 — 날짜 칸이 사라지지 않음
    assert w.year.currentData() == U.CUSTOM


def test_filter_from_other_page(page):
    p = page
    p.apply_filter({"from": "2026-12-01", "to": "2026-12-31"})
    assert _state(p) == (2026, 12, "2026-12-01", "2026-12-31")
    p.apply_filter({"from": "2025-01-01", "to": "2025-12-31"})        # 기록이 없는 해도 보임
    assert _state(p) == (2025, 0, "2025-01-01", "2025-12-31")
    p.apply_filter({"keep": True, "from": ""})
    assert _state(p) == (U.CUSTOM, 0, "", "2025-12-31")
    p.apply_filter({"keep": True, "status": "inv"})
    assert _state(p) == (U.CUSTOM, 0, "", "2025-12-31")
    p.apply_filter({})
    assert _state(p) == (U.ALL, 0, "", "")


def test_new_year_appears(page):
    p, w = page, page.period
    _pick(w.year, 2024)
    p.db.defects[1]["date"] = "2023-05-01"
    p.refresh()
    assert w.year.findData(2023) > 0 and w.year.currentData() == 2024 and _dates(p) == ["2024-02-29"]


def test_match_this_year_until_today():
    assert U.match("2026-01-01", "2026-12-15", "2026-12-15") == (2026, 0)
    assert U.match("2026-01-01", "2026-12-14", "2026-12-15") is None and U.match("2026-02-01", "2026-12-15", "2026-12-15") is None
    assert U.match("2026-01-01", "2026-01-31", "2026-01-31") == (2026, 1)        # 1월 31일에 받은 1월은 1월


def _db(data_dir, today="2026-12-15"):
    s = Store(db_path(data_dir))
    return s, Db.from_store(s, today=today)


def test_ncr_page(qapp, data_dir):
    from qis.ui.pages.ncrs import NcrPage
    s, db = _db(data_dir)
    for i, n in enumerate(db.ncrs):
        n["issueDate"] = "2025-03-05" if i == 0 else "2026-10-05"
    p = NcrPage(db)
    p.status.setCurrentIndex(p.status.findData(""))
    everything = len(p.model.rows)
    w = p.period
    _pick(w.year, 2025)
    assert [n["issueDate"] for n in p.model.rows] == ["2025-03-05"]
    _pick(w.month, 4)
    assert p.model.rows == []
    _pick(w.year, U.ALL)
    assert len(p.model.rows) == everything == len(db.ncrs)
    p.apply_filter({"from": "2026-01-01", "to": "2026-12-15"})             # 협력사 품질의 '올해' 에서 옴
    assert _state(p) == (2026, 0, "2026-01-01", "2026-12-31")
    p.apply_filter({"from": "2026-01-15", "to": "2026-12-15"})
    assert _state(p) == (U.CUSTOM, 0, "2026-01-15", "2026-12-15")
    s.close()


def test_supplier_page(qapp, data_dir):
    from qis.domain import sup as SU
    from qis.ui.pages.sup import SupPage
    s, db = _db(data_dir)
    db.defects[0]["date"] = "2024-02-29"
    went = []
    p = SupPage(db, nav=lambda k, f=None: went.append(f))
    w = p.period
    cnt = lambda: sum(x["cnt"] for x in p.xs)  # noqa: E731
    want = lambda a, b: sum(x["cnt"] for x in SU.sup_stats(db, a, b))  # noqa: E731
    assert _state(p) == (2026, 0, "2026-01-01", "2026-12-15") and (p.f.frm, p.f.to) == ("2026-01-01", "2026-12-15")
    _pick(w.year, U.ALL)                                                   # 전체 기간 — 0 이 아니라 모두 셈
    assert (p.f.frm, p.f.to) == ("", "2026-12-15") and cnt() == want("0000", "9999") > 0
    _pick(w.year, 2024)
    assert (p.f.frm, p.f.to) == ("2024-01-01", "2024-12-31") and cnt() == want("2024-01-01", "2024-12-31")
    _pick(w.year, 2026)
    _pick(w.month, 10)
    assert (p.f.frm, p.f.to) == ("2026-10-01", "2026-10-31")
    _pick(w.month, 0)
    db._today = "2027-01-02"                                               # 켜 둔 채 해가 바뀜
    p.refresh()
    assert p.f.to == "2026-12-31" and w.year.findData(2027) > 0
    s.close()
