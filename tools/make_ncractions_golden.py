"""NCR 빠른 처리 골든 — v6.1 목록 · 창의 통보 완료 · 회신 접수 · 독촉 · 재대책 · 삭제 · RCA 요청 (qis-desktop · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_ncractions_golden.py /경로/qis-desktop

장면마다: 물음 제목, 안내(toast · offerAction 과 그 단추 글), 독촉 창의 처음 값, 서버로 보내는 묶음.
그리고 대시보드의 독촉 단추가 붙는 NCR (nudgeIds — NCR 목록 차림표의 '독촉 기록' 조건).
시험 데이터 · 서버 준비는 make_ncrform_golden.py 와 같음 + ncractions_extra (예전 형식 협력사 담당자). 결과: tests/golden/ncractions_v61.json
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
sys.path.insert(0, str(ROOT / "tools"))
import make_costlog_golden as mk  # noqa: E402
import ncractions_cases as nc  # noqa: E402

PORT = 8799
SCENE = r"""async (c) => {
  await new Promise((r) => setTimeout(r, 900));
  srvSync = async () => {};
  const T = [], A = [], O = [], L = [];
  const toast0 = toast;
  toast = (m, ...r) => { T.push(String(m)); return toast0(m, ...r); };
  offerAction = (m, l) => { O.push(String(m)); L.push(String(l)); };
  offerUndo = (snap, m) => { O.push(String(m)); };
  askConfirm = async (o) => { A.push(o.title); return c.op[0] !== 'rca'; };
  czOpenCase = () => {};
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const [k, id, x] = c.op, out = {};
  if (k === 'notify') await ncrQuickNotify(id);
  else if (k === 'reply') await ncrQuickReply(id);
  else if (k === 'rework') { mfDirty = false; await ncrRework(id); }
  else if (k === 'delete') await delNcr(id);
  else if (k === 'rca') await czFromNcr(id);
  else if (k === 'nudge') {
    ncrNudge(id);
    const f = $('#mf');
    out.form = { method: f.method.value, party: f.party.value, text: f.text.value, mail: !!f.mail };
    for (const [kk, v] of Object.entries(x)) { f[kk].value = v; fire(f[kk]); }
    if (f.mail) f.mail.checked = false;
    T.length = 0;
    [...document.querySelectorAll('#mfoot button')].find((b) => b.textContent === '독촉 기록').click();
  }
  await wait(300);
  clearTimeout(srvTimer);
  out.asked = A; out.toasts = T; out.offers = O; out.offerLabels = L;
  out.changes = JSON.parse(JSON.stringify(srvCollect().map((y) => ({ coll: y.coll, id: y.id, data: y.data }))));
  return out;
}"""

# 대시보드의 '회신지연' 줄 (독촉 단추가 붙는 NCR) — 14-dashboard renderDash 의 식을 v6 함수 그대로:
#   open = 종결 아님 → fl = ncrFlags → replyLate → filter(own = RCA 로 관리하지 않음). 화면은 8건까지만 보여서 식으로 모음.
NUDGE = r"""() => db.ncrs.filter((n) => ncrStatus(n) !== '종결').map((n) => ({ n, f: ncrFlags(n) })).filter((x) => x.f.replyLate)
  .filter((x) => !czOwns(x.n, 'ncr')).map((x) => x.n.id)"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    recs = []
    for name in ("sample_v6.json", "form_extra.json", "costlog_extra.json", "ncrlog_extra.json", "ncrform_extra.json", "ncractions_extra.json"):
        recs += json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))["records"]
    load = [{"coll": r["coll"], "id": r["id"], "data": r["data"]} for r in recs]
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        env = {**os.environ, "QIS_DATA_DIR": str(data), "PYTHONPATH": str(desk)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        r = subprocess.run([sys.executable, "-c", mk.LOAD, str(data)], input=json.dumps(load, ensure_ascii=False), text=True,
                           capture_output=True, env=env, cwd=str(desk))
        if r.returncode:
            raise SystemExit(r.stderr)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
                pg.clock.set_fixed_time(nc.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                ready = "typeof dataReady!=='undefined'&&dataReady"
                pg.goto(url)
                pg.wait_for_function(ready)
                assert pg.evaluate("today()") == nc.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                nudge_ids = pg.evaluate(NUDGE)
                for case in nc.CASES:
                    pg.goto(url)
                    pg.wait_for_function(ready)
                    out.append({"name": case["name"], **pg.evaluate(SCENE, case)})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "ncractions_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "today": nc.TODAY, "now": nc.NOW, "base": base, "cases": out,
                              "nudgeIds": nudge_ids},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개 · 대시보드 독촉 {nudge_ids}")
    for o in out:
        print(" ·", o["name"], "|", o["toasts"], o["offers"], "| 물음", o["asked"], "| 바뀜", [(x["coll"], x["id"], x["data"] is None) for x in o["changes"]],
              o.get("form", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
