"""사내 대책 창 골든 — v6.1 화면의 사내 대책 창 (editIca · saveIca · icaRework) (qis-desktop · 크롬이 있어야 함, CI 에서는 돌리지 않음).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_ica_golden.py /경로/qis-desktop

순서는 make_form_golden.py 와 같음 (시험 데이터 = sample_v6 + form_extra + ica_extra).
장면마다 editInv 창에 입력을 넣고 saveInv 를 부름 → 서버로 보낼 묶음 · 안내 글. 목록은 보기 · 검색어마다 줄 · 칸 글 · 숫자.

1. v6.1 로 새 데이터 폴더를 만들고 시험 데이터(tests/fixtures/sample_v6.json + form_extra.json)를 v6 저장으로 넣고 서버를 띄움
2. 크롬에서 날짜를 고정하고 한 번 저장해 화면이 읽을 때 고친 내용(migrate · 등급 고정)을 서버에 맞춤 → 'base'
3. 장면마다 화면을 새로 열고 v6 사내 대책 창(editIca)에 tests/ica_cases.CASES 의 입력을 넣고 saveIca (또는 icaRework) 를 부름
   → 서버로 보낼 묶음(srvCollect)과 안내 글(toast)을 적음 (실제로 보내지는 않음 — 다음 장면도 같은 base 에서 시작)
결과: tests/golden/ica_v61.json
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
import ica_cases  # noqa: E402

PORT = 8798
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
  askConfirm = async () => true;
  if (c.rework) {
    $('#toast').textContent = '';
    await icaRework(c.id);
    clearTimeout(srvTimer);
    const ch = srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }));
    const t = $('#toast').textContent;
    return JSON.parse(JSON.stringify({ ret: !!t, toast: t, changes: ch }));
  }
  editIca(c.id);
  const f = $('#mf');
  const shown = { level: f.ica_level.value, verifyResult: f.ica_verifyResult.value, d4: f.ica_d4.value, due: f.ica_due.value,
    docs: ['fmea', 'cp', 'ws', 'insp'].map((k) => f['ica_doc_' + k + '_st'].value), vlots: JSON.parse(JSON.stringify(curVLots)),
    auto: $('#icaAuto').textContent };
  for (const [k, v] of c.set) {
    const el = f[k];
    el.value = v;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }
  if (c.vlots) curVLots = JSON.parse(JSON.stringify(c.vlots));
  $('#toast').textContent = '';
  const r = saveIca(c.id);
  clearTimeout(srvTimer);
  const ch = srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }));
  return JSON.parse(JSON.stringify({ ret: r, toast: $('#toast').textContent, changes: ch, shown }));
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    fx = json.loads((ROOT / "tests" / "fixtures" / "sample_v6.json").read_text(encoding="utf-8"))
    extra = []
    for name in ("form_extra.json", "ica_extra.json"):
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
                pg.clock.set_fixed_time(ica_cases.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                pg.goto(url)
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == ica_cases.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for case in ica_cases.CASES:
                    pg.goto(url)
                    pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                    res = pg.evaluate(RUN, case)
                    out.append({"name": case["name"], **res})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "ica_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "today": ica_cases.TODAY, "now": ica_cases.NOW, "base": base,
                               "cases": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "| 저장" if o["ret"] else "| 안 함", "|", o["toast"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
