"""v6 규칙으로 정답(골든) 만들기 — qis-desktop 저장소와 크롬이 있어야 함 (CI 에서는 돌리지 않음).

  python tools/make_golden.py /경로/qis-desktop

v6 서버를 빈 데이터로 띄우고, 헤드리스 크롬에서 날짜를 TODAY 로 고정한 뒤
화면 안의 db 를 tools/golden_data.py 의 기록으로 바꾸고(migrate 포함) v6 규칙 함수를 불러 결과를 적는다.
결과: tests/golden/rules_v61.json  { today, sets: [{name, records, out}] }
"""
from __future__ import annotations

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

PORT = 8797
# v6 화면 안에서 돌리는 코드 — 입력 기록을 v6 이 읽는 모양으로 바꾸고(migrate) 규칙 함수를 부름
JS = r"""(recs) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  if (raw.bom) db.bom = migrate({ bom: raw.bom }).bom;
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  const pick = (o, ks) => { const x = {}; ks.forEach((k) => { if (o && k in o) x[k] = o[k]; }); return x; };
  const S = {};
  ['ncrRepeat','ncrQty','repeatWindow','sevA','sevB','reply8D','replySimple','replyDays','verifyDays','ntfDays','escCount',
   'evalPass','evalCond','d3Days','impactMap'].forEach((k) => (S[k] = db.settings[k]));
  const defects = db.defects.map((d) => {
    const v = sevOf(d);
    return { id: d.id,
      norm: pick(d, ['partNo', 'partName', 'supplierId', 'fgNo', 'fgName', 'inv', 'photos']),
      sev: { f: v.f, score: v.score, forced: v.forced, auto: v.auto, grade: v.grade, overridden: v.overridden, resp: v.resp,
             rp: v.rp, locked: v.locked },
      stage: defStage(d), stage0: defStage0(d), done: isDone(d), invOpen: !!invOpen(d), invInfo: invInfo(d), ntfDue: ntfDue(d),
      icaLevel: icaLevel(d), icaNeed: !!icaNeed(d), icaVerify: icaVerify(d), ncrReasons: ncrReasons(d),
      escAsk: escAsk(d), stageOf: stageOf(d.source) };
  });
  const ncrs = db.ncrs.map((n) => ({ id: n.id,
      norm: pick(n, ['reqType', 'notifyDate', 'requestDate', 'dueDate']),
      status: ncrStatus(n), notified: ncrNotified(n), notifyLate: notifyLate(n), closeDate: ncrCloseDate(n),
      flags: ncrFlags(n), verify: verifyInfo(n), rejects: ncrRejects(n), esc: ncrEsc(n), farState: farState(n),
      typeDays: typeDays(n.reqType),
      evals: (n.evals || []).map((e) => ({ score: evalScore(e), done: evalDone(e), verdict: evalVerdict(e) })) }));
  const pc = (all) => progCases(all).map((c) => ({ kind: c.kind, id: c.id, title: c.title, sub: c.sub, sup: c.sup, grade: c.grade,
      status: c.status, owner: c.owner, last: c.last, next: c.next, flags: c.flags, stale: c.stale, late: c.late }));
  const prog = { mine: pc(false), all: pc(true), noRca: pc('noRca') };
  const owns = { defects: db.defects.filter((d) => czOwns(d, 'defect')).map((d) => d.id),
                 ncrs: db.ncrs.filter((n) => czOwns(n, 'ncr')).map((n) => n.id) };
  const insp = db.parts.map((p) => ({ id: p.id, cycle: inspCycleOf(p), models: inspModelsOf(p), label: inspModelLabel(p),
      state: inspCycleOf(p) > 0 ? inspState(p) : null, due: inspDue(p), next: inspNext(p) }));
  const cont = {
    defects: db.defects.map((d) => { const o = defContain(d); return { id: d.id, rows: o.rows, fromNcr: o.fromNcr, text: defContainText(d),
      sum: ctSumText(o.rows), sd: d.ica ? sdOf(d.ica) : null, sdMsg: d.ica ? sdValidMsg(sdOf(d.ica), d.ica.docNA) : null,
      sdText: d.ica ? sdText(sdOf(d.ica), d.ica.docNA) : null, sdAny: d.ica ? sdAny(sdOf(d.ica)) : null }; }),
    cases: db.cases.map((c) => ({ id: c.id, own: czCtOwn(c), linked: czCtLinked(c), all: czCtAll(c), sum: ctSumText(czCtAll(c)),
      sd: sdOfCase(c), sdMsg: sdValidMsg(sdOfCase(c), c.DocNA), sdText: sdText(sdOfCase(c), c.DocNA) })),
  };
  const ms = lastMonths(today().slice(0, 7), 14);
  const ppm = {
    months: db.suppliers.map((s) => ({ id: s.id, rows: ms.map((m) => supMonthPpm(s.id, m)),
      range: [ppmRange(s.id, ms[0], ms[13]), ppmRange(s.id, '2026-09', '2026-11'), ppmRange(s.id, '2026-11', '2026-09'), ppmRange(s.id, '2026-12', '2027-02')],
      rcvRange: rcvSumRange(s.id, '2026-01', '2026-06') })),
    recs: ppmScarRecs().map((r) => ({ id: r.s.id, rows: r.rows, from: r.from, to: r.to })),
    presets: db.suppliers.map((s) => ppmScarPreset(s.id)),
    qty: db.defects.map((d) => [d.id, ppmCounts(d), ppmQty(d), shareOf(d)]),
    txt: [null, 0, 1.5, 2.5, 1234567.89].map(ppmTxt),
    lastMonths: [lastMonths('2026-01', 3), lastMonths('2026-12', 1)], nextMonth: ['2026-12', '2026-01'].map(nextMonth),
  };
  const cellOf = (d) => {
    const div = document.createElement('div');
    div.innerHTML = actCell(d);
    const lines = [...div.querySelectorAll('.act:not(.nx)')].map((e) => {
      const ak = e.querySelector('.ak').textContent, a = e.querySelector('a');
      return [ak, e.textContent.slice(ak.length), a ? [...a.classList].filter((c) => c !== 'bg')[0] || '' : ''];
    });
    const todos = [...div.querySelectorAll('.nx button')].map((b) => [b.textContent, b.title]);
    const last = div.lastElementChild;
    return { lines, todos, note: last && !last.classList.contains('act') ? last.textContent : '' };
  };
  const dl = db.defects.map((d) => {
    const s = defStage(d), n = d.ncrId ? db.ncrs.find((x) => x.id === d.ncrId) : null,
      v = s.done ? (n ? verifyInfo(n) : icaVerify(d)) : null;
    return { id: d.id, cell: cellOf(d), stage: s, verify: v, vd: (n ? n.verifyDue : d.ica && d.ica.verifyDue) || '-',
      cost: costTotal(d), needCost: needCost(d), claim: claimStatus(d), needClaim: needClaim(d), won: won(costTotal(d)) };
  });
  const F = [{}, { from: '2026-10-01' }, { to: '2026-09-30' }, { from: '2026-11-01', to: '2026-11-30' }, { sup: 's2' }, { type: '치수' },
    { sev: 'A' }, { sev: 'B' }, { sev: 'C' }, { q: 'qp-1' }, { q: '협력사s3' }, { q: '기록' }, { q: 'burr' }, { q: '홍길동' }, { q: 'a1' },
    ...['open', '처리 대기', 'inv', 'NCR 발행 필요', 'ica', 'ncrRec', '공동 귀책 — 분담 협의', '처리 중', '대책서 대기', '대책서 검토',
      '대책서 보완', 'done', 'vwait'].map((status) => ({ status })), { status: 'open', sev: 'A', sup: 's1' }];
  const filt = F.map((f) => { state.df = { from: '', to: '', sup: '', status: '', type: '', sev: '', q: '', ...f };
    return { f, ids: filteredDefects().map((d) => d.id) }; });
  return { settings: S, defects, ncrs, prog, owns, insp, cont, ppm, dl, filt, invLate: invLateN() };
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [
        ("기본 설정", golden_data.make(seed=7)),
        ("바꾼 설정", golden_data.make(seed=21, n_def=200, n_ncr=80, settings={
            "sevA": "10", "sevB": 6, "ncrRepeat": 2, "ncrQty": "30", "repeatWindow": 60, "reply8D": "", "replySimple": 4,
            "ntfDays": "20", "escCount": 3, "evalPass": 70, "evalCond": "50", "impactMap": {"치수": 4, "기타": 1}})),
        ("최근 기록 (새 완료 조건)", golden_data.make(seed=33, n_def=260, n_ncr=110, recent=True)),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "QIS_DATA_DIR": str(Path(tmp) / "data"), "QIS_PORT": str(PORT)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
                    break
                except Exception:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page()
                pg.clock.set_fixed_time(f"{golden_data.TODAY}T09:00:00")
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == golden_data.TODAY
                out = []
                for name, recs in sets:
                    out.append({"name": name, "records": recs, "out": pg.evaluate(JS, recs)})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "rules_v61.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"today": golden_data.TODAY, "source": f"qis-desktop {rev}", "sets": out}, ensure_ascii=False),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — " +
          ", ".join(f"{s['name']}: 불량 {len(s['out']['defects'])} · NCR {len(s['out']['ncrs'])}" for s in out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
