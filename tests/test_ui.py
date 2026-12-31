"""화면 시험 (화면 없이 offscreen 으로)."""
import json

from PySide6.QtCore import Qt

from qis.__main__ import main
from qis.db import Store
from qis.paths import db_path
from qis.ui.main_window import MENU, MainWindow
from qis.ui.pages.defects import DefectsPage


def test_menu_groups(qapp, data_dir):
    """메뉴 묶음 · 순서 — 신속대응 · RCA 는 내부 공정, NCR · 협력사 품질은 협력사 (v6.1 과 일부러 다름)."""
    w = MainWindow(Store(db_path(data_dir)))
    assert [g for g, _ in MENU] == ["현황", "이슈 관리", "부적합 관리", "내부 공정", "협력사", "정기검사 관리", "분석", "관리"]
    assert [k for k, _ in dict(MENU)["내부 공정"]] == ["qrqc", "case"] and [k for k, _ in dict(MENU)["협력사"]] == ["ncr", "sup", "saudit"]
    keys = [k for _, items in MENU for k, _ in items]
    assert keys[:8] == ["fu", "aview", "issue", "defect", "qrqc", "case", "ncr", "sup"] and len(keys) == 15    # 진행 현황은 협력사 F/U 의 탭으로 (2026-12-31)
    assert [k for k, _ in dict(MENU)["분석"]] == ["report", "copq", "kpi"]
    assert w.current == "fu"                     # 첫 화면 = 협력사 F/U (2026-12-30)
    w.go("defect")
    assert w.current == "defect" and w.buttons["defect"].isChecked()
    w.go("없는 화면")
    assert w.current == "fu"


def test_defect_list(qapp, data_dir):
    """불량 목록 — 규칙으로 고른 순서 · 거르기 · 정렬 · 요약 · 칸 내용."""
    from qis.domain import Db
    from qis.ui.pages import defects as P
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today="2026-12-15")
    p = DefectsPage(db)
    m, px = p.model, p.proxy
    p.set_work("")                                                   # 전체 탭 (처음은 '할 일')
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
    assert r["ok"] and r["schema"] == 4 and r["counts"]["defects"] == 5 and len(r["pages"]) == 15
    assert "share" not in r                                 # 공유본은 뺐음 (2026-12-17)
    assert "Pretendard" in r["fonts"]                      # 새 스타일 글꼴 (디자인-1)


def test_shot_with_new_theme_does_not_remember(qapp, data_dir, tmp_path):
    """--theme new 로 화면 그림 — 이번 실행만 (설정에 기억하지 않음). 끝나면 시험용 v6.1 테마로 되돌림."""
    from qis.ui import theme
    try:
        assert main(["--data", str(data_dir), "--shot", str(tmp_path / "shot"), "--theme", "new"]) == 0
        assert theme.CURRENT[0] == "new" and (tmp_path / "shot" / "report.png").exists()
        assert theme.saved() == "v61"                          # 시험의 이 PC 설정 (conftest) 그대로
    finally:
        qapp.setStyleSheet(theme.use("v61"))
        qapp.setFont(theme.app_font())


def test_selftest_reports_missing_data(qapp, tmp_path):
    out = tmp_path / "st.json"
    assert main(["--data", str(tmp_path / "empty"), "--selftest", str(out)]) == 1
    assert "없습니다" in json.loads(out.read_text(encoding="utf-8"))["error"]


