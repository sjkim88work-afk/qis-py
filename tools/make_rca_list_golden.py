"""RCA 목록 · 조치 목록 골든 — v6.1 RCA 화면 (czRender: 'RCA 목록' · '조치' 단추와 숫자, czViewCases 거르기 · 줄, czViewActions)
과 SharePoint 이전용 CSV (czCSV) 를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rca_list_golden.py /경로/qis-desktop

기록 묶음은 A3 골든 (tests/golden/a3_v61.json) 의 기본 · 적음 · 손 묶음에 목록 칸이 고루 차도록 RCA (부품 · 재확인일 · 공 · 다음 행동 ·
옛 번호 · S·I · FAR 점수) · 조치 (담당 · 외부 담당) 값을 더한 것과 빈 DB. 결과: tests/golden/rca_list_v61.json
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

PORT = 8799
A3 = json.loads((ROOT / "tests" / "golden" / "a3_v61.json").read_text(encoding="utf-8"))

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
  const draw = () => { const d = document.createElement('div'); d.innerHTML = czRender(); return d; };
  const segOf = (d) => [...d.querySelectorAll('.seg a[data-act="czNav"]')].map((a) => ({ v: a.dataset.v, t: T(a), on: a.classList.contains('on') }));
  const F0 = { q: '', stage: '', tier: '', status: '미종결', ball: '', late: '', todo: '' };
  const parts = db.parts.filter((p) => db.cases.some((c) => c.PartId === p.id));
  const F = [{}, { status: '' }, { status: '진행중' }, { status: '보류' }, { status: '종결' }, { status: '취소' }, { late: '1' }, { stage: '대책' },
    { stage: '접수', status: '' }, { tier: 'TIER 3' }, { tier: 'TIER 0', status: '' }, { ball: '나' }, { ball: '협력사', status: '' }, { todo: 'mine' },
    { todo: 'chase' }, { todo: 'mine', status: '' }, { q: 'rca-00' }, { q: 'RCA 1' }, { q: '협력사S1', status: '' }, { q: 'legacy' },
    { q: parts[0] ? parts[0].partNo.toLowerCase() : 'x' }, { q: parts[0] ? parts[0].name : 'x', status: '' }, { q: '긁힘' }, { q: '없는 글' }];
  const cases = F.map((f) => {
    czUi.view = 'cases';
    czUi.filt = { ...F0, ...f };
    const d = draw();
    const bar = d.querySelector('.bar:not(.noprint)');
    const sel = [...bar.querySelectorAll('select')].map((s) => ({ k: s.dataset.k, v: s.value, opts: [...s.options].map((o) => [o.value, T(o)]) }));
    const todo = [...bar.querySelectorAll('button')].filter((b) => /todo/.test(b.getAttribute('onclick') || '')).map((b) => ({ t: T(b), on: b.classList.contains('on') }));
    const rows = [...d.querySelectorAll('table.t tbody tr')].map((tr) => {
      const td = tr.querySelectorAll('td');
      if (td.length === 1) return { empty: T(td[0]) };
      const span = (e, s) => { const x = e.querySelector(s); return x ? { t: T(x), cls: x.className } : null; };
      const dc = (e) => { const x = e.querySelector(':scope > span:not(.bg)'); return { t: x ? T(x) : (e.childNodes[0] && e.childNodes[0].nodeType === 3 ? e.childNodes[0].textContent : ''), cls: x ? x.className : '' }; };
      const bg = td[11].querySelector('.bg');
      return {
        id: tr.dataset.id, late: tr.classList.contains('late'), cells: [...td].map(T),
        partMuted: td[2].childNodes.length === 1 && !!td[2].querySelector(':scope > .muted'),
        supMuted: !!td[3].querySelector('.muted'), ncr: T(td[4].querySelector('.bg.inf')), nd: T(td[4].querySelector('.bg.mut')),
        tier: span(td[5], '.badge'), st: span(td[7], '.badge'), ballMe: td[8].querySelector('.ball').classList.contains('me'),
        recheck: dc(td[10]), bump: td[10].querySelector('[data-act="bump"]') ? td[10].querySelector('[data-act="bump"]').title : null,
        target: dc(td[11]), lateBg: bg ? { cls: bg.className.replace(/^bg ?/, ''), t: T(bg), title: bg.title || '' } : null,
      };
    });
    return { f, seg: segOf(d), h1: T(d.querySelector('h1')), sub: T(d.querySelector('p.sub')), sel, todo,
      q: bar.querySelector('input').value, head: [...d.querySelectorAll('table.t thead th')].map(T), rows, start: !!d.querySelector('.card.start') };
  });
  const acts = [];
  const owners0 = db.settings.owners.slice();
  for (const o of [owners0, []]) {
    db.settings.owners = o;
    for (const v of ['open', 'late', 'mine', 'all']) {
      czUi.view = 'actions';
      czUi.actFilt = v;
      const d = draw();
      const rows = [...d.querySelectorAll('table.t tbody tr')].map((tr) => {
        const td = tr.querySelectorAll('td');
        if (td.length === 1) return { empty: T(td[0]) };
        const val = (k) => { const e = tr.querySelector(`[data-f="${k}"]`); return e ? e.value : null; };
        const a = td[0].querySelector('a');
        return { case: T(td[0]), caseId: a ? a.dataset.id : null, del: tr.querySelector('[data-act="delAct"]').dataset.id,
          lateStyle: (tr.querySelector('[data-f="DueDate"]').getAttribute('style') || '').includes('var(--red)'),
          ...Object.fromEntries(['Title', 'Category', 'Assignee', 'ExternalOwner', 'DueDate', 'DoneDate', 'ActionStatus'].map((k) => [k, val(k)])) };
      });
      const bar = d.querySelector('.bar:not(.noprint)');
      acts.push({ owners: o.length, v, seg: segOf(d), h1: T(d.querySelector('h1')), sub: T(d.querySelector('p.sub')),
        tabs: [...bar.querySelectorAll('.seg a')].map((a) => ({ v: a.dataset.v, t: T(a), on: a.classList.contains('on') })),
        note: T([...bar.querySelectorAll(':scope > .muted')][0]), head: [...d.querySelectorAll('table.t thead th')].map(T), rows });
    }
  }
  db.settings.owners = owners0;
  const csv = {};
  const dl0 = downloadCSVText;
  downloadCSVText = (name, rows) => { csv._last = { name, text: '﻿' + rows.map((r) => r.map(csvCell).join(',')).join('\r\n') }; };
  for (const l of ['cases', 'actions', 'parts', 'suppliers']) { czCSV(l); csv[l] = csv._last; }
  delete csv._last;
  downloadCSVText = dl0;
  const k = czCounts();
  return { cases, acts, csv, counts: { mine: k.mine, chase: k.chase, lateActs: k.lateActs, open: k.open } };
}"""


