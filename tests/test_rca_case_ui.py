"""RCA 건 창 시험 (offscreen) — qis/domain/rca_case.py 의 결과를 그대로 그리는지, 칸 · 단추를 쓰면 실제 qis.db 에 저장되는지,
저장이 거부되면 파일 · 메모리가 그대로인지, 보기 전용이면 고칠 수 없는지. 글 · 계산이 v6.1 과 같은지는 tests/test_rca_case_golden.py.
"""
from __future__ import annotations

from qis.i18n import josa_ro

import copy
import json
import sqlite3

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton
from test_dash_ui import boxes  # noqa: F401  (시험 준비를 같이 씀)
from test_rca_case_golden import SETS, TODAY
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.domain import rca_case as C
from qis.domain import rca_link as L
from qis.paths import db_path
from qis.ui.pages import issue_form as IF
from qis.ui.pages import rca_case as UC
from qis.ui.pages.defect_form import DateField
from qis.write import Writer
from qis.write.writer import ID_RE

TIME_KEYS = ("updatedAt", "createdAt")


def _load(tmp_path, name):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    ren = {}                                  # 골든의 채운 건 조치 번호 (f0_발생대책 등) 는 저장소가 받는 모양으로

    def rid(x):
        if ID_RE.match(x["id"]):
            return x["id"]
        return ren.setdefault(x["id"], f"t{len(ren)}")
    recs = [{"coll": x["coll"], "id": rid(x), "data": {**x["data"], "id": rid(x)}} for x in SETS[name]["records"]]
    r = w0.sync(recs)
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, boxes, request):  # noqa: F811
    data = _load(tmp_path, getattr(request, "param", "기본"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    asks = []
    IF.UI_ASK.clear()
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "store": store, "asks": asks}
    IF.UI_ASK.clear()
    w.close()
    store.close()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _all(data, coll):
    c = sqlite3.connect(str(data / "qis.db"))
    r = {i: json.loads(d) for i, d in c.execute("SELECT id, data FROM records WHERE coll=? AND deleted=0", (coll,))}
    c.close()
    return r


def _strip(r):
    """시각 (updatedAt · 이력의 at) 을 뺀 기록 — 도메인을 따로 돌린 결과와 견줌."""
    r = {k: v for k, v in copy.deepcopy(r).items() if k not in TIME_KEYS}
    for x in r.get("Log") or []:
        x.pop("at", None)
    return r


def _twin(env):
    """같은 파일을 다시 읽은 Db — 도메인을 따로 돌려 창의 저장 결과와 견줌."""
    return Db.from_store(Store(db_path(env["data"])), today=TODAY, lock=True)


def _val(w):
    if isinstance(w, DateField):
        return w.iso()
    if isinstance(w, QComboBox):
        return w.currentData()
    if isinstance(w, QLineEdit):
        return w.text()
    if isinstance(w, UC._Area):
        return w.toPlainText()
    return None


def _count_sync(env):
    """저장 (writer.sync) 을 부른 횟수를 셈 — 저장은 그대로 함."""
    w, calls = env["writer"], []
    real = w.sync

    def sync(payload):
        calls.append(payload)
        return real(payload)
    w.sync = sync
    return calls


def _settle():
    """미뤄 둔 다시 그리기 (칸을 벗어나며 저장한 뒤) 까지 끝냄."""
    for _ in range(3):
        QApplication.processEvents()


def _type(w, text):
    w.setFocus()
    w.setText(text)
    w.setModified(True)
    w.editingFinished.emit()
    _settle()


def _pick(cb, val):
    cb.setCurrentIndex(cb.findData(val))
    cb.activated.emit(cb.currentIndex())
    _settle()


def test_draws_domain_values(env):
    db = env["db"]
    for c in db.c["cases"][:12]:
        dlg = UC.CaseDialog(db, env["writer"], c["id"])
        h = C.head(db, c, False, "basic")
        assert dlg.windowTitle() == f"{c['CaseNo']} RCA"
        assert dlg.w["Status"].currentData() == h["status"] and [dlg.w["Status"].itemData(i) for i in range(dlg.w["Status"].count())] == \
            [v for v, _ in h["status_opts"]]
        assert [b.text() for b in dlg.btns.values()] == [josa_ro(b["t"]) for b in h["btns"]]     # 화면은 '(으)로' 를 받침에 맞게
        assert (_val(dlg.w["Ball"]), _val(dlg.w["NextAction"]), _val(dlg.w["RecheckDate"])) == (h["ball"], h["next"], h["recheck"])
        assert len(dlg.stage_btns) == len(h["stages"]) and dlg.gate_box is None
        assert list(dlg.tab_btns) == [t["id"] for t in h["tabs"]]
        for tab in dlg.tab_btns:
            dlg.tab_btns[tab].click()
            assert dlg.tab == tab and dlg.tab_btns[tab].isChecked()
            if tab == "hist":
                rows = L.hist_rows(db, c)
                assert dlg.htable.rowCount() == max(1, len(rows))
                for i, x in enumerate(rows):
                    assert (dlg.htable.item(i, 2).text(), dlg.htable.item(i, 3).text()) == (x["text"], x["src"])
                    assert dlg.htable.item(i, 0).text().startswith(x["date"])
                continue
            b = C.body(db, c, tab, False)
            if tab == "actions":
                assert dlg.atable.rowCount() == len(b["rows"])
                for i, r in enumerate(b["rows"]):
                    if "id" in r:
                        assert dlg.atable.cellWidget(i, 0).text() == r["Title"] and dlg.atable.cellWidget(i, 1).currentData() == r["Category"]
                        assert dlg.atable.cellWidget(i, 4).iso() == r["DueDate"] and bool(dlg.atable.cellWidget(i, 4).styleSheet()) == r["late"]
                    elif "ghost" in r:
                        assert dlg.atable.cellWidget(i, 0).placeholderText() == r["ph"] and dlg.atable.cellWidget(i, 4).iso() == r["due"]
                continue
            for f in b["fields"]:
                if f.get("type") in ("text", "number", "date", "textarea", "select"):
                    assert _val(dlg.w[f["key"]]) == f["value"], (c["id"], tab, f["key"])
                if f.get("type") == "cttable":
                    t = dlg.w["Contain"]
                    assert [[t.table.item(i, j).text() if j != 4 else t.table.cellWidget(i, 4).currentData() for j in range(6)]
                            for i in range(t.table.rowCount())] == f["ct"]
                if f.get("type") == "sdtable":
                    for cells in f["sd"]:
                        assert [_val(dlg.w[k]) for k, _ in cells] == [v for _, v in cells]
        dlg.close()


def test_set_field_saves_to_file(env):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    twin = _twin(env)
    _type(dlg.w["NextAction"], "협력사 회신 독촉")
    exp = C.set_field(twin, cid, "NextAction", "협력사 회신 독촉")
    got = _rec(data, "cases", cid)
    assert got["NextAction"] == "협력사 회신 독촉" and dlg.changed
    assert _strip(got) == _strip(next(d for c_, i, d in exp.changes if (c_, i) == ("cases", cid)))
    assert db.by_id("cases", cid)["NextAction"] == "협력사 회신 독촉"
    _pick(dlg.w["Ball"], "협력사")
    assert _rec(data, "cases", cid)["Ball"] == "협력사"
    d = dlg.w["RecheckDate"]
    d.set_iso("2026-12-20")
    calls = _count_sync(env)
    d.calendarWidget().clicked.emit(d.date())
    d.editingFinished.emit()                                # 달력을 누르고 칸을 떠나도 한 번만 저장
    assert _rec(data, "cases", cid)["RecheckDate"] == "2026-12-20" and len(calls) == 1
    dlg.tab_btns["cause"].click()
    a = dlg.w["CauseOccur"]
    a.setPlainText("금형 마모")
    a.left.emit()
    assert _rec(data, "cases", cid)["CauseOccur"] == "금형 마모"
    dlg.tab_btns["basic"].click()
    sv = dlg.w["SevS"]
    last = sv.itemData(sv.count() - 1)
    _pick(sv, last)
    assert _rec(data, "cases", cid)["SevS"] == last == db.by_id("cases", cid)["SevS"] == dlg.w["SevS"].currentData()
    before = _rec(data, "cases", cid)
    calls = _count_sync(env)
    _type(dlg.w["NextAction"], before["NextAction"])          # 바뀐 것이 없으면 저장하지 않음
    assert _rec(data, "cases", cid) == before and calls == []


def test_part_lookup(env):
    db, data = env["db"], env["data"]
    cid = db.c["cases"][0]["id"]
    p = next(p for p in db.c["parts"] if p.get("supplierId"))
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _type(dlg.w["PartId"], p["partNo"])
    r = _rec(data, "cases", cid)
    assert (r["PartId"], r["SupplierId"]) == (p["id"], p["supplierId"])
    _type(dlg.w["PartId"], "없는 품번")
    assert _rec(data, "cases", cid)["PartId"] == "" and "기준정보에 없는 품번" in dlg.msg.text()


@pytest.mark.parametrize("env", ["채움"], indirect=True)
def test_stage_next_and_prev(env):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if C.next_stage(c) and C.next_stage(c) != "종결" and not C.gate(db, c, C.next_stage(c))
               and C.prev_stage(c))
    c0 = copy.deepcopy(db.by_id("cases", cid))
    ns = C.next_stage(c0)
    dlg = UC.CaseDialog(db, env["writer"], cid)
    dlg.btns["stageNext"].click()
    r = _rec(data, "cases", cid)
    assert r["Stage"] == ns and r["Log"][-1]["type"] == "단계" and dlg.tab == C.STAGE_TAB.get(ns, dlg.tab)
    assert dlg.msg.text() == f"{ns} 단계로 넘어갔습니다. 다음 행동을 확인하세요."
    IF.UI_ASK["reason"] = lambda title, body, label: env["asks"].append(title) or None       # 취소 — 그대로
    dlg.btns["stagePrev"].click()
    assert _rec(data, "cases", cid) == r and env["asks"] == [f"{c0['Stage']} 단계로 되돌릴까요?"]
    IF.UI_ASK["reason"] = lambda title, body, label: "원인 재분석"
    dlg.btns["stagePrev"].click()
    r2 = _rec(data, "cases", cid)
    assert r2["Stage"] == c0["Stage"] and r2["Log"][-1]["type"] == "되돌림" and r2["Log"][-1]["reason"] == "원인 재분석"


