"""창 크기 시험 (창 크기 1단계) — 좁은 화면 · 노트북 화면에서 화면 · 창이 넘치지 않는지 (qis/ui/flow.py · fit.py · main_window.py).

- 거르기 · 도구 줄 (FlowRow): 좁으면 다음 줄로. 칸 순서 · 위젯은 그대로. 가장 작은 너비 = 가장 넓은 칸 하나.
- 화면: 모든 화면의 가장 작은 너비 ≤ 1024 − 메뉴 200. 주 창 ≤ 1024.
- 주 창: 처음 크기 = min(1440×880, 화면의 95%). 1400 보다 좁으면 메뉴를 위쪽 가로 탭으로 (단추를 옮기기만 — 화면 · 입력은 그대로).
- 창 (대화상자): 1280×720 (1920 · 150%) · 1366×768 · 1024×700 화면에서 화면 안에 들어가고, 저장 단추가 창 안에 보임. 최대화 단추. 760 아래는 최대화.
  닫을 때 크기를 기억하고 다음에 그 크기로 (지금 화면보다 크면 줄임).
화면 크기는 QIS_SCREEN 으로 바꿔 끼움 (offscreen 화면은 800×800 — tests/conftest.py).
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QLineEdit, QPushButton, QAbstractScrollArea, QScrollArea, QWidget

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui import fit
from qis.ui.flow import FlowRow
from qis.ui.main_window import MENU, SIDE_MIN, MainWindow
from qis.ui.widgets import toolbar
from qis.write import Writer
from test_dash_ui import TODAY, _load

SCREENS = [(1280, 720), (1366, 768), (1024, 700)]
# 1024 화면에서 아직 넘치는 창 (2단계 C — 칸 배치를 너비에 따라 바꿀 때 고침). 고쳐지면 이 시험이 알려 줌 → 여기서 지움
WIDE_1024: dict[str, str] = {}                                     # 1024 화면에 안 들어가는 창 (마감 2 에서 이슈 창도 들어감 — 지금은 없음)
SAVE = {"저장", "등록", "발행", "저장하고 항목 · 기록으로", "저장하고 기록 · 분류로", "PDF 로 저장"}


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    return _load(tmp_path_factory.mktemp("ws"), "기본")


@pytest.fixture
def env(qapp, data):
    store = Store(db_path(data))
    w = Writer(data, rules_mode="off", today=TODAY, backup=False)
    yield {"db": Db.from_store(store, lock=True), "store": store, "writer": w}
    w.close()
    store.close()


def _bar(n_combo=6):
    tb, row = toolbar()
    ws = [QComboBox() for _ in range(n_combo)]
    for i, c in enumerate(ws):
        c.addItem(f"거르기 칸 {i} 전체 보기")
        row.addWidget(c)
    q = QLineEdit(placeholderText="검색")
    q.setMinimumWidth(220)
    q.setMaximumWidth(420)
    row.addWidget(q)
    row.addStretch(1)
    b = QPushButton("CSV 내려받기")
    row.addWidget(b)
    return tb, row, ws, q, b


def _at(tb, row, width):
    """도구 줄을 너비 width 로 배치 (창으로 띄우지 않음 — offscreen 화면 800 보다 넓게도)."""
    tb.resize(width, row.heightForWidth(width))
    row.setGeometry(QRect(0, 0, width, row.heightForWidth(width)))


# ---- A · B: 줄바꿈 줄 ----
def test_toolbar_wraps_and_keeps_order(qapp):
    tb, row, ws, q, b = _bar()
    assert isinstance(row, FlowRow) and tb.layout() is row
    order = [row.itemAt(i).widget() for i in range(row.count())]
    one = row.sizeHint().width()
    assert tb.minimumSizeHint().width() < 300 < one                 # 가장 작은 너비 = 가장 넓은 칸 하나 (합이 아님)
    _at(tb, row, 3000)
    assert row.lines() == 1
    h1 = tb.height()
    assert b.geometry().right() == 3000 - 12 - 1                     # addStretch 뒤 칸은 오른쪽 끝 (v6 margin-left:auto)
    assert q.width() == 420                                           # 검색칸은 남는 너비를 갖되 최대 너비까지
    _at(tb, row, 800)
    assert row.lines() >= 2 and tb.height() > h1                      # 800 에서 두 줄 이상 (v6 flex-wrap)
    assert all(tb.rect().contains(w.geometry()) for w in ws + [q, b])  # 가로로 넘치지 않음
    # 읽는 순서 (줄 → 왼쪽부터) 가 넣은 순서와 같음. 위젯은 그대로 (새로 만들지 않음)
    shown = [w for w in order if w is not None]
    pos = sorted(shown, key=lambda w: (w.geometry().center().y() // 10, w.geometry().x()))
    assert [row.itemAt(i).widget() for i in range(row.count())] == order and pos == shown
    _at(tb, row, 250)                                                 # 칸 하나보다 좁음 → 칸을 최소 너비까지 줄임
    assert row.lines() == len(shown) and all(w.geometry().right() < 250 for w in shown)
    h = row.heightForWidth(250)
    b.hide()                                                          # 숨긴 칸은 자리를 차지하지 않음
    row.invalidate()
    assert row.heightForWidth(250) < h and row.lines(250) == len(shown) - 1


def test_flow_shares_room_and_shrinks(qapp):
    """남는 너비: 최대 너비에 닿은 칸 몫은 다른 늘어나는 칸으로. 한 칸이 줄보다 넓으면 최소 너비까지 줄임. 줄 사이 간격."""
    tb, row = toolbar()
    q, q2 = QLineEdit(), QLineEdit()
    q.setMaximumWidth(300)
    row.addWidget(q)
    row.addWidget(q2)
    _at(tb, row, 2000)
    assert q.width() == 300 and q2.x() == q.geometry().right() + 1 + row.spacing() and q2.geometry().right() == 2000 - 12 - 1
    tb2, row2 = toolbar()
    c = QLineEdit()
    c.setMinimumWidth(40)
    row2.addWidget(c)
    assert c.sizeHint().width() > 100
    _at(tb2, row2, 100)
    assert c.geometry().right() < 100 - 12
    tb3, row3 = toolbar()
    bs = [QPushButton(f"단추 {i}") for i in range(3)]
    for b in bs:
        row3.addWidget(b)
    _at(tb3, row3, bs[0].sizeHint().width() + 30)
    assert row3.lines() == 3 and bs[1].y() - bs[0].y() == bs[0].height() + row3.spacing()
    tb4, row4 = toolbar()                                             # 줄바꿈 글 칸: 받은 너비에 맞는 높이
    lab = QLabel("긴 안내 글 " * 40, wordWrap=True)
    row4.addWidget(lab, 1)
    _at(tb4, row4, 300)
    assert lab.height() == lab.heightForWidth(lab.width()) and lab.height() > 3 * lab.fontMetrics().height()


def test_flow_height_follows_width(qapp):
    tb, row, *_ = _bar(10)
    hs = [row.heightForWidth(w) for w in (3000, 1366, 1024, 800, 500)]
    assert hs == sorted(hs) and hs[0] < hs[-1]
    row.addSpacing(30)
    assert row.count() == 10 + 4 and row.takeAt(row.count() - 1) is not None and row.count() == 13
    assert row.takeAt(99) is None and row.itemAt(99) is None


# ---- B · G: 화면 · 주 창 ----
def test_pages_fit_1024(env):
    w = MainWindow(env["store"], env["writer"])
    w.resize(1024, 700)
    w.show()
    QApplication.processEvents()
    wide = {k: w.page(k).minimumSizeHint().width() for k in w.index}
    assert max(wide.values()) <= 1024 - 200, wide                     # 메뉴가 왼쪽에 있어도 1024 에 들어감
    assert w.minimumSizeHint().width() <= 1024
    assert w.width() == 1024                                          # 1600 으로 늘어나지 않음
    w.go("defect")                                                    # 위 줄의 안내 글은 좁으면 다음 줄로 (단추 옆에서 눌려 세로로 늘어지지 않음)
    p = w.stack.currentWidget()
    m = p.status_msg
    m.setText("안내 " * 80)
    for width in (1024, 800):                                         # 800 → 가장 작은 너비
        w.resize(width, 700)
        QApplication.processEvents()
        QApplication.processEvents()
        # 글꼴에 따라 단추 옆에 들어가기도 하고 다음 줄로 가기도 함 (CI 글꼴은 좁음). 어느 쪽이든 제 너비 (sizeHint) 보다 좁게 눌리지 않음
        room = p.width() - 2 * 20
        assert m.width() >= min(m.sizeHint().width(), room) and m.height() >= m.heightForWidth(m.width()), (width, m.width(), m.sizeHint())
        if m.y() > p.add_btn.y() + p.add_btn.height():                # 다음 줄이면 줄 너비 전체
            assert m.width() >= room - 10
    w.resize(1920, 1000)                                              # 넓은 창: 검색칸이 남는 너비를 가짐 (예전 고정 260 · 220 이 아님)
    for k in ("case",):
        w.go(k)
        QApplication.processEvents()
        assert w.stack.width() == 1440, w.stack.width()               # 본문은 v6 main{max-width:1440px} (마감 2)
        q = w.stack.currentWidget().q
        row = q.parentWidget().layout()
        line = [row.itemAt(i) for i in range(row.count())
                if abs(row.itemAt(i).geometry().center().y() - q.geometry().center().y()) <= 12]
        used = sum(it.geometry().width() for it in line) + row.spacing() * (len(line) - 1)
        # 검색칸이 남는 너비를 가짐: 260 보다 넓거나, 1440 본문에서 그 줄이 꽉 찼음 (남는 너비가 없음)
        assert q.minimumWidth() == 220 and (q.width() > 260 or used >= row.contentsRect().width() - 1), (k, q.width(), used)
    w.close()


@pytest.mark.parametrize("sw, sh", SCREENS)
def test_pages_no_horizontal_overflow(env, monkeypatch, sw, sh):
    """노트북 화면 크기의 주 창에서 화면마다 도구 줄 · 단추가 창 밖으로 나가지 않음."""
    monkeypatch.setenv("QIS_SCREEN", f"{sw}x{sh}")
    w = MainWindow(env["store"], env["writer"])
    full = fit.fit_main(w)
    if full:
        w.resize(sw, sh)                                                # 최대화 (사용 영역 가득)
    w.show()
    QApplication.processEvents()
    assert w.width() <= sw and w.height() <= sh                        # 줄바꿈한 도구 줄이 창 높이를 늘리지 않음
    for k in [k for _, items in MENU for k, _ in items]:
        w.go(k)
        QApplication.processEvents()
        page = w.stack.currentWidget()
        assert page.width() <= w.width()
        for b in page.findChildren(QPushButton) + page.findChildren(QLineEdit):
            if not b.isVisible() or _in_scroll(b, page):
                continue
            r = QRect(b.mapTo(page, QPoint(0, 0)), b.size())
            assert r.right() <= page.width(), (k, b.text() if hasattr(b, "text") else "", r, page.width())
    w.close()


def test_main_window_first_size(qapp, env, monkeypatch):
    monkeypatch.setenv("QIS_SCREEN", "1920x1040")
    w = MainWindow(env["store"])
    assert fit.fit_main(w) is False and (w.width(), w.height()) == (1440, 880)
    for sw, sh in ((1280, 680), (1366, 728)):
        monkeypatch.setenv("QIS_SCREEN", f"{sw}x{sh}")
        assert fit.fit_main(w) is True                                   # 화면이 작으면 최대화로 엶
        assert (w.width(), w.height()) == (int(sw * 0.95), int(sh * 0.95))
    w.close()


def test_menu_moves_to_top_under_1400(env):
    """1400 보다 좁으면 메뉴를 위쪽 가로 탭으로 (v6.1). 단추 · 숫자 · 누른 상태 · 화면은 그대로 (새로 만들지 않음)."""
    w = MainWindow(env["store"], env["writer"])
    w.resize(1600, 880)
    w.show()
    QApplication.processEvents()
    keys = [k for _, items in MENU for k, _ in items]
    side_at = {k: w.nav_v.indexOf(w.buttons[k]) for k in keys}
    btns, pages = dict(w.buttons), [w.page(k) for k in keys]
    assert not w.nav_top and w.side.isVisible() and not w.top_nav.isVisible() and all(v >= 0 for v in side_at.values())
    w.go("ncr")
    w.stack.currentWidget().q.setText("쓰던 검색")
    w.resize(SIDE_MIN - 1, 800)
    QApplication.processEvents()
    assert w.nav_top and not w.side.isVisible() and w.top_nav.isVisible()
    row = [w.top_row.itemAt(i).widget() for i in range(w.top_row.count())]
    assert [x for x in row if isinstance(x, QPushButton)] == [w.buttons[k] for k in keys]          # 같은 순서
    assert sum(1 for x in row if x.objectName() == "navSep") == len(MENU) - 1                       # 묶음 사이 세로선
    assert w.buttons["ncr"].isChecked() and w.buttons["ncr"].property("top") is True
    assert w.stack.width() >= SIDE_MIN - 1 - 2                                                       # 본문이 메뉴 자리만큼 넓어짐
    for k, b in w.buttons.items():                                     # 옆 숫자가 글자를 덮지 않게 단추를 넓힘
        n = w.badges[k]
        assert n.parentWidget() is b
        if not n.isHidden():
            assert b.width() >= b.sizeHint().width() + n.width()
    w.badges["ncr"].setText("1234")
    w.badges["ncr"].show()
    w.refresh_badges()
    assert w.buttons["ncr"].minimumWidth() == w.buttons["ncr"].sizeHint().width() + w.badges["ncr"].sizeHint().width() + 10 \
        or w.badges["ncr"].isHidden()
    w.buttons["defect"].click()                                       # 위쪽 탭으로도 옮겨 감
    assert w.current == "defect"
    w.resize(1500, 880)
    QApplication.processEvents()
    assert not w.nav_top and w.side.isVisible() and w.top_row.count() == 0
    assert {k: w.nav_v.indexOf(w.buttons[k]) for k in keys} == side_at                              # 원래 자리 (묶음 머리글 사이)
    assert w.buttons == btns and [w.page(k) for k in keys] == pages
    assert w.page("ncr").q.text() == "쓰던 검색" and w.buttons["defect"].isChecked()
    assert all(b.minimumWidth() == 0 for b in w.buttons.values())    # 왼쪽 메뉴에서는 메뉴 너비 그대로
    w.resize(1000, 700)                                               # 아주 좁으면 가로 탭도 줄바꿈 (넘치지 않음)
    QApplication.processEvents()                                      # 메뉴를 옮긴 뒤 줄 높이는 다음 배치에서 (Qt heightForWidth)
    QApplication.processEvents()
    assert w.nav_top and w.top_row.lines(500) >= 2
    assert all(w.top_nav.rect().contains(b.geometry()) for b in w.buttons.values())
    w.close()


# ---- D: 창 (대화상자) ----
def _dialogs(env):
    from qis.ui.pages import cost, defect_form, ica, inv, issue_form, logbook, ncr_form, qrqc_form, rca_case, rca_new
    from qis.ui.pages.report import WeekMemo
    db, w = env["db"], env["writer"]
    did, nid = db.c["defects"][0]["id"], db.c["ncrs"][0]["id"]
    cid, iid, qid = db.c["cases"][0]["id"], db.c["issues"][0]["id"], db.c["qrqcs"][0]["id"]
    return {
        "defect_form": lambda: defect_form.DefectForm(db, w, did),
        "defect_new": lambda: defect_form.DefectForm(db, w, None),
        "ncr_form": lambda: ncr_form.NcrDialog(db, w, nid),
        "ncr_new": lambda: ncr_form.NcrDialog(db, w, None),
        "rca_case": lambda: rca_case.CaseDialog(db, w, cid),
        "issue_form": lambda: issue_form.IssueDialog(db, w, iid),
        "issue_new": lambda: issue_form.IssueFormDialog(db, w),
        "qrqc_form": lambda: qrqc_form.QrqcDialog(db, w, qid),
        "qrqc_new": lambda: qrqc_form.QrqcFormDialog(db, w),
        "cost": lambda: cost.CostDialog(db, w, did),
        "logbook": lambda: logbook.LogDialog(db, w, did),
        "inv": lambda: inv.InvDialog(db, w, did),
        "ica": lambda: ica.IcaDialog(db, w, did),
        "week_memo": lambda: WeekMemo(),
        "rca_new": lambda: rca_new.NewCaseDialog(db, w),
    }


def _scroll_of(wd: QWidget, top: QWidget):
    """wd 를 품은 가장 가까운 QScrollArea (top 안) — 없으면 None."""
    p = wd.parentWidget()
    while p is not None and p is not top:
        if isinstance(p, QScrollArea) and p.widget() is not None and p.widget().isAncestorOf(wd):
            return p
        p = p.parentWidget()
    return None


def _in_scroll(wd: QWidget, top: QWidget) -> bool:
    p = wd.parentWidget()
    while p is not None and p is not top:
        if isinstance(p, QAbstractScrollArea) or isinstance(p.parentWidget(), QAbstractScrollArea):
            return True
        p = p.parentWidget()
    return False


@pytest.mark.parametrize("sw, sh", SCREENS)
def test_dialogs_fit_screen(env, monkeypatch, sw, sh):
    """모든 창이 화면 안 (v6 너비 ≤ 화면 − 32, 높이 ≤ 화면 − 48) 이고, 저장 단추가 창 안에 보임. 최대화 단추가 있음."""
    monkeypatch.setenv("QIS_SCREEN", f"{sw}x{sh}")
    for name, make in _dialogs(env).items():
        d = make()
        if sw == 1024 and name in WIDE_1024:
            assert d.minimumSizeHint().width() > sw - fit.PAD_W, f"{name} 이 이제 1024 에 들어감 — WIDE_1024 에서 지우세요"
            continue
        assert d.windowFlags() & Qt.WindowMaximizeButtonHint, name
        assert d.width() <= sw - fit.PAD_W and d.height() <= sh - fit.PAD_H, (name, d.size())
        d.show()
        QApplication.processEvents()
        assert d.width() <= sw - fit.PAD_W and d.height() <= sh - fit.PAD_H, (name, d.size(), d.minimumSizeHint())
        if name == "logbook":               # 쓰는 칸과 저장은 팝업에 — 팝업도 화면 안인지 봄
            own = d                          # noqa: F841 (팝업의 주인 창을 붙들어 둠)
            d.btn["add"].click()
            d = d.pop
            QApplication.processEvents()
            assert d.width() <= sw - fit.PAD_W and d.height() <= sh - fit.PAD_H, (name, d.size())
        saves = [b for b in d.findChildren(QPushButton) if b.text() in SAVE and b.isVisible()]
        assert saves, name
        for b in saves:
            sc = _scroll_of(b, d)
            if sc is not None:                  # 굴림 영역 안의 단추 (이슈 창의 진행 기록 쓰는 칸 등) — 굴려서 닿으면 됨
                inner = sc.widget()
                assert QRect(b.mapTo(inner, QPoint(0, 0)), b.size()).bottom() <= inner.height(), (name, b.text())
                assert d.rect().contains(QRect(sc.mapTo(d, QPoint(0, 0)), sc.size())), (name, "굴림 영역이 창 밖")
                continue
            r = QRect(b.mapTo(d, QPoint(0, 0)), b.size())
            assert d.rect().contains(r), (name, b.text(), r, d.size())
        # 창 아래 단추 줄: 스크롤 상자 밖의 단추는 모두 창 안
        for b in d.findChildren(QPushButton):
            if b.isVisible() and not _in_scroll(b, d):
                assert QRect(b.mapTo(d, QPoint(0, 0)), b.size()).right() <= d.width(), (name, b.text())
        d.hide()
        d.deleteLater()


def test_rca_case_is_wide_and_tall_like_v6(env, monkeypatch):
    from qis.ui.pages import rca_case
    cid = env["db"].c["cases"][0]["id"]
    monkeypatch.setenv("QIS_SCREEN", "1920x1040")
    d = rca_case.CaseDialog(env["db"], env["writer"], cid)
    assert (d.width(), d.height()) == (1320, 1040 - 48)               # v6: 너비 min(1320, 화면), 높이 = 화면 − 48
    monkeypatch.setenv("QIS_SCREEN", "1280x680")
    d2 = rca_case.CaseDialog(env["db"], env["writer"], cid)
    assert (d2.width(), d2.height()) == (1280 - 32, 680 - 48)


def test_narrow_screen_opens_maximized(env, monkeypatch):
    from qis.ui.pages import defect_form
    monkeypatch.setenv("QIS_SCREEN", "740x900")
    d = defect_form.DefectForm(env["db"], env["writer"], env["db"].c["defects"][0]["id"])
    assert d.windowState() & Qt.WindowMaximized                       # v6 .modal 760px 아래 전체 화면
    monkeypatch.setenv("QIS_SCREEN", "1366x728")
    d2 = defect_form.DefectForm(env["db"], env["writer"], env["db"].c["defects"][0]["id"])
    assert not d2.windowState() & Qt.WindowMaximized and d2.size().toTuple() == (1040, 728 - 48)   # 불량 창 v6 너비 1040 (마감 2)


def test_dialog_remembers_size(env, monkeypatch, ui_ini):
    """닫을 때 크기를 창 종류별로 기억 → 다음에 그 크기로. 화면이 작아졌으면 화면에 맞게 줄임. 기억은 시험마다 새 파일 (사용자 설정 아님)."""
    from qis.ui.pages import cost
    did = env["db"].c["defects"][0]["id"]
    monkeypatch.setenv("QIS_SCREEN", "1920x1040")
    d = cost.CostDialog(env["db"], env["writer"], did)
    assert d.size().toTuple() == (980, 800) and fit.remembered("cost") is None
    d.show()
    d.resize(1200, 900)
    QApplication.processEvents()
    d.reject()                                                        # 닫힘 (finished) → 기억
    assert fit.remembered("cost") == (1200, 900, False) and Path(ui_ini).exists()
    d2 = cost.CostDialog(env["db"], env["writer"], did)
    assert d2.size().toTuple() == (1200, 900)
    monkeypatch.setenv("QIS_SCREEN", "1280x680")
    d3 = cost.CostDialog(env["db"], env["writer"], did)
    assert d3.size().toTuple() == (1200, 680 - 48)                   # 높이 900 → 화면 − 48
    assert fit.remembered("logbook") is None                          # 다른 창은 따로
    fit._settings().setValue("size/cost", "망가진 값")
    assert fit.remembered("cost") is None
    fit._settings().setValue("size/cost", "0,0,0")
    assert fit.remembered("cost") is None
    d4 = cost.CostDialog(env["db"], env["writer"], did)
    assert d4.size().toTuple() == (980, 680 - 48)


def test_avail_uses_real_screen_without_switch(qapp, monkeypatch):
    monkeypatch.delenv("QIS_SCREEN")
    a = fit.avail(None)
    assert a == QApplication.primaryScreen().availableGeometry()
    w = QLabel("x")
    assert fit.avail(w) == w.screen().availableGeometry()
    p = QDialog()
    c = QDialog(p)
    assert fit.avail(c) == p.screen().availableGeometry()


def test_dialog_never_reopens_tiny_and_comes_to_front(env, monkeypatch, ui_ini):
    """2026-12-17 사용자 (Windows): 새 창이 아주 작게 · 주 창 뒤에 열림. 작은 크기는 기억하지 않고 (최소화 · 최대화로만 쓴 창 포함),
    창은 처음 보일 때 최소화를 풀고 앞으로 옴."""
    from qis.ui.pages import cost
    did = env["db"].c["defects"][0]["id"]
    monkeypatch.setenv("QIS_SCREEN", "1920x1040")
    fit._settings().setValue("size/cost", "200,150,0")                # 예전 판이 기억한 아주 작은 크기
    assert fit.remembered("cost") is None
    d = cost.CostDialog(env["db"], env["writer"], did)
    assert d.size().toTuple() == (980, 800)
    d.show()
    d.resize(300, 200)
    QApplication.processEvents()
    d.reject()
    assert fit.remembered("cost") is None                             # 작게 줄인 채 닫아도 기억하지 않음
    d2 = cost.CostDialog(env["db"], env["writer"], did)
    d2.setWindowState(Qt.WindowMinimized)
    d2.show()
    QApplication.processEvents()
    assert not d2.windowState() & Qt.WindowMinimized                 # 최소화로 열리지 않음
    d2.reject()


def test_badge_tip_and_short_help(env):
    """메뉴 옆 숫자에는 무엇을 세는지 풍선 도움말. 위쪽 가로 메뉴에서는 '도움말' 로 짧게."""
    from qis.ui.main_window import BADGE_TIP
    w = MainWindow(env["store"], env["writer"])
    w.resize(1600, 880)
    w.show()
    QApplication.processEvents()
    w.refresh_badges()
    for k, n in w.badges.items():
        if not n.isHidden() and k in BADGE_TIP:
            assert n.toolTip() == f"{BADGE_TIP[k]} — {n.text()}" == w.buttons[k].toolTip()
        elif n.isHidden():
            assert n.toolTip() == ""
    assert any(not n.isHidden() for n in w.badges.values())
    assert w.help_btn.text() == "용어 · 도움말"
    w.resize(1280, 720)
    QApplication.processEvents()
    assert w.nav_top and w.help_btn.text() == "도움말" and w.help_btn.toolTip() == "용어 · 도움말"
    w.resize(1600, 880)
    QApplication.processEvents()
    assert w.help_btn.text() == "용어 · 도움말"
    w.close()
