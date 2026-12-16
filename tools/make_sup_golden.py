"""협력사 품질 골든 (6단계-다1) — v6.1 18-supplier.js supStats · renderSup (협력사별 품질 현황 표 · 정렬) · rcvOverview (월별 입고수량 현황) ·
supDetail (협력사 품질 이력 카드) · contactCard (연락처 카드) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_sup_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록 (협력사 5 · 불량 · NCR · 입고).
- 협력사: 기본 + 이름 순서 (한글 · 영문 · 대소문자 · 숫자) · 품목 · 연락처 (주담당 · 종료 · 옛 형식) · 변경 이력 · 감점 · 기록 없는 협력사 · 등급 기준을 바꾼 설정.
- 빈: 협력사 없음.
그림표 (pareto · barChart) 는 넘기는 값을 적음 — 그림 자체는 대시보드 골든이 이미 비교함.
결과: tests/golden/sup_v61.json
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

PORT = 8805
NOW = golden_data.TODAY + "T09:00:00.000Z"
SQ = ["name", "items", "cnt", "nA", "qty", "rcv", "ppm", "grade", "ncr", "open", "late", "avgReply", "avgEval", "firstPass", "escN", "pen", "cost", "rec", "os"]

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
  const txt = (td) => {
    const x = document.createElement('div');
    x.innerHTML = td.innerHTML.replace(/<br>/g, '\n').replace(/<\/(span|div|a|b)>/g, '</$1> ');
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const bgs = (el) => [...el.querySelectorAll('span.bg, a.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.trim()]);
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = () => {};
  let charts = [];
  pareto = (m, unit) => { charts.push({ kind: 'pareto', map: Object.entries(m), unit }); return ''; };
  barChart = (labels, series) => { charts.push({ kind: 'bar', labels, series: JSON.parse(JSON.stringify(series)) }); return ''; };
  const rowsOf = (tb) => [...tb.querySelectorAll('tr')].map((tr) => { const tds = [...tr.querySelectorAll('td')];
    return { cells: tds.map(txt), badges: tds.map(bgs), cs: tds.length === 1 ? tds[0].getAttribute('colspan') : null,
      op: tr.getAttribute('style') || '' }; });
  const out = { lists: [], rcv: [], detail: [], contact: [] };
  fresh();
  // ---- 협력사별 품질 현황 ----
  for (const [from, to, k, d] of opts.lists) {
    state.supFrom = from; state.supTo = to; msState.supq = { k, d };
    const div = document.createElement('div');
    div.innerHTML = renderSup();
    const det = div.querySelectorAll('details')[0];
    const ths = [...det.querySelectorAll('thead th')].map((th) => [T(th), th.title, th.className]);
    out.lists.push({ from, to, k, d, help: T(div.querySelector('.help')), sum: T(det.querySelector('summary')), ths,
      rows: rowsOf(det.querySelector('tbody')), ids: [...det.querySelectorAll('tbody a.lk')].map((a) => a.getAttribute('onclick').match(/'(.*)'/)[1]) });
  }
  // ---- 월별 입고수량 현황 ----
  for (const [y, k, d] of opts.rcv) {
    state.rcvYear = y; msState.rcvq = { k, d };
    const div = document.createElement('div');
    div.innerHTML = rcvOverview();
    out.rcv.push({ y, k, d, years: [...div.querySelectorAll('select option')].map((o) => [o.textContent, o.selected]),
      ths: [...div.querySelectorAll('thead th')].map((th) => T(th)), rows: rowsOf(div.querySelector('tbody')),
      grey: [...div.querySelectorAll('tbody a.lk')].map((a) => a.style.color !== 'inherit').slice(0, 40),
      months: [...div.querySelectorAll('tbody a.lk')].map((a) => a.getAttribute('onclick').match(/'(.*)'/)[1]).slice(0, 13) });
  }
  // ---- 품질 이력 카드 ----
  for (const [id, from, to] of opts.detail) {
    state.supFrom = from; state.supTo = to; charts = [];
    supDetail(id);
    const mb = $('#mbody');
    const tws = [...mb.querySelectorAll('.tw')];
    out.detail.push({ id, from, to, title: $('#mt').textContent, help: T(mb.querySelector('.help')), secs: [...mb.querySelectorAll('.sec')].map(T),
      noContact: T(mb.querySelector(':scope form > .muted')), contacts: tws.length === 3 ? rowsOf(tws[0].querySelector('tbody')) : null,
      defects: rowsOf(tws[tws.length - 2].querySelector('tbody')), ncrs: rowsOf(tws[tws.length - 1].querySelector('tbody')), charts,
      foot: [...$('#mfoot').querySelectorAll('button')].map((b) => T(b)) });
  }
  // ---- 연락처 카드 ----
  for (const id of opts.contact) {
    contactCard(id);
    const mb = $('#mbody');
    const tw = mb.querySelector('.tw');
    out.contact.push({ id, title: $('#mt').textContent, contacts: tw ? rowsOf(tw.querySelector('tbody')) : null,
      ths: tw ? [...tw.querySelectorAll('th')].map(T) : null, none: tw ? '' : T(mb.querySelector('form > .muted')),
      log: [...mb.querySelectorAll('ul.act li')].map(T), logNone: mb.querySelector('ul.act') ? '' : T([...mb.querySelectorAll('form > .muted')].pop()),
      tels: [...mb.querySelectorAll('a[href]')].map((a) => a.getAttribute('href')),
      foot: [...$('#mfoot').querySelectorAll('button')].map((b) => T(b)) });
  }
  return out;
}"""