@pytest.mark.parametrize("env", ["채움"], indirect=True)
def test_gate_shown_and_goto(env):
    db, data = env["db"], env["data"]
    c = next(c for c in db.c["cases"] if C.next_stage(c) and any(r.tab not in ("head", "basic") and r.f for r in C.gate(db, c, C.next_stage(c))))
    before = _rec(data, "cases", c["id"])
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    dlg.show()
    g = next(x for x in dlg.stage_btns if x.cursor().shape() == Qt.PointingHandCursor)   # 단계 줄의 다음 단계 → 남은 조건
    QTest.mouseClick(g, Qt.LeftButton)
    assert dlg.gate_box is not None and dlg.show_gate
    dlg.close()                                              # 열어 둔 창이 남으면 뒤에 도는 시험 (함께 쓰기의 새로 읽기) 이 막힘
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    dlg.show()
    dlg.btns["stageNext"].click()                            # 조건이 남으면 저장하지 않고 게이트를 보임
    assert _rec(data, "cases", c["id"]) == before and dlg.gate_box is not None
    m = C.gate(db, c, C.next_stage(c))
    labels = dlg.gate_box.findChildren(QLabel)
    assert [x.text() for x in labels[1:]] == [f"<a href='#'>{x.t}</a>" for x in m]
    j = next(j for j, r in enumerate(m) if r.tab not in ("head", "basic") and r.f)
    dlg.go_tab("basic")
    labels = dlg.gate_box.findChildren(QLabel)
    labels[1 + j].linkActivated.emit("#")
    assert dlg.tab == m[j].tab
    if m[j].f in dlg.w:
        assert dlg.focusWidget() is dlg.w[m[j].f]
    dlg.close()


