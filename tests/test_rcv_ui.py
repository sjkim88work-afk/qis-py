"""입고 가져오기 · 직접 입력 · 내보내기 화면 시험 (offscreen, 실제 qis.db) — 6단계-다2.

- 입고 내역 가져오기: 파일 → 열 연결 · 안내 · 미리보기 → '등록' 한 번에 qis.db (v6 골든과 같은 기록), 붙여넣기 · 시트 바꾸기 · 열 바꾸기.
- 월별 입고수량 가져오기: 덮어쓰기 물음 (취소면 아무것도 쓰지 않음) · 반영 · 단추 글 · 양식 내려받기.
- 직접 입력 · 수정: 월별 현황 칸을 누르면 그 달 · 칸을 비우면 묻고 지움 · 월 바꾸기 물음.
- 망가진 파일 · DOCTYPE · 너무 큰 파일 · .xls → 안내만, qis.db 그대로. 보기 전용이면 단추를 끔.
- 입고 내역 표 · '불량 N' → 불량 목록 (검색 = 품번) · 엑셀 내보내기 (v6 과 같은 바이트).
- 입고 줄의 '불량 등록' (v6 rcvDefect) → 채워진 불량 창 → 저장하면 그 입고 건에 연결된 불량. 보기 전용이면 꺼짐.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import rcv as R
from qis.domain import xlsx as X
from qis.paths import db_path
from qis.ui.pages import issue_form as IF
from qis.ui.pages import rcv as UR
from qis.ui.pages import sup as US
from qis.write import Writer
from test_rcv_golden import FILES, GOLD, SETS, _ws, want_changes
from test_write_golden import base_db

TODAY = GOLD["today"]


def _load(tmp_path, name):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in SETS[name]["records"]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, qapp, monkeypatch, request):
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = _load(tmp_path, getattr(request, "param", "입고"))
    w = Writer(data, rules_mode="off", today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    files = tmp_path / "files"
    files.mkdir()
    for n, b in FILES.items():
        (files / n).write_bytes(b)
    picks, saves = [], []
    UR.UI_FILE["open"] = lambda: str(files / picks.pop(0)) if picks else None
    UR.UI_FILE["save"] = lambda name: saves.append(name) or str(tmp_path / name)
    asks, ans = [], []
    IF.UI_ASK["confirm"] = lambda t, b: asks.append((t, b)) or (ans.pop(0) if ans else True)
    yield {"data": data, "db": db, "writer": w, "store": store, "boxes": boxes, "files": files, "picks": picks, "saves": saves,
           "asks": asks, "ans": ans, "tmp": tmp_path}
    UR.UI_FILE.clear()
    IF.UI_ASK.pop("confirm", None)
    w.close()
    store.close()


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


def _stored(data, keys) -> dict:
    s = Store(db_path(data))
    db = Db.from_store(s, today=TODAY, lock=False)
    out = {}
    for c, i in keys:
        out[(c, i)] = db.by_id(c, i)
    s.close()
    return out


def _same(got: dict, want: dict) -> None:
    """저장된 기록 = 골든 (저장 시각 updatedAt · createdAt 은 지금 시각이라 뺌)."""
    cut = lambda d: d if d is None else {k: v for k, v in d.items() if k not in ("updatedAt", "createdAt")}  # noqa: E731
    for k, v in want.items():
        assert cut(got[k]) == cut(v), k


def _gold(kind, **kw):
    return next(x for x in SETS["입고"]["out"][kind] if all(x["c"].get(k) == v for k, v in kw.items()) and set(x["c"]) == set(kw))


def _ids(monkeypatch, uids):
    it = iter(uids)
    monkeypatch.setattr(R, "uid", lambda: next(it))


def test_lines_import_file_saves_like_v6(env, monkeypatch):
    p = US.SupPage(env["db"], env["writer"], "")
    w = _gold("rl", file="거래명세서현황.xlsx", apply=True)
    _ids(monkeypatch, w["ap"]["uids"])
    dlg = UR.RlImportDialog(env["db"], env["writer"], parent=p, notify=p.note)
    env["picks"].append("거래명세서현황.xlsx")
    dlg.file_btn.click()
    assert dlg.sheet_box.isVisibleTo(dlg) and dlg.sheet_box.currentData() == "거래명세서현황"
    assert [_ws(x) for x in R.rl_view(env["db"], dlg.st)["lines"]] == w["view"]["lines"]
    assert dlg.combos["qty"].currentData() == 10 and dlg.table.rowCount() == len(w["view"]["rows"])
    assert w["view"]["lines"][0] in dlg.banner.text()
    assert dlg.apply()
    assert dlg.saved and p.status_msg.text() == w["ap"]["toast"][0]
    want = want_changes(w["ap"]["changes"])
    _same(_stored(env["data"], want), want)


def test_lines_import_sheet_paste_and_map(env):
    dlg = UR.RlImportDialog(env["db"], env["writer"])
    env["picks"].append("거래명세서현황.xlsx")
    dlg.choose()
    dlg.sheet_box.setCurrentIndex(0)                                 # 표지 (1줄) → 안내만, 등록할 것 없음
    assert dlg.st.rows == [] and dlg.more.text() == R.RL_EMPTY and not dlg.table.isVisibleTo(dlg)
    h0 = _hash(env["data"])
    assert not dlg.apply() and env["boxes"][-1][2] == "등록할 내역이 없습니다" and _hash(env["data"]) == h0
    dlg.sheet_box.setCurrentIndex(1)
    dlg.combos["sup"].setCurrentIndex(0)                              # 협력사 열을 (없음) 으로 → 필수 열 안내
    w = _gold("rl", file="거래명세서현황.xlsx", map=[["sup", None]])
    assert [_ws(x) for x in R.rl_view(env["db"], dlg.st)["lines"]] == w["view"]["lines"] and "협력사 열을 고르세요" in dlg.banner.text()
    dlg.paste.setPlainText(SETS["입고"]["plan"]["rl"][16]["paste"])     # 붙여넣기
    w = SETS["입고"]["out"]["rl"][16]
    assert dlg.st.name == "붙여넣기" and dlg.st.hdr == w["view"]["rl"]["hdr"] and dlg.st.map == w["view"]["rl"]["map"]
    dlg.paste.setPlainText(SETS["입고"]["plan"]["rl"][22]["paste"])     # 모르는 협력사 8곳
    assert "이 줄들은 건너뜁니다" in dlg.banner.text()
    dlg.add_sup.setChecked(True)
    assert "새로 추가해서 등록합니다." in dlg.banner.text()


@pytest.mark.parametrize("fname, msg", [("망가짐.xlsx", "xlsx 형식이 아닙니다"), ("구버전.xls", "구버전 .xls"), ("통합문서없음.xlsx", "엑셀 통합문서를 찾을 수 없습니다")])
def test_bad_file_writes_nothing(env, fname, msg):
    h0 = _hash(env["data"])
    for cls in (UR.RlImportDialog, UR.RiImportDialog):
        dlg = cls(env["db"], env["writer"])
        env["picks"].append(fname)
        dlg.choose()
        assert env["boxes"][-1][0] == "warning" and msg in env["boxes"][-1][2]
        assert dlg.st.rows == []
        if cls is UR.RlImportDialog:
            assert not dlg.apply()
        else:
            assert not dlg.ok_btn.isEnabled() and not dlg.commit()
    assert _hash(env["data"]) == h0


def test_doctype_and_huge_file_rejected(env, monkeypatch):
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]><workbook>&a;</workbook>')
    (env["files"] / "dt.xlsx").write_bytes(b.getvalue())
    h0 = _hash(env["data"])
    dlg = UR.RlImportDialog(env["db"], env["writer"])
    env["picks"].append("dt.xlsx")
    dlg.choose()
    assert "DOCTYPE" in env["boxes"][-1][2] and dlg.st.rows == []
    monkeypatch.setattr(X, "MAX_FILE", 100)
    env["picks"].append("거래명세서현황.xlsx")
    dlg.choose()
    assert "너무 큽니다" in env["boxes"][-1][2] and dlg.st.rows == []
    assert _hash(env["data"]) == h0


def test_month_import_confirm_and_commit(env, monkeypatch):
    p = US.SupPage(env["db"], env["writer"], "")
    w = _gold("ri", file="월합계.csv", commit=True, ans=[True])
    dlg = UR.RiImportDialog(env["db"], env["writer"], parent=p, notify=p.note)
    assert dlg.def_month.text() == w["view"]["defMonth"] and [dlg.year.itemData(i) for i in range(dlg.year.count())] == w["view"]["years"]
    env["picks"].append("월합계.csv")
    dlg.file_btn.click()
    assert dlg.name_lab.text() == w["view"]["name"]
    assert (dlg.ok_btn.text(), not dlg.ok_btn.isEnabled()) == tuple(w["view"]["btn"])
    assert len(dlg.map_boxes) == len(w["view"]["cols"]) and [b.currentData() for b in dlg.map_boxes] == [c[1] for c in w["view"]["cols"]]
    assert dlg.table.rowCount() == len(w["view"]["rows"])
    h0 = _hash(env["data"])
    env["ans"].append(False)                                         # 덮어쓰기 물음에서 취소 → 아무것도 쓰지 않음
    assert not dlg.commit() and _hash(env["data"]) == h0
    assert env["asks"][-1][0] == w["cm"]["asked"][0]["title"] and env["asks"][-1][1] == "\n".join(w["cm"]["asked"][0]["items"])
    _ids(monkeypatch, w["cm"]["uids"])
    assert dlg.commit() and dlg.saved
    assert p.status_msg.text() == w["cm"]["offers"][0][1]
    want = want_changes(w["cm"]["changes"])
    _same(_stored(env["data"], want), want)


def test_failed_save_closes_dialog(env, monkeypatch):
    """저장이 일부 거부되면 창을 닫음 — 같은 미리보기로 '더하기' 를 다시 눌러 저장된 달에 또 더하지 않게 (검토 지적)."""
    dlg = UR.RiImportDialog(env["db"], env["writer"])
    env["picks"].append("월합계.csv")
    dlg.file_btn.click()
    dlg.mode.setCurrentIndex(1)                                      # 더하기
    assert dlg.st.mode == "add" and dlg.ok_btn.isEnabled()
    monkeypatch.setattr(UR, "save_changes", lambda db, w, ch, main=None: (False, "규칙에 맞지 않음", []))
    assert dlg.commit() is False
    assert dlg.saved and dlg.result() == QDialog.Accepted
    assert env["boxes"][-1][0] == "critical" and "창을 닫습니다" in env["boxes"][-1][2]


def test_month_import_options_and_template(env):
    dlg = UR.RiImportDialog(env["db"], env["writer"])
    env["picks"].append("가로형.xlsx")
    dlg.choose()
    w = _gold("ri", file="가로형.xlsx")
    assert dlg.st.map == w["view"]["ri"]["map"] and "가로형" in dlg.sec.text()
    dlg.year.setCurrentIndex(1)                                      # 작년 → 다시 읽음 (월 열이 작년으로)
    w2 = SETS["입고"]["out"]["ri"][16]
    assert dlg.st.year == "2025" and dlg.st.map == w2["view"]["ri"]["map"]
    dlg.mode.setCurrentIndex(1)
    dlg.add_sup.setChecked(True)
    assert dlg.st.mode == "add" and dlg.st.add_sup
    dlg.map_boxes[0].setCurrentIndex(0)                              # 협력사 열을 무시 → 안내 · 단추 끔
    assert "협력사명·협력사코드·품번" in dlg.badges.text() and not dlg.ok_btn.isEnabled()
    dlg.paste.setPlainText("협력사\n")
    dlg.read_paste()
    assert env["boxes"][-1][2] == R.RI_FEW
    dlg.tpl_btn.click()
    t = SETS["입고"]["out"]["exp"][3]["files"][0]
    assert env["saves"][-1] == t[0] and (env["tmp"] / t[0]).read_bytes() == base64.b64decode(t[1])


def test_edit_from_overview_and_save(env, monkeypatch):
    p = US.SupPage(env["db"], env["writer"], "")
    opened = []
    real = UR.ReceiptsDialog

    def spy(*a, **k):
        d = real(*a, **k)
        opened.append(d)
        return d
    monkeypatch.setattr(UR, "ReceiptsDialog", spy)
    p.rcv_tog.click()
    p.year_box.setCurrentIndex(p.year_box.findData("2026"))
    p.rcv.cellClicked.emit(0, 10)                                    # 10월 칸
    assert opened and opened[-1].cur_month == "2026-10"
    w = _gold("edit", month="2026-10", vals={"sB": "", "s1": ""}, save=True, ans=[True])
    d = real(env["db"], env["writer"], "2026-10", parent=p, notify=p.note)
    for sid, v in w["c"]["vals"].items():
        d.edits[sid].setText(v)
    h0 = _hash(env["data"])
    env["ans"].append(False)
    assert not d.save() and _hash(env["data"]) == h0
    assert env["asks"][-1][0] == "입고수량을 삭제할까요?"
    _ids(monkeypatch, w["sv"]["uids"])
    assert d.save()
    assert p.status_msg.text() == "2026-10 입고수량 저장됨"
    want = want_changes(w["sv"]["changes"])
    _same(_stored(env["data"], want), want)


def test_edit_month_change_asks(env):
    d = UR.ReceiptsDialog(env["db"], env["writer"], "2026-10")
    d.edits["sB"].setText("1")
    d.month.setText("2026-09")
    env["ans"].append(False)
    d._month_changed()
    assert d.cur_month == "2026-10" and d.month.text() == "2026-10"
    d.month.setText("2026-09")
    d._month_changed()
    assert d.cur_month == "2026-09" and d.edits["sA"].text() == "11000"
    d.month.setText("2026-1")
    assert not d.save() and env["boxes"][-1][2] == "대상월을 선택하세요"


def test_readonly_disables_writes(env):
    p = US.SupPage(env["db"], env["writer"], "다른 사람이 쓰는 중")
    assert not p.btn_rl.isEnabled() and not p.btn_ri.isEnabled() and not p.btn_ed.isEnabled() and p.btn_x.isEnabled()
    dlg = UR.RlImportDialog(env["db"], env["writer"], readonly_reason="보기 전용 DB")
    assert not dlg.ok_btn.isEnabled()
    env["picks"].append("거래명세서현황.xlsx")
    dlg.choose()
    h0 = _hash(env["data"])
    assert not dlg.apply() and _hash(env["data"]) == h0


def test_lines_card_filters_and_defect_link(env):
    navs = []
    p = US.SupPage(env["db"], env["writer"], "", nav=lambda k, f: navs.append((k, f)))
    w = SETS["입고"]["out"]["card"][1]
    assert _ws(p.rl_head.text()) == w["sum"] and p.rl_m.currentData() == w["st"]["m"]
    p.rl_m.setCurrentIndex(0)                                        # 전체 기간
    w = SETS["입고"]["out"]["card"][2]
    assert p.lf.m == "all" and _ws(p.rl_head.text()) == w["sum"] and p.lines.rowCount() == len(w["rows"])
    r = next(i for i, x in enumerate(w["rows"]) if x["link"])
    p.lines.cellClicked.emit(r, 10)
    assert navs == [("defect", {"q": p.line_rows[r]["partNo"], "from": "", "to": "", "keep": True})]
    p.rl_q.setText("없는말")
    assert p.lines.rowCount() == 1 and p.lines.columnSpan(0, 0) == 11


def test_exports_same_bytes(env):
    p = US.SupPage(env["db"], env["writer"], "")
    h0 = _hash(env["data"])
    assert p.export_sup()
    t = SETS["입고"]["out"]["exp"][0]["files"][0]
    assert env["saves"][-1] == t[0] and (env["tmp"] / t[0]).read_bytes() == base64.b64decode(t[1])
    assert p.export_lines()
    t = SETS["입고"]["out"]["exp"][2]["files"][0]
    assert env["saves"][-1] == t[0] and (env["tmp"] / t[0]).read_bytes() == base64.b64decode(t[1])
    assert _hash(env["data"]) == h0


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty_card(env):
    p = US.SupPage(env["db"], env["writer"], "")
    p.show_view("rl")
    assert p.rl_empty.isVisibleTo(p) and p.rl_empty.text() == R.RL_CARD_EMPTY and not p.lines.isVisibleTo(p)
    d = UR.ReceiptsDialog(env["db"], env["writer"], "")
    assert d.table.rowCount() == 1 and "협력사가 없습니다." in d.table.item(0, 0).data(US.HTML_ROLE)



def test_defects_keep_filter(env):
    """'불량 N' 의 거르기 (keep): 기간 · 검색만 바꾸고 협력사 등 다른 거르기는 그대로 (v6 state.df={...state.df, q, from:'', to:''})."""
    from qis.ui.pages.defects import DefectsPage
    d = DefectsPage(env["db"], env["writer"], "")
    d.sup.setCurrentIndex(1)
    sup = d.sup.currentData()
    d.d_from.set_iso("2026-01-01")
    d.apply_filter({"q": "QP-1", "from": "", "to": "", "keep": True})
    assert d.q.text() == "QP-1" and d.d_from.iso() == "" and d.sup.currentData() == sup
    d.apply_filter({"from": "2026-12-01", "to": "2026-12-15"})         # 대시보드 거르기는 그대로 모두 풂
    assert d.q.text() == "" and d.sup.currentData() in ("", None)


def test_line_defect_button(env, monkeypatch):
    """입고 줄의 '불량 등록' (v6 rcvDefect) — 수입검사 · 품번 · 입고 건을 채운 불량 창, 저장하면 실제 qis.db 에 그 입고 건과 연결된 불량."""
    from qis.ui.pages import defect_form as UD
    db, data = env["db"], env["data"]
    seen = []

    def run(dlg):
        seen.append(dlg)
        dlg._set("qty", "2")
        dlg._set("type", "치수")
        assert dlg.save()
        return 1
    monkeypatch.setattr(UD.DefectForm, "exec", run)
    p = US.SupPage(db, env["writer"], "")
    p.rl_m.setCurrentIndex(0)                                        # 전체 기간
    r = next(i for i, x in enumerate(p.line_rows) if x["id"] == "L2")
    box = p.lines.cellWidget(r, len(R.RL_HEAD))
    b = next(w for w in box.findChildren(UD.QPushButton) if w.text() == "불량 등록")
    assert b.objectName() == "primary" and b.isEnabled()             # 불합격 줄은 눈에 띄게
    ok = next(i for i, x in enumerate(p.line_rows) if x["id"] == "L1")
    assert next(w for w in p.lines.cellWidget(ok, len(R.RL_HEAD)).findChildren(UD.QPushButton)).objectName() == ""
    n0, d0 = len(db.c["defects"]), p.line_rows[r]["dcnt"]
    b.click()
    f = seen[0].form
    assert f.values["source"] == "수입검사" and f.values["partNo"] == "RP-100" and f.rcv_id == "L2"
    assert f.values["delivDate"] == "2026-11-21" and f.values["supplierId"] == "sA"
    did = seen[0].saved_id
    rec = _rec(data, "defects", did)
    assert rec["rcvId"] == "L2" and rec["partNo"] == "RP-100" and rec["source"] == "수입검사" and len(db.c["defects"]) == n0 + 1
    r = next(i for i, x in enumerate(p.line_rows) if x["id"] == "L2")    # 다시 그린 표: 불량 수가 하나 늘어남
    assert p.line_rows[r]["dcnt"] == d0 + 1


def test_line_defect_button_readonly(env):
    p = US.SupPage(env["db"], env["writer"], "다른 사람이 쓰는 중")
    h0 = _hash(env["data"])
    box = p.lines.cellWidget(0, len(R.RL_HEAD))
    assert box is not None and not any(w.isEnabled() for w in box.findChildren(US.QPushButton))
    assert not p.rcv_defect(p.line_rows[0]["id"]) and _hash(env["data"]) == h0
    assert not US.SupPage(env["db"], None, "").rcv_defect(p.line_rows[0]["id"])


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    row = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(row[0]) if row else None