def enrich(recs: list[dict], seed: int = 13) -> list[dict]:
    rnd = random.Random(seed)
    recs = copy.deepcopy(recs)
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")["data"]
    st.update({"gradeA": 100, "gradeB": "500", "gradeC": 3000, "escCount": 1, "evalPass": 85, "evalCond": 60})
    sups = {r["id"]: r["data"] for r in recs if r["coll"] == "suppliers"}
    sups["s1"].update({"items": "브래킷 · <볼트>", "contacts": [
        {"id": "c1", "role": "품질 담당", "name": "김품질", "dept": "품질팀/과장", "phone": "02-123-4567", "mobile": "010 1234 5678", "email": "q@s1.co.kr",
         "primary": True, "active": True, "since": "2024-01-01", "until": "", "note": "<주> 연락"},
        {"id": "c2", "role": "영업 담당", "name": "이영업", "dept": "", "phone": "", "mobile": "+82-10-9999-0000", "email": "", "primary": False,
         "active": False, "since": "", "until": "2026-06-30", "note": ""},
        {"id": "c3", "role": "SCM · 물류", "name": "박물류", "dept": "물류", "phone": "031-000", "mobile": "", "email": "l@s1", "active": True}],
        "contactLog": [{"at": "2026-11-02 10:00", "ts": "2026-11-02T01:00:00Z", "text": "이영업 종료", "reason": "퇴사"},
                       {"at": "2026-12-01 09:00", "text": "김품질 주담당", "reason": ""},
                       {"at": "2026-10-01", "ts": "2026-12-05T00:00:00Z", "text": "<태그> 바꿈"}]})
    sups["s2"].update({"items": "하네스", "contact": " 옛담당 ", "phone": "02-777", "email": "old@s2"})       # 옛 형식 (contacts 없음)
    sups["s3"].update({"contacts": [{"id": "c9", "role": "", "name": "종료만", "active": False, "until": "2025-12-31", "primary": True}]})
    for sid, name in (("s6", "ABC 정밀"), ("s7", "abc 정밀"), ("s8", "가나 산업"), ("s9", "Z-10"), ("s10", "Z-9"), ("s11", "기록 없음")):
        add("suppliers", sid, {"id": sid, "name": name, "code": sid.upper(), "items": rnd.choice(["", "사출", "도장"])})
    dfs = [r["data"] for r in recs if r["coll"] == "defects"]
    ncrs = [r["data"] for r in recs if r["coll"] == "ncrs"]
    for d in rnd.sample(dfs, 60):
        d["supplierId"] = rnd.choice(["s6", "s7", "s8", "s9", "s10"])
    for n in ncrs:
        if rnd.random() < 0.3:
            n["penalty"] = rnd.choice([5, "10", 0, "x", 2.5])
        if rnd.random() < 0.15:
            n["supplierId"] = rnd.choice(["s6", "s8"])
    for k, sid in enumerate(["s6", "s7", "s8", "s9", "s10"]):
        for m in ("2026-10", "2026-11", "2026-12"):
            if rnd.random() < 0.7:
                add("receipts", f"rx{k}{m}", {"id": f"rx{k}{m}", "supplierId": sid, "month": m, "qty": rnd.choice([1000, 50000, "2000"])})
    add("receipts", "ry1", {"id": "ry1", "supplierId": "s1", "month": "2024-03", "qty": 10})
    # 불량수량이 같으면 불량건수 순 (영점 공업 2건 · 기록 없음 0건 — 이름 순과 반대), 유형 없는 불량 → '(미지정)'
    add("suppliers", "s12", {"id": "s12", "name": "영점 공업", "code": "S12"})
    base = next(d for d in dfs if d.get("date", "") >= "2026-01-01")
    for k, (typ, qty) in enumerate((("", 0), ("치수", "0"))):
        d = copy.deepcopy(base)
        d.update({"id": f"dz{k}", "supplierId": "s12", "date": "2026-05-0" + str(k + 1), "type": typ, "qty": qty, "resp": "협력사", "ncrId": "",
                  "costs": [{"id": f"cz{k}", "amt": 1000 * (k + 1)}, {"id": f"cy{k}", "date": "2025-01-01", "amt": 7}]})   # 날짜 없는 비용 줄은 불량 발생일
        add("defects", d["id"], d)
    add("suppliers", "s13", {"id": "s13", "name": "옛 전화만", "code": "S13", "contact": "  ", "phone": "02-1"})        # 이름 없는 옛 연락처
    # 기호 · 띄어쓰기 · 숫자가 든 이름 (ICU 'ko' 순서: 공백 · 기호 → 숫자 → 한글 → 영문), 입고 · 불량이 같아 이름 순서로만 갈림
    for sid, name in (("s14", "(주)가람"), ("s15", "가 나 산업"), ("s16", "-가 공업"), ("s17", "가_1 정공"), ("s18", "1가 화학"), ("s19", "가나 산업"),
                      ("s20", "가·나 기공"), ("s21", "가(구형) 산업"), ("s22", "가《나》 상사")):
        add("suppliers", sid, {"id": sid, "name": name, "code": sid.upper()})
        add("receipts", f"rz{sid}", {"id": f"rz{sid}", "supplierId": sid, "month": "2026-11", "qty": 500})
    return recs