def test_reopen_from_status(env):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "종결" and c.get("Stage") == "종결")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    before = _rec(data, "cases", cid)
    IF.UI_ASK["reason"] = lambda title, body, label: None
    _pick(dlg.w["Status"], "진행중")
    assert _rec(data, "cases", cid) == before and dlg.w["Status"].currentData() == "종결"     # 취소 — 고르기도 되돌림
    IF.UI_ASK["reason"] = lambda title, body, label: "재발"
    _pick(dlg.w["Status"], "보류")
    r = _rec(data, "cases", cid)
    assert (r["Status"], r["CloseDate"], r["Log"][-1]["type"], r["Log"][-1]["reason"]) == ("보류", "", "다시 열기", "재발")
    assert r["Stage"] != "종결" and dlg.msg.text() == "다시 열었습니다. 사유가 이력에 남았습니다."


def test_actions_edit(env):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중" and C.ghost_rows(db, c))
    n0 = len(_all(data, "actions"))
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="actions")
    assert dlg.tab == "actions"
    dlg.b_add.click()
    acts = _all(data, "actions")
    assert len(acts) == n0 + 1
    new = next(a for a in acts.values() if a["CaseId"] == cid and not a.get("Title"))
    i = next(i for i in range(dlg.atable.rowCount()) if isinstance(dlg.atable.cellWidget(i, 0), QLineEdit)
             and not dlg.atable.cellWidget(i, 0).placeholderText() and dlg.atable.cellWidget(i, 0).text() == "")
    _type(dlg.atable.cellWidget(i, 0), "치구 보완")
    assert _rec(data, "actions", new["id"])["Title"] == "치구 보완"
    i = next(i for i in range(dlg.atable.rowCount()) if isinstance(dlg.atable.cellWidget(i, 0), QLineEdit) and dlg.atable.cellWidget(i, 0).text() == "치구 보완")
    _pick(dlg.atable.cellWidget(i, 6), "완료")
    a = _rec(data, "actions", new["id"])
    assert (a["ActionStatus"], a["DoneDate"]) == ("완료", TODAY)
    assert _rec(data, "cases", cid)["Log"][-1]["type"] == "조치 완료"
    IF.UI_ASK["confirm"] = lambda title, body: env["asks"].append((title, body)) or False
    i = next(i for i in range(dlg.atable.rowCount()) if isinstance(dlg.atable.cellWidget(i, 0), QLineEdit) and dlg.atable.cellWidget(i, 0).text() == "치구 보완")
    dlg.atable.cellWidget(i, 7).click()
    assert env["asks"] == [("이 조치를 삭제할까요?", "치구 보완")] and _rec(data, "actions", new["id"])
    IF.UI_ASK["confirm"] = lambda title, body: True
    dlg.atable.cellWidget(i, 7).click()
    assert _rec(data, "actions", new["id"]) is None and db.by_id("actions", new["id"]) is None
    g = next(i for i in range(dlg.atable.rowCount()) if isinstance(dlg.atable.cellWidget(i, 0), QLineEdit) and dlg.atable.cellWidget(i, 0).placeholderText())
    cat = C.ghost_rows(db, db.by_id("cases", cid))[0]["ghost"]
    _type(dlg.atable.cellWidget(g, 0), "  ")                 # 빈 글은 등록하지 않음
    assert len(_all(data, "actions")) == n0
    _type(dlg.atable.cellWidget(g, 0), "검사 기준 추가")
    got = [a for a in _all(data, "actions").values() if a["CaseId"] == cid and a.get("Title") == "검사 기준 추가"]
    assert len(got) == 1 and got[0]["Category"] == cat and dlg.msg.text() == f"{cat} 조치를 등록했습니다."


