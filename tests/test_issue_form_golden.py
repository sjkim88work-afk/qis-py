"""이슈 등록 · 상세 창 골든 — v6.1 의 editIssue · saveIssue · 상세 창 · 처리 방향(종결 · 불량 등록) · 다시 열기 · 삭제 · 기록 ·
NCR 종결 뒤 '이슈 종결' 안내와 이 프로그램(qis/domain/issue_form.py · logs.py · ncr_form.py)이 같은지.

장면(tests/issue_cases.py)의 조작을 그대로 돌려 비교한다: 창의 처음 칸 값, 물음, 안내 · 단추 글, 상세 창에 보이는 것(머리 · 칸 · 처리 방향 ·
후속 건 · 안내 · 아래 단추 · 기록 줄), 불량 창의 처음 칸 값, 서버로 보내는 묶음 (빈 값끼리의 차이는 뺌, 지운 기록은 None).
새 기록의 번호는 골든의 번호를 그대로 씀 (v6 은 무작위).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from issue_cases import CASES
from qis.domain import Db
from qis.domain import defect_form as DF
from qis.domain import issue_form as IF
from qis.domain import logs as G
from qis.domain import ncr_form as NF
from qis.domain.js import js_str
from qis.write.writer import diff

GOLD = json.loads((Path(__file__).parent / "golden" / "issueform_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in GOLD["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in GOLD["base"]}
NOW, NOW_MIN = GOLD["now"], GOLD["nowMin"]


def db0() -> Db:
    return Db.from_records(GOLD["base"], today=GOLD["today"], now=NOW)


def apply(db: Db, changes, acc: dict) -> None:
    for c, i, d in changes:
        db.put(c, d, i)
        acc[(c, i)] = d
    db.changed()


def real(items: dict) -> dict:
    return {k: d for k, d in items.items() if d is None or BASE.get(k) is None or diff(BASE[k], d)}


def _ws(t: str) -> str:
    return " ".join(str(t).split())


def tidy(t) -> str:
    t = re.sub(r"[ \t]+\n", "\n", str(t or ""))
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def form_snap(f: IF.IssueForm, new: bool) -> dict:
    v = {k: f.values[k] for k in ("title", "source", "loc", "owner", "desc", "partNo", "qty", "urg", "containText")}
    v["shareTo"] = "" if new else None
    v.update(special=f.special, contain=f.contain, date=f.values["date"], band=f.values["band"], time=f.values["time"],
             sources=f.lists["source"], urgs=f.lists["urg"],
             foot=["취소", "저장 (분류는 나중에)", "저장하고 기록 · 분류로"] if new else ["삭제", "취소", "저장"])
    return v


def view_snap(db: Db, iid: str, route: str) -> dict:
    d = IF.detail(db, iid)
    ro = d["closed"]
    r = IF.ROUTE_BY[route]
    head = [d["no"], d["urg"][0]] + (["CC/SC 특별특성"] if d["special"] else []) + [d["status"][0], d["title"]]
    book = G.open_book(db, "issue", iid)
    logs = []
    for x in G.entries(db, book):
        own = x.get("_i") is not None
        src = x.get("src") or (f"수정 {len(x['hist'])}회 · 이력" if x.get("hist") else "")
        logs.append({"when": G.lg_when(x), "kind": _ws(js_str(x.get("kind")) if x.get("kind") is not None else ""), "src": _ws(src),
                     "text": _ws(tidy(x.get("text")).replace("\n", "")), "acts": own and not x.get("sys") and not ro})
    return {
        "head": [_ws(h) for h in head],
        "kv": [[_ws(a), _ws(b)] + ([_ws(c)] if c else []) for a, b, c, _ in d["kv"]],
        "desc": _ws(d["desc"].replace("\n", "")),
        "route": route,
        "routes": [] if ro else [[x["l"], x["w"], x["k"] == route] for x in IF.ROUTES],
        "prev": [] if ro else r["m"],
        "warn": "" if ro or not (route == "close" and d["open"]) else f"진행 중인 후속 건 {len(d['open'])}건 — 종결해도 후속 건은 각자 계속 진행됩니다",
        "cta": "" if ro else r["cta"],
        "follow": [[x["tag"][0], _ws(x["text"])] + [_ws(b[0]) for b in x["badges"]] for x in d["follow"]],
        "note": d["note"] or ("" if d["follow"] else "아직 없습니다 — 처리 방향을 정하면 여기에 이어집니다."),
        "foot": ["삭제"] + (["다시 열기"] if ro else []) + ["수정", "닫기", "저장"],
        "logs": logs,
        "composer": not ro and not book.own,
    }


def new_ids(want_changes, coll: str) -> list[str]:
    """골든 묶음에서 새로 생긴 기록의 번호와 그 기록의 새 기록 번호들."""
    out = []
    for c in want_changes:
        if c["coll"] == coll and (coll, c["id"]) not in BASE and c["data"]:
            out.append(c["id"])
            out += [x["id"] for x in c["data"].get("logs") or []]
    return out


def new_log_ids(want_changes, iid: str) -> list[str]:
    known = {x.get("id") for x in (BASE.get(("issues", iid)) or {}).get("logs") or []}
    for c in want_changes:
        if c["coll"] == "issues" and c["id"] == iid and c["data"]:
            return [x["id"] for x in c["data"].get("logs") or [] if x["id"] not in known]
    return []


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_issue_form_same_as_v6(case):
    want = BY[case["name"]]
    db, acc = db0(), {}
    T, O, L, A, forms, views, dforms = [], [], [], [], [], [], []
    form, cur, route, dform = None, None, "", None
    ids = new_ids(want["changes"], "issues")
    for op in case["ops"]:
        k = op[0]
        if k in ("new", "edit"):
            cur = op[1] if k == "edit" else None
            form = IF.open_form(db, cur, now_min=NOW_MIN)
            forms.append(form_snap(form, k == "new"))
        elif k == "set":
            name, v = op[1], op[2]
            if name == "iatB":
                IF.set_band(form, v, NOW_MIN)
            else:
                form.values[{"iatD": "date", "iatT": "time"}.get(name, name)] = v
        elif k == "chk":
            setattr(form, op[1], op[2])
        elif k == "save":
            answers = list(op[2])
            err = IF.check_issue(db, form)
            if err:
                T.append(err)
                continue
            if IF.needs_confirm(form):
                A.append({"title": IF.URG_MSG[0], "msg": IF.URG_MSG[1], "items": [], "note": "", "ph": "", "label": "", "ok": "그래도 저장"})
                if not answers.pop(0):
                    continue
            b = IF.save_issue(db, form, now=NOW, now_min=NOW_MIN, ids=ids)
            assert not b.error, b.error
            apply(db, b.changes, acc)
            if op[1] != "저장하고 기록 · 분류로" and b.message:      # 수정 저장은 안내 없음 (b.message 가 비어 있음)
                T.append(b.message)
            if op[1] != "저장 (분류는 나중에)":                       # 저장하고 기록 · 분류로 · 수정 저장 → 상세 창
                cur = b.record["id"]
                route = IF.first_route(db, cur, route)
        elif k == "open":
            if op[1]:
                cur = op[1]
                route = IF.first_route(db, cur, route)
            views.append(view_snap(db, cur, route))
        elif k == "route":
            answers = list(op[2])
            route = op[1]
            if op[1] == "close":
                q = IF.close_question(db, cur)
                A.append({"title": q["title"], "msg": q["msg"], "items": q["items"], "note": "", "ph": q["ph"], "label": "종결 사유", "ok": "종결"})
                a = answers.pop(0)
                if a is None or not a.strip():
                    continue
                b = IF.close_issue(db, cur, a, now=NOW, now_min=NOW_MIN, new_id=(new_log_ids(want["changes"], cur) or [None])[0])
                apply(db, b.changes, acc)
                T.append(b.message)
            else:
                pre = IF.defect_preset(db, cur)
                dform = DF.open_form(db, None, pre)
                i = db.by_id("issues", cur)
                dforms.append({**{kk: dform.values.get(kk) for kk in ("date", "source", "partNo", "partName", "supplierId", "model", "qty", "desc",
                                                                       "containment", "owner", "resp", "type")},
                               "special": bool(dform.sev.get("special")),
                               "banner": f"이슈 {i['no']} {i['title']} — 이슈 내용 · 사진을 채웠습니다. 불량 유형 · 처리를 확인하고 저장하세요"})
        elif k == "dset":
            DF.set_value(db, dform, op[1], op[2])
        elif k == "dsave":
            nid = next(c["id"] for c in want["changes"] if c["coll"] == "defects" and ("defects", c["id"]) not in BASE)
            b = DF.build(db, dform, now=NOW, new_id=nid)
            b = IF.link_defect(db, b, cur, now=NOW, now_min=NOW_MIN, new_id=new_log_ids(want["changes"], cur)[-1])
            apply(db, b.changes, acc)
            T.append(b.message)
            if b.action:
                O.append(b.offer)
                L.append(b.action)
        elif k == "reopen":
            A.append({"title": f"{db.by_id('issues', cur)['no']} 이슈를 다시 열까요?", "msg": "", "items": [], "note": "", "ph": "예: 동일 현상 재발",
                      "label": "다시 여는 사유", "ok": "다시 열기"})
            b = IF.reopen_issue(db, cur, op[1], now=NOW, now_min=NOW_MIN, new_id=new_log_ids(want["changes"], cur)[0])
            apply(db, b.changes, acc)
        elif k == "del":
            q = IF.delete_info(db, cur)
            A.append({"title": q["title"], "msg": "", "items": q["items"], "note": q["note"], "ph": "", "label": "", "ok": ""})
            if not op[1]:
                continue
            b = IF.delete_issue(db, cur, now=NOW)
            apply(db, b.changes, acc)
            O.append(b.message)
            L.append("되돌리기")
        elif k == "log":
            book = G.open_book(db, "issue", cur)
            d = G.draft_defaults(db, "issue", NOW_MIN)
            v = {**d, **op[1]}
            ld = {"date": d["date"], "band": d["band"], "time": d["time"], "kind": d["kind"], "kinds": G.kinds_of(db, "issue")}
            assert ld == want["logDraft"]
            b = G.add_log(db, book, v["date"], v["band"], v["time"], v["kind"], v["party"], v["method"], v["text"], v["result"], now=NOW,
                          new_id=(new_log_ids(want["changes"], cur) or [None])[0])
            if b.error:
                T.append(b.error)
                continue
            apply(db, b.changes, acc)
            T.append(b.message)
        elif k == "logEdit":
            book = G.open_book(db, "issue", cur)
            i = next(n for n, x in enumerate(book.own) if x.get("id") == op[1])
            v = G.edit_defaults(book.own[i])
            v["text"] = op[2]
            b = G.edit_log(db, book, i, v["date"], v["band"], v["time"], v["kind"], v["party"], v["method"], v["text"], v["result"],
                           reason=op[3], now=NOW)
            assert not b.error, b.error
            apply(db, b.changes, acc)
            T.append(b.message)
        elif k == "ncrClose":
            f = NF.open_ncr(db, op[1], mode="verify")
            NF.set_value(db, f, "verifyDate", GOLD["today"])
            NF.set_value(db, f, "verifyResult", "유효")
            s = NF.save_ncr(db, f, now=NOW)
            assert not s.error, s.error
            apply(db, s.changes, acc)
            T.append(s.message)
            O += s.notes
            if s.follow:
                L.append(s.follow[2])
    assert forms == want["forms"]
    assert dforms == want["dforms"]
    for a, b in zip(views, want["views"]):
        for key in b:
            assert a[key] == b[key], (key, a[key], b[key])
    assert len(views) == len(want["views"])
    assert A == want["asked"]
    assert T == want["toasts"]
    assert O == want["offers"] and L == want["offerLabels"]
    w = real({(c["coll"], c["id"]): c["data"] for c in want["changes"]})
    g = real(acc)
    assert sorted(g) == sorted(w)
    for key in w:
        assert g[key] == w[key], key


def test_golden_covers():
    cs = GOLD["cases"]
    assert sum(1 for c in cs if c["changes"]) >= 14
    assert any("이슈 종결" in c["offerLabels"] for c in cs) and any("FAR 요청" in c["offerLabels"] for c in cs)
    asked = [a["title"] for c in cs for a in c["asked"]]
    for t in ("이슈를 종결할까요?", "이슈를 다시 열까요?", "삭제할까요?", "즉시 조치(격리) 없이 저장할까요?"):
        assert any(t in a for a in asked), t
    assert any(v["follow"] for c in cs for v in c["views"]) and any(c["dforms"] for c in cs)
