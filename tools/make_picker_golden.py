"""검색형 선택 목록 골든 (마감 2) — v6.1 의 COMBO_SRC (parts · fg · dparts) 와 cbOpen 이 그린 목록을 적는다
(qis-desktop v6.1.0 · 크롬 필요, CI 에서는 돌리지 않음).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_picker_golden.py /경로/qis-desktop

데이터: tests/golden/rcv_v61.json 의 '입고' 묶음 (부품 32 · BOM 완성품 3) + 대소문자 · 한글 · 기호가 섞인 부품 몇 개 + 하위 레벨 · 조달구분이 있는 BOM 줄.
장면마다 글 칸에 글을 넣고 cbOpen → 줄마다 (값 · 굵은 글 HTML · 둘째 줄 HTML · 고른 줄), 아래 안내, 빈 목록 글.
결과: tests/golden/picker_v61.json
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
import golden_data

PORT = 8819
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async ([recs, cases]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  db = migrate(raw);
  _bomIx = null; _bpIx = null;
  const out = [];
  for (const c of cases) {
    document.querySelectorAll('#tmpf').forEach((x) => x.remove());
    const mf = $('#mf');
    if (mf) mf.id = 'mf_old';
    document.body.insertAdjacentHTML('beforeend', `<form id="mf" class="tmpf"><input name="fgNo"><input id="tmpi" data-combo="${c.src}"></form>`);
    const f = $('#mf');
    f.fgNo.value = c.fg || '';
    const inp = $('#tmpi');
    inp.value = c.q;
    cbOpen(inp);
    const rows = [...$('#cbxL').children].map((d) => d.dataset.i === undefined ? { empty: d.textContent }
      : { i: +d.dataset.i, ac: d.classList.contains('ac'), b: d.querySelector('b').innerHTML, s: d.querySelector('span').innerHTML });
    out.push({ ...c, items: cbo.items.map((x) => ({ v: x.v, t: x.t, s: x.s })), idx: cbo.idx, rows, foot: $('#cbxF').textContent });
    cbClose();
    f.remove();
    const o = $('#mf_old');
    if (o) o.id = 'mf';
  }
  return JSON.parse(JSON.stringify(out));
}"""


def records() -> list[dict]:
    rg = json.loads((ROOT / "tests" / "golden" / "rcv_v61.json").read_text(encoding="utf-8"))
    recs = json.loads(json.dumps(next(s for s in rg["sets"] if s["name"] == "입고")["records"]))
    extra = [("x1", "ab-1", "알파 브래킷", "M1", "sA"), ("x2", "AB-2", "Alpha <Bracket>", "", "sB"), ("x3", "Ab3", "", "", ""),
             ("x4", "가나-1", "한글 품번", "K1", "s1"), ("x5", "qp-1a", "작은 글자", "", "s2"), ("x6", "QP_9", "밑줄 & 기호", "", "s3")]
    for i, no, name, model, sid in extra:
        recs.append({"coll": "parts", "id": i, "data": {"id": i, "partNo": no, "name": name, "model": model, "supplierId": sid}})
    for r in recs:
        if r["coll"] == "doc" and r["id"] == "bom":
            r["data"]["rows"] += [
                {"fgNo": "FG-2", "fgName": "제품2", "seq": 1, "partNo": "QP-2", "level": 1, "qty": 2, "proc": "10: 사내 가공"},
                {"fgNo": "FG-2", "fgName": "제품2", "seq": 2, "partNo": "QP-3", "level": 2, "qty": 3, "parentNo": "QP-2", "proc": "구매"},
                {"fgNo": "FG-2", "fgName": "제품2", "seq": 3, "partNo": "QP-3", "level": 2, "qty": 1, "parentNo": "QP-2"},
                {"fgNo": "FG-2", "fgName": "제품2", "seq": 4, "partNo": "ZZ-NEW", "partName": "BOM 에만", "level": 1, "qty": 0.5}]
    return recs


def cases() -> list[dict]:
    out = []
    for q in ["", "qp", "QP-1", "qp-1", "부품", "부품1 s", "a1", "ab", "AB-2", "alpha", "<bracket", "&", "없는말", "  ", "qp 1", "한빛", "1a"]:
        out.append({"src": "parts", "q": q})
    for q in ["", "fg", "FG-2", "제품", "b2"]:
        out.append({"src": "fg", "q": q})
    for fg, q in [("FG-2", ""), ("FG-2", "qp-3"), ("FG-1", "qp"), ("없음", ""), ("", "부품2"), (" FG-2 ", "")]:
        out.append({"src": "dparts", "q": q, "fg": fg})
    return out


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    recs, cs = records(), cases()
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
                pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1000)
                out = pg.evaluate(JS, [recs, cs])
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "picker_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "source": golden_data.source(desk), "records": recs, "cases": out},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for o in out:
        print(" ·", o["src"], repr(o["q"]), o.get("fg", ""), len(o["items"]), o["idx"], o["foot"][:40], [x["v"] for x in o["items"][:5]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
