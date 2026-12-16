"""창 크기 2단계 (마감 2) — 자동 열 격자 (AutoGrid) · 최대 너비 · 표 열 너비 (qis/ui/grid.py · fit.py · colfit.py).

- AutoGrid: v6 `.fg` (칸 190 이상 자동) · `.fg4` (4열, 화면 820 이하 2열) · `.cz .grid` (4열, 900 이하 2열) · `.kgs` · `.g2` 의 열 수.
  불량 창의 열 수는 1920 · 1024 · 800 화면에서 4 · 4 · 2 (v6 과 같은 숫자). 칸 순서 · 숨긴 칸 · 한 줄 전체 · 위치 순서 (at).
- 최대 너비: 창을 최대화해도 내용은 가운데 1040 (RCA 1320), 주 창 본문 1440.
- 표 열: 남는 너비는 글이 긴 열이 가짐 — 마지막 열이 늘어나지 않음.
실제 qis.db (test_winsize_ui 와 같은 준비).
"""
from __future__ import annotations

import test_winsize_ui as W
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from qis.ui.grid import FULL, AutoGrid
from qis.ui.main_window import MainWindow

data, env = W.data, W.env          # 시험 준비를 같이 씀 (실제 qis.db)


def _grid(width: int, **kw) -> tuple[QDialog, AutoGrid, list[QLineEdit]]:
    d = QDialog()
    v = QVBoxLayout(d)
    v.setContentsMargins(0, 0, 0, 0)
    box = QWidget()
    v.addWidget(box)
    g = AutoGrid(box, **kw)
    eds = []
    for i in range(6):
        e = QLineEdit(f"칸 {i}")
        eds.append(e)
        g.add(QLabel(f"이름 {i}"), e, span=FULL if i == 4 else 1)
    d.resize(width, 400)
    d.show()
    QApplication.processEvents()
    return d, g, eds


def test_auto_columns_follow_width(qapp):
    for width, cols in ((1000, 5), (790, 4), (590, 3), (390, 2), (300, 1)):   # (너비 + 10) ÷ 200 — v6 minmax(190px,1fr)
        d, g, eds = _grid(width)
        assert g.columns() == cols, (width, g.columns())
        xs = sorted({e.x() for e in eds[:4]})
        assert len(xs) == min(cols, 4)
        ws = {e.width() for e in eds[:4]}
        assert max(ws) - min(ws) <= 1                                       # 모든 열 같은 너비
        assert eds[4].width() == g.geometry().width()                       # 한 줄 전체
        assert eds[4].y() > eds[3].y()
        d.close()


def test_fixed_columns_narrow_by_window(qapp):
    d, g, _ = _grid(1000, cols=4, narrow=(820, 2))
    assert g.columns() == 4
    d.resize(780, 400)                                                   # 창 780 + 바깥 32 = 812 ≤ 820 → 2열 (v6 .fg4)
    QApplication.processEvents()
    assert g.columns() == 2
    d.resize(800, 400)
    QApplication.processEvents()
    assert g.columns() == 4
    d.close()


def test_hidden_cell_frees_place_and_order_kept(qapp):
    d, _g, eds = _grid(1000)
    x1 = eds[1].x()
    eds[0].hide()
    d.findChildren(QLabel)[0].hide()
    QApplication.processEvents()
    assert eds[1].x() < x1                                               # 숨긴 칸 자리를 비우고 다음 칸이 당겨짐
    eds[0].show()
    d.findChildren(QLabel)[0].show()
    QApplication.processEvents()
    assert eds[1].x() == x1 and [e for e in d.findChildren(QLineEdit)] == eds   # 위젯은 그대로 (새로 만들지 않음)
    d.close()


