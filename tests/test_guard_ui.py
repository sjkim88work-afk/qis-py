"""입력 창의 Enter · 닫기 지킴이 (qis/ui/guard.py) — 2026-12-31 사용성 점검에서 나온 것.

- 글 칸의 Enter 가 창의 단추 (취소 · 저장 · 재발로 연결 …) 를 누르지 않음. 초점이 있는 단추는 누름.
- 불량 등록 · 새 RCA · 신속대응 등록: 쓰던 내용이 있으면 닫기 전에 물음. 없으면 묻지 않음.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QDialog, QLineEdit, QPushButton, QVBoxLayout

from qis.db import Store
from qis.domain.model import Db
from qis.paths import db_path
from qis.ui import guard
from qis.ui.fit import fit_dialog
from qis.ui.pages import defect_form as UF
from qis.ui.pages.qrqc_form import QrqcFormDialog
from qis.ui.pages.rca_new import NewCaseDialog
from qis.write import Writer
from test_write_golden import base_db

TODAY = "2026-12-15"


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    w = Writer(data, today=TODAY)
    asked = []
    answer = {"yes": False}
    monkeypatch.setattr(guard, "ASK", lambda parent: (asked.append(parent), answer["yes"])[1])
    yield {"db": db, "writer": w, "asked": asked, "answer": answer}
    w.close()
    store.close()


def _shown(d):
    d.show()
    QApplication.processEvents()
    return d


def _plain_edit(d) -> QLineEdit:
    """보통 글 칸 (날짜 · 고르기 칸 안의 글 칸은 뺌)."""
    return next(x for x in d.findChildren(QLineEdit)
                if x.isVisible() and not x.isReadOnly() and not isinstance(x.parent(), (QComboBox, QAbstractSpinBox)))


def test_enter_in_text_field_presses_no_button(qapp):
    d = QDialog()
    v = QVBoxLayout(d)
    e = QLineEdit()
    first, second = QPushButton("취소"), QPushButton("저장")
    hits = []
    first.clicked.connect(lambda: hits.append("취소"))
    second.clicked.connect(lambda: hits.append("저장"))
    for x in (e, first, second):
        v.addWidget(x)
    fit_dialog(d, 400, 300)
    _shown(d)
    e.setFocus()
    QTest.keyClick(e, Qt.Key_Return)
    QTest.keyClick(e, Qt.Key_Enter)
    assert hits == [] and d.isVisible()               # 전에는 첫 단추 '취소' 가 눌렸음
    second.setFocus()
    QTest.keyClick(second, Qt.Key_Return)
    assert hits == ["저장"]                            # 초점이 있는 단추는 Enter 로 눌림
    d.close()


def test_line_edit_return_pressed_still_fires(qapp):
    d = QDialog()
    v = QVBoxLayout(d)
    e = QLineEdit()
    v.addWidget(e)
    v.addWidget(QPushButton("닫기", clicked=d.reject))
    got = []
    e.returnPressed.connect(lambda: got.append(1))
    fit_dialog(d, 400, 300)
    _shown(d)
    e.setFocus()
    QTest.keyClick(e, Qt.Key_Return)
    assert got == [1] and d.isVisible()
    d.close()


def test_defect_form_enter_does_not_save_and_esc_asks(env):
    f = _shown(UF.DefectForm(env["db"], env["writer"], None))
    n0 = len(env["db"].c["defects"])
    f.reject()                                        # 쓴 것이 없으면 묻지 않고 닫음
    assert env["asked"] == [] and not f.isVisible()
    f = _shown(UF.DefectForm(env["db"], env["writer"], None))
    e = _plain_edit(f)
    e.setFocus()
    QTest.keyClicks(e, "abc")
    QTest.keyClick(e, Qt.Key_Return)
    assert f.isVisible() and len(env["db"].c["defects"]) == n0     # Enter 로 저장 · 닫기가 되지 않음
    QTest.keyClick(f, Qt.Key_Escape)
    assert len(env["asked"]) == 1 and f.isVisible()   # 물음 → 아니오 → 그대로
    env["answer"]["yes"] = True
    f.reject()
    assert len(env["asked"]) == 2 and not f.isVisible()


@pytest.mark.parametrize("make", [lambda e: NewCaseDialog(e["db"], e["writer"]), lambda e: QrqcFormDialog(e["db"], e["writer"])])
def test_new_rca_and_qrqc_enter_and_close(env, make):
    d = _shown(make(env))
    d.reject()
    assert env["asked"] == [] and not d.isVisible()   # 쓴 것이 없으면 묻지 않음
    d = _shown(make(env))
    e = _plain_edit(d)
    e.setFocus()
    QTest.keyClicks(e, "abc")
    QTest.keyClick(e, Qt.Key_Return)
    assert d.isVisible() and env["asked"] == []       # 전에는 Enter 가 '취소' 를 눌러 쓴 글이 사라졌음
    d.reject()
    assert len(env["asked"]) == 1 and d.isVisible()
    env["answer"]["yes"] = True
    d.reject()
    assert not d.isVisible()


def _wheel(w) -> None:
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    c = QPointF(w.rect().center())
    QApplication.sendEvent(w, QWheelEvent(c, QPointF(w.mapToGlobal(w.rect().center())), QPoint(0, 0), QPoint(0, -120),
                                          Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def test_no_plain_combo_left_in_screens():
    """목록의 거르기 칸도 바퀴로 바뀌지 않게 — 화면 코드에서는 보통 QComboBox 를 만들지 않고 widgets.Combo 를 씀."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "qis" / "ui"
    bad = [f"{p.relative_to(root)}:{i}" for p in root.rglob("*.py") if p.name != "widgets.py"
           for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"(?<![\w.])QComboBox\(", line)]
    assert bad == [], f"QComboBox( 대신 Combo( 를 쓰세요: {bad}"


def test_list_filters_ignore_wheel(env):
    from qis.ui.pages.defects import DefectsPage
    from qis.ui.pages.followup import FollowupPage
    for p, names in ((DefectsPage(env["db"], env["writer"]), ("sup", "typ", "sev", "status")),
                     (FollowupPage(env["db"], env["writer"], "", nav=lambda *a, **k: None), ("show_", "sup", "owner"))):
        p.show()
        QApplication.processEvents()
        for n in names:
            cb = getattr(p, n)
            before = cb.currentIndex()
            _wheel(cb)
            assert cb.currentIndex() == before, n
        for cb in (p.period.year, p.period.month) if hasattr(p, "period") else ():
            before = cb.currentIndex()
            _wheel(cb)
            assert cb.currentIndex() == before
        p.close()


def test_josa_ro():
    """'(으)로' 를 받침에 맞게 — RCA 창의 다음 단계 단추."""
    from qis.i18n import josa_ro
    assert [josa_ro(x + "(으)로 →") for x in ("처분", "대책", "종결", "표준화", "격리")] == ["처분으로 →", "대책으로 →", "종결로 →", "표준화로 →", "격리로 →"]
    assert josa_ro("종결 처리") == "종결 처리"
