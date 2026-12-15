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


def test_defect_list_sort_and_filter(qapp, data_dir):
    p = DefectsPage(Store(db_path(data_dir)))
    assert p.proxy.rowCount() == 5
    first = p.proxy.index(0, 0).data()
    assert first == max(r["date"] for r in p.model.rows)          # 발생일 최근 순
    p.table.sortByColumn(6, Qt.DescendingOrder)                     # 수량: 숫자로 정렬 (글자 정렬 아님)
    assert p.proxy.index(0, 6).data() == "12"
    p.sup_box.setCurrentIndex(p.sup_box.findData("대성스프링"))
    assert p.proxy.rowCount() == 2
    p.q.setText("spring")                                           # 대소문자 무시
    assert p.proxy.rowCount() == 1
    assert "1건 / 전체 5건" in p.sumbar.text()


def test_selftest_command(qapp, data_dir, tmp_path):
    out = tmp_path / "st.json"
    assert main(["--data", str(data_dir), "--selftest", str(out)]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["ok"] and r["schema"] == 4 and r["counts"]["defects"] == 5 and len(r["pages"]) == 13


def test_selftest_reports_missing_data(qapp, tmp_path):
    out = tmp_path / "st.json"
    assert main(["--data", str(tmp_path / "empty"), "--selftest", str(out)]) == 1
    assert "없습니다" in json.loads(out.read_text(encoding="utf-8"))["error"]
