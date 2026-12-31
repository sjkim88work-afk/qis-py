"""테마 시험 (디자인-1) — docs/디자인_개편_계획.md.

- 두 테마 (v61 · new) 의 값 이름이 같음. 스타일시트의 색은 모두 그 테마의 값에서 옴.
- 화면 코드 (qis/ui, theme.py 밖) 에 색 값 (#RRGGBB) 을 직접 쓰지 않음.
- use() 는 같은 T 를 바꿔 씀 (`from .theme import T` 한 곳도 같이 바뀜). 모르는 이름이면 기본값.
- 고른 테마는 이 PC 설정 (QIS_UI_INI) 에만 — 설정 › 일반의 '화면 스타일' 칸으로 바꿔도 qis.db 는 그대로.
- 새 스타일의 글자색은 흰 바탕 · 회색 바탕에서 대비 4.5:1 이상. Pretendard 글꼴이 등록됨.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from qis.ui import theme

ROOT = Path(__file__).resolve().parent.parent
HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")


@pytest.fixture(autouse=True)
def back_to_v61():
    yield
    theme.use("v61")


def test_same_keys():
    assert set(theme._V61) == set(theme._NEW)


@pytest.mark.parametrize("name", ["v61", "new"])
def test_qss_colors_come_from_theme(name):
    css = theme.use(name)
    vals = {str(v).upper() for v in theme.THEMES[name].values()}
    used = {h.upper() for h in HEX.findall(css)}
    assert used <= vals, used - vals
    assert theme.CURRENT[0] == name


def test_use_changes_shared_dict_and_falls_back():
    t = theme.T
    theme.use("new")
    assert theme.T is t and t["pri"] == theme._NEW["pri"]
    assert theme.FONT_FAMILIES[0] == "Pretendard"
    theme.use("없는테마")
    assert theme.CURRENT[0] == theme.DEFAULT and t["pri"] == theme.THEMES[theme.DEFAULT]["pri"]


def test_new_is_default_and_qss_name_is_v61():
    """디자인-4: 고른 적 없는 PC 는 새 스타일. 예전 이름 QSS 는 v6.1 스타일시트 그대로."""
    assert theme.DEFAULT == "new"
    assert theme.QSS == theme.use("v61")


def test_no_color_literals_in_screen_code():
    bad = []
    for f in sorted((ROOT / "qis" / "ui").rglob("*.py")):
        if f.name == "theme.py":
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if HEX.search(line):
                bad.append(f"{f.relative_to(ROOT)}:{i}")
    assert not bad, bad


def _lum(h: str) -> float:
    def ch(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _ratio(a: str, b: str) -> float:
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize("ink", ["ink", "sub", "zero", "pri", "ok", "warn", "bad", "red", "nav_ink", "nav_gh", "ink2", "sub2", "warn2"])
@pytest.mark.parametrize("bg", ["card", "bg", "nav"])
def test_new_theme_contrast(ink, bg):
    if bg == "nav" and ink not in ("nav_ink", "nav_gh"):
        return
    if bg != "nav" and ink in ("nav_ink", "nav_gh"):
        return
    assert _ratio(theme._NEW[ink], theme._NEW[bg]) >= 4.5


def test_badge_and_primary_text_contrast():
    n = theme._NEW
    assert _ratio(n["on_pri"], n["pri"]) >= 4.5
    assert _ratio(n["on_pri"], n["badge"]) >= 4.5


def test_pretendard_registered(qapp):
    assert "Pretendard" in theme.load_fonts()


def test_saved_roundtrip(ui_ini):
    ui_ini.unlink()                                          # 고른 적 없는 PC
    assert theme.saved() == theme.DEFAULT == "new"
    theme.save("new")
    assert theme.saved() == "new"
    assert "theme=new" in ui_ini.read_text(encoding="utf-8")
    theme.save("이상한값")
    assert theme.saved() == theme.DEFAULT


def test_settings_pick_saves_only_on_this_pc(tmp_path, qapp, ui_ini):
    from PySide6.QtWidgets import QComboBox

    from qis.db import Store
    from qis.domain import Db
    from qis.paths import db_path
    from qis.ui.pages import settings as US
    from qis.write import Writer
    from test_settings_ui import TODAY, _hash, _load
    data = _load(tmp_path, "설정")
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    try:
        before = _hash(data)
        for ro in (False, True):                       # 보기 전용이어도 고를 수 있음 (이 PC 설정)
            page = US.SettingsPage(Db.from_store(store, today=TODAY, lock=True), None if ro else w, "보기 전용 (시험)" if ro else "")
            page.go_tab("general")
            cb = page.findChild(QComboBox, "themePick")
            assert cb is not None and cb.isEnabled() and cb.currentData() == ("v61" if not ro else "new")
            assert [cb.itemText(i) for i in range(cb.count())] == ["새 스타일", "기존 (v6.1)"]
            want = "v61" if ro else "new"
            cb.activated.emit(cb.findData(want))
            assert theme.saved() == want
            assert "다시 켜면" in page.status_msg.text()
            assert theme.CURRENT[0] == "v61"           # 지금 화면은 그대로 (다시 켤 때 바뀜)
            page.close()
        assert _hash(data) == before
    finally:
        w.close()
        store.close()


def test_new_extra_only_in_new_theme():
    """디자인-2: 알약 단추 · 둥근 입력 칸 · 격자선 없는 표는 새 스타일에만 — v6.1 스타일시트는 그대로."""
    v61 = theme.use("v61")
    assert "border-radius: 15px" not in v61 and "QTableView::item" not in v61
    new = theme.use("new")
    assert "border-radius: 15px" in new and "QTableView::item" in new


def test_badge_v61_has_no_background_new_has():
    import importlib

    from qis.ui import rich
    try:
        theme.use("v61")
        importlib.reload(rich)
        b = rich.badge("A 10", "svA")
        assert "■" in b and "background" not in b
        theme.use("new")
        importlib.reload(rich)
        b = rich.badge("A 10", "svA")
        assert "■" not in b and f"background-color:{theme._NEW['b_bad']}" in b and theme._NEW["red"] in b
        assert "background" not in rich.badge("기록", "inf")        # 바탕 없는 종류는 글자색만
    finally:
        theme.use("v61")
        importlib.reload(rich)


def test_page_head_only_in_new_theme(qapp, data_dir):
    """디자인-3: 화면 머리 (묶음 이름 + 큰 제목) 는 새 스타일에만 — v6.1 주 창에는 없음."""
    from qis.db import Store
    from qis.paths import db_path
    from qis.ui.main_window import MainWindow
    store = Store(db_path(data_dir))
    try:
        theme.use("v61")
        w = MainWindow(store)
        assert w.head is None
        w.close()
        theme.use("new")          # 앱 스타일은 그대로 — 앞 시험이 남긴 창이 많으면 다시 입히는 데 몇 분 걸림 (머리 유무만 봄)
        w = MainWindow(store)
        w.go("defect")
        assert (w.head_group.text(), w.head_title.text()) == ("부적합 관리", "불량 관리")
        w.go("home")                                            # 예전 '메인' → 첫 화면 (협력사 F/U)
        assert (w.head_group.text(), w.head_title.text()) == ("현황", "협력사 F/U")
        w.close()
    finally:
        theme.use("v61")
        store.close()


def test_list_widgets_by_theme(qapp):
    """디자인-5: 목록 화면 공용 부품 — 새 스타일만 카드 나눔 · 세그먼트 · 제목 뺌. v6.1 은 전과 같은 위젯."""
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

    from qis.ui import widgets
    try:
        for name in ("v61", "new"):
            theme.use(name)
            box, v = widgets.list_panel()
            row_w = QWidget()
            row = QHBoxLayout(row_w)
            bs = [QPushButton("가"), QPushButton("나")]
            widgets.segment(row, bs)
            t = widgets.add_title(row, "이슈")
            if name == "v61":
                assert box.objectName() == "panel" and v.spacing() == 0
                assert row.count() == 3 and bs[0].parentWidget() is row_w and t.text().startswith("<b style='font-size:20px'>")
            else:
                assert box.objectName() == "listBox" and v.spacing() == 12
                assert row.count() == 1 and bs[0].parentWidget().objectName() == "seg" and t is None
            pw, pv = widgets.page()
            assert pv.contentsMargins().left() == (20 if name == "v61" else 28)
    finally:
        theme.use("v61")


def test_new_theme_top_is_low(qapp, data_dir):
    """목록 화면 윗부분 (2026-12-23 사용자: 너무 높음) — 알림이 없으면 빈 줄 없음, 숫자 칸은 두 줄 높이."""
    from qis.db import Store
    from qis.ui import theme
    from qis.ui.main_window import MainWindow
    old = theme.CURRENT[0]
    theme.use("new")
    try:
        win = MainWindow(Store(data_dir / "qis.db"))
        for k in ("issue", "qrqc", "insp"):
            win.go(k)
            pg = win.page(k)
            assert pg.status_msg.isHidden()
            pg.status_msg.setText("저장했습니다")                     # 알림은 창 아래쪽 띠에 (화면의 줄은 그대로 숨김 — 표가 밀리지 않음)
            assert pg.status_msg.isHidden() and pg.status_msg.text() == "저장했습니다"
            assert not win.undo_bar.isHidden() and win.undo_bar.label.text() == "저장했습니다" and win.undo_bar.btn.isHidden()
            assert win.undo_bar.timer.isActive()                     # 몇 초 뒤 사라짐
            win.undo_bar.clear()
            pg.status_msg.setText("")
            assert pg.status_msg.isHidden() and win.undo_bar.isHidden()
            c = pg.kpis[0]
            assert c.sizeHint().height() < c.l.sizeHint().height() + c.v.sizeHint().height() + c.s.sizeHint().height()
        for k in ("copq", "kpi", "data"):
            win.go(k)
            assert win.page(k).status_msg.isHidden()
        win.close()
    finally:
        theme.use(old)


def test_note_label_without_main_window(qapp):
    """주 창이 없으면 (화면만 띄움) 알림은 전처럼 화면의 줄에 보임. 단추 줄 안의 자리 (spacer) 는 숨기지 않음."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from qis.ui import theme
    from qis.ui.widgets import NoteLabel
    old = theme.CURRENT[0]
    theme.use("new")
    try:
        w = QWidget()
        lay = QVBoxLayout(w)
        a, b = NoteLabel(), NoteLabel(spacer=True)
        lay.addWidget(a)
        lay.addWidget(b)
        assert a.isHidden() and not b.isHidden()
        a.setText("저장했습니다")
        b.setText("저장했습니다")
        assert not a.isHidden() and a.text() == "저장했습니다" and b.text() == "저장했습니다"
        a.setText("")
        assert a.isHidden() and not b.isHidden()
    finally:
        theme.use(old)
