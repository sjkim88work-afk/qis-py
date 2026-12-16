"""COPQ 골든 (6단계-라) — v6.1 19-copq.js renderCopq (연도 · 집계 기준 · 윗줄 일곱 칸 · 비용 미입력 · 구상 미청구 · 미회수 · 이의 관리 ·
월별 막대 · 월별 상세 · 파레토) · markNoCost ('비용 없음') · exportCopqCSV · exportClaimCSV (xlsx 바이트) 의 결과를 적는다
(qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_copq_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록 (비용은 '선별' 만 · 청구 몇 건).
- 비용: 기본 + 항목 여섯 가지 · 날짜 없는 비용 줄 (불량 발생일로) · 해를 넘긴 비용 · 소수 · 글자 금액 · 고객 발생 불량 · 나눠 받은 회수 ·
  이의 (사유) · 포기 · 합의 · 청구일 없는 청구 · 귀책이 바뀐 청구 · 숫자 같은 협력사 이름 · 유형 없는 불량 · 귀책 미정 비용.
- 빈: 불량 없음.
그림표 (pareto · barChart) 는 넘기는 값을 적음 — 그림 자체는 대시보드 골든이 이미 비교함.
결과: tests/golden/copq_v61.json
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

PORT = 8807
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async ([recs, opts]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  const fresh = () => {
    db = migrate(JSON.parse(JSON.stringify(raw)));
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev();
    czSyncAll();
  };
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const bgs = (el) => [...el.querySelectorAll('span.bg, a.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.trim()]);
  let toastMsg = [], dl = [], charts = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = (m) => { toastMsg.push(String(m)); };
  download = (n, b) => { dl.push([n, b]); };
  pareto = (m, unit) => { charts.push({ kind: 'pareto', map: Object.entries(m), unit }); return ''; };
  barChart = (labels, series) => { charts.push({ kind: 'bar', labels, series: series.map((s) => ({ name: s.name, values: s.values, color: s.color })) }); return ''; };
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const K = ['suppliers', 'parts', 'defects', 'ncrs', 'receipts', 'cases', 'actions'];
  const snap = () => Object.fromEntries(K.map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))]));
  const diff = (a) => {
    const out = [];
    for (const k of K) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    return out;
  };
  const b64 = async (b) => { const u = new Uint8Array(await b.arrayBuffer()); let s = ''; for (const c of u) s += String.fromCharCode(c); return btoa(s); };
  const oid = (el) => { const m = (el.getAttribute('onclick') || '').match(/'([^']*)'/); return m ? m[1] : null; };
  const rowsOf = (tb) => (tb ? [...tb.querySelectorAll('tr')].map((tr) => { const tds = [...tr.querySelectorAll('td')];
    return { cells: tds.map(T), badges: tds.map(bgs), ids: [...tr.querySelectorAll('[onclick]')].map((e) => [T(e), oid(e)]) }; }) : null);
  const out = { views: [], marks: [], exp: [] };
  for (const [y, basis] of opts.views) {
    fresh();
    state.copqYear = y; state.copqBasis = basis; charts = [];
    const div = document.createElement('div');
    div.innerHTML = renderCopq();
    const sels = div.querySelectorAll('select');
    const kpis = [...div.querySelectorAll('.kpi')].map((k) => ({ cls: k.className, l: T(k.querySelector('.l')), v: T(k.querySelector('.v')),
      s: T(k.querySelector('.s')), title: k.title || '', link: [...k.querySelectorAll('a')].map((a) => [T(a), a.getAttribute('onclick')]) }));
    const cards = [...div.querySelectorAll(':scope > .card, :scope > .grid > .card')];
    const card = (h) => cards.find((c) => T(c.querySelector('h3')).startsWith(h));
    const listCard = (h) => { const c = card(h); if (!c) return null;
      return { h3: T(c.querySelector('h3')), badges: bgs(c.querySelector('h3')), rows: rowsOf(c.querySelector('tbody')), none: T(c.querySelector(':scope > .muted')) }; };
    const oc = card('구상 미회수');
    const det = card('월별 상세');
    out.views.push({ y, basis, years: [...sels[0].querySelectorAll('option')].map((o) => [o.textContent, o.selected]),
      bases: [...sels[1].querySelectorAll('option')].map((o) => [o.value, o.textContent, o.selected]),
      btns: [...div.querySelectorAll('.card.noprint button')].map(T), help: T(div.querySelector('.help')), kpis,
      nc: listCard('비용 미입력'), ncl: listCard('구상 미청구'),
      oc: { h3: T(oc.querySelector('h3')), badges: bgs(oc.querySelector('h3')), ths: [...oc.querySelectorAll('thead th')].map(T),
        rows: rowsOf(oc.querySelector('tbody')), none: T(oc.querySelector(':scope > .muted')) },
      detail: { ths: [...det.querySelectorAll('thead th')].map(T), rows: rowsOf(det.querySelector('tbody')) },
      heads: cards.map((c) => T(c.querySelector('h3'))), charts });
  }
  // ---- '비용 없음' ----
  for (const id of opts.marks) {
    fresh(); toastMsg = [];
    const s0 = snap();
    markNoCost(id);
    out.marks.push({ id, toast: toastMsg, changes: diff(s0) });
  }
  // ---- 엑셀 ----
  for (const e of opts.exp) {
    fresh(); dl = [];
    if (e[0] === 'copq') { state.copqYear = e[1]; exportCopqCSV(); } else exportClaimCSV();
    const files = [];
    for (const [n, b] of dl) files.push([n, await b64(b)]);
    out.exp.push({ e, files });
  }
  return out;
}"""

