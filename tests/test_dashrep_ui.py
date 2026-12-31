"""보고서 화면 시험 (offscreen) — 월간 특이사항 · 검토 의견 (입력 0.5초 뒤 저장 · 자동 요약 초안 · 기준월 바꾸기 · 보기 전용 · 저장 거부),
주간 · 월간 보고 PDF 저장 (실제로 PDF 를 만들어 읽어 봄), KPI 의 그림표 카드.
글자 · 숫자가 v6.1 과 같은지는 tests/test_dashrep_golden.py 가 본다.
"""
from __future__ import annotations

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QMessageBox, QPushButton

from qis.domain import dash_report as DR
from qis.ui.pages import ncr_print as UP
from qis.ui.pages.kpi import KpiPage
from qis.ui.pages.report import ReportPage
from test_dash_ui import _rec, boxes, env  # noqa: F401  (시험 준비를 같이 씀)
from test_dash_ui import TODAY


def _page(env, ro=False):
    return ReportPage(env["db"], None if ro else env["writer"], "시험" if ro else "")


def test_chart_cards_drawn(env):
    p = KpiPage(env["db"], env["writer"], nav=lambda k, f=None: env["navs"].append((k, f)))
    want = DR.chart_cards(env["db"], "2026-12")
    assert [c.card["h"] for c in p.chart_views] == [c["h"] for c in want]
    assert len(p.chart_views) >= 4
    for cv in p.chart_views:
        img = cv.grab()                       # 그리다 멈추지 않음 (빈 파레토 포함)
        assert img.height() == cv.h
        if not cv.empty():                    # 칸 너비로 다시 그림 (v6 fitCharts)
            assert f'viewBox="0 0 {max(200, cv.width())} {cv.h}"' in cv.svg() and "paint-order" not in cv.svg()
    sup = next(c for c in p.chart_views if c.card.get("btn"))
    n0 = len(env["boxes"])
    sup.parent().findChildren(QPushButton)[0].click()      # '협력사 품질' → 그 달 기간으로 협력사 품질 화면 (6단계-다1)
    assert env["navs"][-1] == ("sup", {"from": "2026-12-01", "to": "2026-12-31"}) and len(env["boxes"]) == n0
    p.month.setDate(p.month.date().addMonths(-11))
    assert p.chart_views[0].card["labels"][-1] == "26.01" and "2026-01" in p.chart_views[2].card["h"]


def test_review_save_and_month(env, monkeypatch):
    db, data = env["db"], env["data"]
    monkeypatch.setattr("qis.domain.defect_form.now_iso", lambda: "2026-12-15T12:00:00.000Z")      # 저장 시각 (아래 '저장됨 12-')
    p = _page(env)
    assert p.rev_title.text() == "월간 특이사항 · 검토 의견 (2026-12)"
    assert p.rev_saved.text() == "입력하면 자동 저장" and p.rev_author.text() == "홍길동"
    p.rev_issues.setPlainText("첫 줄\n둘째 줄")
    assert p._rev_timer.isActive() and DR.get_review(db, "2026-12") is None       # 0.5초 뒤 저장
    p.rev_flush()
    r = _rec(data, "reviews", DR.get_review(db, "2026-12")["id"])
    assert r["month"] == "2026-12" and r["issues"] == "첫 줄\n둘째 줄" and r["author"] == "홍길동" and r["opinion"] == ""
    assert r["updatedAt"] and r["createdAt"] and p.rev_saved.text().startswith("저장됨 ")
    rid = r["id"]
    p.rev_opinion.setPlainText("의견")
    p.rev_author.setText("")
    p.rev_author.textEdited.emit("김")
    p.rev_flush()
    r = _rec(data, "reviews", rid)
    assert r["opinion"] == "의견" and r["author"] == "김" and r["issues"] == "첫 줄\n둘째 줄" and len(db.c["reviews"]) == 1
    p.rev_issues.setPlainText("다른 달로 옮기기 전")      # 쓰는 중에 기준월을 바꾸면 먼저 저장하고 그 달 기록을 보임
    p.month.setDate(p.month.date().addMonths(-1))
    assert _rec(data, "reviews", rid)["issues"] == "다른 달로 옮기기 전"
    assert p.rev_title.text().endswith("(2026-11)") and p.rev_issues.toPlainText() == "" and p.rev_saved.text() == "입력하면 자동 저장"
    p.month.setDate(p.month.date().addMonths(1))
    assert p.rev_issues.toPlainText() == "다른 달로 옮기기 전" and p.rev_saved.text().startswith("저장됨 12-")


