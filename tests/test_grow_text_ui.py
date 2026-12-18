"""긴 글 칸 (grow_text) — 글이 칸보다 길면 칸이 자라서 글이 다 보임 (진행 기록 '내용' 칸이 작아 긴 글이 안 보이던 문제).

전에는 '줄 수 x 글꼴 줄 간격 + 고정 여백' 으로 재서 스타일시트 여백 · 실제 줄 높이 · 붙여 넣은 직후의 줄바꿈이 빠졌음.
"""
from __future__ import annotations

from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

from test_attach_ui import _defect, env  # noqa: F401 (env = 시험 DB · writer)

from qis.ui.widgets import grow_text

LONG = ("10월 성형품 사용관련하여 내방\n1. 라인에투입직전 알코올 세척 진행\n"
        "-> 라인 투입하였을때 탄흔 지속적으로 발생하여 추가적인 선별방안 필요\n2.투과율 30%이상인 제품 sorting\n"
        "2박스(140ea) 선별 하여 라인 투입 진행 투입결과 5개\n" + "추가 확인 내용입니다 " * 25)


def _settle(app, n: int = 6) -> None:
    for _ in range(n):
        app.processEvents()


def _content_h(e: QPlainTextEdit) -> float:
    doc, h = e.document(), 0.0
    b = doc.begin()
    while b.isValid():
        h += doc.documentLayout().blockBoundingRect(b).height()
        b = b.next()
    return h + 2 * doc.documentMargin()


def _box(qapp, width: int, max_h: int = 600):
    w = QWidget()
    v = QVBoxLayout(w)
    e = QPlainTextEdit()
    e.setStyleSheet("QPlainTextEdit { padding: 5px 7px; }")      # 새 스타일 테마의 여백 (칸 높이에 넣어야 함)
    v.addWidget(e)
    v.addStretch(1)
    grow_text(e, 70, max_h)
    w.resize(width, 900)
    w.show()
    _settle(qapp)
    return w, e


def test_long_text_fully_visible(qapp):
    w, e = _box(qapp, 520)
    e.setPlainText(LONG)
    _settle(qapp)
    assert e.verticalScrollBar().maximum() == 0
    assert e.viewport().height() >= _content_h(e)
    w.close()


def test_regrows_when_narrower_and_shrinks_when_short(qapp):
    w, e = _box(qapp, 700)
    e.setPlainText(LONG)
    _settle(qapp)
    wide = e.height()
    w.resize(420, 900)                  # 좁히면 줄바꿈이 늘어남 → 칸도 커짐
    _settle(qapp)
    assert e.height() > wide and e.verticalScrollBar().maximum() == 0
    e.setPlainText("짧음")
    _settle(qapp)
    assert e.height() == 70
    w.close()


def test_capped_then_scrolls(qapp):
    w, e = _box(qapp, 420, max_h=150)
    e.setPlainText(LONG)
    _settle(qapp)
    assert e.height() == 150 and e.verticalScrollBar().maximum() > 0
    w.close()


def test_logbook_text_grows(env, qapp):
    from qis.ui.pages import logbook as UL
    did = _defect(env["db"])["id"]
    dlg = UL.LogDialog(env["db"], env["writer"], did)
    dlg._act("add")
    dlg.show()
    _settle(qapp)
    before = dlg.e_text.height()
    dlg.e_text.setPlainText(LONG)
    _settle(qapp)
    assert dlg.e_text.height() > before
    assert dlg.e_text.verticalScrollBar().maximum() == 0 or dlg.e_text.height() == 360
    dlg.close()