CATS = ["선별", "재작업", "폐기", "물류/운송", "고객클레임", "기타"]


def enrich(recs: list[dict], seed: int = 19) -> list[dict]:
    rnd = random.Random(seed)
    pick = rnd.choice
    recs = copy.deepcopy(recs)
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    dfs = [r["data"] for r in recs if r["coll"] == "defects"]
    for sid, name in (("s7", "123"), ("s8", "7"), ("s9", "가 공업")):          # 숫자 같은 이름은 Object.entries 에서 앞으로
        add("suppliers", sid, {"id": sid, "name": name, "code": sid.upper()})
    for d in dfs:
        r = rnd.random()
        if r < 0.35:
            dd = d.get("date") or ""
            d["costs"] = [{"id": f"k{d['id']}_{j}", "cat": pick(CATS + [""]),
                           "amt": pick([10000, "25000", 1234.5, 0.1, 0.2, 70000, "", "x", 333.33]),
                           "date": pick(["", dd, golden_data._d(golden_data.TODAY, rnd, -500, 10), "2025-12-31", "2026-01-01"]),
                           **({"qty": pick([3, "4", 0]), "price": pick([1000, "2500.5"])} if rnd.random() < 0.5 else {}),
                           **({"basis": "선별 2명 × 4시간", "memo": pick(["<메모>", "", "두 줄\n둘째"])} if rnd.random() < 0.3 else {})}
                          for j in range(rnd.randint(1, 4))]
            if rnd.random() < 0.15:
                d["costs"][0].pop("date", None)
        if rnd.random() < 0.12:
            d["source"] = pick(["고객(클레임)", "필드", "고객"])
        if rnd.random() < 0.08:
            d["supplierId"] = pick(["s7", "s8", "s9"])
        if rnd.random() < 0.04:
            d["type"] = ""
        if rnd.random() < 0.18 and d.get("resp") in ("협력사", "공동", "사내"):
            rq = pick([50000, "80000", 120000.4, 0])
            c = {"reqAmt": rq, "reqDate": pick(["", golden_data._d(golden_data.TODAY, rnd, -120, 0)]), "method": pick(["입금", "상계", ""]),
                 "memo": pick(["", "<합의>"])}
            k = rnd.random()
            if k < 0.2:
                c.update({"dispute": True, "disputeReason": pick(["", "귀책 불인정 <이의>"])})
            elif k < 0.3:
                c.update({"waive": True, "waiveReason": "소액"})
            elif k < 0.5:
                c.update({"agreeAmt": pick([40000, "45000"]), "agreeDate": golden_data._d(golden_data.TODAY, rnd, -60, 0)})
            elif k < 0.7:
                c.update({"recvAmt": pick([20000, 50000, 200000]), "recvDate": pick(["", golden_data._d(golden_data.TODAY, rnd, -400, 0)])})
            elif k < 0.85:
                rs = [{"date": golden_data._d(golden_data.TODAY, rnd, -400, 0), "amt": pick([10000, "5000", 2.5])} for _ in range(rnd.randint(1, 3))]
                c.update({"recvs": rs, "recvAmt": sum(float(x["amt"]) for x in rs), "recvDate": rs[-1]["date"]})
            d["claim"] = c
    # 귀책이 사내로 바뀐 청구 (미회수에서 빠짐) · 이의만 (청구액 없음)
    for k, (resp, cl) in enumerate((("사내", {"reqAmt": 90000, "reqDate": "2026-09-01"}),
                                     ("협력사", {"dispute": True, "disputeReason": "이의만", "reqDate": "2026-02-01"}),
                                     ("공동", {"reqAmt": "abc", "reqDate": "2026-13-45"}))):
        d = copy.deepcopy(dfs[k])
        d.update({"id": f"cq{k}", "resp": resp, "claim": cl, "ncrId": "", "costs": [{"id": f"cqk{k}", "cat": "폐기", "amt": 5000, "date": "2026-03-03"}]})
        add("defects", d["id"], d)
    # 회수일이 없으면 합의일 → 청구일 달 (recvDateOf), 다른 해에만 있는 비용 · 회수 날짜 (연도 목록), 청구 경과 30 · 31 · 60 · 61일 (배지 경계),
    # 이의가 아닌데 남은 이의 사유, 숫자 아닌 청구액의 이의 (won → NaN), 언어 없는 localeCompare 로 갈리는 비용 날짜 (2026a · 2026B)
    extra = [("협력사", {"reqAmt": 30000, "reqDate": "2026-04-10", "agreeAmt": 30000, "agreeDate": "2026-06-10", "recvAmt": 30000}, None),
             ("협력사", {"reqAmt": 30000, "reqDate": "2026-05-10", "recvAmt": 10000}, None),
             ("협력사", {"reqAmt": 10000, "recvAmt": 10000, "recvDate": "2021-03-03"}, [{"id": "cx1", "cat": "기타", "amt": 1, "date": "2023-02-02"}]),
             ("협력사", {"reqAmt": 10000, "recvs": [{"date": "2022-07-07", "amt": 100}], "recvAmt": 100}, None),
             ("협력사", {"reqAmt": 1000, "reqDate": "2026-11-15"}, None), ("협력사", {"reqAmt": 1000, "reqDate": "2026-11-14"}, None),
             ("협력사", {"reqAmt": 1000, "reqDate": "2026-10-16"}, None), ("협력사", {"reqAmt": 1000, "reqDate": "2026-10-15"}, None),
             ("협력사", {"reqAmt": 1000, "reqDate": "2026-08-01", "dispute": False, "disputeReason": "남은 사유"}, None),
             ("협력사", {"reqAmt": "abc", "reqDate": "2026-08-02", "dispute": True, "disputeReason": "청구액 글자"}, None),
             ("사내", None, [{"id": "cx2", "cat": "선별", "amt": 11, "date": "2026a"}, {"id": "cx3", "cat": "선별", "amt": 12, "date": "2026B"},
                           {"id": "cx4", "cat": "선별", "amt": 13, "date": "2026-02-02"}])]
    for k, (resp, cl, costs) in enumerate(extra):
        d = copy.deepcopy(dfs[20 + k])
        d.update({"id": f"cx{k}", "resp": resp, "ncrId": "", "date": "2024-05-05" if k == 2 else d.get("date"),
                  "costs": costs or [{"id": f"cxk{k}", "cat": "재작업", "amt": 2000, "date": "2026-05-05"}]})
        if cl is None:
            d.pop("claim", None)
        else:
            d["claim"] = cl
        add("defects", d["id"], d)
    # 귀책 미정 · 조사 중 (비용 있음)
    for k in range(3):
        d = copy.deepcopy(dfs[10 + k])
        d.update({"id": f"cu{k}", "resp": "미정", "ncrId": "", "closed": None, "doneDate": "", "inv": {},
                  "costs": [{"id": f"cuk{k}", "cat": "선별", "amt": 7000 * (k + 1), "date": "2026-11-0" + str(k + 1)}]})
        add("defects", d["id"], d)
    return recs


def empty(recs: list[dict]) -> list[dict]:
    return [copy.deepcopy(r) for r in recs if r["coll"] != "defects"]


def plan(recs: list[dict]) -> dict:
    ids = [r["id"] for r in recs if r["coll"] == "defects"]
    views = [[y, b] for y in ("2026", "2025", "2024", "2030") for b in ("cost", "defect")] + [["2026", ""]]
    marks = ids[:6] + [i for i in ("old1",) if i in ids] + ["없는불량"]
    exp = [["copq", "2026"], ["copq", "2025"], ["copq", "2031"], ["claim"]]
    return {"views": views, "marks": marks, "exp": exp}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    sets = [("기본", base), ("비용", ex), ("빈", empty(base))]
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "QIS_DATA_DIR": str(Path(tmp) / "data"), "QIS_PORT": str(PORT)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
                    break
                except OSError:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page(timezone_id="UTC")
                pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == golden_data.TODAY
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                out = []
                for name, recs in sets:
                    o = plan(recs)
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [recs, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "copq_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
