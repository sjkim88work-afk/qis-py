"""SQLite 내보내기 골든 (6단계-사2b) — v6.1 core/24-sqlite-export.js buildSqlite 가 만든 QIS.sqlite 를 그대로 적는다
(qis-desktop v6.1.0 · 크롬 필요 — sql.js 는 v6 서버가 주는 lib/sql-wasm.js 를 씀).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_sqlite_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록 + 이상한 항목 (연락처 · 연락 기록 · 사진 · 비용 · 이상한 열 이름 · 숫자 이름 칸 ·
  큰 수 · 작은 수 · 참 거짓 · 객체 · 겹친 검토 id · 로고 · 서명 · 레벨이 빈 BOM 줄).
- 빈: 설정만.
파일 (sql.js 가 export 한 바이트) 을 파이썬 sqlite3 로 열어 적음: sqlite_master (표 · 조회의 CREATE 글) · 표마다 모든 줄 (값과 typeof) ·
조회 (VIEW) 의 결과. about 의 exported_at 은 시각이라 뺌.
결과: tests/golden/sqlite_v61.json
"""
from __future__ import annotations

import base64
import copy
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
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PORT = 8814
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async (recs) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  await loadSql();                          // sql.js 를 먼저 불러 둠 (아래에서 서버 저장을 막으려고 fetch 를 바꾸므로)
  window.fetch = () => new Promise(() => {});
  save = () => {}; render = () => {}; toast = () => {};
  db = migrate(JSON.parse(JSON.stringify(raw)));
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();
  czSyncAll();
  const { bytes, n } = await buildSqlite();
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return { b64: btoa(s), n, ver: APP_VER };
}"""


def enrich(recs: list[dict]) -> list[dict]:
    out = copy.deepcopy(recs)
    by = {}
    for r in out:
        by.setdefault(r["coll"], []).append(r)

    def add(coll, data):
        out.append({"coll": coll, "id": data.get("id", f"x{len(out)}"), "data": data})
    s0, s1 = by["suppliers"][0]["data"], by["suppliers"][1]["data"]
    s0["contacts"] = [{"id": "c1", "name": "김주담", "mobile": "", "phone": "02-111", "email": "a@x.kr", "primary": True},
                      {"id": "c2", "name": "퇴사자", "mobile": "010-9", "active": False}]
    s0["contactLog"] = [{"id": "l1", "date": "2026-01-02", "by": "관리자", "note": "전화", "files": [{"id": "f1", "name": "a.pdf"}]},
                        {"id": "l2", "date": "2026-01-05", "note": "메일", "x": 1}]
    s1["contacts"] = [{"id": "c3", "name": "박대리", "mobile": "010-1", "phone": "031-2"}, {"id": "c4", "name": "이과장", "primary": True, "email": "", "mobile": "010-4", "phone": "031-4"}]
    s1.update({"2026": "숫자 이름", "a-b c": 1, "한글 열": "값", "_private": "뺌", "emoji😀": "e", "flag": True, "obj": {"b": 1, "10": [1, 2.5, None], "a": "글"},
               "big": 3000000000, "tiny": 1e-7, "frac": 0.1 + 0.2, "neg": -2.5, "zero": 0, "empty": ""})
    for i, v in enumerate(["글", 3000000000, 5, 0.5, 1e-7]):            # 글자가 섞인 열 (TEXT) 에 넣은 숫자 — 32비트 정수만 정수로
        by["suppliers"][i]["data"]["mix"] = v
    add("suppliers", {"id": "S-NEW", "name": "기록 없는 협력사"})
    p0, p1, p2 = (by["parts"][i]["data"] for i in range(3))
    p0.update({"currency": "USD", "price": 12.5})
    p1.update({"price": ""})
    add("parts", {"id": "P-FG", "partNo": "fg-1", "name": "제품 (BOM 의 제품 품번)", "supplierId": s0["id"]})
    p2.update({"price": "1,000", "currency": "KRW"})
    for i, r in enumerate(by["defects"][:12]):
        d = r["data"]
        if i % 3 == 0:
            d["photos"] = ["ph1", {"id": "ph2", "caption": "x"}, {}] if i % 2 == 0 else ["ph3"]
        if i % 4 == 1:
            d["costs"] = [{"kind": "선별", "amt": 1000}, {"kind": "운송", "amt": "2,500"}, {"amt": "300"}]
        if i % 5 == 2:
            d["inspQty"] = 2000
            d["qty"] = 3
        if i == 7:
            d["x_month"] = "덮어씀"
            d["ok"] = False
    add("reviews", {"id": "rv1", "month": "2026-01", "note": "검토", "done": True})
    add("reviews", {"id": "rv1", "month": "2026-02", "note": "같은 id"})
    add("reviews", {"id": "rv3", "month": "2026-03", "score": 3.5})
    for r in out:
        if r["coll"] == "doc" and r["id"] == "settings":
            r["data"].update({"logo": "data:image/png;base64,AAAA", "signs": {"관리자": "data:image/png;base64,BBBB"}, "company": "회사",
                              "ppmTarget": 100, "bigS": 3000000000, "negS": -7, "fx": {"USD": 1350.5}, "2025": "숫자", "flag": True, "frac": 0.5})
        if r["coll"] == "doc" and r["id"] == "bom":
            rows = r["data"]["rows"]
            rows.append({"fgNo": "FG-1", "fgName": "제품", "seq": 99, "partNo": "QP-99", "level": "", "qty": "2"})
            rows.append({"fgNo": "FG-9", "seq": 0, "partNo": "QP-1", "level": 2, "qty": 3, "_tmp": 1})
    return out


def empty(recs: list[dict]) -> list[dict]:
    return [copy.deepcopy(r) for r in recs if r["coll"] == "doc" and r["id"] == "settings"]


def dump(path: Path) -> dict:
    """파일 → 비교할 내용 (CREATE 글 · 줄 (값의 typeof) · 조회 결과)."""
    c = sqlite3.connect(str(path))
    try:
        master = [list(r) for r in c.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY rowid")]
        tables, views = {}, {}
        for typ, name, _, _ in master:
            if typ == "table":
                tables[name] = [[[c.execute("SELECT typeof(?)", (v,)).fetchone()[0], v] for v in row]
                                for row in c.execute(f'SELECT * FROM "{name}" ORDER BY rowid')]
            elif typ == "view":
                views[name] = [list(row) for row in c.execute(f'SELECT * FROM "{name}"')]
        tables["about"] = [r for r in tables.get("about", []) if r[0][1] not in ("exported_at", "app_version")]
        return {"master": master, "tables": tables, "views": views}
    finally:
        c.close()


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7, n_def=60, n_ncr=25, n_case=8)
    sets = [("기본", enrich(base)), ("빈", empty(base))]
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
                assert pg.evaluate("today()") == golden_data.TODAY
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                out = []
                for name, recs in sets:
                    r = pg.evaluate(JS, recs)
                    f = Path(tmp) / f"{name}.sqlite"
                    f.write_bytes(base64.b64decode(r["b64"]))
                    out.append({"name": name, "records": recs, "n": r["n"], "ver": r["ver"], "out": dump(f)})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "sqlite_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], s["n"], "views", list(s["out"]["views"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
