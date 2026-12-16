"""KPI 골든 (6단계-바) — v6.1 19a-kpi.js 의 renderKpi (연도 · 단추 · 안내 · 숨긴 자동 KPI · 종합 점수 · KPI 칸 · 추이 그림 · 실적 표) ·
kpiRows (달 · 누계 · 분기 · 연간 · 목표 · 달성률) · kpiChart (SVG, 너비 620 · 1000) · exportKpiCSV (xlsx 바이트) 의 결과를 적는다
(qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_kpi_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록, KPI 설정 없음 (자동 KPI 열 개만).
- 설정: 기본 + KPI 설정 (구분 · 가중치 (글자 · 음수) · 주기 (월간 · 누적 · 분기 · 틀린 값) · 숨김 · 연도별 목표 (글자 · 빈 값 · 0) ·
  직접 입력 KPI 다섯 (합계 · 평균 · 마지막 값 · 틀린 계산 · 원 · % · 분기) · 실적 (글자 · 빈 값 · 다른 해)).
- 달성: 직접 입력 KPI 하나 (가중치 100 · 목표 달성) — 종합 점수 'ok'.
- 이상: settings.kpi 가 배열 · targets 가 배열 · custom 이 객체.
- 빈: 불량 · NCR · 입고 · 정기검사 없음.
결과: tests/golden/kpi_v61.json
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PORT = 8810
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
  let dl = [], charts = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = () => {};
  download = (n, b) => { dl.push([n, b]); };
  chartBox = (draw, h) => { charts.push([draw(620), draw(1000), h]); return ''; };
  const b64 = async (b) => { const u = new Uint8Array(await b.arrayBuffer()); let s = ''; for (const c of u) s += String.fromCharCode(c); return btoa(s); };
  const key = (el) => { const m = (el.getAttribute('onclick') || '').match(/'([^']*)'/); return m ? m[1] : null; };
  const out = { views: [], rows: [], exp: [] };
  for (const [y, sel] of opts.views) {
    fresh();
    state.kpiYear = y; state.kpiSel = sel; charts = [];
    const div = document.createElement('div');
    div.innerHTML = renderKpi();
    const cards = [...div.querySelectorAll(':scope > .card')];
    const top = cards[0], tiles = cards[1], tr = cards.find((c) => T(c.querySelector('h3')) === 'KPI 실적');
    const ch = cards.length === 4 ? cards[2] : null;
    const tb = tr.querySelector('table');
    out.views.push({ y, sel,
      years: [...top.querySelectorAll('option')].map((o) => [o.textContent, o.selected]),
      btns: [...top.querySelectorAll('button')].map((b) => [T(b), b.className]),
      help: T(top.querySelector('.help')), hid: [...top.querySelectorAll('.help a')].map((a) => [T(a), key(a)]),
      h3: T(tiles.querySelector('h3')),
      tiles: [...tiles.querySelectorAll('.kpi')].map((k) => ({ cls: k.className, l: T(k.querySelector('.l')), v: T(k.querySelector('.v')),
        s: T(k.querySelector('.s')), red: T(k.querySelector('.s span')), title: k.title || '', key: key(k) })),
      chart: ch ? { h3: T(ch.querySelector('h3')), edit: [...ch.querySelectorAll('h3 button')].map((b) => [T(b), key(b)]),
        note: T(ch.querySelector('.help')), svg: charts.map((c) => [c[0], c[1], c[2]]) } : null,
      ths: [...tb.querySelectorAll('thead th')].map((t) => [T(t), t.className]),
      trs: [...tb.querySelectorAll('tbody tr')].map((r) => ({ cls: r.className,
        tds: [...r.querySelectorAll('td')].map((td) => {
          const sp = td.querySelector(':scope > span'), a = td.querySelector('a'), cu = td.querySelector('.kcum');
          return [T(td), td.className, td.getAttribute('rowspan') || '', td.getAttribute('colspan') || '', sp ? sp.className : '',
            a ? [key(a), a.title] : null, cu ? [T(cu), cu.className] : null, [...td.querySelectorAll('button')].map((b) => [T(b), key(b)])];
        }) })) });
  }
  for (const y of opts.years) {
    fresh();
    out.rows.push({ y, rows: kpiRows(y).map((r) => ({ key: r.key, name: r.name, auto: r.auto, unit: r.unit, dir: r.dir, kind: r.kind || null, agg: r.agg || null,
      group: r.group, weight: r.weight, period: r.period, hide: r.hide, months: r.months, cum: r.cum, quarters: r.quarters, year: r.year,
      target: r.target, rate: kpiRate(r) })), years: kpiYears() });
  }
  for (const y of opts.exp) {
    fresh(); dl = [];
    state.kpiYear = y;
    exportKpiCSV();
    const files = [];
    for (const [n, b] of dl) files.push([n, await b64(b)]);
    out.exp.push({ y, files });
  }
  return out;
}"""