def test_fill_summary(env, monkeypatch):
    p = _page(env)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[1]) or QMessageBox.Yes))
    summ = DR.auto_summary(env["db"], "2026-12")
    p.fill_summary()                              # 비어 있으면 묻지 않음
    assert not asked and p.rev_issues.toPlainText() == summ and "자동 요약" in p.status_msg.text()
    p.rev_issues.setPlainText("내가 쓴 글")
    p.fill_summary()
    assert asked == ["자동 요약을 넣을까요?"] and p.rev_issues.toPlainText() == "내가 쓴 글\n\n" + summ
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Cancel))
    p.fill_summary()
    assert p.rev_issues.toPlainText() == "내가 쓴 글\n\n" + summ
    p.rev_flush()
    assert DR.get_review(env["db"], "2026-12")["issues"] == "내가 쓴 글\n\n" + summ


def test_review_readonly_and_refused(env):
    db = env["db"]
    ro = _page(env, ro=True)
    assert ro.rev_issues.isReadOnly() and ro.rev_author.isReadOnly() and not ro.rev_sum_btn.isEnabled()
    ro.rev_issues.setPlainText("x")
    assert not ro._rev_timer.isActive() and ro.rev_flush() and DR.get_review(db, "2026-12") is None
    p = _page(env)

    class No:
        def sync(self, ch):
            return {"results": [{"ok": False, "message": "권한 없음"} for _ in ch]}
    p.writer = No()
    p.rev_issues.setPlainText("거부될 글")
    assert not p.rev_flush() and "권한 없음" in p.status_msg.text() and DR.get_review(db, "2026-12") is None
    assert p._rev_pending == {"2026-12": {"issues": "거부될 글"}}       # 남겨 두고 다음에 다시
    p.refresh()                                                          # 다시 그려도 쓰던 글이 칸에 남음
    assert p.rev_issues.toPlainText() == "거부될 글" and "저장하지 못한" in p.rev_saved.text()
    p.writer = env["writer"]
    assert p.rev_flush() and DR.get_review(db, "2026-12")["issues"] == "거부될 글"


def test_reports_saved_as_pdf(env, monkeypatch, tmp_path):
    from qis.ui.report_pdf import pdf_info
    p = _page(env)
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: asked.append("열기?") and False)
    from qis.ui.pages import report as UD
    monkeypatch.setattr(UD, "WEEK_MEMO", lambda parent: {"memo": "이번 주 <특이> 사항\n둘째 줄", "plan": "다음 주 감사"})
    w = p.week_report()
    assert asked[:2] == [f"주간품질보고_{TODAY}.pdf", "열기?"] and w.endswith(".pdf")
    i = pdf_info(w)
    assert i["pages"] >= 1 and "주간 품질 현황 보고" in i["text"] and "인쇄 미리보기" not in i["text"]
    assert "이번 주 <특이> 사항" in i["text"] and "다음 주 감사" in i["text"]
    p.rev_issues.setPlainText("보고서에 들어갈 특이사항")      # 저장 전이어도 월간 보고에는 들어감 (먼저 저장)
    m = p.month_report()
    assert asked[2] == "품질현황보고_2026-12.pdf" and DR.get_review(env["db"], "2026-12")["issues"] == "보고서에 들어갈 특이사항"
    i = pdf_info(m)
    assert i["pages"] >= 2 and "월간 품질 현황 보고 (2026년 12월)" in i["text"] and "보고서에 들어갈 특이사항" in i["text"]
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: "")       # 취소
    assert p.week_report() == ""
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or "")
    n = len(asked)
    monkeypatch.setattr(UD, "WEEK_MEMO", lambda parent: None)            # 점선 칸 창에서 취소 — 저장할 곳도 묻지 않음
    assert p.week_report() == "" and len(asked) == n


