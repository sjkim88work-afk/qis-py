"""골든 시험용 무작위 데이터 — v6 규칙과 파이썬 규칙에 같은 기록을 넣기 위해 (seed 고정 → 늘 같은 데이터).

여러 상태(귀책 · 처리 · FAR · 사내 대책 · NCR 단계 · 검증 · 평가 · RCA)와 이상한 값(빈 값 · 글자 숫자 · 빠진 칸)을
골고루 섞는다. 날짜는 기준일(TODAY) 앞뒤로 퍼뜨려 지연 · 임박 · 정상이 모두 나오게 한다.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

TODAY = "2026-12-15"
TYPES = ["치수", "외관(스크래치)", "외관(찍힘/변형)", "이물", "녹/부식", "기능불량", "소음/NVH", "오삽/혼입", "누락/결품",
         "포장불량", "기타", "없는 유형"]
SOURCES = ["수입검사", "공정", "출하검사", "고객(클레임)", "라인", "필드", ""]
RESPS = ["협력사", "사내", "공동", "미정", "고객", "", None]
REQ = ["8D 보고서", "간이 대책서", "단순 통보", "통보만 (회신 불요)"]
STAGES = ["접수", "격리", "처분", "원인분석", "대책", "효과검증", "표준화", "종결"]
EVAL8 = ["d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8"]
EVALS = ["s1", "s2", "s3", "s4"]


def _d(base: str, rnd: random.Random, lo: int, hi: int) -> str:
    return (date.fromisoformat(base) + timedelta(days=rnd.randint(lo, hi))).isoformat()


def make(seed: int = 7, n_def: int = 320, n_ncr: int = 130, n_case: int = 30, settings: dict | None = None,
         recent: bool = False) -> list[dict]:
    """records 표의 모양 [{coll, id, rev, seq, data}] 로 돌려줌.

    recent=True: 날짜를 2026-11-22 (새 완료 조건 적용일) 뒤로 모음 — 남은 사내 일 · 검증 임박을 많이 만들기 위해.
    """
    rnd = random.Random(seed)
    pick = rnd.choice
    sups = [f"s{i}" for i in range(1, 6)]
    out: list[dict] = []

    def add(coll, rid, data):
        out.append({"coll": coll, "id": rid, "rev": 1, "seq": len(out) + 1, "data": data})

    for s in sups:
        add("suppliers", s, {"id": s, "name": f"협력사{s}", "code": s.upper()})
    add("doc", "settings", {"owners": ["홍길동"], **(settings or {})})

    cases = []
    for i in range(n_case):
        st = pick(["진행중", "진행중", "종결", "보류"])
        c = {"id": f"c{i}", "Status": st, "Stage": "종결" if st == "종결" else pick(STAGES[:-1]), "Title": f"RCA {i}"}
        cases.append(c)
        add("cases", c["id"], c)

    ncrs = []
    for i in range(n_ncr):
        rt = pick(REQ)
        issue = _d(TODAY, rnd, -22, -1) if recent else _d(TODAY, rnd, -120, -1)
        n = {"id": f"n{i}", "no": f"NCR-{i:03d}", "issueDate": issue if rnd.random() > 0.03 else "", "supplierId": pick(sups),
             "reqType": rt, "defectIds": []}
        step = rnd.randint(0, 7)       # 진행 정도
        if rnd.random() < 0.8:
            n["notifyDate"] = _d(issue, rnd, 0, 3) if step >= 1 else ""
        if step >= 2 and rt != "단순 통보":
            n["requestDate"] = _d(issue, rnd, 0, 4)
            if rnd.random() < 0.85:
                n["dueDate"] = _d(n["requestDate"], rnd, 3, 10)
            if rnd.random() < 0.6:
                n["d3Due"] = _d(n["requestDate"], rnd, 1, 2)
                if rnd.random() < 0.5:
                    n["d3Date"] = _d(n["requestDate"], rnd, 0, 4)
        if step >= 3 and rt != "단순 통보":
            n["replyDate"] = _d(n.get("requestDate") or issue, rnd, 2, 20)
            n["validity"] = pick(["", "보완요청", "적정", "적정"])
            if n["validity"] == "보완요청" and rnd.random() < 0.4:
                n["resubPending"] = True
        if n.get("validity") == "적정":
            n["approvedDate"] = _d(n["replyDate"], rnd, 0, 5)
            n["verifyDue"] = _d(TODAY, rnd, -3, 6) if recent else _d(n["approvedDate"], rnd, 7, 30)
            if step >= 6:
                n["verifyDate"] = _d(n["approvedDate"], rnd, 5, 40)
                n["verifyResult"] = pick(["유효", "유효", "무효(재발)", "", "무효"])
        if rt == "단순 통보" and step >= 6 and rnd.random() < 0.3:
            n["verifyDate"] = _d(issue, rnd, 5, 40)
            n["verifyResult"] = pick(["유효", "무효(재발)"])
        if rnd.random() < 0.25:
            n["far"] = {"reqDate": _d(issue, rnd, 0, 5), "due": _d(issue, rnd, 3, 30) if rnd.random() < 0.8 else ""}
            if rnd.random() < 0.5:
                n["far"]["replyDate"] = _d(issue, rnd, 4, 40)
                n["far"]["review"] = pick(["", "적정", "재분석 요청"])
        if rnd.random() < 0.4:
            evs = []
            for _ in range(rnd.randint(1, 3)):
                simple = rnd.random() < 0.4
                keys = EVALS if simple else EVAL8
                sc = {k: pick([0, 0.5, 1, 1, 1]) for k in keys if rnd.random() < 0.93}
                evs.append({"type": "간이 대책서" if simple else "8D 보고서", "sc": sc})
            n["evals"] = evs
        if rnd.random() < 0.15:
            n["verifyHist"] = [{"date": issue, "result": pick(["유효", "무효(재발)"])} for _ in range(rnd.randint(1, 2))]
        if rnd.random() < 0.1:
            n["caseId"] = pick(cases)["id"]
        ncrs.append(n)

    for i in range(n_def):
        dd = (_d(TODAY, rnd, -23, 0) if recent else _d(TODAY, rnd, -150, 0)) if rnd.random() > 0.03 else ""
        d = {"id": f"d{i}", "date": dd, "supplierId": pick(sups + [""]), "type": pick(TYPES), "source": pick(SOURCES),
             "qty": pick([1, 2, 3, 5, 12, 60, 200, "4", "", None, "x", 0, 2.5]), "partNo": pick(["QP-1", "QP-2", "QP-3", ""]),
             "owner": "홍길동"}
        if rnd.random() < 0.6:
            d["inspQty"] = pick([10, 50, 100, 1000, "", "20"])
        r = pick(RESPS)
        if r is not None:
            d["resp"] = r
        if rnd.random() < 0.7:
            d["disposition"] = pick(["반품", "선별", "재작업", "특채", "폐기", ""])
        if rnd.random() < 0.1:
            d["closed"] = True
        if rnd.random() < 0.08:
            d["status"] = "완료"
        if rnd.random() < 0.3:
            d["doneDate"] = _d(dd or TODAY, rnd, 0, 20)
        if rnd.random() < 0.45:
            sv = {"special": rnd.random() < 0.1, "override": pick(["", "", "", "A", "B", "C"]), "reason": ""}
            if rnd.random() < 0.4:
                sv["impact"] = pick([1, 2, 3, 4])
            if rnd.random() < 0.3:
                sv["scope"] = pick([1, 2, 3, 4])
            d["sev"] = sv
        if rnd.random() < 0.08:
            d["sevLock"] = {"f": {"impact": 2, "stage": 1, "scope": 2, "repeat": 1}, "score": 6, "forced": [], "auto": "C", "rn": 1}
        if d.get("resp") == "미정" or rnd.random() < 0.15:
            iv = {}
            if rnd.random() < 0.8:
                iv["farReq"] = _d(dd or TODAY, rnd, 0, 10)
                if rnd.random() < 0.7:
                    iv["farDue"] = _d(iv["farReq"], rnd, 3, 40)
                if rnd.random() < 0.4:
                    iv["farRecv"] = _d(iv["farReq"], rnd, 2, 30)
            if rnd.random() < 0.3:
                iv["verdict"] = pick(["협력사", "사내", "공동", "원인 불명"])
            if rnd.random() < 0.5:
                iv["share"] = pick(["", None, 30, "50", 100])
            d["inv"] = iv
        if d.get("resp") in ("사내", "공동") or rnd.random() < 0.1:
            c = {}
            if rnd.random() < 0.5:
                c["level"] = pick(["8D", "간이 대책", "불필요(기록만)", "엉뚱한 값"])
            if rnd.random() < 0.5:
                c[pick(EVAL8)] = pick(["원인 기록", "  ", ""])
            if rnd.random() < 0.4:
                c["doneDate"] = _d(dd or TODAY, rnd, 2, 30)
                if rnd.random() < 0.7:
                    c["verifyDue"] = _d(c["doneDate"], rnd, -5, 25)
                if rnd.random() < 0.4:
                    c["verifyDate"] = _d(c["doneDate"], rnd, 5, 30)
                    c["verifyResult"] = pick(["유효", "무효(재발)", ""])
            d["ica"] = c
        if rnd.random() < 0.3:
            d["escJudge"] = pick(["", "샘플링 한계", "검사 항목 아님", "검사 누락·오판정"])
        if rnd.random() < 0.12:
            d["caseId"] = pick(cases)["id"] if rnd.random() < 0.9 else "c_없음"
        if rnd.random() < 0.35:
            n = pick(ncrs)
            d["ncrId"] = n["id"]
            n["defectIds"].append(d["id"])
            if rnd.random() < 0.6:
                n["supplierId"] = d["supplierId"] or n["supplierId"]
        add("defects", d["id"], d)
    for n in ncrs:
        add("ncrs", n["id"], n)
    # 이전 판 형식 (migrate 가 고치는 것) 몇 건
    out.append({"coll": "defects", "id": "old1", "rev": 1, "seq": len(out) + 1, "data": {
        "id": "old1", "date": "2026-10-01", "supplierId": "s1", "type": "치수", "source": "공정", "qty": 3, "resp": "협력사",
        "causePartNo": "QP-9", "causePartName": "원인 부품", "causeSupplierId": "s2", "partNo": "FG-1", "partName": "완제품",
        "far": {"reqDate": "2026-10-02", "due": "2026-10-09", "replyDate": "", "verdict": "", "summary": ""},
        "respHist": [{"to": "공동", "date": "2026-10-05", "basis": "FAR"}]}})
    return out
