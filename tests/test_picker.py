"""검색형 선택 목록 (v6 core/25-picker.js) — v6.1 과 같은 항목 · 순서 · 강조 · 안내, 그리고 화면 동작.

골든: tests/golden/picker_v61.json (tools/make_picker_golden.py) — 부품 · 완성품 · 불량 부품 (완성품 구성품 먼저) 28장면.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLineEdit

from qis.domain import Db
from qis.domain import picker as P
from qis.ui.picker import Picker, part_picker

G = json.loads((Path(__file__).parent / "golden" / "picker_v61.json").read_text(encoding="utf-8"))


def _db() -> Db:
    return Db.from_records(G["records"], today=G["today"])


@pytest.mark.parametrize("c", G["cases"], ids=[f"{i}-{c['src']}-{c['q']}" for i, c in enumerate(G["cases"])])
def test_same_as_v6(c):
    db = _db()
    src = {"parts": lambda: P.parts(db), "fg": lambda: P.fgs(db), "dparts": lambda: P.dparts(db, c.get("fg", ""))}[c["src"]]()
    r = P.pick(src, c["q"])
    assert [{"v": x["v"], "t": x["t"], "s": x["s"]} for x in r["items"]] == c["items"]
    assert r["idx"] == c["idx"] and r["foot"] == c["foot"]
    if r["items"]:
        assert [{"i": i, "ac": i == r["idx"], "b": P.hi_txt(x["t"], r["mark"]), "s": P.hi_txt(x["s"], r["mark"]) or "&nbsp;"}
                for i, x in enumerate(r["items"])] == c["rows"]
    else:
        assert [{"empty": r["empty"]}] == c["rows"]


def _key(w, k):
    QApplication.sendEvent(w, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))     # 이벤트 거르개를 거침 (실제 키와 같음)


def test_widget_keys_and_pick(qapp):
    db = _db()
    e = QLineEdit()
    pk = part_picker(e, db)
    got = []
    pk.picked.connect(got.append)
    e.setText("alpha")
    e.textEdited.emit("alpha")                                       # 글을 바꾸면 열림 — 품명으로도 찾음
    assert pk.is_open() and pk.list.count() == 1 and pk.res["items"][0]["v"] == "AB-2"
    assert pk.foot.text() == "38개 중 1개 · ↑↓ 이동 · Enter 선택 · Esc 닫기"
    assert pk.list.currentRow() == -1
    _key(e, Qt.Key_Down)
    assert pk.list.currentRow() == 0
    _key(e, Qt.Key_Return)
    assert got == ["AB-2"] and e.text() == "AB-2" and not pk.is_open()
    e.textEdited.emit("AB-2")                                        # 같은 값이면 그 줄을 고른 채로 엶
    assert pk.is_open() and pk.list.currentRow() == 0 and pk.list.count() == 38
    _key(e, Qt.Key_Up)
    assert pk.list.currentRow() == 37                                 # v6 (idx − 1 + n) % n
    _key(e, Qt.Key_Escape)
    assert not pk.is_open() and got == ["AB-2"]
    _key(e, Qt.Key_Down)                                             # 닫혀 있으면 ↓ 로 엶
    assert pk.is_open()
    e.setText("없는말")
    pk.open()
    assert pk.list.count() == 1 and pk.res["items"] == [] and pk.res["empty"].startswith("일치하는 부품이 없습니다")
    _key(e, Qt.Key_Return)                                           # 고른 줄이 없으면 닫기만 (입력한 번호 그대로)
    assert not pk.is_open() and e.text() == "없는말" and got == ["AB-2"]
    assert pk.choose(0) is False
    assert isinstance(pk, Picker)


def test_defect_form_part_search_fills(qapp, monkeypatch):
    """불량 창 품번 칸: 품명으로 찾아 고르면 v6 onPartNo 처럼 품명 · 차종 · 협력사가 채워짐."""
    from qis.ui.pages import defect_form as UF
    db = _db()
    f = UF.DefectForm(db, None, None)
    pn = f.w["partNo"]
    pn.setText("부품10")
    pn.textEdited.emit("부품10")
    i = next(k for k, x in enumerate(f.pn_pick.res["items"]) if x["v"] == "QP-10")
    assert f.pn_pick.choose(i)
    assert f.form.values["partNo"] == "QP-10" and f.form.values["partName"] == "부품10" and f.w["partName"].text() == "부품10"
    f.w["fgNo"].setText("FG-2")
    f._set("fgNo", "FG-2")
    pn.setText("")
    f.pn_pick.open()                                                 # 완성품을 넣으면 그 구성품이 맨 위 (v6 dparts)
    assert [x["v"] for x in f.pn_pick.res["items"][:3]] == ["QP-2", "QP-3", "ZZ-NEW"]
    f.close()
