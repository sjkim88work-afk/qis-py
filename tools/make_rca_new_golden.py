"""RCA 만들기 · 삭제 · 보고서 골든 — v6.1 czCreateCase · czFromDefect · czFromNcr · czNewCaseModal ('등록') · issRoute(…, 'rca') ·
czDelCase · czReport (anaReport 포함) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rca_new_golden.py /경로/qis-desktop

기록 묶음: 기본 · 적음 · 손 (RCA 목록 골든과 같은 기록), 번호 (적음 + 번호 형식 설정), 분석 (워크시트를 채운 RCA — 보고서의 분석 요약).
결과: tests/golden/rca_new_v61.json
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
import golden_data
import make_rca_case_golden as M

PORT = 8803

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
  const txt = (h) => { const d = document.createElement('div'); d.innerHTML = h; return T(d); };
  let toastMsg = '', seq = 0, asked = [], answers = [], opened = null, uids = [], modal = null, report = null, closed = 0;
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  czSoft = () => {};
  toast = (m) => { toastMsg = String(m); };
  takeSnap = async () => null;
  offerUndo = (s, m) => { toastMsg = String(m); };
  closeModal = () => { closed += 1; };
  czOpenCase = (id, tab) => { opened = [id, tab || null]; };
  openModal = (title, body, btns) => { modal = { title, body, btns }; };
  reportWin = () => ({});
  reportShow = (w, html, fname) => { report = { html, fname }; };
  askConfirm = async (o) => {
    asked.push({ title: o.title || '', msg: o.msg ? txt(o.msg) : '', items: (o.items || []).map(txt), note: o.note || '', ok: o.ok || '' });
    return answers.length ? answers.shift() : true;
  };
  const R0 = Math.random;
  Math.random = () => { seq += 1; const r = (seq * 0.0137) % 1; uids.push(Date.now().toString(36) + r.toString(36).slice(2, 9)); return r; };
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const K = ['cases', 'defects', 'ncrs', 'actions', 'issues'];
  const snap = () => Object.fromEntries(K.map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))]));
  const diff = (a) => {
    const out = [];
    for (const k of K) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    return out;
  };
  const begin = (keep) => { toastMsg = ''; if (!keep) seq = 0; asked = []; opened = null; uids = []; modal = null; report = null; closed = 0; };
  const run = async (ans, fn, keep) => {
    if (!keep) fresh();
    begin(keep);
    answers = [...ans];
    const s0 = snap();
    const ret = await fn();
    czSyncAll();
    return { ret: ret === undefined ? null : ret, toast: toastMsg, asked, opened, uids, closed, seq: num(db.meta.caseSeq), changes: diff(s0) };
  };
  const newCase = async (form) => {
    czNewCaseModal();
    const m = modal;
    gather = () => Object.fromEntries(Object.entries(Object.assign({ Title: '', Origin: '수입검사', part: '', DefectType: '', DefectQty: '', Description: '', SevS: '', ImpI: '', Response: '' }, form))
      .map(([k, v]) => [k, typeof v === 'string' ? v.trim() : v]));          // v6 gather 는 값의 앞뒤 공백을 뺌
    await m.btns[1].fn();
  };
  const ops = [];
  fresh();
  const pick = (L, n) => L.slice(0, n);
  const defs = pick(db.defects.map((d) => d.id), opts.nDef);
  const ncrs = pick(db.ncrs.map((n) => n.id), opts.nNcr);
  const iss = pick((db.issues || []).map((i) => i.id), opts.nIss);
  const cases = db.cases.map((c) => c.id);
  for (const id of defs) ops.push({ op: 'fromDefect', id, ans: [true], ...(await run([true], () => czFromDefect(id))) });
  for (const id of defs.slice(0, 4)) ops.push({ op: 'fromDefect', id, ans: [false], ...(await run([false], () => czFromDefect(id))) });
  ops.push({ op: 'fromDefect', id: 'zz', ans: [true], ...(await run([true], () => czFromDefect('zz'))) });
  for (const id of ncrs) ops.push({ op: 'fromNcr', id, ans: [true], ...(await run([true], () => czFromNcr(id))) });
  for (const id of ncrs.slice(0, 4)) ops.push({ op: 'fromNcr', id, ans: [false], ...(await run([false], () => czFromNcr(id))) });
  ops.push({ op: 'fromNcr', id: 'zz', ans: [true], ...(await run([true], () => czFromNcr('zz'))) });
  for (const id of iss) ops.push({ op: 'fromIssue', id, ans: [true], ...(await run([true], () => issRoute(id, 'rca'))) });
  for (const id of iss.slice(0, 2)) ops.push({ op: 'fromIssue', id, ans: [false], ...(await run([false], () => issRoute(id, 'rca'))) });
  const pn = (db.parts[0] || {}).partNo || '';
  const forms = [
    { Title: '' },
    { Title: '   ' },
    { Title: '도어래치 스프링 파단' },
    { Title: '  앞뒤 공백  ', Description: '\n  여러 줄\n', DefectQty: ' 7 ', part: ' ' + pn + ' ' },
    { Title: '고객 클레임', Origin: '고객사', part: pn, DefectType: '치수', DefectQty: '12', Description: '두 줄\n내용', SevS: '4', ImpI: '5', Response: '8D' },
    { Title: '필드 건', Origin: '필드', part: pn, SevS: '1', ImpI: '1', Response: '간이 대책서' },
    { Title: '없는 품번', part: 'NO-SUCH-PART', SevS: '3', ImpI: '3', Response: '현장조치' },
    { Title: '공정 건', Origin: '공정', part: pn, SevS: '2', ImpI: '3' },
  ].concat(opts.forms || []);
  for (const f of forms) {
    for (const ans of (f.part === 'NO-SUCH-PART' ? [[true], [false]] : [[true]])) ops.push({ op: 'newCase', form: f, ans, ...(await run(ans, () => newCase(f))) });
  }
  for (const id of cases) ops.push({ op: 'delCase', id, ans: [true], ...(await run([true], () => czDelCase(id))) });
  for (const id of cases.slice(0, 2)) ops.push({ op: 'delCase', id, ans: [false], ...(await run([false], () => czDelCase(id))) });
  // 한 세션에서 만들기 → 지우기 → 만들기 (지운 번호를 다시 쓰지 않음 — db.meta.caseSeq)
  {
    fresh();
    const steps = [];
    steps.push({ op: 'newCase', form: { Title: '첫째', Response: '' }, ...(await run([true], () => newCase({ Title: '첫째' }), true)) });
    const cid = (steps[0].opened || [])[0];
    steps.push({ op: 'delCase', id: cid, ...(await run([true], () => czDelCase(cid), true)) });
    steps.push({ op: 'newCase', form: { Title: '둘째', Response: '8D' }, ...(await run([true], () => newCase({ Title: '둘째', Response: '8D' }), true)) });
    steps.push({ op: 'newCase', form: { Title: '셋째' }, ...(await run([true], () => newCase({ Title: '셋째' }), true)) });
    ops.push({ op: 'chain', steps });
  }
  const reports = [];
  for (const id of cases) {
    fresh(); begin();
    czUi.caseId = id;
    czReport();
    reports.push({ id, html: report ? report.html : null, fname: report ? report.fname : null });
  }
  fresh(); begin(); czUi.caseId = 'zz'; czReport();
  reports.push({ id: 'zz', html: report ? report.html : null, fname: null });
  Math.random = R0;
  return { ops, reports };
}"""


