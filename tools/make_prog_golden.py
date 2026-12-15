"""진행 현황 골든 — v6.1 진행 현황 화면 (renderProg: 왼쪽 건 목록 · 거르기 단추 · 고르기, 오른쪽 건별 전체 이력 progHistHTML)
과 progOpen (다른 곳에서 이력 열기) 을 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_prog_golden.py /경로/qis-desktop

기록 묶음은 tools/make_dash_golden.py 와 같고, 이력이 고루 나오게 RCA 기록 (Log — 시각 · 기록자 · 조치 완료) · 불량 · NCR 기록 (구분 · 시각 ·
결과 · 사진 · 무효 · 자동) · 불량의 이슈 연결을 조금 더한다. 결과: tests/golden/prog_v61.json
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
import make_dash_golden as md  # noqa: E402
import make_issuelist_golden as mi  # noqa: E402
import make_qrqc_golden as mq  # noqa: E402

PORT = 8797
NOW = golden_data.TODAY + "T09:00:00.000Z"
JS = r"""(recs) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();
  czSyncAll();
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const oc = (e) => (e ? e.getAttribute('onclick') || '' : '');
  const D = { kind: '', owner: '', stale: '', sup: '', sort: 'stale', late: '', q: '', sel: null, hk: '', done: false };
  const draw = (pf) => {
    state.pf = { ...D, ...pf };
    const d = document.createElement('div');
    d.innerHTML = renderProg();
    const tool = d.querySelector('.pltool');
    const sels = tool.querySelectorAll('select');
    const list = {
      chips: [...tool.querySelectorAll('button')].map((b) => ({ t: T(b), on: b.classList.contains('on') })),
      kind: sels[0].value, sups: [...sels[1].options].map((o) => [o.value, T(o)]), sup: sels[1].value,
      owners: [...sels[2].options].map((o) => T(o)), owner: sels[2].value, q: tool.querySelector('input').value,
      head: [...d.querySelectorAll('.pgl thead th')].map(T),
      rows: [...d.querySelectorAll('.pgl tbody tr')].map((tr) => {
        const td = tr.querySelectorAll('td');
        if (td.length === 1) return { empty: T(td[0]) };
        const due = td[3], bg = due.querySelector('.bg');
        return { go: oc(tr), sel: tr.classList.contains('sel'), title: tr.title, name: T(td[0]), sup: T(td[1]), st: T(td[2]),
          due: bg ? { cls: bg.className.replace(/^bg ?/, ''), t: T(bg), title: bg.title || '' } : { t: T(due) }, dueTitle: due.title || '' };
      }),
      help: T(d.querySelector('.pgl .help')),
    };
    const h = d.querySelector('.pgr .pgh');
    let hist = null;
    if (h) {
      const r = d.querySelector('.pgr');
      hist = { h: T(h.querySelector('h3')), sub: T(h.querySelector('.muted')),
        btns: [...h.querySelectorAll('button')].filter((b) => !/A3/.test(b.textContent)).map((b) => ({ t: T(b), go: oc(b) })),
        flow: [...r.querySelectorAll('.pgflow > div')].map((x) => ({ cls: x.className, k: T(x.querySelector('b')), st: T(x.querySelector('span')),
          t: T(x.querySelector('small')), title: x.querySelector('small').title })),
        kinds: [...r.querySelectorAll('.pgf button')].map((b) => ({ t: T(b), on: b.classList.contains('on'), go: oc(b) })),
        auto: r.querySelector('.pgf input').checked,
        rows: [...r.querySelectorAll('table.pght tbody tr')].map((tr) => {
          const td = tr.querySelectorAll('td');
          if (td.length === 1) return { empty: T(td[0]) };
          const a = td[3].querySelector('a');
          return { date: T(td[0]), kind: T(td[1]), text: T(td[2]), src: T(a), go: oc(a), by: T(td[4]) };
        }),
        help: T(r.querySelector(':scope > .help')) };
    } else hist = { none: T(d.querySelector('.pgr')) };
    return { list, hist };
  };
  const all = progCases(), done = progDoneCases();
  const owners = [...new Set(all.map((c) => c.owner).filter(Boolean))];
  const F = [{}, { late: '1' }, { stale: '14' }, { done: true }, { kind: 'rca' }, { kind: 'ncr' }, { kind: 'defect' }, { kind: 'insp' },
    { owner: owners[0] || '없음' }, { sup: 's1' }, { q: 'qp-1' }, { q: '협력사S2' }, { done: true, kind: 'ncr' }, { done: true, q: 'rca' },
    { late: '1', kind: 'defect', sup: 's2' }, { done: true, late: '1', stale: '14' }, { q: owners[0] || '없음' }];
  const lists = F.map((f) => ({ f, ...draw(f).list }));
  // 고르기: 종류마다 앞의 두 건 + 끝난 건 셋 + 목록에 없는 끝난 건 (progClosed)
  const pick = [];
  for (const k of ['rca', 'ncr', 'defect', 'insp']) all.filter((c) => c.kind === k).slice(0, 2).forEach((c) => pick.push({ sel: { kind: c.kind, id: c.id } }));
  all.filter((c) => c.kind === 'insp' && inspOf(c.obj.partNo).some((r) => r.date)).slice(0, 2).forEach((c) => pick.push({ sel: { kind: c.kind, id: c.id } }));
  db.cases.filter((c) => (c.Log || []).some((x) => x.text === '시각 순서 시험') || (c.Status === '취소' && c.NcrId))
    .forEach((c) => pick.push({ sel: { kind: 'rca', id: c.id } }));
  done.slice(0, 3).forEach((c) => pick.push({ sel: { kind: c.kind, id: c.id }, done: true }));
  if (done.length) pick.push({ sel: { kind: done[0].kind, id: done[0].id } });
  pick.push({ sel: { kind: 'ncr', id: '없는번호' } });
  const hists = [];
  for (const p of pick) {
    const base = draw(p).hist;
    hists.push({ f: p, ...base });
    if (base.kinds) {
      for (const k of base.kinds.slice(1)) hists.push({ f: { ...p, hk: k.t }, ...draw({ ...p, hk: k.t }).hist });
      hists.push({ f: { ...p, hauto: false }, ...draw({ ...p, hauto: false }).hist });
    }
  }
  // progOpen: 다른 곳에서 이력 열기 — 끝난 건이면 '끝난 건' 보기로
  const opens = [];
  const go0 = go;
  go = () => {};
  for (const c of [...all.slice(0, 2), ...done.slice(0, 2)]) {
    state.pf = { ...D, late: '1', q: 'x', owner: 'y', hk: 'NCR', hauto: false };
    progOpen(c.kind, c.id);
    opens.push({ kind: c.kind, id: c.id, pf: JSON.parse(JSON.stringify(state.pf)) });
  }
  go = go0;
  return { lists, hists, opens };
}"""


def enrich(recs: list[dict], seed: int) -> list[dict]:
    """이력이 고루 나오게: RCA Log · 불량 · NCR 기록 여러 모양 · 불량 → 이슈 연결."""
    recs = copy.deepcopy(recs)
    rnd = random.Random(seed)
    pick = rnd.choice
    T = golden_data.TODAY
    issues = [r["data"] for r in recs if r["coll"] == "issues"]
    defs = {r["data"]["id"]: r["data"] for r in recs if r["coll"] == "defects"}
    for i in issues:
        for did in i.get("defectIds") or []:
            if did in defs and rnd.random() < 0.7:
                defs[did]["issueId"] = i["id"]
    acts = {}
    for r in recs:
        if r["coll"] == "actions":
            acts.setdefault(r["data"].get("CaseId"), []).append(r["data"])
    for r in recs:
        d = r["data"]
        if r["coll"] == "cases" and rnd.random() < 0.6:
            L = []
            for k in range(rnd.randint(1, 4)):
                day = golden_data._d(T, rnd, -60, 0)
                x = {"type": pick(["생성", "단계", "상태", "메모", "되돌림"]), "text": pick(["원인분석 → 대책", "협력사 방문", ""]), "by": pick(["홍길동", "", "김철수"])}
                f = rnd.random()
                if f < 0.4:
                    x["at"] = f"{day}T{rnd.randint(0, 23):02d}:{pick(['05', '30', '59'])}:00.000Z"
                    x["date"] = day
                elif f < 0.7:
                    x["date"] = day
                else:
                    x["at"] = f"{day}T0{rnd.randint(0, 9)}:00:00.000Z"
                L.append(x)
            done = [a for a in acts.get(d["id"], []) if a.get("ActionStatus") == "완료"]
            if done and rnd.random() < 0.5:
                L.append({"type": "조치 완료", "actId": done[0]["id"], "date": done[0].get("DoneDate") or T, "text": "조치 완료"})
            if d.get("Status") == "종결" and rnd.random() < 0.5:
                d["CloseDate"] = golden_data._d(T, rnd, -30, 0)
                L.append({"type": "종결", "date": d["CloseDate"], "text": "종결"})
            elif d.get("Status") == "종결" and rnd.random() < 0.7:
                d["CloseDate"] = golden_data._d(T, rnd, -30, 0)
            d["Log"] = L
        if r["coll"] in ("defects", "ncrs") and rnd.random() < 0.35:
            L = d.get("logs") if isinstance(d.get("logs"), list) else []
            for k in range(rnd.randint(1, 3)):
                x = {"date": golden_data._d(T, rnd, -50, 0), "text": pick(["통화 — 다음 주 회신", "현장 확인", ""])}
                if rnd.random() < 0.5:
                    x["kind"] = pick(["통화", "방문", "메일"])
                if rnd.random() < 0.4:
                    x["time"] = f"{rnd.randint(8, 18):02d}:{pick(['00', '30'])}"
                if rnd.random() < 0.3:
                    x["by"] = pick(["홍길동", "김철수"])
                if rnd.random() < 0.2:
                    x["result"] = "확인됨"
                if rnd.random() < 0.2:
                    x["photos"] = ["ph1", "ph2"]
                if rnd.random() < 0.1:
                    x["void"] = {"reason": "잘못", "at": NOW}
                if rnd.random() < 0.1:
                    x["sys"] = True
                if rnd.random() < 0.1:
                    x.pop("date")
                    x["at"] = golden_data._d(T, rnd, -10, 0) + "T03:00:00.000Z"
                L.append(x)
            d["logs"] = L
    return recs


def extra(recs: list[dict]) -> list[dict]:
    """정해 둔 경우 몇 가지: 같은 날 시각이 다른 RCA 기록 (시각 순서) · 시간대가 붙은 시각 · 취소된 RCA 에 묶인 NCR."""
    cases = [r["data"] for r in recs if r["coll"] == "cases"]
    day = golden_data.TODAY
    c0 = next(c for c in cases if c.get("Status") not in ("종결", "취소"))
    c0["Log"] = (c0.get("Log") or []) + [{"type": "메모", "text": "시각 순서 시험", "at": f"{day}T01:00:00.000Z"},
                                         {"type": "메모", "text": "시각 순서 시험", "at": f"{day}T05:00:00.000Z"},
                                         {"type": "메모", "text": "시각 순서 시험", "date": day, "at": f"{day}T08:30:00+09:00"}]
    c1 = next(c for c in cases if c.get("NcrId") and c.get("Status") not in ("종결", "취소") and c is not c0)
    c1["Status"] = "취소"
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [("기본", extra(enrich(md.ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=71), 5, 60), 7, 40)), 1))),
            ("최근 · PPM", enrich(md.ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=72, n_def=200, n_ncr=80, recent=True,
                                                                                settings={"ppmScar": 1, "ppmScarMonths": 1}), 6, 30), 8, 20)), 2)),
            ("적음", enrich(golden_data.make(seed=73, n_def=12, n_ncr=4, n_case=3), 3)),
            ("손", md.hand()),
            ("빈 DB", [])]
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
                except Exception:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page(timezone_id="UTC")
                pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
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
    dst = ROOT / "tests" / "golden" / "prog_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 목록", [len(x["rows"]) for x in o["lists"]], "| 이력", len(o["hists"]),
              [len(h.get("rows") or []) for h in o["hists"]][:12])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
