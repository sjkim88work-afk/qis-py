"""고칠 수 있는 작은 표 (RowTable, 마감 2) — 한 번 누르면 바로 씀 · 날짜 칸은 달력 날짜 칸 · 숫자 칸은 숫자만 · 줄 수만큼 높이."""
from __future__ import annotations

from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QStyleOptionViewItem

from qis.ui.dates import DateField
from qis.ui.tables import RowTable


def _t(rows):
    return RowTable(rows, [("loc", "위치", "text"), ("qty", "수량", "num"), ("due", "완료일", "date"),
                           ("st", "처리", "choice", [("", "-"), ("선별", "선별")])], new_row=lambda: {"loc": "", "qty": "", "due": "", "st": ""})


def test_editors_by_kind(qapp):
    rows = [{"loc": "창고", "qty": "3", "due": "2026-12-01", "st": ""}]
    rt = _t(rows)
    t = rt.table
    assert t.editTriggers() == QAbstractItemView.AllEditTriggers
    d = t.itemDelegate()
    opt = QStyleOptionViewItem()
    ed = d.createEditor(t.viewport(), opt, t.model().index(0, 2))
    assert isinstance(ed, DateField)
    d.setEditorData(ed, t.model().index(0, 2))
    assert ed.iso() == "2026-12-01"
    ed.calendarWidget().clear_btn.click()
    d.setModelData(ed, t.model(), t.model().index(0, 2))
    assert rows[0]["due"] == ""
    ed.set_iso("2026-12-05")
    d.setModelData(ed, t.model(), t.model().index(0, 2))
    assert rows[0]["due"] == "2026-12-05"
    num = d.createEditor(t.viewport(), opt, t.model().index(0, 1))
    assert isinstance(num, QLineEdit) and num.validator() is not None
    num.setText("12a")
    assert num.hasAcceptableInput() is False or num.text() != "12a"
    txt = d.createEditor(t.viewport(), opt, t.model().index(0, 0))
    assert isinstance(txt, QLineEdit) and txt.validator() is None


def test_height_follows_rows(qapp):
    rows = [{"loc": str(i), "qty": "", "due": "", "st": ""} for i in range(2)]
    rt = _t(rows)
    h2 = rt.table.height()
    for _ in range(6):
        rt.add_row()
    assert rt.table.height() > h2 and rt.table.height() <= rt.max_h
    for _ in range(60):
        rt.add_row()
    assert rt.table.height() == rt.max_h                             # 아주 많으면 이 높이에서 안쪽 스크롤


def _open_close(rt, i, j, change=None):
    """칸에 들어갔다 나옴 (change 가 있으면 그 사이 입력 상자에 넣음) — 표가 하는 것과 같은 순서."""
    t = rt.table
    d = t.itemDelegate()
    ix = t.model().index(i, j)
    ed = d.createEditor(t.viewport(), QStyleOptionViewItem(), ix)
    d.setEditorData(ed, ix)
    if change is not None:
        change(ed)
    d.setModelData(ed, t.model(), ix)
    return ed


def test_entering_cell_without_change_keeps_value(qapp):
    """검토 (마감 2): 날짜 칸에 들어갔다 나오기만 해도 YYYY-MM-DD 가 아니거나 2000 년 이전인 값이 지워져 저장되던 것.
    v6 처럼 바꾸지 않으면 그대로 — 그런 값은 달력이 아니라 글 칸으로 열어 잃지 않음."""
    rows = [{"loc": "창고", "qty": "1,200", "due": "2026.12.05", "st": ""}, {"loc": "", "qty": "3", "due": "1999-12-31", "st": "선별"},
            {"loc": "x", "qty": "", "due": "2026-12-01", "st": ""}, {"loc": "", "qty": "", "due": "2000-01-01", "st": ""}]
    calls = []
    rt = RowTable(rows, [("loc", "위치", "text"), ("qty", "수량", "num"), ("due", "완료일", "date"),
                         ("st", "처리", "choice", [("", "-"), ("선별", "선별")])],
                  new_row=dict, on_change=lambda: calls.append(1))
    calls.clear()
    before = [dict(r) for r in rows]
    for i in range(4):
        for j in range(3):
            ed = _open_close(rt, i, j)
            if j == 2:
                assert isinstance(ed, DateField) == (i == 2)                       # 달력으로 나타낼 수 없는 값은 글 칸
    assert rows == before and calls == []                                          # 아무것도 쓰지 않음
    _open_close(rt, 0, 2, lambda e: e.setText("2026-12-06"))                       # 글 칸에서 고치면 다른 날짜 칸처럼 씀
    _open_close(rt, 1, 2, lambda e: e.setText("1999/12/31"))                       # 날짜가 아닌 글로 고치면 빈 값 (HTML 날짜 칸과 같음)
    _open_close(rt, 2, 2, lambda e: e.set_iso("2026-12-09"))
    _open_close(rt, 2, 1, lambda e: e.setText("7"))
    assert [r["due"] for r in rows] == ["2026-12-06", "", "2026-12-09", "2000-01-01"] and rows[2]["qty"] == "7"
    assert rows[0]["qty"] == "1,200" and len(calls) == 4
