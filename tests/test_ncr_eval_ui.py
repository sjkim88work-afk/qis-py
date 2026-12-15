"""대책서 평가 화면(EvalBox) 시험 — 골든 장면의 조작을 화면 부품(단추 · 칸)으로 그대로 하고, 화면에 보이는 것이 v6.1 화면(evViews)과 같은지.

검토 요구 (PR #16): 회차 단추 글, 줄마다 고른 단추 · 점수, 총점, 판정 글(배지 + foot[len(판정):] 나머지), 의견 · 안내 글 · 기준 글.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PySide6.QtGui import QTextDocument

from ncrform_cases import CASES
from qis.domain import Db
from qis.domain import ncr_eval as E
from qis.ui.pages import ncr_form as UF
from test_defect_form_ui import _FakeWriter

G = json.loads((Path(__file__).parent / "golden" / "ncrform_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}
EV = [c for c in CASES if any(op[0] == "evView" for op in c["ops"])]


def plain(html: str) -> str:
    d = QTextDocument()
    d.setHtml(html)
    return d.toPlainText().replace(" ", " ").replace("■ ", "").strip()


def state(dlg) -> dict:
    """화면 부품에서 읽음 (도메인의 view() 를 쓰지 않음)."""
    eb = dlg.evalbox
    w = eb.w
    if "rows" not in w:
        lab = eb.body.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)[0]
        return {"msg": lab.text(), "start": "start" in w}
    tabs = [b.text() for b in w["tabs"]] + [w["resub"].text()] + ([w["del"].text()] if "del" in w else [])
    rows = []
    for r in w["rows"]:
        on = next((i for i, b in enumerate(r["btns"]) if b.isChecked()), -1)
        lt = plain(r["label"].text())
        rows.append({"t": lt.replace("\n", ""), "on": on, "score": plain(r["score"].text()), "ph": r["cm"].placeholderText(), "cm": r["cm"].text(),
                     "must": "필수" in lt})
    rule = plain(w["rule"].text())
    return {"tabs": tabs, "cur": dlg.f.ev_idx, "date": w["date"].iso(), "by": w["by"].currentText(), "rows": rows,
            "total": plain(w["total"].text()), "foot": re.sub(r"\s+", " ", plain(w["foot"].text())), "note": w["note"].text(),
            "rule": rule[len("총점 "):]}


@pytest.mark.parametrize("case", EV, ids=[c["name"] for c in EV])
def test_eval_box_same_as_v6_screen(case, qapp):
    want = BY[case["name"]]["evViews"]
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    dlg, got = None, []
    for op in case["ops"]:
        k = op[0]
        if k == "open":
            dlg = UF.NcrDialog(db, _FakeWriter(), op[1], mode=op[2])
        elif k == "set":
            dlg.set(op[1], op[2])
        elif k == "evAdd":
            (dlg.evalbox.w.get("start") or dlg.evalbox.w["resub"]).click()
        elif k == "evClick":
            i = [it["k"] for it in E.view(db, dlg.f)["rows"]].index(op[1])
            dlg.evalbox.w["rows"][i]["btns"][op[2]].click()
        elif k == "evIdx":
            dlg.evalbox.w["tabs"][op[1]].click()
        elif k == "evCm":
            i = [it["k"] for it in E.view(db, dlg.f)["rows"]].index(op[1])
            dlg.evalbox.w["rows"][i]["cm"].setText(op[2])
            dlg.evalbox.w["rows"][i]["cm"].textEdited.emit(op[2])
        elif k == "evSet":
            w = dlg.evalbox.w[op[1]]
            if op[1] == "date":
                w.set_iso(op[2])
            elif op[1] == "by":
                w.setEditText(op[2])
            else:
                w.setText(op[2])
                w.textEdited.emit(op[2])
        elif k == "evDel":
            dlg.evalbox.ask = lambda t, a=op[1]: a
            dlg.evalbox.w["del"].click()
        elif k == "evView":
            got.append(state(dlg))
    assert len(got) == len(want)
    for g, w in zip(got, want):
        if "msg" in w:
            assert g == w
            continue
        w = {**w, "rows": [{kk: r[kk] for kk in ("t", "on", "score", "ph", "cm", "must")} for r in w["rows"]]}
        assert g == w
