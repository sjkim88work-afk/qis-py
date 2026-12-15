"""화면 시험 (화면 없이 offscreen 으로)."""
import json

from PySide6.QtCore import Qt

from qis.__main__ import main
from qis.db import Store
from qis.paths import db_path
from qis.ui.main_window import MENU, MainWindow
from qis.ui.pages.defects import DefectsPage


def test_menu_matches_v61(qapp, data_dir):
    """메뉴 묶음 · 순서가 v6.1 과 같음 (진행 현황은 RCA 다음)."""
    w = MainWindow(Store(db_path(data_dir)))
    assert [g for g, _ in MENU] == ["현황", "이슈 관리", "부적합 관리", "정기검사 관리", "분석", "관리"]
    keys = [k for _, items in MENU for k, _ in items]
    assert keys[:7] == ["dash", "issue", "qrqc", "defect", "ncr", "case", "prog"] and len(keys) == 13
    assert w.current == "dash"
    w.go("defect")
    assert w.current == "defect" and w.buttons["defect"].isChecked()
    w.go("없는 화면")
    assert w.current == "dash"


def test_defect_list(qapp, data_dir):
    """불량 목록 — 규칙으로 고른 순서 · 거르기 · 정렬 · 요약 · 칸 내용."""
    from qis.domain import Db
    from qis.ui.pages import defects as P
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today="2026-12-15")
    p = DefectsPage(db)
    m, px = p.model, p.proxy
    assert px.rowCount() == 5
    assert [px.index(i, P.C_DATE).data() for i in range(5)] == ["2026-10-21", "2026-10-20", "2026-10-15", "2026-10-12", "2026-10-02"]
    assert "<b>5</b>건" in p.sumbar.text()
    p.table.sortByColumn(P.C_QTY, Qt.DescendingOrder)                # 수량: 숫자로 정렬
    assert px.index(0, P.C_QTY).data() == "12"
    p.sup.setCurrentIndex(p.sup.findData("s3"))
    assert px.rowCount() == 2
    p.q.setText("SPRING")                                            # 대소문자 무시 (거르기는 바로 — 지연 타이머 대신 직접 부름)
    p.refresh()
    assert px.rowCount() == 1 and "<b>1</b>건" in p.sumbar.text()
    p.sup.setCurrentIndex(0)
    p.q.setText("")
    p.status.setCurrentIndex(p.status.findData("inv"))              # 단계 거르기 '귀책 조사 중'
    ids = {px.index(i, 0).data(P.ID_ROLE) for i in range(px.rowCount())}
    assert ids == {"d5"}                                             # 귀책 미정 · 고객 클레임
    html = px.index(0, P.C_RESP).data(P.HTML_ROLE)
    assert "미정" in html
    p.v_inv.click()                                                  # 둘째 보기: 귀책 조사 중 목록 (v6 FAR 목록)
    assert p.stack.currentIndex() == 1 and p.inv_view.model.rowCount() == 1
    from qis.ui.pages.defect_form import DefectForm
    dlg = DefectForm(db, None, "d5", readonly_reason="보기 시험")   # 저장할 수 없으면 보기 전용
    assert dlg.windowTitle() == "불량 상세" and not dlg.save_btn.isVisible()
    assert dlg.w["partNo"].text() == "P-77" and "→ 대응 수준" in dlg.sev_final.text()
    s.close()


def test_selftest_command(qapp, data_dir, tmp_path):
    out = tmp_path / "st.json"
    assert main(["--data", str(data_dir), "--selftest", str(out)]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["ok"] and r["schema"] == 4 and r["counts"]["defects"] == 5 and len(r["pages"]) == 13


def test_selftest_reports_missing_data(qapp, tmp_path):
    out = tmp_path / "st.json"
    assert main(["--data", str(tmp_path / "empty"), "--selftest", str(out)]) == 1
    assert "없습니다" in json.loads(out.read_text(encoding="utf-8"))["error"]