def test_esc_button(env):
    db, data = env["db"], env["data"]
    c = next(c for c in db.c["cases"] if c.get("Status") == "진행중" and not C.need_esc(c))
    n0 = len(_all(data, "actions"))
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    assert not [b for b in dlg.body_box.findChildren(QPushButton) if "수입검사기준 개정" in b.text()]
    _pick(dlg.w["RcaScope"], "유출")                          # 유출 분석 대상이 되면 단추가 나옴
    assert _rec(data, "cases", c["id"])["RcaScope"] == "유출"
    b = next(b for b in dlg.body_box.findChildren(QPushButton) if "수입검사기준 개정" in b.text())
    b.click()
    acts = [a for a in _all(data, "actions").values() if a["CaseId"] == c["id"]]
    assert len(_all(data, "actions")) == n0 + 2 and {"유출대책", "문서개정"} <= {a["Category"] for a in acts}
    assert dlg.tab == "actions" and dlg.msg.text() == "유출 대책 2건을 조치에 추가했습니다."


def test_contain_table(env):
    db, data = env["db"], env["data"]
    cid = "c7"
    own0 = copy.deepcopy(_rec(data, "cases", cid)["Contain"])
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="contain")
    t = dlg.w["Contain"]
    n = t.table.rowCount()
    exp = C.ct_edit(_twin(env), cid, C.ct_add)
    t.add_btn.click()
    r = _rec(data, "cases", cid)["Contain"]
    assert r == next(d for c_, i, d in exp.changes if i == cid)["Contain"]
    assert len(r) == len(own0) + 1 and r[-1]["loc"] == "" and r[-1]["act"] == ""
    assert any(x.get("target") == 300 for x in r)            # 숫자는 숫자 그대로
    t = dlg.w["Contain"]
    assert t.table.rowCount() == n + 1
    t.table.item(n, 0).setText("고객처")                     # 칸 하나만 바꿈 — 다른 줄 값은 그대로
    r2 = _rec(data, "cases", cid)["Contain"]
    assert r2[-1]["loc"] == "고객처" and r2[:-1] == r[:-1]
    t = dlg.w["Contain"]
    t.set_cell(n, "act", "폐기")
    assert _rec(data, "cases", cid)["Contain"][-1]["act"] == "폐기"
    assert "합계" in dlg.w["Contain"].note.text()
    keep = _rec(data, "cases", cid)["Contain"]
    dlg.w["Contain"].del_row(1)                               # 그 줄만 지움
    assert _rec(data, "cases", cid)["Contain"] == keep[:1] + keep[2:]


