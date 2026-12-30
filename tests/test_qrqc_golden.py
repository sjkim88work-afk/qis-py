"""신속대응 골든 — v6.1 의 목록 (renderQrqc · 윗줄 · 회의록 · 오늘 챙길 일) 과 등록 · 상세 창 (editQrqc · saveQrqc · qqShow · 항목 적기 ·
기록 · 삭제 · 불량 등록 · 이슈 처리 방향 '신속대응') 이 이 프로그램 (qis/domain/qrqc.py · qrqc_form.py) 과 같은지.

목록: 무작위 신속대응 두 묶음을 읽어 (v6 qqNorm 과 같은 정리) 거르기마다 순서, 모든 줄의 칸 글 · 배지 · 풍선 도움말 · 늦은 줄, 윗줄,
건마다 진행현황 · 봉쇄 미완료 · 다음 계획일 · 기록 수 · 화면 상태, 회의록 글, '오늘 챙길 일' 을 비교한다.
창: 장면(tests/qrqc_cases.py)의 조작을 그대로 돌려 창의 처음 칸 값, 상세 창에 보이는 것, 항목 칸, 물음, 안내, 불량 창의 처음 칸 값,
서버로 보내는 묶음 (빈 값끼리의 차이는 뺌, 지운 기록은 None) 을 비교. 새 기록의 번호는 골든의 번호를 그대로 씀 (v6 은 무작위).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qrqc_cases import CASES
from qis.domain import Db
from qis.domain import defect_form as DF
from qis.domain import logs as G
from qis.domain import qrqc as Q
from qis.domain import qrqc_form as QF
from qis.domain.js import js_str
from qis.write.writer import diff

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험

GOLD = json.loads((Path(__file__).parent / "golden" / "qrqc_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in GOLD["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in GOLD["base"]}
NOW, NOW_MIN = GOLD["now"], GOLD["nowMin"]


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _lines(t) -> list[str]:
    return [x for x in (_ws(y) for y in str(t or "").split("\n")) if x]


# ---- 목록 ----
def row_cells(r: dict) -> tuple[list[str], list, list[str], list[bool]]:
    """도메인의 한 줄 → v6 칸 글 (칸 안의 <br> 은 줄바꿈, 꼬리표 뒤는 띄어 씀) · 배지 · 풍선 도움말 · 늦은 날짜."""
    act = _lines(r["action"])
    if r["logs"]:
        act = act[:-1] + [_ws((act[-1] if act else "") + f" 기록 {r['logs']}건")]
    cells = ["\n".join(_lines(Q.qq_sn(r["ov"]))), "\n".join(_lines(r["no"]) + (["재발"] if r["recur"] else [])), _ws(r["date"]),
             "\n".join(_lines(r["part"]) + _lines(r["sub"])), _ws(r["line"]), "\n".join(_lines(r["issue"])),
             *[_ws(f"{Q.qq_sn(c['s'])} {c['date']}") for c in r["cells"]],
             "\n".join(_lines(r["owner"]) + _lines(r["dept"])), "\n".join(act), _ws(r["fc"])]
    badges = [[[Q.QQ_SCLS[r["ov"]], Q.qq_sn(r["ov"]), r["ov_tip"]]], [["bad", "재발", ""]] if r["recur"] else [], [], [], [], [],
              *[[[Q.QQ_SCLS[c["s"]], Q.qq_sn(c["s"]), ""]] for c in r["cells"]], [], [], []]
    tips = [""] * 6 + [c["tip"] for c in r["cells"]] + [""] * 3
    late = [False] * 6 + [c["late"] for c in r["cells"]] + [False] * 3
    return cells, badges, tips, late


@pytest.mark.parametrize("n", range(len(GOLD["lists"])), ids=[s["name"] for s in GOLD["lists"]])
def test_list_same_as_v6(n):
    S = GOLD["lists"][n]
    want = S["out"]
    db = Db.from_records(S["records"], today=GOLD["today"], now=NOW)
    assert json.loads(json.dumps(db.c["qrqcs"], ensure_ascii=False)) == want["stored"]          # 읽을 때의 정리 (qqNorm)
    for w in want["filt"]:
        f = Q.QqFilter(**{"status": "", **w["f"]})
        assert [r["id"] for r in Q.filter_qrqcs(db, f)] == w["ids"], w["f"]
        if not w["ids"]:
            assert w["empty"] == Q.empty_text(db, ro=False)
    assert [r["id"] for r in Q.filter_qrqcs(db, Q.QqFilter(status=""))] == want["ord"]      # 마지막으로 그린 거르기 (전체)
    rows = {r["id"]: r for r in Q.filter_qrqcs(db, Q.QqFilter(status=""))}
    for wr in want["rows"]:
        cells, badges, tips, late = row_cells(Q.row(db, rows[wr["id"]]))
        assert cells == wr["cells"], wr["id"]
        assert badges == wr["badges"], wr["id"]
        assert tips == wr["tips"] and late == wr["lateD"], wr["id"]
        assert Q.row(db, rows[wr["id"]])["late"] == wr["late"]
    assert [{k: str(x[k]) if k == "v" else x[k] for k in ("l", "v", "s", "cls")} for x in Q.kpis(db)] == want["kpis"]
    per = [{"id": r["id"], "ov": Q.qq_overall(db, r), "done": Q.qq_done(r), "cont": Q.qq_cont_wait(r), "next": Q.qq_next(r), "logN": Q.qq_log_n(r),
            "shown": [Q.qq_shown(db, r, c) for c in Q.QQ_CRIT], "title": Q.qq_title(r), "files": len(Q.qq_file_ids(r))} for r in db.c["qrqcs"]]
    assert per == want["per"]
    assert [{k: x[k] for k in ("tag", "id", "k", "link", "text")} for x in Q.dash_items(db)] == want["dash"]
    assert Q.minutes(db) == want["minutes"]
    assert Q.qq_red_n(db) == want["redN"]


def test_list_golden_covers():
    out = [s["out"] for s in GOLD["lists"]]
    ov = {p["ov"] for o in out for p in o["per"]}
    assert ov == {"R", "Y", "G"} and any(p["cont"] for o in out for p in o["per"]) and any(o["dash"] for o in out)
    assert any(not w["ids"] for o in out for w in o["filt"])
    for sec in ("■ 신규 (최근 2일)\n", "■ R 항목 · 계획일 초과\n", "■ 오늘 조치 · 진행 기록\n"):           # 회의록 세 부분 모두 내용이 있는 묶음이 있음
        assert any(not o["minutes"].split(sec)[1].startswith("(없음)") for o in out), sec


# ---- 창 ----
def db0() -> Db:
    return Db.from_records(GOLD["base"], today=GOLD["today"], now=NOW)


def apply(db: Db, changes, acc: dict) -> None:
    for c, i, d in changes:
        if d is None:
            db.remove(c, i)
        else:
            db.put(c, d, i)
        acc[(c, i)] = d
    db.changed()


def real(items: dict) -> dict:
    return {k: d for k, d in items.items() if d is None or BASE.get(k) is None or diff(BASE[k], d)}


def form_snap(db: Db, f: QF.QqForm) -> dict:
    v = {k: f.values[k] for k in ("date", "partNo", "part", "model", "line", "recur", "dept", "owner", "issue", "action", "fc", "ac", "cc", "issueId")}
    r = db.by_id("qrqcs", f.rid) if f.rid else None
    v.update(recurs=f.lists["recur"], issues=[list(x) for x in f.lists["issues"]], lines=f.lists["lines"], depts=f.lists["depts"],
             title=f"{r['no']} 기본 정보 수정" if r else "신속대응 등록", foot=["취소", "저장" if r else "저장하고 항목 · 기록으로"])
    return v


def view_snap(db: Db, rid: str, draft) -> dict:
    order = [r["id"] for r in Q.filter_qrqcs(db, Q.QqFilter())]
    d = QF.detail(db, rid, order)
    head = [d["no"], Q.qq_sn(d["ov"])] + (["재발"] if d["recur"] else []) + [d["part"]]
    kv = []
    for a, b, c, cls in d["kv"]:
        kv.append([a, _ws(b)] + ([_ws(c)] if c else []))
    if d["defects"]:
        kv.append(["불량", _ws("".join(x[1] for x in d["defects"]))])
    book = G.open_book(db, "qrqc", rid)
    logs = [{"when": G.lg_when(x), "kind": _ws(js_str(x.get("kind")) if x.get("kind") is not None else ""),
             "text": _ws(str(x.get("text") or "").replace("\n", "")), "acts": x.get("_i") is not None and not x.get("sys")} for x in G.entries(db, book)]
    cards = [[_ws(f"{c['title']}{Q.qq_sn(c['s'])}"), _ws(f"계획 {c['plan']}" + (" · 초과" if c["over"] else "") + (f" · 완료 {c['done']}" if c["done"] else "")),
              _ws(c["note"]) or "상세내용 없음", _ws(c["meta"])] for c in d["cards"]]
    return {
        "title": d["title"], "head": [_ws(h) for h in head if _ws(h) or h == d["part"]], "kv": kv,
        "issue": _ws("문제내용" + d["issue"].replace("\n", "")) if d["issue"] else "",
        "action": _ws("조치사항" + d["action"].replace("\n", "")) if d["action"] else "",
        "cards": cards, "editor": draft is not None and draft.rid == rid,
        "foot": ["삭제"] + (["▲ 이전"] if d["prev"] else []) + (["▼ 다음"] if d["next"] else []) + ["불량 등록", "기본 정보 수정", "닫기", "저장"],
        "logs": logs,
    }


def new_logs(want_changes, coll: str, rid: str) -> list[str]:
    known = {x.get("id") for x in (BASE.get((coll, rid)) or {}).get("logs") or []}
    for c in want_changes:
        if c["coll"] == coll and c["id"] == rid and c["data"]:
            return [x["id"] for x in c["data"].get("logs") or [] if x["id"] not in known]
    return []


def new_qrqc(want_changes) -> dict | None:
    return next((c for c in want_changes if c["coll"] == "qrqcs" and ("qrqcs", c["id"]) not in BASE and c["data"]), None)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_qrqc_form_same_as_v6(case):
    want = BY[case["name"]]
    db, acc = db0(), {}
    T, O, L, A, forms, views, drafts, dforms = [], [], [], [], [], [], [], []
    form = cur = draft = dform = None
    nq = new_qrqc(want["changes"])
    for op in case["ops"]:
        k = op[0]
        if k in ("new", "edit", "issRoute"):
            pre = QF.issue_preset(db, op[1]) if k == "issRoute" else None
            form = QF.open_form(db, op[1] if k == "edit" else None, pre)
            forms.append(form_snap(db, form))
        elif k == "set":
            form.values[op[1]] = op[2]
        elif k == "partFill":
            form.values["partNo"] = op[1]
            QF.part_fill(db, form)
        elif k == "save":
            err = QF.check(db, form)
            if err:
                T.append(err)
                continue
            if form.rid:
                ids = new_logs(want["changes"], "qrqcs", form.rid)
            else:
                ql = [x["id"] for x in nq["data"]["logs"]]
                iid = form.values.get("issueId")
                ids = [nq["id"], ql[0], *(new_logs(want["changes"], "issues", iid) if iid else []), *ql[1:]]
            b = QF.save_qrqc(db, form, now=NOW, now_min=NOW_MIN, ids=ids)
            assert not b.error, b.error
            apply(db, b.changes, acc)
            if b.message:
                T.append(b.message)
            cur = b.record["id"]
            form = None
        elif k == "open":
            if op[1]:
                if op[1] != cur:
                    draft = None
                cur = op[1]
            views.append(view_snap(db, cur, draft))
        elif k == "pick":
            draft = QF.crit_draft(db, cur, op[1])
            drafts.append({"k": draft.k, "s": draft.s, "done": draft.done, "checker": draft.checker, "note": draft.note, "dirty": draft.dirty})
        elif k == "cset":
            QF.crit_set(db, draft, op[1], op[2])
            drafts.append({"k": draft.k, "s": draft.s, "done": draft.done, "checker": draft.checker, "note": draft.note, "dirty": draft.dirty})
        elif k in ("csave", "saveAll"):
            if k == "saveAll" and not (draft and draft.dirty):
                T.append("저장했습니다")
                continue
            b = QF.crit_save(db, draft, now=NOW, now_min=NOW_MIN, new_id=(new_logs(want["changes"], "qrqcs", cur) or [None])[0])
            if b.error:
                T.append(b.error)
                continue
            apply(db, b.changes, acc)
            T.append(b.message if k == "csave" else "저장했습니다")
            draft = None
        elif k == "log":
            book = G.open_book(db, "qrqc", cur)
            d = G.draft_defaults(db, "qrqc", NOW_MIN)
            v = {**d, **op[1]}
            assert {"date": d["date"], "band": d["band"], "time": d["time"], "kind": d["kind"], "kinds": G.kinds_of(db, "qrqc")} == want["logDraft"]
            b = G.add_log(db, book, v["date"], v["band"], v["time"], v["kind"], v["party"], v["method"], v["text"], v["result"], now=NOW,
                          new_id=(new_logs(want["changes"], "qrqcs", cur) or [None])[0])
            assert not b.error, b.error
            apply(db, b.changes, acc)
            T.append(b.message)
        elif k == "logEdit":
            book = G.open_book(db, "qrqc", cur)
            i = next(n for n, x in enumerate(book.own) if x.get("id") == op[1])
            v = G.edit_defaults(book.own[i])
            b = G.edit_log(db, book, i, v["date"], v["band"], v["time"], v["kind"], v["party"], v["method"], op[2], v["result"], reason=op[3], now=NOW)
            if b.error:
                T.append(b.error)
                continue
            apply(db, b.changes, acc)
            T.append(b.message)
        elif k == "del":
            q = QF.delete_info(db, cur)
            A.append({"title": q["title"], "msg": "", "items": q["items"], "ok": ""})
            if not op[1]:
                continue
            b = QF.delete_qrqc(db, cur, now=NOW)
            apply(db, b.changes, acc)
            O.append(b.message)
            L.append("되돌리기")
        elif k == "todef":
            dform = DF.open_form(db, None, QF.defect_preset(db, cur))
            dforms.append({kk: dform.values.get(kk) for kk in ("date", "source", "partNo", "partName", "supplierId", "model", "qty", "desc",
                                                               "containment", "owner", "resp", "type")})
        elif k == "dset":
            DF.set_value(db, dform, op[1], op[2])
        elif k == "dsave":
            nid = next(c["id"] for c in want["changes"] if c["coll"] == "defects" and ("defects", c["id"]) not in BASE)
            b = DF.build(db, dform, now=NOW, new_id=nid)
            r = db.by_id("qrqcs", cur)
            ids = new_logs(want["changes"], "qrqcs", cur) + (new_logs(want["changes"], "issues", r["issueId"]) if r.get("issueId") else [])
            b = QF.link_defect(db, b, cur, now=NOW, now_min=NOW_MIN, new_ids=ids)
            apply(db, b.changes, acc)
            T.append(b.message)
            if b.action:
                O.append(b.offer)
                L.append(b.action)
    assert forms == want["forms"]
    assert dforms == want["dforms"]
    assert drafts == want["drafts"]
    assert len(views) == len(want["views"])
    for a, b in zip(views, want["views"]):
        for key in b:
            assert a[key] == b[key], (key, a[key], b[key])
    assert A == want["asked"]
    assert T == want["toasts"]
    assert O == want["offers"] and L == want["offerLabels"]
    w = real({(c["coll"], c["id"]): c["data"] for c in want["changes"]})
    g = real(acc)
    assert sorted(g, key=str) == sorted(w, key=str)
    for key in w:
        assert g[key] == w[key], key


def test_golden_covers():
    cs = GOLD["cases"]
    assert sum(1 for c in cs if c["changes"]) >= 12
    assert any("FAR 요청" in c["offerLabels"] for c in cs) and any("되돌리기" in c["offerLabels"] for c in cs)
    assert any(v["editor"] for c in cs for v in c["views"]) and any(c["dforms"] for c in cs) and any(c["drafts"] for c in cs)
    assert any("▲ 이전" in v["foot"] for c in cs for v in c["views"]) and any("▼ 다음" in v["foot"] for c in cs for v in c["views"])


def test_qq_norm_js_falsy():
    """검토 요구 (PR #20): v6 qqNorm 의 `!x || typeof x !== 'object'` 와 같게 — 빈 {} 는 photos 만 더하고, 빈 [] 는 그대로.
    기대값은 qis-desktop 6fe15b7 의 qqNorm 을 node 로 돌린 결과."""
    D = {"s": "R", "done": "", "checker": "", "note": "", "photos": []}
    r = {"crit": {"cont": {}, "rca": [], "act": {"s": "G"}, "ep": "x", "lpa": 0, "ver": True}}
    Q.qq_norm(r)
    assert r["crit"]["cont"] == {"photos": []} and r["crit"]["rca"] == [] and r["crit"]["act"] == {"s": "G", "photos": []}
    assert all(r["crit"][k] == D for k in ("ep", "lpa", "ver", "pfmea", "sw", "ll")) and r["logs"] == []
    r2 = {"crit": [1], "logs": "x"}
    Q.qq_norm(r2)
    assert all(r2["crit"][c["k"]] == D for c in Q.QQ_CRIT) and r2["logs"] == []
