"""통보서 · 8D 보고서 출력 골든 — v6.1 화면의 printNotice · print8D 가 만드는 HTML 글자 그대로 (qis-server · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_print_golden.py /경로/qis-server

장면마다: 안내(toast), 보고서 HTML 전체(reportShow 에 넘기는 것), 파일 이름.
첨부(사진 · 통보서 · 대책서 파일)는 v6 첨부 저장소(data/files/<앞 2글자>/<id>.json)에 넣어 둠.
시험 데이터 = ncrform 골든과 같음 + print_extra. 결과: tests/golden/print_v61.json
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
import print_cases as pc  # noqa: E402

PORT = 8797
FIX = ("sample_v6.json", "form_extra.json", "costlog_extra.json", "ncrlog_extra.json", "ncrform_extra.json", "print_extra.json")
SCENE = r"""async (c) => {
  await new Promise((r) => setTimeout(r, 900));
  srvSync = async () => {};
  const T = [];
  const toast0 = toast;
  toast = (m, ...r) => { T.push(String(m)); return toast0(m, ...r); };
  let H = null;
  reportWin = () => null;
  reportShow = (w, html, fname) => { H = { html, fname }; };
  if (c.settings) Object.assign(db.settings, JSON.parse(JSON.stringify(c.settings)));
  const [k, id] = c.op;
  if (k === 'notice') await printNotice(id); else await print8D(id);
  return { toasts: T, ...(H || { html: null, fname: null }) };
}"""


def write_files(data: Path, files: list[dict]) -> None:
    for f in files:
        p = data / "files" / f["id"][:2] / f"{f['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")


def main(server: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(server).resolve()
    recs, files = [], []
    for name in FIX:
        j = json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))
        recs += j["records"]
        files += j.get("files", [])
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
        write_files(data, files)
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
                pg.clock.set_fixed_time(pc.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                ready = "typeof dataReady!=='undefined'&&dataReady"
                pg.goto(url)
                pg.wait_for_function(ready)
                assert pg.evaluate("today()") == pc.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for case in pc.CASES:
                    pg.goto(url)
                    pg.wait_for_function(ready)
                    out.append({"name": case["name"], **pg.evaluate(SCENE, case)})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "print_v61.json"
    dst.write_text(json.dumps({"source": f"qis-server {rev}", "today": pc.TODAY, "now": pc.NOW, "base": base, "files": files, "cases": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "|", o["fname"], "|", len(o["html"] or ""), "|", o["toasts"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