def test_bump_and_close(env, monkeypatch):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    dlg.b_bump.click()
    assert _rec(data, "cases", cid)["RecheckDate"] == "2026-12-17" and dlg.w["RecheckDate"].iso() == "2026-12-17"
    from qis.ui.pages import ncr_print as UP
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or "")      # 저장할 곳을 묻고 취소 (6단계-가4)
    dlg.btns["report"].click()
    assert asked == [f"8D_{db.by_id('cases', cid)['CaseNo']}.pdf"]
    dlg.b_close.click()
    assert dlg.result() == 1                                  # 저장한 것이 있으면 부른 화면이 다시 그림


def test_readonly(env):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    before = _rec(data, "cases", cid)
    dlg = UC.CaseDialog(db, None, cid, readonly_reason="시험")
    assert not dlg.b_save.isVisibleTo(dlg) and not dlg.b_bump.isVisibleTo(dlg)
    assert not any(dlg.btns[k].isVisibleTo(dlg) for k in ("stagePrev", "reopen", "stageNext") if k in dlg.btns)
    assert not dlg.w["Status"].isEnabled() and dlg.w["NextAction"].isReadOnly()
    assert not dlg.set("NextAction", "x") and not dlg.bump() and not dlg.add_act()
    dlg.go_tab("actions")
    assert not dlg.b_add.isVisibleTo(dlg)
    assert _rec(data, "cases", cid) == before


def test_refused_save_keeps_file_and_memory(env, monkeypatch):
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    before, mem = _rec(data, "cases", cid), copy.deepcopy(db.by_id("cases", cid))
    dlg = UC.CaseDialog(db, env["writer"], cid)
    monkeypatch.setattr(env["writer"], "sync", lambda payload: {"results": [{"ok": False, "message": "다른 사람이 먼저 고쳤습니다"} for _ in payload]})
    _type(dlg.w["NextAction"], "바뀌면 안 됨")
    assert env["boxes"][-1][:2] == ("warning", "저장하지 못했습니다") and "먼저 고쳤습니다" in env["boxes"][-1][2]
    assert _rec(data, "cases", cid) == before and db.by_id("cases", cid) == mem
    assert dlg.w["NextAction"].text() == mem.get("NextAction", "") and not dlg.changed
    n0 = len(db.c["actions"])
    dlg.add_act()
    assert len(db.c["actions"]) == n0