def test_readonly_window_does_not_lock_or_align(qapp, tmp_path):
    """보기 전용(Writer 없음)으로 연 창: v6 읽기 전용처럼 등급 고정(sevLock)과 FAR 맞춤을 하지 않음. Writer 가 있으면 함."""
    from conftest import make_db
    from qis.ui.main_window import MainWindow
    recs = [
        {"coll": "defects", "id": "z1", "rev": 1, "seq": 1, "data": {"id": "z1", "date": "2026-12-01", "type": "치수", "qty": 1, "resp": "협력사",
                                                                    "disposition": "선별", "doneDate": "2026-12-02"}},
        {"coll": "defects", "id": "z2", "rev": 1, "seq": 2, "data": {"id": "z2", "date": "2026-12-01", "type": "치수", "qty": 1, "resp": "협력사",
                                                                    "ncrId": "zn", "inv": {"farReq": "2026-12-02", "farDue": "2026-12-09"}}},
        {"coll": "ncrs", "id": "zn", "rev": 1, "seq": 3, "data": {"id": "zn", "no": "N-1", "issueDate": "2026-12-03", "reqType": "8D 보고서",
                                                                 "defectIds": ["z2"], "notifyDate": "2026-12-03"}},
    ]
    make_db(tmp_path / "d", records=recs)
    s = Store(db_path(tmp_path / "d"))
    ro = MainWindow(s, None, "시험").db
    assert "sevLock" not in ro.by_id("defects", "z1") and "far" not in ro.by_id("ncrs", "zn")

    class _W:      # 저장기가 있으면 (쓰기 가능) v6 처럼 열 때 고정 · 맞춤
        def sync(self, changes):
            return {"results": [], "warnings": []}
    rw = MainWindow(s, _W()).db
    assert "sevLock" in rw.by_id("defects", "z1") and rw.by_id("ncrs", "zn")["far"]["reqDate"] == "2026-12-02"
    s.close()


def test_defect_tabs(qapp, data_dir):
    """탭: 할 일 (처음) · 진행 중 · 끝난 건 · 전체 — 건수가 맞고, 할 일은 급한 순, 거르기 풀기 · 상태 열이 앞쪽."""
    from qis.domain import Db
    from qis.domain import defect_list as L
    from qis.ui.pages import defects as P
    db = Db.from_store(Store(db_path(data_dir)), today="2026-12-15")
    p = DefectsPage(db)
    px = p.proxy
    assert p.work == "todo" and p.v_work["todo"].isChecked()
    n = L.work_counts(db, db.defects)
    assert n["todo"] + n["wait"] + n["done"] == n[""] == 5
    assert px.rowCount() == n["todo"] and str(n["todo"]) in p.v_work["todo"].text()
    ids = [px.index(i, 0).data(P.ID_ROLE) for i in range(px.rowCount())]
    assert all(L.act_cell(db, db.by_id("defects", i)).todos for i in ids)
    urg = [L.urgency(db, db.by_id("defects", i)) for i in ids]
    assert urg == sorted(urg)                                        # 급한 순
    for k in ("wait", "done", ""):
        p.set_work(k)
        assert px.rowCount() == n[k]
    hh = p.table.horizontalHeader()
    assert hh.visualIndex(P.C_STAGE) == P.C_SEV + 1 and hh.visualIndex(P.C_ACT) == P.C_SEV + 2
    assert p.table.isColumnHidden(P.C_MODEL)
    # 거르기 풀기 — 탭은 그대로
    p.set_work("todo")
    assert not p.filtered() and p.clear_btn.isHidden() and p.filt_note.text() == ""
    p.q.setText("없는글자zz")
    p.refresh()
    assert px.rowCount() == 0 and p.filtered() and not p.clear_btn.isHidden() and "5" in p.filt_note.text()
    p.clear_btn.click()
    assert p.work == "todo" and px.rowCount() == n["todo"] and not p.filtered()
    # 다른 화면에서 온 거르기 → 전체 탭
    p.apply_filter({"sup": "s3"})
    assert p.work == "" and p.v_all.isChecked() and px.rowCount() == 2
    # 표 머리로 고른 정렬은 다시 그려도 남음
    p.clear_filters()
    p.table.sortByColumn(P.C_QTY, Qt.DescendingOrder)
    p.refresh()
    assert hh.sortIndicatorSection() == P.C_QTY and px.index(0, P.C_QTY).data() == "12"
    # 저장한 줄 고르기
    assert p.select_id(px.index(1, 0).data(P.ID_ROLE)) and p.table.currentIndex().row() == 1
