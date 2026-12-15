"""A3 보고서 · 이력 출력 골든 — v6.1 a3Report (28-a3-report.js) 가 reportShow 에 넘기는 HTML 과 진행 현황의 progHistHTML (이력 출력이
인쇄하는 칸) 을 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_a3_golden.py /경로/qis-desktop

기록 묶음은 진행 현황 골든 (tests/golden/prog_v61.json) 의 기본 · 적음 · 손 묶음에 A3 칸이 고루 차도록 RCA (원인 · 5why · 실수방지 · 고객 ·
불량률 · 검증 · FMEA · 수평전개 · 종결) · NCR (D4~D7 · FAR · 유효성) · 불량 (완성품 · 로트 · 사내 대책 · 귀책 판정 · 구상 · 비용 · 사진) 값을
더한 것. 사진은 출력 골든 (print_v61.json) 의 첨부를 v6 첨부 저장소에 넣어 둠. 결과: tests/golden/a3_v61.json
"""
from __future__ import annotations

import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PORT = 8798
PROG = json.loads((ROOT / "tests" / "golden" / "prog_v61.json").read_text(encoding="utf-8"))
PRINT = json.loads((ROOT / "tests" / "golden" / "print_v61.json").read_text(encoding="utf-8"))
SIGN = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="

JS = r"""async (recs) => {
  await new Promise((r) => setTimeout(r, 300));
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();
  czSyncAll();
  srvSync = async () => {};
  const T = [];
  const toast0 = toast;
  toast = (m, ...r) => { T.push(String(m)); };
  let H = null;
  reportWin = () => null;
  reportShow = (w, html, fname) => { H = { html, fname }; };
  const a3 = [];
  const run = async (kind, id) => {
    T.length = 0; H = null;
    await a3Report(kind, id);
    a3.push({ kind, id, toasts: T.slice(), ...(H || { html: null, fname: null }) });
  };
  for (const c of db.cases) await run('case', c.id);
  for (const n of db.ncrs.slice(0, 25)) await run('ncr', n.id);
  for (const d of db.defects.filter((d) => d.ica || d.inv || d.photos || d.claim || d.caseId).slice(0, 30)) await run('defect', d.id);
  for (const d of db.defects.slice(0, 8)) await run('defect', d.id);
  for (const p of db.parts.slice(0, 2)) await run('insp', p.id);
  for (const n of db.ncrs.filter((n) => (n.evals || []).some((e) => e.score != null))) await run('ncr', n.id);
  for (const d of db.defects.filter((d) => d.partNo === 'UNIQ-1' || (d.logs || []).some((l) => l.text === '같은 기록') || (d.caseId && !d.ncrId))) await run('defect', d.id);
  await run('ncr', '없는번호');
  await run('case', '없는번호');
  toast = toast0;
  // 이력 출력 (progHistHTML) — 진행 현황 골든의 고른 건 · 보기 그대로
  const D = { kind: '', owner: '', stale: '', sup: '', sort: 'stale', late: '', q: '', sel: null, hk: '', done: false };
  const hists = [];
  for (const h of window.__HISTS || []) {
    state.pf = { ...D, ...h };
    const all = progCases(), doneAll = state.pf.done ? progDoneCases() : null;
    const f = state.pf, sel = f.sel && (doneAll || all).find((c) => c.id === f.sel.id && c.kind === f.sel.kind), selC = sel || (f.sel ? progClosed(f.sel) : null);
    if (!selC) continue;
    hists.push({ f: h, html: progHistHTML(selC) });
  }
  const ready = [];
  for (const k of ['rca', 'ncr', 'defect', 'insp']) {
    const L = k === 'rca' ? db.cases : k === 'ncr' ? db.ncrs : k === 'defect' ? db.defects : db.parts;
    for (const x of L) ready.push([k, x.id, a3Ready(progBundle(k, x.id))]);
  }
  return { a3, hists, ready };
}"""