def test_open_missing_case(env):
    assert UC.open_case_window(None, env["db"], env["writer"], "없음") is None
    assert env["boxes"][-1] == ("information", "RCA", "이 RCA를 찾을 수 없습니다")


def _show(w):
    w.show()
    w.activateWindow()
    QTest.qWaitForWindowActive(w, 2000)
    _settle()


def _click(w):
    """칸을 마우스로 누름 (누르는 동안 앞 칸이 저장됨)."""
    QTest.mouseClick(w, Qt.LeftButton, pos=w.rect().center())


@pytest.mark.parametrize("tab, a, b", [("cause", "CauseOccur", "CauseEscape"), ("basic", "NextAction", "Title"), ("basic", "Title", "Description")])
def test_click_next_field_keeps_focus_and_typing(env, tab, a, b):
    """검토 (PR #26): 칸 A 에 쓰고 칸 B 를 누르면 A 가 저장되고, 다시 그린 뒤에도 B 에 포커스 · B 에 쓰는 글이 남음 (v6 czSoft · czFkey)."""
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab=tab)
    _show(dlg)
    calls = _count_sync(env)
    wa = dlg.w[a]
    _click(wa)
    QTest.keyClicks(wa, "AB")
    _click(dlg.w[b])                                          # A 를 벗어남 → 저장 (다시 그리기는 미룸)
    QTest.keyClicks(QApplication.focusWidget(), "typed")      # 다시 그리기 전에 B 에 씀
    _settle()
    assert len(calls) == 1 and "AB" in str(_rec(data, "cases", cid)[a])
    fw = QApplication.focusWidget()
    assert fw is dlg.w[b] or (fw is not None and dlg.w[b].isAncestorOf(fw)), (a, b, fw)
    txt = dlg.w[b].toPlainText() if isinstance(dlg.w[b], UC._Area) else dlg.w[b].text()
    assert "typed" in txt and "typed" not in str(_rec(data, "cases", cid).get(b))          # B 는 아직 저장 전 (벗어날 때 저장)
    QTest.keyClicks(QApplication.focusWidget(), "2")
    _click(dlg.w[a])
    _settle()
    assert len(calls) == 2 and "typed2" in str(_rec(data, "cases", cid)[b])
    fw = QApplication.focusWidget()
    assert fw is dlg.w[a] or dlg.w[a].isAncestorOf(fw), (fw.property("fkey"), fw.text() if isinstance(fw, QLineEdit) else "", fw.isVisible())
    dlg.close()


def test_click_next_action_cell_keeps_focus(env):
    """조치 표에서도 — 조치 내용을 쓰고 담당자 칸을 누르면 담당자 칸에 포커스 · 글이 남음."""
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if any(a.get("CaseId") == c["id"] for a in db.c["actions"]))
    aid = next(a["id"] for a in db.c["actions"] if a.get("CaseId") == cid)
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="actions")
    _show(dlg)
    cell = lambda f: next(w for w in dlg.atable.findChildren(QLineEdit) if w.property("fkey") == f"act:{aid}:{f}")
    calls = _count_sync(env)
    _click(cell("Title"))
    QTest.keyClicks(cell("Title"), "X")
    _click(cell("Assignee"))
    QTest.keyClicks(QApplication.focusWidget(), "Kim")
    _settle()
    assert len(calls) == 1 and _rec(data, "actions", aid)["Title"].endswith("X")
    assert QApplication.focusWidget() is cell("Assignee") and cell("Assignee").text().endswith("Kim")
    dlg.close()


