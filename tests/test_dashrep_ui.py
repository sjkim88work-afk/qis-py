"""대시보드 아래쪽 화면 시험 (offscreen) — 그림표 카드, 월간 특이사항 · 검토 의견 (접힘 · 입력 0.5초 뒤 저장 · 자동 요약 초안 ·
기준월 바꾸기 · 보기 전용 · 저장 거부), 주간 · 월간 보고 PDF 저장 (실제로 PDF 를 만들어 읽어 봄).
글자 · 숫자가 v6.1 과 같은지는 tests/test_dashrep_golden.py 가 본다.
"""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from qis.domain import dash_report as DR
from qis.ui.pages import ncr_print as UP
from test_dash_ui import _page, _rec, boxes, env  # noqa: F401  (시험 준비를 같이 씀)
from test_dash_ui import TODAY


def test_chart_cards_drawn(env):
    p = _page(env)
    want = DR.chart_cards(env["db"], "2026-12")
    assert [c.card["h"] for c in p.chart_views] == [c["h"] for c in want]
    assert len(p.chart_views) >= 4
    for cv in p.chart_views:
        img = cv.grab()                       # 그리다 멈추지 않음 (빈 파레토 포함)
        assert img.height() == cv.h
        if not cv.empty():                    # 칸 너비로 다시 그림 (v6 fitCharts)
            assert f'viewBox="0 0 {max(200, cv.width())} {cv.h}"' in cv.svg() and "paint-order" not in cv.svg()
    sup = next(c for c in p.chart_views if c.card.get("btn"))
    sup.parent().findChildren(type(p.month_btn))[0].click()      # '협력사 품질' — 아직 없는 화면
    assert env["boxes"][-1][1] == "협력사 품질"
    p.month.setDate(p.month.date().addMonths(-11))
    assert p.chart_views[0].card["labels"][-1] == "26.01" and "2026-01" in p.chart_views[2].card["h"]


def test_review_collapsed_save_and_month(env, monkeypatch):
    db, data = env["db"], env["data"]
    p = _page(env)
    assert not p.rev_open and not p.rev_body.isVisibleTo(p) and p.rev_tog.text() == "월간 특이사항 · 검토 의견 (2026-12)"
    assert p.rev_saved.text() == "입력하면 자동 저장" and p.rev_author.text() == "홍길동"
    p.rev_tog.click()
    assert p.rev_open and p.rev_body.isVisibleTo(p)
    p.refresh()                                 # 다시 그려도 펼친 채 (v6 state.revOpen)
    assert p.rev_body.isVisibleTo(p) and p.rev_tog.isChecked()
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
    assert p.rev_tog.text().endswith("(2026-11)") and p.rev_issues.toPlainText() == "" and p.rev_saved.text() == "입력하면 자동 저장"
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
    assert p._rev_pending == {"issues": "거부될 글"}       # 남겨 두고 다음에 다시
    p.writer = env["writer"]
    assert p.rev_flush() and DR.get_review(db, "2026-12")["issues"] == "거부될 글"


def test_reports_saved_as_pdf(env, monkeypatch, tmp_path):
    from qis.ui.report_pdf import pdf_info
    p = _page(env)
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: asked.append("열기?") and False)
    w = p.week_report()
    assert asked[:2] == [f"주간품질보고_{TODAY}.pdf", "열기?"] and w.endswith(".pdf")
    i = pdf_info(w)
    assert i["pages"] >= 1 and "주간 품질 현황 보고" in i["text"] and "인쇄 미리보기" not in i["text"]
    p.rev_tog.click()
    p.rev_issues.setPlainText("보고서에 들어갈 특이사항")      # 저장 전이어도 월간 보고에는 들어감 (먼저 저장)
    m = p.month_report()
    assert asked[2] == "품질현황보고_2026-12.pdf" and DR.get_review(env["db"], "2026-12")["issues"] == "보고서에 들어갈 특이사항"
    i = pdf_info(m)
    assert i["pages"] >= 2 and "월간 품질 현황 보고 (2026년 12월)" in i["text"] and "보고서에 들어갈 특이사항" in i["text"]
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: "")       # 취소
    assert p.week_report() == ""