def test_week_memo_in_html(env):
    """점선 칸에 쓴 글은 v6 에서 그 칸에 바로 쓴 것과 같은 자리에 (줄바꿈 · 특수 글자)."""
    h0 = DR.week_report(env["db"])["html"]
    h1 = DR.week_report(env["db"], {"memo": "a<b>\nc", "plan": ""})["html"]
    assert h0 == DR.week_report(env["db"], {"memo": "", "plan": ""})["html"]
    assert h1 == h0.replace('<td class="ed" contenteditable></td>', '<td class="ed" contenteditable>a&lt;b&gt;<br>c</td>', 1)


def test_review_pending_per_month(env, monkeypatch):
    """거부된 글은 그 달 것으로 남음 — 다른 달로 옮겨 쓴 글이 앞 달 글을 덮거나, 앞 달 글이 다른 달에 저장되지 않음 (검토 지적)."""
    from qis.ui.pages import report as UD
    db = env["db"]
    p = _page(env)

    class No:
        def sync(self, ch):
            return {"results": [{"ok": False, "message": "권한 없음"} for _ in ch]}
    good = p.writer
    p.writer = No()
    asked = []
    p.rev_issues.setPlainText("12월 특이사항")
    monkeypatch.setattr(UD, "REV_ASK", lambda parent, m: asked.append(m) or False)        # 계속 고치기 → 달을 되돌림
    p.month.setDate(p.month.date().addMonths(-1))
    assert asked == ["2026-12"] and p.m() == "2026-12" and p.rev_issues.toPlainText() == "12월 특이사항"
    p.writer = good
    monkeypatch.setattr(UD, "REV_ASK", lambda parent, m: asked.append(m) or True)
    p.month.setDate(p.month.date().addMonths(-1))         # 이제는 저장되고 옮겨 감 (묻지 않음)
    assert len(asked) == 1 and p.m() == "2026-11" and DR.get_review(db, "2026-12")["issues"] == "12월 특이사항"
    p.writer = No()
    p.rev_issues.setPlainText("11월 글")
    p.month.setDate(p.month.date().addMonths(1))          # 버리고 옮기기
    assert asked[-1] == "2026-11" and p.m() == "2026-12" and p.rev_issues.toPlainText() == "12월 특이사항" and not p.rev_unsaved()
    p.rev_opinion.setPlainText("12월 의견")                # 다른 달 글이 섞이지 않음
    assert p._rev_pending == {"2026-12": {"opinion": "12월 의견"}}
    p.writer = good
    assert p.rev_flush() and DR.get_review(db, "2026-11") is None
    r = DR.get_review(db, "2026-12")
    assert r["issues"] == "12월 특이사항" and r["opinion"] == "12월 의견"


def test_month_typing_asks_once(env, monkeypatch):
    """기준월 칸에 치는 동안에는 옮기지 않고, 다 고친 뒤 (editingFinished) 한 번만 — 저장 거부 물음이 여러 번 뜨지 않음 (PR #22 검토)."""
    from qis.ui.pages import report as UD
    p = _page(env)

    class No:
        def sync(self, ch):
            return {"results": [{"ok": False, "message": "권한 없음"} for _ in ch]}
    p.writer = No()
    p.rev_issues.setPlainText("12월 글")
    asked = []
    monkeypatch.setattr(UD, "REV_ASK", lambda parent, m: asked.append(m) or True)
    monkeypatch.setattr(p.month, "hasFocus", lambda: True)          # 칸에서 치는 중
    for mo in (1, 10, 11):                                         # 치는 동안 바뀌는 달들
        p.month.setDate(QDate(2026, mo, 1))
    assert asked == [] and p._rev_shown == "2026-12" and p.rev_issues.toPlainText() == "12월 글"
    p.month.editingFinished.emit()                                 # 다 고침 → 한 번만 묻고 옮김
    assert asked == ["2026-12"] and p._rev_shown == "2026-11"
    p.rev_issues.setPlainText("11월 글")                            # 저장 거부 — 쓰던 글이 남음
    assert p.rev_unsaved()
    p.month.editingFinished.emit()                                 # 칸을 떠나기만 함 (같은 달) — 묻지 않음
    assert asked == ["2026-12"] and p._rev_shown == "2026-11"