def test_unchanged_field_does_not_save_or_redraw(env, monkeypatch):
    """값이 그대로인 칸을 벗어나거나 (한 줄 · 날짜 달력 + 칸 떠나기 · 빈 기본 항목) 하면 저장도 다시 그리기도 하지 않음 (v6 change 이벤트는 값이 바뀔 때만)."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중" and C.ghost_rows(db, c))
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _show(dlg)
    calls = _count_sync(env)
    n = []
    real = dlg.refresh
    monkeypatch.setattr(dlg, "refresh", lambda: n.append(1) or real())
    dlg.later.fn = dlg.refresh
    e = dlg.w["NextAction"]
    e.setFocus()
    e.setModified(True)
    e.editingFinished.emit()                                   # 고치지 않고 벗어남
    _settle()
    assert calls == [] and n == []
    d = dlg.w["RecheckDate"]
    d.set_iso("2026-12-21")
    d.calendarWidget().clicked.emit(d.date())
    d.editingFinished.emit()
    _settle()
    assert len(calls) == 1 and len(n) == 1                     # 달력을 누르고 칸을 떠나도 저장 · 다시 그리기는 한 번
    dlg.go_tab("actions")
    n.clear()
    g = next(w for w in dlg.atable.findChildren(QLineEdit) if str(w.property("fkey")).startswith("ghost:"))
    g.setText("   ")
    g.editingFinished.emit()
    _settle()
    assert len(calls) == 1 and n == []
    assert not dlg.ghost(str(g.property("fkey"))[6:], "  ", "")
    _settle()
    assert len(calls) == 1 and n == []
    dlg.close()


def _count_refresh(dlg, monkeypatch):
    n, real = [], dlg.refresh
    monkeypatch.setattr(dlg, "refresh", lambda: n.append(1) or real())
    dlg.later.fn = dlg.refresh
    return n


@pytest.mark.parametrize("tab, a, b", [("cause", "CauseOccur", "CauseEscape"), ("basic", "NextAction", "Title")])
def test_redraw_waits_for_mouse_release(env, monkeypatch, tab, a, b):
    """칸 A 를 벗어나며 저장해도, B 를 누르고 있는 동안은 다시 그리지 않음 — 손을 뗀 뒤에 (v6 czMouse · czPending)."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab=tab)
    _show(dlg)
    calls = _count_sync(env)
    n = _count_refresh(dlg, monkeypatch)
    wa, wb = dlg.w[a], dlg.w[b]
    _click(wa)
    QTest.keyClicks(wa, "AB")
    QTest.mousePress(wb, Qt.LeftButton, pos=wb.rect().center())
    assert len(calls) == 1 and n == []                        # 저장은 바로, 다시 그리기는 미룸
    _settle()
    assert n == [] and dlg.w[b] is wb                          # 누르고 있는 동안은 그대로
    QTest.mouseRelease(wb, Qt.LeftButton, pos=wb.rect().center())
    _settle()
    assert len(n) == 1 and dlg.w[b] is not wb
    fw = QApplication.focusWidget()
    assert fw is dlg.w[b] or (fw is not None and dlg.w[b].isAncestorOf(fw))
    dlg.close()


def test_action_cell_redraw_waits_for_mouse_release(env, monkeypatch):
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if any(a.get("CaseId") == c["id"] for a in db.c["actions"]))
    aid = next(a["id"] for a in db.c["actions"] if a.get("CaseId") == cid)
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="actions")
    _show(dlg)
    cell = lambda f: next(w for w in dlg.atable.findChildren(QLineEdit) if w.property("fkey") == f"act:{aid}:{f}")
    calls = _count_sync(env)
    n = _count_refresh(dlg, monkeypatch)
    _click(cell("Title"))
    QTest.keyClicks(cell("Title"), "X")
    b = cell("Assignee")
    QTest.mousePress(b, Qt.LeftButton, pos=b.rect().center())
    _settle()
    assert len(calls) == 1 and n == []
    QTest.mouseRelease(b, Qt.LeftButton, pos=b.rect().center())
    _settle()
    assert len(n) == 1 and QApplication.focusWidget() is cell("Assignee")
    dlg.close()


def test_retire_blocks_signals():
    """다시 그려서 바뀐 옛 칸은 신호를 끊음 — 옛 칸이 포커스를 잃거나 사라져도 저장하지 않음."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    box = QWidget()
    lay = QVBoxLayout(box)
    e = QLineEdit()
    lay.addWidget(e)
    got = []
    e.editingFinished.connect(lambda: got.append(1))
    later = []
    UC.retire(box, later)
    e.editingFinished.emit()
    assert got == [] and later == [box]
    box2 = QWidget()
    UC.retire(box2)
    assert box2.isHidden()


def test_no_save_while_drawing(env, monkeypatch):
    """다시 그리는 동안 (옛 칸이 포커스를 잃음) 에는 칸 · 조치 · 봉쇄 표 · 기본 항목 모두 저장하지 않음."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    got = []
    monkeypatch.setattr(dlg, "apply", lambda *a, **k: got.append(a) or True)
    monkeypatch.setattr(UC.C, "ct_edit", lambda *a: "ct")
    dlg._drawing = True
    aid = next((a["id"] for a in db.c["actions"]), "x")
    assert not dlg.set("NextAction", "zz")
    assert not dlg.act_set(aid, "Title", "zz")
    assert not dlg.ct(lambda c: None)
    assert not dlg.ghost("발생대책", "zz", "")
    assert got == []
    dlg._drawing = False
    assert dlg.ct(lambda c: None) and got == [("ct",)]
    dlg.close()