def a3_extra(recs: list[dict], seed: int) -> list[dict]:
    """A3 칸이 고루 차게 — 값 몇 가지를 무작위로 더함."""
    recs = copy.deepcopy(recs)
    rnd = random.Random(seed)
    pick = rnd.choice
    T = golden_data.TODAY
    phs = [f["id"] for f in PRINT["files"] if f.get("kind") in (None, "photo") or str(f.get("mime", "")).startswith("image")]
    for r in recs:
        d = r["data"]
        if r["coll"] == "doc" and r["id"] == "settings":
            d.update({"company": "한빛정밀", "dept": "품질팀", "approver": "이품질", "signs": {"이품질": SIGN, "홍길동": SIGN}})
            if seed == 1:
                d["logo"] = SIGN
        elif r["coll"] == "cases":
            if rnd.random() < 0.7:
                d["CauseOccur"] = pick(["금형 마모로 치수 변동\n교체 주기 미설정", "작업자 숙련도 부족", ""])
            if rnd.random() < 0.5:
                d["CauseEscape"] = pick(["출하 검사 누락", "샘플링 기준 부족"])
            if rnd.random() < 0.3:
                d["CauseSystem"] = "변경점 관리 미흡"
            if rnd.random() < 0.5:
                d["Analyses"] = [{"tool": "5why", "occ": ["치수 불량", "금형 마모", "", "점검 주기 없음"], "esc": pick([["", ""], ["검사 누락", "기준 없음"]])}]
                d["AnalysisTools"] = ["5why"] + (["특성요인도"] if rnd.random() < 0.5 else [])
            if rnd.random() < 0.4:
                d["PokaYoke"] = pick(["적용완료", "검토중", "해당없음"])
                d["PokaYokeType"] = pick(["", "센서"])
                d["PokaYokeReason"] = pick(["", "설비 한계"])
            if rnd.random() < 0.4:
                d["Customer"] = pick(["현대", "기아"])
                d["CustomerClaimNo"] = pick(["", "CL-2026-11"])
            if rnd.random() < 0.5:
                d["RateBefore"] = pick(["1.2%", "3500ppm", 0])
                d["RateAfter"] = pick(["", "0.1%", "0"])
            if rnd.random() < 0.5:
                d["VerifyStart"] = golden_data._d(T, rnd, -40, -10)
                d["VerifyEnd"] = golden_data._d(T, rnd, -9, 30)
                d["VerifyResult"] = pick(["미검증", "유효", "재발"])
                d["Recurred"] = pick(["", "없음", "1건"])
            if rnd.random() < 0.4:
                d["Yokoten"] = "동일 금형 3벌 점검"
            if rnd.random() < 0.2:
                d["DocNAReason"] = "표준 변경 없음"
            if d.get("Status") == "종결":
                d["CloseDate"] = d.get("CloseDate") or golden_data._d(T, rnd, -20, 0)
                d["CloseApprover"] = pick(["", "이품질"])
            if rnd.random() < 0.3:
                d["Description"] = "고객 라인에서 조립 불가"
        elif r["coll"] == "ncrs":
            if rnd.random() < 0.6:
                d["d4"] = pick(["사출 조건 변동", "작업자 실수\n교육 미흡"])
            if rnd.random() < 0.5:
                d["d5"] = pick(["조건 표준화", ""])
                d["d6"] = pick(["관리 기준 개정", "검사 강화"])
            if rnd.random() < 0.3:
                d["d7"] = "전 라인 수평 전개"
            if rnd.random() < 0.3:
                d["far"] = {"reqDate": golden_data._d(T, rnd, -40, -20), "replyDate": pick(["", golden_data._d(T, rnd, -19, 0)]), "summary": pick(["", "재질 이상"])}
            if rnd.random() < 0.2:
                d["caseId"] = pick([x["id"] for x in recs if x["coll"] == "cases"] or [None])
        elif r["coll"] == "defects":
            if rnd.random() < 0.3:
                d["fgNo"] = pick(["FG-100", ""])
                d["fgName"] = pick(["도어 모듈", ""])
                d["fgQty"] = pick([0, 12, 1500])
            if rnd.random() < 0.3:
                d["inspQty"] = pick([1000, 333, 8])
            if rnd.random() < 0.3:
                d["delivDate"] = golden_data._d(T, rnd, -60, -30) if rnd.random() < 0.5 else ""
                d["lot"] = "L-77"
            if rnd.random() < 0.4:
                d["desc"] = pick(["외관 긁힘 다수", "치수 0.3mm 초과\n전수 선별"])
            if rnd.random() < 0.25:
                d["ica"] = {"d4": pick(["", "지그 마모"]), "d5": pick(["지그 교체", ""]), "d6": "점검표 추가", "due": golden_data._d(T, rnd, -10, 20),
                            "doneDate": pick(["", golden_data._d(T, rnd, -10, 0)]), "verifyDue": pick(["", golden_data._d(T, rnd, 0, 30)]),
                            "verifyDate": pick(["", golden_data._d(T, rnd, -5, 0)]), "verifyResult": pick(["유효", ""]),
                            "std": pick([{}, {"fmea": True, "ws": True}, {"cp": True, "insp": True}])}
            if rnd.random() < 0.3:
                iv = d.get("inv") if isinstance(d.get("inv"), dict) else {}
                iv.update({"verdict": pick(["협력사", "공동", ""]), "verdictDate": golden_data._d(T, rnd, -30, 0), "basis": pick(["", "FAR 회신"]),
                           "share": pick(["", 60]), "farReq": pick(["", golden_data._d(T, rnd, -40, -20)]), "farRecv": pick(["", golden_data._d(T, rnd, -19, 0)]),
                           "farResult": pick(["", "재질 불량 확인"]), "rca": pick(["", "용접 조건 이탈"])})
                d["inv"] = iv
            if rnd.random() < 0.2:
                d["claim"] = {"reqAmt": pick([0, 500000]), "recvAmt": pick([0, 200000]), "status": pick(["청구", "일부회수", "회수"])}
            if rnd.random() < 0.3:
                d["costs"] = [{"cat": pick(["선별", "재작업", "기타", ""]), "amt": pick([10000, 2500.5, "3000"])} for _ in range(rnd.randint(1, 3))]
            if phs and rnd.random() < 0.08:
                d["photos"] = rnd.sample(phs, min(len(phs), rnd.randint(1, 4)))
            if rnd.random() < 0.15:
                L = d.get("logs") if isinstance(d.get("logs"), list) else []
                for k in range(rnd.randint(1, 12)):
                    L.append({"date": golden_data._d(T, rnd, -50, 0), "text": pick(["협력사 현장 확인 — " + "선별 작업 진행 상황 점검 및 재발 방지 대책 협의 " * 3, "통화"]),
                              "result": pick(["", "합의 완료 — " + "선별비 부담 " * 6])})
                d["logs"] = L
            if rnd.random() < 0.05:
                d["partNo"] = pick([x["data"].get("partNo") for x in recs if x["coll"] == "defects" and x["data"].get("partNo")])
    return fixed(recs) if seed == 1 else recs