def test_month_report_warns_when_review_refused(env, monkeypatch, tmp_path):
    p = _page(env)

    class No:
        def sync(self, ch):
            return {"results": [{"ok": False, "message": "권한 없음"} for _ in ch]}
    p.writer = No()
    p.rev_issues.setPlainText("못 저장한 글")
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: "")
    p.month_report()
    assert env["boxes"][-1][0] == "warning" and "마지막으로 저장된 내용" in env["boxes"][-1][2]
    assert p.rev_unsaved()


def test_close_window_flushes_or_asks(env, monkeypatch):
    from PySide6.QtGui import QCloseEvent
    from qis.ui import main_window as MW
    monkeypatch.setattr("qis.domain.model._clock", lambda: TODAY)      # 주 창은 DB 를 스스로 읽어 이 PC 의 오늘을 씀
    win = MW.MainWindow(env["store"], env["writer"])
    rep = win.page("report")
    rep.rev_issues.setPlainText("닫기 전에 쓴 글")       # 0.5초가 지나기 전에 닫음 → 저장하고 닫힘
    asked = []
    monkeypatch.setattr(MW, "CLOSE_ASK", lambda parent: asked.append(1) or False)
    e = QCloseEvent()
    win.closeEvent(e)
    assert e.isAccepted() and not asked and DR.get_review(win.db, "2026-12")["issues"] == "닫기 전에 쓴 글"

    class No:
        def sync(self, ch):
            return {"results": [{"ok": False, "message": "권한 없음"} for _ in ch]}
    rep.writer = No()
    rep.rev_issues.setPlainText("저장 못 할 글")
    e = QCloseEvent()
    win.closeEvent(e)                                   # 묻고 '아니오' → 닫지 않음
    assert asked == [1] and not e.isAccepted() and rep.rev_unsaved()
    monkeypatch.setattr(MW, "CLOSE_ASK", lambda parent: asked.append(2) or True)
    e = QCloseEvent()
    win.closeEvent(e)
    assert asked == [1, 2] and e.isAccepted()


def test_review_save_skips_menu_counts(env, monkeypatch):
    """검토 의견만 저장하면 메뉴 숫자를 다시 세지 않음 (입력 중 멈칫하지 않게). 다른 저장은 다시 셈."""
    from qis.ui import main_window as MW
    win = MW.MainWindow(env["store"], env["writer"])
    rep = win.page("report")
    n = []
    monkeypatch.setattr(win, "refresh_badges", lambda: n.append(1))
    rep.rev_issues.setPlainText("글")
    assert rep.rev_flush() and n == []
    win._saved({"reviews", "ncrs"})
    win._saved(set())
    assert n == [1, 1]


def test_month_calendar_pick_moves_at_once(env, monkeypatch):
    """달력에서 고르면 칸에 초점이 있어도 바로 옮김 (칸을 떠날 때까지 기다리지 않음 — PR #23 검토)."""
    p = _page(env)
    monkeypatch.setattr(p.month, "hasFocus", lambda: True)
    cal = p.month.calendarWidget()
    cal.setSelectedDate(QDate(2026, 10, 15))
    cal.clicked.emit(QDate(2026, 10, 15))
    assert p.m() == "2026-10" and p._rev_shown == "2026-10"
    cal.activated.emit(QDate(2026, 9, 3))
    assert p.m() == "2026-09" and p._rev_shown == "2026-09"
