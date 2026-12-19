"""골든 시험 — v6.1 JavaScript 규칙의 결과(tests/golden/rules_v61.json)와 파이썬 규칙의 결과가 같은지.

골든은 tools/make_golden.py 가 v6.1 화면 안에서 규칙 함수를 불러 만든다 (기준일 고정).
여기서는 같은 기록으로 파이썬 규칙을 돌려 칸마다 비교한다. 다르면 어느 기록 · 어느 칸인지 보여 준다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from qis.domain import Db, progress as P, rules as R

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험

GOLD = json.loads((Path(__file__).parent / "golden" / "rules_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


def _norm(v):
    """JSON 을 한 번 거친 모양으로 (튜플 → 목록, 12.0 → 12)."""
    return json.loads(json.dumps(v, ensure_ascii=False))


def _diff(kind, rid, want: dict, got: dict) -> list[str]:
    out = []
    for k in sorted(set(want) | set(got)):
        a, b = _norm(want.get(k)), _norm(got.get(k))
        if a != b:
            out.append(f"{kind} {rid} · {k}: v6={json.dumps(a, ensure_ascii=False)} py={json.dumps(b, ensure_ascii=False)}")
    return out


def _pick(o: dict, ks):
    return {k: o[k] for k in ks if k in o}


def _defect(db: Db, d: dict) -> dict:
    v = R.sev_of(db, d)
    return {
        "norm": _pick(d, ["partNo", "partName", "supplierId", "fgNo", "fgName", "inv", "photos"]),
        "sev": {k: v[k] for k in ("f", "score", "forced", "auto", "grade", "overridden", "resp", "rp", "locked")},
        "stage": R.def_stage(db, d), "stage0": R.def_stage0(db, d),
        "done": R.is_done(db, d) or None,  # v6 의 isDone 은 끝나지 않았으면 undefined
        "invOpen": R.inv_open(db, d), "invInfo": R.inv_info(db, d), "ntfDue": R.ntf_due(db, d),
        "icaLevel": R.ica_level(db, d), "icaNeed": R.ica_need(db, d), "icaVerify": R.ica_verify(db, d),
        "ncrReasons": R.ncr_reasons(db, d), "escAsk": R.esc_ask(d), "stageOf": R.stage_of(d.get("source")),
    }


def _ncr(db: Db, n: dict) -> dict:
    return {
        "norm": _pick(n, ["reqType", "notifyDate", "requestDate", "dueDate"]),
        "status": R.ncr_status(n), "notified": R.ncr_notified(n), "notifyLate": R.notify_late(db, n),
        "closeDate": R.ncr_close_date(n), "flags": R.ncr_flags(db, n), "verify": R.verify_info(db, n),
        "rejects": R.ncr_rejects(db, n), "esc": R.ncr_esc(db, n), "farState": R.far_state(db, n),
        "typeDays": R.ncr_type_days(db, n.get("reqType")),
        "evals": [{"score": R.eval_score(e), "done": R.eval_done(e), "verdict": R.eval_verdict(db, e)} for e in (n.get("evals") or [])],
    }


@pytest.mark.parametrize("name", list(SETS))
def test_same_as_v6(name):
    g = SETS[name]
    db = Db.from_records(g["records"], today=GOLD["today"], sync=False)
    out = g["out"]
    errs = _diff("설정", "-", out["settings"], {k: db.settings.get(k) for k in out["settings"]})
    want_d = {x["id"]: x for x in out["defects"]}
    want_n = {x["id"]: x for x in out["ncrs"]}
    assert [d["id"] for d in db.defects] == list(want_d)
    assert [n["id"] for n in db.ncrs] == list(want_n)
    for d in db.defects:
        w = dict(want_d[d["id"]])
        w.pop("id")
        errs += _diff("불량", d["id"], w, _defect(db, d))
    for n in db.ncrs:
        w = dict(want_n[n["id"]])
        w.pop("id")
        errs += _diff("NCR", n["id"], w, _ncr(db, n))
    assert not errs, f"{len(errs)}건 다름 (앞 30건):\n" + "\n".join(errs[:30])


PROG_KEYS = ("kind", "id", "title", "sub", "sup", "grade", "status", "owner", "last", "next", "flags", "stale", "late")


@pytest.mark.parametrize("name", list(SETS))
def test_progress_same_as_v6(name):
    """진행 현황 건 목록 (RCA 소유 제외 · 전체 · RCA 빼고) · RCA 소유 · 정기검사 판정."""
    g = SETS[name]
    db = Db.from_records(g["records"], today=GOLD["today"], sync=False)
    out, errs = g["out"], []
    for mode, arg in (("mine", False), ("all", True), ("noRca", "noRca")):
        want = out["prog"][mode]
        got = [{k: c.get(k) for k in PROG_KEYS} for c in P.prog_cases(db, arg)]
        assert [(c["kind"], c["id"]) for c in got] == [(c["kind"], c.get("id")) for c in want], mode
        for w, c in zip(want, got):
            errs += _diff(f"진행({mode}) {c['kind']}", c["id"], {k: w.get(k) for k in PROG_KEYS}, c)
    assert [d["id"] for d in db.defects if P.cz_owns(db, d, "defect")] == out["owns"]["defects"]
    assert [n["id"] for n in db.ncrs if P.cz_owns(db, n, "ncr")] == out["owns"]["ncrs"]
    for w in out["insp"]:
        p = db.by_id("parts", w["id"])
        cyc = P.insp_cycle_of(db, p)
        got = {"cycle": cyc, "models": P.insp_models_of(db, p), "label": P.insp_model_label(db, p),
               "state": P.insp_state(db, p) if cyc > 0 else None, "due": P.insp_due(db, p), "next": P.insp_next(db, p)}
        errs += _diff("정기검사", w["id"], {k: v for k, v in w.items() if k != "id"}, got)
    assert not errs, f"{len(errs)}건 다름 (앞 30건):\n" + "\n".join(errs[:30])


def test_golden_covers_cases():
    """골든 데이터가 여러 경우를 덮는지 — 데이터를 줄이다 시험이 약해지지 않게."""
    defs = [d for s in GOLD["sets"] for d in s["out"]["defects"]]
    ncrs = [n for s in GOLD["sets"] for n in s["out"]["ncrs"]]
    stages = {d["stage"]["label"].split(" D")[0] for d in defs}
    assert len(stages) >= 25
    assert {d["sev"]["grade"] for d in defs} == {"A", "B", "C"}
    assert {n["status"] for n in ncrs} >= {"종결", "대책요청", "대책서 검토", "승인(검증대기)", "미통보", "검증 무효", "보완요청"}
    assert {e["verdict"] for n in ncrs for e in n["evals"]} >= {"", "승인", "보완요청", "반려"}
    assert any(d["sev"]["rp"]["re"] for d in defs)
    prog = [c for s in GOLD["sets"] for c in s["out"]["prog"]["all"]]
    assert {c["kind"] for c in prog} == {"ncr", "defect", "rca", "insp"}
    assert sum(bool(c["late"]) for c in prog) >= 50 and any(len(c["late"]) > 1 for c in prog)
    assert {x["state"] for s in GOLD["sets"] for x in s["out"]["insp"]} >= {"none", "ng", "ok", "soon", "late"}


@pytest.mark.parametrize("name", list(SETS))
def test_contain_ppm_same_as_v6(name):
    """봉쇄 표 · 표준화 문서 · 입고 · PPM · PPM 초과 협력사."""
    from qis.domain import contain as K, ppm as M
    from qis.domain.js import truthy
    g = SETS[name]
    db = Db.from_records(g["records"], today=GOLD["today"], sync=False)
    out, errs = g["out"], []
    for w in out["cont"]["defects"]:
        d = db.by_id("defects", w["id"])
        o, ic = K.def_contain(db, d), d.get("ica")
        has_ic = truthy(ic)  # 빈 {} 도 참 (JavaScript 와 같게)
        sd = K.sd_of(ic) if has_ic else None
        got = {"rows": o["rows"], "fromNcr": o["fromNcr"], "text": K.def_contain_text(db, d), "sum": K.ct_sum_text(o["rows"]),
               "sd": sd, "sdMsg": K.sd_valid_msg(sd, ic.get("docNA")) if has_ic else None,
               "sdText": K.sd_text(sd, ic.get("docNA")) if has_ic else None, "sdAny": K.sd_any(sd) if has_ic else None}
        errs += _diff("불량 봉쇄", w["id"], {k: v for k, v in w.items() if k != "id"}, got)
    for w in out["cont"]["cases"]:
        c = db.by_id("cases", w["id"])
        sd = K.sd_of_case(c)
        got = {"own": K.cz_ct_own(c), "linked": K.cz_ct_linked(db, c), "all": K.cz_ct_all(db, c), "sum": K.ct_sum_text(K.cz_ct_all(db, c)),
               "sd": sd, "sdMsg": K.sd_valid_msg(sd, c.get("DocNA")), "sdText": K.sd_text(sd, c.get("DocNA"))}
        errs += _diff("RCA 봉쇄", w["id"], {k: v for k, v in w.items() if k != "id"}, got)
    P_ = out["ppm"]
    ms = M.last_months(GOLD["today"][:7], 14)
    for w in P_["months"]:
        sid = w["id"]
        got = {"rows": [M.sup_month_ppm(db, sid, m) for m in ms],
               "range": [M.ppm_range(db, sid, ms[0], ms[13]), M.ppm_range(db, sid, "2026-09", "2026-11"),
                         M.ppm_range(db, sid, "2026-11", "2026-09"), M.ppm_range(db, sid, "2026-12", "2027-02")],
               "rcvRange": M.rcv_sum_range(db, sid, "2026-01", "2026-06")}
        errs += _diff("PPM", sid, {k: v for k, v in w.items() if k != "id"}, got)
    recs = [{"id": r["s"]["id"], "rows": r["rows"], "from": r["from"], "to": r["to"]} for r in M.ppm_scar_recs(db)]
    errs += _diff("PPM 초과", "-", {"recs": P_["recs"], "presets": P_["presets"]},
                  {"recs": recs, "presets": [M.ppm_scar_preset(db, sp["id"]) for sp in db.c["suppliers"]]})
    errs += _diff("PPM 수량", "-", {"qty": P_["qty"]},
                  {"qty": [[d["id"], M.ppm_counts(d), M.ppm_qty(db, d), M.share_of(d)] for d in db.defects]})
    errs += _diff("PPM 도구", "-", {k: P_[k] for k in ("txt", "lastMonths", "nextMonth")},
                  {"txt": [M.ppm_txt(v) for v in (None, 0, 1.5, 2.5, 1234567.89)],
                   "lastMonths": [M.last_months("2026-01", 3), M.last_months("2026-12", 1)],
                   "nextMonth": [M.next_month(m) for m in ("2026-12", "2026-01")]})
    assert not errs, f"{len(errs)}건 다름 (앞 30건):\n" + "\n".join(errs[:30])


@pytest.mark.parametrize("name", list(SETS))
def test_defect_list_same_as_v6(name):
    """불량 목록: 거르기 29가지 · '진행 · 다음 할 일' 칸 · 상태 칸 · 비용 · 구상."""
    from qis.domain import defect_list as L
    g = SETS[name]
    db = Db.from_records(g["records"], today=GOLD["today"], sync=False)
    out, errs = g["out"], []
    for w in out["filt"]:
        f = w["f"]
        flt = L.DefectFilter(frm=f.get("from", ""), to=f.get("to", ""), sup=f.get("sup", ""), status=f.get("status", ""),
                             type=f.get("type", ""), sev=f.get("sev", ""), q=f.get("q", ""))
        got = [d["id"] for d in L.filter_defects(db, flt)]
        if got != w["ids"]:
            errs.append(f"거르기 {f}: v6 {len(w['ids'])}건 py {len(got)}건 (앞 다른 곳 {next((i for i, (a, b) in enumerate(zip(got, w['ids'])) if a != b), '-')})")
    for w in out["dl"]:
        d = db.by_id("defects", w["id"])
        c = L.act_cell(db, d)
        st, v, vd = L.stage_badges(db, d)
        got = {"cell": {"lines": [[x.key, x.text, x.cls] for x in c.lines], "todos": [[t.label, t.title] for t in c.todos],
                        "note": c.note},
               "stage": st, "verify": v, "vd": vd, "cost": L.cost_total(d), "needCost": L.need_cost(db, d),
               "claim": L.claim_status(d), "needClaim": L.need_claim(d), "won": L.won(L.cost_total(d))}
        want = {k: v_ for k, v_ in w.items() if k != "id"}
        want["needCost"] = bool(want["needCost"])  # v6 은 끝나지 않은 불량에서 undefined
        errs += _diff("불량 목록", w["id"], want, got)
    if L.inv_late_n(db) != out["invLate"]:
        errs.append(f"귀책 조사 지연 수: v6 {out['invLate']} py {L.inv_late_n(db)}")
    assert not errs, f"{len(errs)}건 다름 (앞 30건):\n" + "\n".join(errs[:30])