CUSTOM = [
    {"id": "c_a", "name": "협력사 방문 진단 / Level up", "unit": "건", "dir": "up", "agg": "sum"},
    {"id": "c_b", "name": "<점검> & \"만족도\"", "unit": "점", "dir": "up", "agg": "avg"},
    {"id": "c_c", "name": "재고 금액", "unit": "원", "dir": "down", "agg": "last"},
    {"id": "c_d", "name": "비율", "unit": "%", "dir": "x", "agg": "zzz"},
    {"id": "c_e", "name": "분기 합", "dir": "down", "agg": "sum"},
    {"id": "c_f", "name": "숨긴 직접 KPI", "unit": "건", "dir": "up", "agg": "sum"},
    {"id": "c_g", "name": "음수 목표", "unit": "건", "dir": "down", "agg": "sum"},
]
KPI = {
    "targets": {"2026": {"ppm": 500, "supClaim": "12", "recovery": 80, "ncr8d": 90, "claim": "", "defect": "abc", "copq": 10000000, "ncrDays": 20,
                         "ncrReply": 75.5, "inspPass": 0, "c_a": 30, "c_b": 4, "c_c": 50, "c_d": 100, "c_e": 3, "c_g": -1},
                "2025": {"ppm": 300, "c_a": 10, "c_b": -5}, "20x": {"ppm": 1}, "2023": None},
    "meta": {"ppm": {"group": "고유업무", "weight": 25, "period": "mc"}, "supClaim": {"group": "고유업무", "weight": "20", "period": "q"},
             "recovery": {"group": "고유업무", "weight": 15, "period": "m"}, "ncr8d": {"group": "고유업무", "weight": 20, "period": "x"},
             "claim": {"hide": True}, "defect": {"group": "기타", "weight": -5}, "copq": {"weight": "abc", "period": "mc"},
             "ncrDays": {"group": "전략과제", "weight": 5, "period": "mc"}, "c_a": {"group": "전략과제", "weight": 10, "period": "q"},
             "c_b": {"group": "전략과제", "weight": 10.5, "period": "mc"}, "c_c": {"group": "", "weight": 0, "period": "mc"},
             "c_e": {"period": "q", "weight": 3}, "c_f": {"hide": 1}},
    "custom": CUSTOM,
    "vals": {"c_a": {"2026-Q1": 2, "2026-Q2": "3", "2026-Q3": "", "2026-Q4": "x", "2026-01": 9, "2024-Q1": 1},
             "c_b": {"2026-01": 80, "2026-02": "85.5", "2026-03": "Infinity", "2026-04": 90, "2026-12": 70, "2026-13": 5, "2025-06": 60},
             "c_c": {"2026-03": 1234567.4, "2026-05": 2500000, "2026-11": "-1000"},
             "c_d": {"2026-01": 99.95, "2026-02": 0.04, "2026-03": 123.45},
             "c_e": {"2026-Q1": 1, "2026-Q4": 2, "2026-02": 7}, "ghost": {"2019-01": 1}, "c_f": None, "c_g": {"2026-01": 0}},
}
EXTRA = [   # 기한 날 종결 · 발행일보다 앞선 종결일 · 합격 / 불합격이 아닌 결과 · 다른 해 · 글자 날짜의 불량
    {"coll": "ncrs", "id": "nx1", "data": {"id": "nx1", "no": "NCR-X1", "issueDate": "2026-03-10", "reqType": "8D 보고서", "verifyDue": "2026-03-20",
                                          "verifyDate": "2026-03-20", "verifyResult": "유효"}},
    {"coll": "ncrs", "id": "nx2", "data": {"id": "nx2", "no": "NCR-X2", "issueDate": "2026-04-20", "reqType": "8D 보고서", "verifyDue": "2026-04-30",
                                          "verifyDate": "2026-04-10", "verifyResult": "유효"}},
    {"coll": "ncrs", "id": "nx3", "data": {"id": "nx3", "no": "NCR-X3", "issueDate": "abc", "reqType": "8D 보고서", "verifyDue": "2026-03-25",
                                          "verifyDate": "2026-03-21", "verifyResult": "유효"}},          # 평균 종결 일수가 NaN (v6 도 NaN)
    {"coll": "ncrs", "id": "nx4", "data": {"id": "nx4", "no": "NCR-X4", "issueDate": "2026-12-01", "reqType": "8D 보고서",
                                          "verifyDue": golden_data.TODAY, "verifyDate": golden_data.TODAY, "verifyResult": "유효"}},   # 기한이 오늘
    {"coll": "inspections", "id": "ix1", "data": {"id": "ix1", "partNo": "QP-1", "date": "2026-06-05", "result": "조건부"}},
    {"coll": "inspections", "id": "ix2", "data": {"id": "ix2", "partNo": "QP-1", "date": "2026-06-06", "result": ""}},
    {"coll": "defects", "id": "kx1", "data": {"id": "kx1", "date": "2023-05-01", "resp": "협력사", "source": "고객(클레임)", "qty": 1}},
    {"coll": "defects", "id": "kx2", "data": {"id": "kx2", "date": "abc", "qty": 1}},
]
DONE = {"targets": {"2026": {"c_x": 10}}, "meta": {"c_x": {"group": "전략과제", "weight": 100, "period": "mc"}},
        "custom": [{"id": "c_x", "name": "개선 과제", "unit": "건", "dir": "up", "agg": "sum"}], "vals": {"c_x": {"2026-01": 4, "2026-06": 8}}}