def rca_extra(recs: list[dict], seed: int) -> list[dict]:
    recs = copy.deepcopy(recs)
    rnd = random.Random(seed)
    pick = rnd.choice
    T = golden_data.TODAY
    parts = [r["data"] for r in recs if r["coll"] == "parts"]
    cases = [r["data"] for r in recs if r["coll"] == "cases"]
    for i, c in enumerate(cases):
        if parts and rnd.random() < 0.6:
            c["PartId"] = pick(parts)["id"]
        if rnd.random() < 0.6:
            c["RecheckDate"] = golden_data._d(T, rnd, -5, 5) if rnd.random() < 0.8 else T
        if rnd.random() < 0.5:
            c["Ball"] = pick(["나", "협력사", "고객", "타부서", "보류", ""])
        if rnd.random() < 0.5:
            c["NextAction"] = pick(["협력사 회신 확인", "효과 검증 데이터, \"3로트\" 확인", "현장 점검\n재교육"])
        if rnd.random() < 0.3:
            c["LegacyNo"] = pick(["LEGACY-7", "old-12"])
        if rnd.random() < 0.4:
            c["SevS"], c["ImpI"] = pick(["5", "4", "3", "1", ""]), pick(["5", "3", "1"])
        if rnd.random() < 0.2:
            c["Response"] = "FAR"
            c["D3Score"], c["D7Score"], c["D14Score"] = pick([4, 10]), pick(["7", ""]), 0
        if rnd.random() < 0.15:
            c["Status"] = pick(["보류", "취소"])
        if rnd.random() < 0.2 and i:
            c["ParentCaseId"] = cases[0]["id"]
        if rnd.random() < 0.2:
            c["Tier"] = pick(["", "TIER 0", "TIER 1"])
        if rnd.random() < 0.15:
            c["Created"] = pick(["", c.get("Created")])
        if rnd.random() < 0.2:
            c["TierReason"] = "고객 요청, 상향"
    for r in recs:
        if r["coll"] == "actions":
            a = r["data"]
            if rnd.random() < 0.5:
                a["Assignee"] = pick(["홍길동", "김철수", "홍길동, 이영희"])
            if rnd.random() < 0.3:
                a["ExternalOwner"] = pick(["협력사 박과장", ""])
            if rnd.random() < 0.2:
                a["DueDate"] = pick(["", T, golden_data._d(T, rnd, -10, -1)])
    if cases:
        cases[0]["Ball"] = "나"
        cases[0]["Status"] = "진행중"
        cases[0]["RecheckDate"] = T
    for s in (r["data"] for r in recs if r["coll"] == "suppliers"):
        if rnd.random() < 0.5:
            s["contacts"] = [{"name": "김품질", "email": "q@x.kr", "primary": rnd.random() < 0.5, "active": True},
                             {"name": "박담당", "email": "p@x.kr", "active": rnd.random() < 0.5}]
        elif rnd.random() < 0.5:
            s["contact"] = pick(["  이담당 ", ""])
            s["email"] = pick(["e@x.kr", ""])
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in A3["sets"]}
    sets = [("기본", rca_extra(by["기본"]["records"], 1)), ("적음", rca_extra(by["적음"]["records"], 3)), ("손", rca_extra(by["손"]["records"], 4)),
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
                pg.clock.set_fixed_time(A3["now"].replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == A3["today"]
                out = [{"name": name, "records": recs, "out": pg.evaluate(JS, recs)} for name, recs in sets]
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rca_list_v61.json"
    dst.write_text(json.dumps({"today": A3["today"], "now": A3["now"], "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 목록", [len(x["rows"]) for x in o["cases"]], "| 조치", [len(x["rows"]) for x in o["acts"]], "|", o["counts"],
              "| CSV", {k: len(v["text"]) for k, v in o["csv"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