def test_grid_position_order_and_bottom_align(qapp):
    d = QDialog()
    v = QVBoxLayout(d)
    g = AutoGrid(full_at=3)
    v.addLayout(g)
    a, b, c = QLineEdit("a"), QLineEdit("b"), QLineEdit("c")
    t = QPlainTextEdit()
    t.setFixedHeight(120)
    g.addWidget(c, 1, 0)
    g.addWidget(a, 0, 0)
    g.addWidget(t, 0, 2)
    g.add(QLabel("긴 이름표\n두 줄"), b, at=(0, 1))
    g.addWidget(QLabel("한 줄 전체"), 2, 0, 1, 3)
    d.resize(1000, 500)
    d.show()
    QApplication.processEvents()
    assert a.x() < b.x() < t.x()                                         # (행, 열) 순서 — 넣은 순서와 달라도
    assert a.y() + a.height() == b.y() + b.height() == t.y() + t.height()   # 아래 맞춤 (v6 justify-content:flex-end)
    assert (c.y(), c.x()) > (t.y(), t.x())                              # 다음 행 (1, 0) 은 그 뒤 — 자리가 있으면 같은 줄 (v6 자동 배치)
    full = next(w for w in d.findChildren(QLabel) if w.text() == "한 줄 전체")
    assert full.width() == g.geometry().width()
    d.close()


def test_defect_form_columns_like_v6(env, monkeypatch):
    from qis.ui.pages import defect_form
    got = {}
    for sw, sh in ((1920, 1080), (1024, 700), (800, 900)):
        monkeypatch.setenv("QIS_SCREEN", f"{sw}x{sh}")
        f = defect_form.DefectForm(env["db"], env["writer"], env["db"].c["defects"][0]["id"])
        f.show()
        QApplication.processEvents()
        grids = [w.layout() for w in f.findChildren(QWidget) if isinstance(w.layout(), AutoGrid)]
        got[sw] = grids[0].columns()
        assert f.width() <= sw - 32
        sc = next(s for s in f.findChildren(QWidget) if s.metaObject().className() == "QScrollArea")
        assert not sc.horizontalScrollBar().isVisible(), sw                # 가로로 넘치지 않음
        f.close()
    assert got == {1920: 4, 1024: 4, 800: 2}


def test_dialog_content_capped_when_maximized(env, monkeypatch):
    from qis.ui.pages import defect_form, ncr_form
    monkeypatch.setenv("QIS_SCREEN", "1920x1080")
    for make in (lambda: defect_form.DefectForm(env["db"], env["writer"], env["db"].c["defects"][0]["id"]),
                 lambda: ncr_form.NcrDialog(env["db"], env["writer"], env["db"].c["ncrs"][0]["id"])):
        d = make()
        d.resize(1800, 900)
        d.show()
        QApplication.processEvents()
        m = d.layout().contentsMargins()
        assert d.width() - m.left() - m.right() <= 1040                  # v6 .modal min(1040px,100%)
        assert abs(m.left() - m.right()) <= 1                            # 가운데
        d.resize(900, 800)
        QApplication.processEvents()
        m = d.layout().contentsMargins()
        assert m.left() < 40                                             # 좁으면 여백을 되돌림
        d.close()


def test_main_body_capped_and_last_column_not_stretched(env):
    w = MainWindow(env["store"], env["writer"])
    w.resize(2400, 1000)
    w.show()
    w.go("defect")
    QApplication.processEvents()
    assert w.stack.width() == 1440                                       # v6 main{max-width:1440px}
    p = w.stack.currentWidget()
    from qis.ui.pages.defects import C_ACT, C_STAGE
    t = p.table
    hh = t.horizontalHeader()
    assert not hh.stretchLastSection()
    assert hh.sectionSize(C_STAGE) <= 200                                # '상태' 열이 남는 너비를 갖지 않음
    total = sum(hh.sectionSize(c) for c in range(hh.count()) if not hh.isSectionHidden(c))
    assert total >= t.viewport().width() - 1 and hh.sectionSize(C_ACT) >= 260 - 1   # 남는 너비는 '진행 · 다음 할 일'
    w.close()


def test_dashboard_cards_columns(env):
    w = MainWindow(env["store"], env["writer"])
    w.go("dash")
    for width, cols in ((1920, 4), (1100, 3), (800, 2)):
        w.resize(width, 900)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        p = w.stack.currentWidget()
        inner = p.grid.geometry().width()
        assert p.grid.columns() == min(4, max(1, (inner + 12) // 312)), (width, inner)
        assert p.charts.columns() == (1 if width <= 1000 else 2)
        if width == 1920:
            assert p.grid.columns() == cols
    w.close()
