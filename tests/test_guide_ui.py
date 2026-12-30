"""처음 쓰는 사람을 위한 안내 (offscreen): 대시보드 '시작하기' 카드 · 빈 목록의 안내 · 용어 ⓘ · '용어 · 도움말' 창 · '지금 처리할 쪽'."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QLabel

from qis.db import Store
from qis.domain import Db
from qis.domain import start as START
from qis.domain import terms as TM
from qis.paths import db_path
from qis.ui.help import HelpWindow, TermHint
from qis.ui.main_window import MainWindow
from qis.ui.pages.dashboard import DashboardPage
from qis.write import Writer
from test_write_golden import base_db

TODAY = "2026-12-15"


@pytest.fixture()
def empty(tmp_path, qapp, monkeypatch):
    """기록이 하나도 없는 DB 를 연 주 창."""
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    store, w = Store(db_path(data)), Writer(data, today=TODAY)
    win = MainWindow(store, w, data_dir=data)
    yield win
    win.close()
    w.close()
    store.close()


def _marks(page):
    return {k: ("완료" if "완료" in m.text() else "지금" if "지금" in m.text() else "") for k, (m, _) in page.start.rows.items()}


def test_start_card_steps(empty):
    """순서대로 '지금' 이 옮겨 가고, 단추는 그 화면 · 탭으로, 모두 끝나면 카드가 사라짐."""
    win, db = empty, empty.db
    page = win.page("dash")
    assert not page.start.isHidden() and _marks(page) == {"company": "지금", "sup": "", "part": "", "defect": ""}
    page.start.rows["company"][1].click()
    assert win.current == "data" and win.page("data").tab == "general"
    db.settings.update(company="회사", owners=["홍길동"])
    db.c["suppliers"].append({"id": "s1", "name": "협력사"})
    win.go("dash")
    assert _marks(page) == {"company": "완료", "sup": "완료", "part": "지금", "defect": ""}
    page.start.rows["part"][1].click()
    assert win.current == "master" and win.page("master").view() == "part"
    db.c["parts"].append({"id": "p1", "partNo": "P-1"})
    db.c["defects"].append({"id": "d1", "date": TODAY, "type": "치수", "qty": 1})
    assert all(START.done(db).values())
    win.go("dash")
    assert page.start.isHidden()


def test_start_card_roles(empty):
    db, w = empty.db, empty.writer
    assert DashboardPage(db, None).start.isHidden()                       # 보기 전용
    ed = DashboardPage(db, w, admin=False)                                # 작성자: 설정은 관리자 일 → '지금' 은 협력사부터
    assert not ed.start.rows["company"][1].isEnabled() and _marks(ed)["sup"] == "지금"


def test_empty_lists_tell_next_step(empty):
    win, db = empty, empty.db
    win.go("ncr")
    p = win.page("ncr")
    assert p.table.isHidden() and not p.empty.isHidden() and "협력사를 먼저 등록" in p.empty.lab.text()
    p.empty.btn.click()
    assert win.current == "master" and win.page("master").view() == "sup"
    db.c["suppliers"].append({"id": "s1", "name": "협력사"})
    win.go("ncr")
    p.empty.btn.click()
    assert win.current == "defect"
    d, opened = win.page("defect"), []
    assert not d.empty.isHidden() and d.empty.btn.text() == "+ 불량 등록"
    d.open_form = opened.append
    d.empty.btn.click()
    assert opened == [None]
    db.c["defects"].append({"id": "d1", "date": TODAY, "type": "치수", "qty": 1})
    d.refresh()
    assert d.empty.isHidden() and not d.table.isHidden()
    d.q.setText("없는 글")
    d.refresh()
    assert not d.empty.isHidden() and d.empty.btn.text() == "조건 모두 지우기"      # 거르기 때문에 빈 것과 구분
    d.empty.btn.click()
    assert d.empty.isHidden() and d.q.text() == ""


def test_terms_complete():
    """ⓘ 와 화면 머리가 쓰는 이름은 모두 풀이가 있고, 이름이 겹치지 않음."""
    names = [k for _, items in TM.TERMS for k, _ in items]
    assert len(names) == len(set(names)) and all(TM.TEXT.values())
    assert {k for ks in TM.PAGE_TERMS.values() for k in ks} <= set(names)
    assert TM.ball_text("공") == TM.BALL and TM.ball_text("원인분석 · 공 협력사") == "원인분석 · 지금 처리할 쪽 협력사"
    assert TM.ball_text("공정 감사 · 가공 부품") == "공정 감사 · 가공 부품"


def test_help_window(empty):
    win = empty
    win.help_btn.click()
    h = win.help_win
    assert isinstance(h, HelpWindow) and h.isVisible() and "일의 순서" in h.text.text() and "COPQ" in h.text.text()
    assert not win._form_open()                                            # 열어 둔 채로도 함께 쓰기의 새로 읽기가 됨
    h.q.setText("far")
    assert "원인 분석 보고서" in h.text.text() and "COPQ" not in h.text.text()
    h.q.setText("없는말")
    assert "찾는 용어가 없습니다" in h.text.text()
    assert win.open_help() is h                                            # 하나만
    h.close()


def test_hints_on_pages(empty):
    win = empty
    win.go("case")
    if win.head is not None:
        assert win.head_hint.names == TM.PAGE_TERMS["case"]
    p = win.page("case")
    assert "지금 처리할 쪽" in [p.table.horizontalHeaderItem(i).text() for i in range(p.table.columnCount())]
    assert ["TIER"] in [x.names for x in p.findChildren(TermHint)]
    assert all("공 " not in x.text() for x in p.findChildren(QLabel))


def test_rca_table_uses_ball_name(qapp, tmp_path):
    from qis.ui.pages.prog import _cells
    db = Db.from_records([{"coll": "cases", "id": "c1", "data": {"id": "c1", "CaseNo": "RCA-1", "Stage": "원인분석", "Status": "진행중", "Ball": "협력사"}}], today=TODAY)
    from qis.domain.progress import prog_cases
    assert _cells(db, prog_cases(db)[0])["st"].endswith("지금 처리할 쪽 협력사")