def empty(recs: list[dict]) -> list[dict]:
    return [copy.deepcopy(r) for r in recs if r["coll"] != "suppliers"]


def plan(recs: list[dict], big: bool) -> dict:
    sids = [r["id"] for r in recs if r["coll"] == "suppliers"]
    T = golden_data.TODAY
    periods = [("2026-01-01", T), ("2026-12-01", "2026-12-31"), ("2025-01-01", "2026-12-31"), ("2026-06-01", "2026-05-01"), ("", T),
               ("2026-11-15", "2026-12-10")]
    lists = [[f, t, "", 1] for f, t in periods]
    if big:
        lists += [[periods[0][0], periods[0][1], k, d] for k in SQ for d in (1, -1)]
        lists += [[periods[2][0], periods[2][1], k, -1] for k in ("ppm", "avgReply", "grade", "name")]
    rcv = [[y, "", 1] for y in ("2026", "2025", "2024")]
    if big:
        rcv += [["2026", k, d] for k in ("name", "tot", "m1", "m12", "m10") for d in (1, -1)]
    det = [[sid, f, t] for sid in sids for f, t in periods[:2]] + [["s1", "", T], ["s1", "2026-06-01", "2026-05-01"]] if sids else []
    return {"lists": lists, "rcv": rcv, "detail": det if big else det[:4], "contact": sids}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    sets = [("기본", base, plan(base, True)), ("협력사", ex, plan(ex, True)), ("빈", empty(base), plan(empty(base), False))]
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
                for name, recs, o in sets:
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [recs, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "sup_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
