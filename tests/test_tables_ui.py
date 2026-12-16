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
