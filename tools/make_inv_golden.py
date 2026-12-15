"""귀책 조사(FAR) 골든 — v6.1 화면의 FAR 창 · '귀책 조사 중' 목록 (qis-desktop · 크롬이 있어야 함, CI 에서는 돌리지 않음).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_inv_golden.py /경로/qis-desktop

순서는 make_form_golden.py 와 같음 (시험 데이터 = sample_v6 + form_extra + inv_extra).
장면마다 editInv 창에 입력을 넣고 saveInv 를 부름 → 서버로 보낼 묶음 · 안내 글. 목록은 보기 · 검색어마다 줄 · 칸 글 · 숫자.

1. v6.1 로 새 데이터 폴더를 만들고 시험 데이터(tests/fixtures/sample_v6.json + form_extra.json)를 v6 저장으로 넣고 서버를 띄움
2. 크롬에서 날짜를 고정하고 한 번 저장해 화면이 읽을 때 고친 내용(migrate · 등급 고정)을 서버에 맞춤 → 'base'
3. 장면마다 화면을 새로 열고 v6 불량 창(editDefect)에 tests/inv_cases.CASES 의 입력을 넣고 saveDefect 를 부름
   → 서버로 보낼 묶음(srvCollect)과 안내 글(toast)을 적음 (실제로 보내지는 않음 — 다음 장면도 같은 base 에서 시작)
결과: tests/golden/inv_v61.json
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
import inv_cases  # noqa: E402

PORT = 8799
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
RUN = r"""async (c) => {
  editInv(c.id, '', c.stage);
  const f = $('#mf');
  for (const [k, v] of c.set) {
    if (k === 'inv_farItem') {
      f.querySelectorAll('input[name=inv_farItem]').forEach((x) => (x.checked = v.includes(x.value)));
      continue;
    }
    if (k === 'inv_costNotice') { f.inv_costNotice.checked = !!v; continue; }
    const el = f[k];
    el.value = v;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }
  $('#toast').textContent = '';
  const r = saveInv(c.id);
  clearTimeout(srvTimer);
  const ch = srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }));
  return JSON.parse(JSON.stringify({ ret: r, toast: $('#toast').textContent, changes: ch }));
}"""
LIST = r"""(views) => {
  const cell = (td) => { const x = document.createElement('div'); x.innerHTML = td.innerHTML.replace(/<br>/g, '\n'); return x.textContent; };
  const out = views.map(([status, q]) => {
    state.ivf = { status, q };
    const div = document.createElement('div');
    div.innerHTML = invTable();
    const rows = [...div.querySelectorAll('tbody tr')].filter((tr) => tr.querySelectorAll('td').length > 1).map((tr) => {
      const tds = [...tr.querySelectorAll('td')];
      const p = tds[10].querySelector('button.p');
      const ids = /editInv\('([^']+)'/.exec(tds[1].innerHTML);
      return { id: ids && ids[1], cells: tds.slice(0, 10).map(cell),
               cls: (tds[4].querySelector('.bg') || { classList: [] }).classList[1] || '',
               next: p ? /'(req|reply|judge)'\)/.exec(p.getAttribute('onclick'))[1] : '' };
    });
    return { status, q, rows };
  });
  const all = db.defects.filter((d) => d.resp === '미정' || !!d.inv), open = all.filter(invOpen), m = today().slice(0, 7);
  const kpis = { open: open.length, pre: open.filter((d) => invInfo(d).k === 'pre').length, late: open.filter((d) => invInfo(d).late).length,
    judge: open.filter((d) => invInfo(d).k === 'judge').length, ntf: open.filter((d) => d.date && today() > ntfDue(d)).length,
    doneM: all.filter((d) => d.inv && d.inv.verdict && (d.inv.verdictDate || '').startsWith(m)).length,
    chipLate: all.filter((d) => invOpen(d) && (invInfo(d).late || (d.date && today() > ntfDue(d)))).length,
    chipDone: all.filter((d) => d.inv && d.inv.verdict).length, all: all.length, lateN: invLateN() };
  const steps = db.defects.filter((d) => d.resp === '미정' || !!d.inv).map((d) => {
    const x = document.createElement('div'); x.innerHTML = invSteps(d);
    return { id: d.id, steps: [...x.firstChild.children].map((e) => ({ cls: e.className, text: e.textContent })) };
  });
  return { views: out, kpis, steps };
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    fx = json.loads((ROOT / "tests" / "fixtures" / "sample_v6.json").read_text(encoding="utf-8"))
    extra = []
    for name in ("form_extra.json", "inv_extra.json"):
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
                pg.clock.set_fixed_time(inv_cases.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                pg.goto(url)
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == inv_cases.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for case in inv_cases.CASES:
                    pg.goto(url)
                    pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                    res = pg.evaluate(RUN, case)
                    out.append({"name": case["name"], **res})
                pg.goto(url)
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                lists = pg.evaluate(LIST, [list(v) for v in inv_cases.VIEWS])
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "inv_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "today": inv_cases.TODAY, "now": inv_cases.NOW, "base": base,
                               "cases": out, "list": lists}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "| 저장" if o["ret"] else "| 안 함", "|", o["toast"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
