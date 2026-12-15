"""비용 · 구상 창과 진행 기록 창 골든 — v6.1 화면의 openCost · openLog (qis-desktop · 크롬이 있어야 함, CI 에서는 돌리지 않음).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_costlog_golden.py /경로/qis-desktop

순서는 make_form_golden.py 와 같음 (시험 데이터 = sample_v6 + form_extra + costlog_extra).
장면마다 editInv 창에 입력을 넣고 saveInv 를 부름 → 서버로 보낼 묶음 · 안내 글. 목록은 보기 · 검색어마다 줄 · 칸 글 · 숫자.

1. v6.1 로 새 데이터 폴더를 만들고 시험 데이터(tests/fixtures/sample_v6.json + form_extra.json)를 v6 저장으로 넣고 서버를 띄움
2. 크롬에서 날짜를 고정하고 한 번 저장해 화면이 읽을 때 고친 내용(migrate · 등급 고정)을 서버에 맞춤 → 'base'
3. 장면마다 화면을 새로 열고 v6 비용 창(openCost) · 기록 창(openLog)에 tests/cc.CASES 의 입력을 넣고 같은 조작을 함
   → 서버로 보낼 묶음(srvCollect)과 안내 글(toast)을 적음 (실제로 보내지는 않음 — 다음 장면도 같은 base 에서 시작)
결과: tests/golden/costlog_v61.json
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import costlog_cases as cc  # noqa: E402

PORT = 8796
LOAD = r"""
import json, sys
from qis.config import load_config
from qis.db import open_db
from qis.auth import ensure_local_user
from qis.store import Store
cfg = load_config(sys.argv[1]); cfg.rules_mode = "off"
db = open_db(cfg); u = ensure_local_user(db, "시험자"); st = Store(db, cfg)
r = st.sync(u, None, json.loads(sys.stdin.read()))
assert all(x["ok"] for x in r["results"]), r
db.checkpoint(); db.close()
"""
COST = r"""async (c) => {
  askConfirm = async () => true;
  openCost(c.id);
  const COL = { date: 0, cat: 1, qty: 2, price: 3, amt: 4, basis: 5, memo: 6 };
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const toasts = [];
  const first = { tot: $('#costTot').textContent, amt: $('#cbAmt').textContent, badge: $('#clmSt').textContent, qty: $('#cbQty').value,
    price: $('#cbPrice').value, cat: $('#cbCat').value, recvs: JSON.parse(JSON.stringify(curClaim.recvs || [])) };
  for (const op of c.ops) {
    $('#toast').textContent = '';
    const k = op[0];
    if (k === 'row') {
      const el = document.querySelectorAll('#costBox table.ct tbody tr')[op[1]].children[COL[op[2]]].firstElementChild;
      el.value = op[3]; fire(el);
    } else if (k === 'add') addCost({});
    else if (k === 'base') { const el = $(op[1] === 'qty' ? '#cbQty' : '#cbPrice'); el.value = op[2]; fire(el); }
    else if (k === 'addBase') { $('#cbCat').value = op[1]; addBaseCost(); }
    else if (k === 'labor') { $('#lbH').value = op[1]; $('#lbN').value = op[2]; addLabor(); }
    else if (k === 'del') await delCost(op[1]);
    else if (k === 'claim') { setClaim(op[1], op[2]); if (op[1] === 'dispute' || op[1] === 'waive') renderCostBox(); }
    else if (k === 'addRecv') addRecv();
    else if (k === 'recv') setRecv(op[1], op[2], op[3]);
    else if (k === 'delRecv') delRecv(op[1]);
    else if (k === 'reqCosts') [...document.querySelectorAll('#costBox a.lk')].find((a) => a.textContent.includes('비용 합계')).click();
    else if (k === 'reqBase') [...document.querySelectorAll('#costBox a.lk')].find((a) => a.textContent.includes('수량×단가')).click();
    if ($('#toast').textContent) toasts.push($('#toast').textContent);
  }
  const last = { tot: $('#costTot').textContent, amt: $('#cbAmt').textContent, badge: $('#clmSt').textContent };
  $('#toast').textContent = '';
  [...document.querySelectorAll('#mfoot button')].find((b) => b.textContent === '저장').click();
  clearTimeout(srvTimer);
  const ch = srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }));
  return JSON.parse(JSON.stringify({ ret: true, toast: $('#toast').textContent, toasts, first, last, changes: ch }));
}"""
LOGS = r"""async (c) => {
  askConfirm = async () => true;
  openLog(c.id);
  const set = (id, v) => { const el = document.getElementById(id); el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const F = [['date', 'AtD'], ['band', 'AtB'], ['time', 'AtT'], ['kind', 'Kind'], ['party', 'Party'], ['method', 'Method'], ['text', 'Text'], ['result', 'Result']];
  $('#toast').textContent = '';
  if (c.op === 'add') {
    lgOpen();
    F.forEach(([k, id]) => { if (k in c) set('lg' + id, c[k]); });
    $('#toast').textContent = '';
    addLog();
  } else if (c.op === 'edit') {
    lgEdit(c.i);
    F.forEach(([k, id]) => { if (k in c) set('le' + id, c[k]); });
    if ($('#leReason')) set('leReason', c.reason || '');
    $('#toast').textContent = '';
    saveLog(c.i);
  } else if (c.op === 'void') {
    tl.voiding = c.i; renderLogs();
    set('lvReason', c.reason || '');
    $('#toast').textContent = '';
    lgVoid(c.i);
  } else if (c.op === 'del') await delLog(c.i);
  else if (c.op === 'move') lgMove(c.i, c.dir);
  clearTimeout(srvTimer);
  const ch = srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }));
  const t = $('#toast').textContent;
  return JSON.parse(JSON.stringify({ ret: ch.some((x) => x.id === c.id), toast: t, changes: ch }));
}"""
VIEW = r"""(ids) => {
  const row = (x) => ({ i: x._i == null ? null : x._i, date: x.date || '', when: lgWhen(x), kind: x.kind, text: x.text, src: x.src || '', auto: !!x.auto,
    ro: !!x.ro, void: !!x.void, late: !!lgLate(x), hist: (x.hist || []).length, sys: !!x.sys });
  const lists = ids.map((id) => {
    openLog(id);
    const out = {};
    [false, true].forEach((h) => {
      let L = [...tl.own.map((x, i) => ({ ...x, _i: i })), ...tlReadonly()];
      if (h) L = L.filter((e) => !e.auto);
      out[h ? 'manual' : 'all'] = L.sort(lgCmpDesc).map(row);
    });
    const moves = tl.own.map((x, i) => { const D = tl.own.filter((y) => (y.date || '') === (x.date || '')).sort(lgCmpDesc), n = D.indexOf(x);
      return [D.length > 1 && n > 0, D.length > 1 && n < D.length - 1]; });
    closeModal(true);
    return { id, ...out, moves };
  });
  const lm = (k, o) => { const m = caseLastManual(k, o); return { id: o.id, last: caseLast(k, o), lastM: m ? { date: m.date, text: m.text, src: m.src || '' } : null,
    lastLog: k === 'defect' && lastLog(o) ? lastLog(o).id : null }; };
  return { lists, defects: db.defects.map((d) => lm('defect', d)), ncrs: db.ncrs.map((n) => lm('ncr', n)),
    prog: progCases(true).filter((c) => c.kind === 'ncr' || c.kind === 'defect').map((c) => ({ kind: c.kind, id: c.id,
      lastM: c.lastM ? { date: c.lastM.date, text: c.lastM.text, src: c.lastM.src || '' } : null })),
    cost: db.defects.map((d) => ({ id: d.id, out: outstanding(d), part: partKRW(partByNo(String(d.partNo || '').trim())) })) };
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    fx = json.loads((ROOT / "tests" / "fixtures" / "sample_v6.json").read_text(encoding="utf-8"))
    extra = []
    for name in ("form_extra.json", "costlog_extra.json"):
        extra += json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))["records"]
    load = [{"coll": r["coll"], "id": r["id"], "data": r["data"]} for r in fx["records"] + extra]
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        env = {**os.environ, "QIS_DATA_DIR": str(data), "PYTHONPATH": str(desk)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        r = subprocess.run([sys.executable, "-c", LOAD, str(data)], input=json.dumps(load, ensure_ascii=False), text=True,
                           capture_output=True, env=env, cwd=str(desk))
        if r.returncode:
            raise SystemExit(r.stderr)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out = []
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
                pg.clock.set_fixed_time(cc.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                pg.goto(url)
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == cc.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for js, cases in ((COST, cc.COST), (LOGS, cc.LOGS)):
                    for case in cases:
                        pg.goto(url)
                        pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                        res = pg.evaluate(js, case)
                        out.append({"name": case["name"], **res})
                pg.goto(url)
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                view = pg.evaluate(VIEW, ["k4", "k5", "k2"])
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "costlog_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "today": cc.TODAY, "now": cc.NOW, "base": base,
                               "cases": out, "view": view}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "| 저장" if o["ret"] else "| 안 함", "|", o["toast"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
