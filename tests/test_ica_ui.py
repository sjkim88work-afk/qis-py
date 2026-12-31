"""사내 대책 창 · 봉쇄 표 · FAR 창 보완 화면 시험 (offscreen) — 창의 칸 → 저장(Writer) → 파일 · 메모리."""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.pages import defect_form as UF
from qis.ui.pages import ica as UI
from qis.ui.pages import inv as UV
from qis.ui.pages.defects import DefectsPage
from qis.write import Writer
from test_defect_form_ui import _FakeWriter
from test_write_golden import base_db

TODAY = "2026-12-15"
DOCS4 = {k: {"st": "완료", "rev": "", "date": ""} for k in ("fmea", "cp", "ws", "insp")}
EXTRA = [
    {"id": "x1", "date": "2026-12-01", "source": "공정", "type": "치수", "qty": 3, "resp": "사내", "disposition": "선별", "photos": []},
    {"id": "x2", "date": "2026-12-02", "source": "공정", "type": "치수", "qty": 3, "resp": "사내", "disposition": "선별", "photos": [],
     "ica": {"level": "8D", "d4": "지그 마모", "doneDate": "2026-12-06", "verifyDue": "2026-12-27", "verifyDate": "2026-12-12",
             "verifyResult": "무효(재발)", "docs": DOCS4, "vlots": [{"lot": "L1", "date": "2026-12-08", "insp": "10", "ng": "1"}]}},
    {"id": "x3", "date": "2026-12-03", "source": "공정", "type": "치수", "qty": 3, "resp": "사내", "caseId": "cz1", "photos": [],
     "inv": {"rca": "RCA 에서 관리"}},
]


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w = Writer(data, today=TODAY)
    for d in EXTRA:
        assert w.save("defects", d["id"], d)["ok"]
    assert w.save("cases", "cz1", {"id": "cz1", "CaseNo": "RCA-001", "Stage": "원인분석", "Status": "진행중", "DefectIds": ["x3"]})["ok"]
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    yield {"data": data, "db": db, "writer": w, "boxes": boxes}
    w.close()
    store.close()


