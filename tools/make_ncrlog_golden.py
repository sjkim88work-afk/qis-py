"""NCR 진행 기록 골든 — v6.1 의 NCR 창(editNcr) 안 '조사 · 진행 기록'에 같은 조작을 한 결과 (qis-desktop · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_ncrlog_golden.py /경로/qis-desktop

v6 은 이미 저장된 NCR 의 기록을 할 때마다 바로 저장한다 (tlPersist) — 그때 서버로 보내는 묶음과 안내 글을 적는다.
조작 순서 · 화면 스크립트는 make_costlog_golden.py 의 것을 그대로 쓰고, 여는 창만 NCR 창으로 바꾼다.
시험 데이터 = sample_v6 + form_extra + costlog_extra + ncrlog_extra. 결과: tests/golden/ncrlog_v61.json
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
import ncrlog_cases as nc  # noqa: E402

PORT = 8797
LOGS = mk.LOGS.replace("openLog(c.id);", "editNcr(c.id);")
VIEW = mk.VIEW.replace("openLog(id);", "editNcr(id);")
assert "editNcr(c.id)" in LOGS and "editNcr(id)" in VIEW


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    recs = []
    for name in ("sample_v6.json", "form_extra.json", "costlog_extra.json", "ncrlog_extra.json"):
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
                for case in nc.LOGS:
                    pg.goto(url)
                    pg.wait_for_function(ready)
                    out.append({"name": case["name"], **pg.evaluate(LOGS, case)})
                pg.goto(url)
                pg.wait_for_function(ready)
                view = pg.evaluate(VIEW, nc.VIEW_IDS)["lists"]
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "ncrlog_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "today": nc.TODAY, "now": nc.NOW, "base": base, "cases": out, "lists": view},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "| 저장" if o["ret"] else "| 안 함", "|", o["toast"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