def fixed(recs: list[dict]) -> list[dict]:
    """정해 둔 경우: 0.125% (toFixed 반올림) · 월 최대 1개 · 같은 날 같은 기록 · 점수가 적힌 평가 · 원인 칸이 빈 5why ·
    RCA 에만 NCR 이 걸린 불량 · 종결 NCR 에 끝나지 않은 불량."""
    T = golden_data.TODAY
    cases = [r["data"] for r in recs if r["coll"] == "cases"]
    ncrs = [r["data"] for r in recs if r["coll"] == "ncrs"]
    defs = [r["data"] for r in recs if r["coll"] == "defects"]
    a, b, c_, e = defs[0], defs[1], defs[2], defs[3]
    a.update({"qty": 1, "inspQty": 800, "partNo": "UNIQ-1", "date": T, "claim": {"reqAmt": 0}})
    b["logs"] = [{"date": T, "text": "같은 기록"}, {"date": T, "text": "같은 기록"}, {"date": T, "text": "다른 기록"}]
    b["claim"] = {"reqAmt": 0}
    cz = next(x for x in cases if x.get("NcrId"))
    c_.pop("ncrId", None)
    c_["caseId"] = cz["id"]
    c_["claim"] = {"reqAmt": 0}
    n0 = next(n for n in ncrs if n.get("evals"))
    for ev in n0["evals"]:
        ev["score"] = 77
    ncrs[0]["evals"] = n0["evals"]
    cases[0]["Analyses"] = [{"tool": "5why", "occ": ["", " "], "esc": ["", ""]}]
    nz = next(n for n in ncrs if n.get("verifyDate") and n.get("approvedDate"))
    nz["defectIds"] = list(nz.get("defectIds") or []) + [e["id"]]
    e["ncrId"] = nz["id"]
    for k in ("doneDate", "closed"):
        e.pop(k, None)
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in PROG["sets"]}
    sets = [("기본", a3_extra(by["기본"]["records"], 1)), ("적음", a3_extra(by["적음"]["records"], 3)), ("손", a3_extra(by["손"]["records"], 4))]
    hists = {name: [h["f"] for h in by[name]["out"]["hists"] if "none" not in h] for name, _ in sets}
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        env = {**os.environ, "QIS_DATA_DIR": str(data), "QIS_PORT": str(PORT)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        for f in PRINT["files"]:
            p = data / "files" / f["id"][:2] / f"{f['id']}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
                    break
                except Exception:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page(timezone_id="UTC")
                pg.clock.set_fixed_time(PROG["now"].replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == PROG["today"]
                out = []
                for name, recs in sets:
                    pg.evaluate("(h) => { window.__HISTS = h; }", hists[name])
                    out.append({"name": name, "records": recs, "out": pg.evaluate(JS, recs)})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "a3_v61.json"
    dst.write_text(json.dumps({"today": PROG["today"], "now": PROG["now"], "source": golden_data.source(desk), "files": PRINT["files"], "sets": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        a = s["out"]["a3"]
        print(" ·", s["name"], "| A3", len(a), "만듦", sum(1 for x in a if x["html"]), "| 안내", sorted({t for x in a for t in x["toasts"]}),
              "| 사진", sum(x["html"].count('<div class="ph">') for x in a if x["html"]), "| 이력", len(s["out"]["hists"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