def _rec(data, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll='defects' AND id=?", (rid,)).fetchone()
    c.close()
    return json.loads(r[0])


def test_save_text_and_level_visibility(env):
    db, w = env["db"], env["writer"]
    dlg = UI.IcaDialog(db, w, "x1")
    assert dlg.w["level"].currentData() == dlg.f.auto and not dlg.f.level_touched
    dlg.set_level("간이 대책")
    assert [k for k in ("d1", "d4", "d5", "d6", "d8") if dlg.w[k].isVisibleTo(dlg)] == ["d4", "d5", "d6"]
    assert dlg.text_lbl["d4"].text() == "원인 (발생 · 유출)"
    dlg.set_level("불필요(기록만)")
    assert not dlg.std.isVisibleTo(dlg) and not dlg.vf.isVisibleTo(dlg) and not dlg.w["d4"].isVisibleTo(dlg)
    dlg.set_level("8D")
    dlg.w["d4"].setPlainText("  지그 유격  ")
    msg = []
    dlg.notify = msg.append
    assert dlg.save()
    c = _rec(env["data"], "x1")["ica"]
    assert (c["level"], c["d4"], c["due"], c["doneDate"]) == ("8D", "지그 유격", "2026-12-08", "")
    assert db.by_id("defects", "x1")["ica"]["d4"] == "지그 유격" and msg[-1] == "사내 대책을 저장했습니다"


def test_done_needs_docs_then_saves(env):
    db, w = env["db"], env["writer"]
    dlg = UI.IcaDialog(db, w, "x1")
    dlg.w["doneDate"].set_iso("2026-12-10")
    assert not dlg.save() and env["boxes"][-1][2].startswith("사내 대책 완료 전에 — 표준화 문서의 갱신 판정이 남았습니다")
    assert "ica" not in _rec(env["data"], "x1")
    for k in ("fmea", "cp", "ws", "insp"):
        c = dlg.w[f"doc_{k}_st"]
        c.setCurrentIndex(c.findData("완료"))
        c.activated.emit(c.currentIndex())
    dlg.lots.set_cell(0, "lot", "L9")
    dlg.lots.set_cell(0, "insp", "100")
    dlg.lots.set_cell(0, "date", "2026-13-40")          # 없는 날짜 → 빈 값
    assert "합격 1 LOT" in dlg.lots.note.text() and dlg.f.vlots[0]["date"] == ""
    assert dlg.save()
    c = _rec(env["data"], "x1")["ica"]
    assert c["doneDate"] == "2026-12-10" and c["verifyDue"] == "2026-12-31" and c["std"] == {k: True for k in DOCS4}
    assert c["vlots"] == [{"lot": "L9", "date": "", "insp": "100", "ng": ""}] and "level" not in c


def test_rework(env):
    db, w = env["db"], env["writer"]
    page = DefectsPage(db, w)
    dlg = UI.IcaDialog(db, w, "x2", parent=page)
    assert dlg.rework_btn.isVisibleTo(dlg)
    assert dlg.rework() and dlg.reopen
    c = _rec(env["data"], "x2")["ica"]
    assert (c["doneDate"], c["verifyResult"], c["verifyDate"], c["vlots"], c["due"]) == ("", "", "", [], "2026-12-22")
    assert c["verifyHist"][0]["result"] == "무효(재발)" and c["verifyHist"][0]["doneDate"] == "2026-12-06"
    assert not UI.IcaDialog(db, w, "x2").rework()         # 이제 무효가 아님
    assert not UI.IcaDialog(db, w, "x1").rework_btn.isVisibleTo(dlg)


def test_case_managed_is_view_only(env):
    db, w = env["db"], env["writer"]
    dlg = UI.IcaDialog(db, w, "x3")
    assert dlg.ro and not dlg.save_btn.isVisible() and not dlg.save()
    far = UV.InvDialog(db, w, "x3", stage="judge")
    assert far.w["rca"].isReadOnly()                      # RCA 가 있으면 사내 분석 메모는 고치지 않음 (v6 숨은 칸)
    assert not UV.InvDialog(db, w, "x1", stage="judge").w["rca"].isReadOnly()


def test_far_hint_inside_window(env):
    db, w = env["db"], env["writer"]
    far = UV.InvDialog(db, w, "d5", stage="judge")
    assert not far.hint.isVisibleTo(far)
    far._set("verdict", "협력사")
    far.w["cause_part"].setText("")
    far._set("cause_part", "")
    assert far.hint.isVisibleTo(far) and "원인 품번을 지정해야" in far.hint.text()
    far.w["cause_part"].setText("QP-10299")
    far._set("cause_part", "QP-10299")
    assert not far.hint.isVisibleTo(far)


def test_rejected_and_warnings(env):
    db = env["db"]
    before = json.dumps(db.by_id("defects", "x1"), ensure_ascii=False, sort_keys=True)
    dlg = UI.IcaDialog(db, _FakeWriter(ok=False), "x1")
    dlg.w["d4"].setPlainText("원인")
    assert not dlg.save() and env["boxes"][-1][0] == "critical"
    assert json.dumps(db.by_id("defects", "x1"), ensure_ascii=False, sort_keys=True) == before
    seen = []
    dlg = UI.IcaDialog(db, _FakeWriter(ok=True, warnings=["확인하세요"]), "x1", notify=seen.append)
    assert dlg.save() and env["boxes"][-1] == ("information", "저장 알림", "확인하세요") and "확인하세요" in seen[-1]


def test_readonly_without_writer(env):
    dlg = UI.IcaDialog(env["db"], None, "x1", readonly_reason="시험")
    assert not dlg.save_btn.isVisible() and not dlg.w["d4"].isEnabled() and not dlg.w["vlots"].isEnabled() and not dlg.save()


def test_menu_opens_ica(env):
    from qis.domain import defect_list as L
    db, w = env["db"], env["writer"]
    c = L.act_cell(db, db.by_id("defects", "x1"))
    assert ("ica", "x1") in [t.action for t in c.todos]
    page = DefectsPage(db, w)
    from PySide6.QtGui import QAction
    a = QAction("사내 대책", page)
    page._bind(a, ("ica", "x1"))
    assert a.isEnabled() and "준비 중" not in a.text()
    assert page.open_ica("x1").f.did == "x1"


def test_contain_table_in_defect_form(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d1")
    t = f.contain
    f.show_widget(t)                                                  # '봉쇄 · 처리 · 귀책' 탭
    assert f.tabs.currentIndex() == 1
    assert [r["loc"] for r in f.form.contain] == ["당사 재고", "생산 라인", "협력사 재고"] and t.add_btn.isVisibleTo(f)
    t.set_cell(0, "target", "1,200")
    t.set_cell(0, "sorted", "300EA")
    t.set_cell(0, "act", "선별")
    t.add_row()
    t.set_cell(3, "loc", "고객 창고")
    t.set_cell(3, "done", "2026-12-10")
    t.del_row(1)
    assert "대상 1,200 · 선별 300 · 불량 0 · 남음 900 EA" in t.note.text()
    assert f.save()
    rows = _rec(env["data"], "d1")["contain"]
    assert rows == [{"loc": "당사 재고", "target": "1,200", "sorted": "300EA", "ng": "", "act": "선별", "done": ""},
                    {"loc": "고객 창고", "target": "", "sorted": "", "ng": "", "act": "", "done": "2026-12-10"}]
    assert db.by_id("defects", "d1")["contain"] == rows
    g = UF.DefectForm(db, w, "d3")                        # NCR 이 있는 불량: NCR 의 표를 보기만
    assert g.form.contain_ro and not g.contain.add_btn.isVisibleTo(g)


def test_print_ica_saves_then_pdf(env, monkeypatch, tmp_path):
    """'저장 후 사내 대책서 출력' — 저장이 막히면 출력하지 않고, RCA 로 관리하는 건은 단추가 없음."""
    from qis.ui.pages import ncr_print as NP
    out, html = tmp_path / "ica.pdf", []
    monkeypatch.setattr(NP, "ask_path", lambda parent, default: str(out))
    monkeypatch.setattr(NP, "ask_open", lambda parent, path: False)
    monkeypatch.setattr(NP, "html_to_pdf", lambda h, path, *a, **k: (html.append(h) or True, ""))
    db, w = env["db"], env["writer"]
    dlg = UI.IcaDialog(db, w, "x1")
    dlg.w["d4"].setPlainText("지그 유격 확인")
    assert dlg.print_ica() == str(out) and "지그 유격 확인" in html[0]
    assert _rec(env["data"], "x1")["ica"]["d4"] == "지그 유격 확인"
    bad = UI.IcaDialog(db, w, "x1")
    bad.w["doneDate"].set_iso("2026-12-10")                       # 표준화 문서 없이 완료 → 저장이 막힘
    assert bad.print_ica() == "" and len(html) == 1
    assert UI.IcaDialog(db, w, "x3").print_btn.isHidden()