ODD = [[1, 2], {"targets": [1], "meta": "x", "custom": {"a": 1}, "vals": None}, {"custom": [{"id": "c_n"}], "meta": {"c_n": {"weight": 50}}}]


def with_kpi(recs: list[dict], kpi) -> list[dict]:
    recs = copy.deepcopy(recs)
    st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")["data"]
    st["kpi"] = copy.deepcopy(kpi)
    return recs


def empty(recs: list[dict]) -> list[dict]:
    return [copy.deepcopy(r) for r in recs if r["coll"] not in ("defects", "ncrs", "receipts", "inspections")]


Y = ["2026", "2025", "2024", "2027"]
VIEWS = {
    "기본": [["2026", None], ["2026", "copq"], ["2026", "ncr8d"], ["2026", "inspPass"], ["2026", "recovery"], ["2026", "ncrReply"], ["2026", "defect"],
            ["2026", "ncrDays"], ["2026", "claim"], ["2025", "ppm"], ["2027", None]],
    "설정": [["2026", None], ["2026", "c_a"], ["2026", "c_b"], ["2026", "c_c"], ["2026", "c_d"], ["2026", "c_e"], ["2026", "supClaim"], ["2026", "claim"],
            ["2026", "ncrDays"], ["2026", "copq"], ["2026", "c_f"], ["2026", "없는것"], ["2025", None], ["2024", "c_b"], ["2030", "c_a"], ["2026", "c_g"], ["2026", "ncr8d"]],
    "달성": [["2026", None], ["2025", None]],
    "빈": [["2026", None], ["2026", "ppm"]],
}


def sets() -> list[tuple[str, dict]]:
    """(이름, 계획) — 계획의 kpi 는 settings.kpi (없으면 넣지 않음), empty 면 불량 · NCR · 입고 · 정기검사를 뺌."""
    out = [("기본", {"views": VIEWS["기본"], "years": Y, "exp": ["2026", "2027"]}),
           ("설정", {"kpi": KPI, "extra": EXTRA, "views": VIEWS["설정"], "years": Y + ["2030"], "exp": ["2026", "2025"]}),
           ("달성", {"kpi": DONE, "views": VIEWS["달성"], "years": ["2026"], "exp": []})]
    for i, k in enumerate(ODD):
        out.append((f"이상{i + 1}", {"kpi": k, "views": [["2026", None]], "years": ["2026"], "exp": []}))
    out.append(("빈", {"empty": True, "views": VIEWS["빈"], "years": ["2026"], "exp": ["2026"]}))
    return out


def records(base: list[dict], o: dict) -> list[dict]:
    recs = empty(base) if o.get("empty") else base
    recs = with_kpi(recs, o["kpi"]) if "kpi" in o else copy.deepcopy(recs)
    for x in o.get("extra", []):
        recs.append({**copy.deepcopy(x), "rev": 1, "seq": len(recs) + 1})
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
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
                for name, o in sets():
                    out.append({"name": name, "plan": o, "out": pg.evaluate(JS, [records(base, o), o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "kpi_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "base": base, "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