def numbered(recs: list[dict]) -> list[dict]:
    """'번호' — 번호 형식 설정 (RCA 는 연 단위, 사내 8D 는 기본 형식 · 초기화 없음) 과 그 형식에 맞는 / 다른 해의 / 맞지 않는 번호."""
    recs = copy.deepcopy(recs)
    st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")["data"]
    st["rcaFormat"], st["rcaReset"] = "R{YY}-{SEQ3}", "year"
    cs = [r["data"] for r in recs if r["coll"] == "cases"]
    nos = [("R26-007", "2026-03-02"), ("R25-031", "2025-12-30"), ("I8D-20261201-0009", "2026-12-01")]
    for c, (no, d) in zip(cs, nos):
        c["CaseNo"], c["Created"] = no, d
    return recs


def quantities(recs: list[dict]) -> list[dict]:
    """'수량' — 영향도 I 의 경계 (1000 · 100) 와 천 단위 쉼표 · 소수 수량 (NCR 물음의 'N개')."""
    recs = copy.deepcopy(recs)
    by = {(r["coll"], r["id"]): r["data"] for r in recs}
    by[("defects", "h1")]["qty"] = 1000
    by[("defects", "h2")]["qty"] = 100
    h3 = {**copy.deepcopy(by[("defects", "h1")]), "id": "h3", "qty": 1234.5}
    h4 = {**copy.deepcopy(by[("defects", "h1")]), "id": "h4", "qty": 0.5}
    h5 = {**copy.deepcopy(by[("defects", "h2")]), "id": "h5", "qty": 99}
    for d in (h3, h4, h5):
        d.pop("caseId", None)
        d.pop("ncrId", None)
    recs += [{"coll": "defects", "id": d["id"], "data": d} for d in (h3, h4, h5)]
    by[("ncrs", "hn1")]["defectIds"] = ["h3", "h4"]
    by[("ncrs", "hn2")]["defectIds"] = ["h5"]
    for c in ("hc1", "hc2"):
        by[("cases", c)]["NcrId"] = ""
    for n in ("hn1", "hn2"):
        by[("ncrs", n)]["caseId"] = ""
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    import make_rca_ana_golden as A
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in M.LIST["sets"]}
    ana = A.analysed(by["기본"]["records"], 7, 26)
    sets = [("기본", by["기본"]["records"], {"nDef": 80, "nNcr": 50, "nIss": 30}),
            ("적음", by["적음"]["records"], {"nDef": 99, "nNcr": 99, "nIss": 99}),
            ("손", by["손"]["records"], {"nDef": 99, "nNcr": 99, "nIss": 99}),
            ("번호", numbered(by["적음"]["records"]), {"nDef": 6, "nNcr": 4, "nIss": 1, "forms": [{"Title": "사내 8D", "Response": "8D"}]}),
            ("분석", ana, {"nDef": 0, "nNcr": 0, "nIss": 0}),
            ("수량", quantities(by["손"]["records"]), {"nDef": 99, "nNcr": 99, "nIss": 0})]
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
                pg.clock.set_fixed_time(M.LIST["now"].replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == M.LIST["today"]
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                out = []
                for name, recs, o in sets:
                    out.append({"name": name, "out": pg.evaluate(JS, [recs, o])})
                    if name in ("번호", "분석", "수량"):
                        out[-1]["records"] = recs          # 나머지 묶음의 기록은 rca_list_v61.json
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rca_new_v61.json"
    dst.write_text(json.dumps({"today": M.LIST["today"], "now": M.LIST["now"], "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 일", len(o["ops"]), "| 보고서", len(o["reports"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