def test_redraw_shows_new_head_and_tabs_at_once(env):
    """새 머리 · 탭 줄은 바로 보임 (다음 이벤트를 기다리면 그 사이 포커스를 줄 곳이 없음)."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _show(dlg)
    dlg.refresh()
    assert dlg.headbox.isVisible() and dlg.tabbox.isVisible() and dlg.body_box.isVisible()
    dlg.close()


def test_redraw_waits_while_combo_popup_open(env, monkeypatch):
    """검토 (PR #26): 칸에 쓰고 고르기 상자 (상태) 를 누르면 목록이 열림 — 목록이 열려 있는 동안은 다시 그리지 않고 (목록이 닫히고 포커스가 없어짐),
    닫힌 뒤에 다시 그려 같은 고르기 상자에 포커스."""
    db, data = env["db"], env["data"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _show(dlg)
    calls = _count_sync(env)
    n = _count_refresh(dlg, monkeypatch)
    a, st = dlg.w["NextAction"], dlg.w["Status"]
    _click(a)
    QTest.keyClicks(a, "AB")
    _click(st)                                                 # 목록이 열림
    _settle()
    pop = QApplication.activePopupWidget()
    assert pop is not None and pop.isVisible() and st.view().isVisible()
    assert len(calls) == 1 and "AB" in _rec(data, "cases", cid)["NextAction"] and n == []
    assert dlg.w["Status"] is st and QApplication.focusWidget() is not None
    st.hidePopup()                                             # 고르지 않고 닫음
    _settle()
    assert len(n) == 1 and dlg.w["Status"] is not st and QApplication.activePopupWidget() is None
    assert QApplication.focusWidget() is dlg.w["Status"]
    dlg.close()


def test_redraw_waits_while_calendar_open(env, monkeypatch):
    """날짜 칸의 달력도 — 열려 있는 동안은 다시 그리지 않음."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _show(dlg)
    calls = _count_sync(env)
    n = _count_refresh(dlg, monkeypatch)
    a, d = dlg.w["NextAction"], dlg.w["RecheckDate"]
    _click(a)
    QTest.keyClicks(a, "AB")
    QTest.mouseClick(d, Qt.LeftButton, pos=d.rect().center() + QPoint(d.width() // 2 - 6, 0))       # 오른쪽 단추 → 달력
    _settle()
    pop = QApplication.activePopupWidget()
    assert pop is not None and d.calendarWidget().isVisible()
    assert len(calls) == 1 and n == [] and dlg.w["RecheckDate"] is d
    pop.hide()
    _settle()
    assert len(n) == 1 and dlg.w["RecheckDate"] is not d
    assert QApplication.focusWidget() is dlg.w["RecheckDate"] or dlg.w["RecheckDate"].isAncestorOf(QApplication.focusWidget())
    dlg.close()


def test_focus_state_through_popup(env):
    """목록이 열려 포커스가 다른 창 (목록) 에 있어도 그 고르기 상자의 칸 이름을 찾음."""
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if c.get("Status") == "진행중")
    dlg = UC.CaseDialog(db, env["writer"], cid)
    _show(dlg)
    st = dlg.w["Status"]
    _click(st)
    _settle()
    assert QApplication.activePopupWidget() is not None and not dlg.isAncestorOf(QApplication.focusWidget())
    assert UC.focus_state(dlg) == {"k": "Status"}
    st.hidePopup()
    other = QLineEdit()
    other.setProperty("fkey", "Status")                       # 이 창 밖의 같은 이름 칸은 아님
    assert UC.focus_state(other) is None
    dlg.close()
