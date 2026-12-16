"""남은 기능 골든 (6단계-자) — v6.1 의 rcvDefect (입고 줄의 '불량 등록' → 불량 창 → 저장) 와 migrate 의
'코드: 이름' 협력사 합치기 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요, CI 에서는 돌리지 않음).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rest_golden.py /경로/qis-desktop

1. 입고 데이터 = tests/golden/rcv_v61.json 의 '입고' 묶음 (+ 기준정보에 없는 품번 · 차종만 있는 입고 줄 몇 개)
2. 장면마다 화면 데이터를 새로 읽고 (migrate · lockSev · czSyncAll) rcvDefect(id) → 창의 칸 값 · 연결된 입고 →
   (불량수량 등) 칸을 넣고 saveDefect → 바뀐 기록 (메모리 비교) · 안내 글
3. 협력사 합치기: 작은 기록 묶음을 migrate 에 넣고 협력사 (id · 코드 · 이름) 와 모든 기록의 협력사 칸, 지운 id
uid 는 Math.random 을 정해진 값으로 바꿔 만듦 (시계도 고정) — 다시 만들어도 같은 파일.
결과: tests/golden/rest_v61.json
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

PORT = 8818
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async ([recs, opts]) => {
  let seq = 0;
  Math.random = () => { seq += 1; return (seq * 0.0137) % 1; };   // uid 를 정해진 값으로 — 다시 만들어도 같은 파일 (시계는 NOW 로 고정)
  const raw0 = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw0[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw0[r.coll] = raw0[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  let toastMsg = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = (m) => { toastMsg.push(String(m)); };
  takeSnap = async () => null;
  offerUndo = () => {};
  askConfirm = async () => true;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const snap = () => Object.fromEntries(COLLS.map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))]));
  const diff = (a) => {
    const out = [];
    for (const k of COLLS) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    return out;
  };
  const fresh = (c) => {
    const raw = JSON.parse(JSON.stringify(raw0));
    if (c.sources) raw.settings = { ...(raw.settings || {}), sources: c.sources };
    db = migrate(raw);
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev();
    czSyncAll();
  };
  const out = { rcv: [], mig: [] };
  for (const c of opts.rcv || []) {
    fresh(c);
    const a = snap();
    toastMsg = [];
    rcvDefect(c.id);
    await sleep(150);
    const f = $('#mf');
    const o = { case: c, open: !!(f && $('#modal').classList.contains('on')) };
    if (o.open) {
      o.form = [...f.elements].filter((e) => e.name).map((e) => [e.name, e.type === 'checkbox' ? e.checked : e.value]);
      o.rcvId = curRcvId;
      for (const [k, v] of c.set || []) {
        const el = f[k];
        el.value = v;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }
      toastMsg = [];
      o.ret = (await saveDefect()) || null;
      o.toast = toastMsg;
      o.changes = diff(a);
    }
    mfDirty = false;
    await closeModal(true);
    out.rcv.push(o);
  }
  for (const m of opts.mig || []) {
    const d = migrate(JSON.parse(JSON.stringify(m.raw)));
    const sup = {};
    for (const k of COLLS) for (const x of d[k] || []) {
      const v = {};
      for (const f of ['supplierId', 'SupplierId', 'causeSupplierId']) if (f in x) v[f] = x[f];
      if (Object.keys(v).length) sup[k + '/' + x.id] = v;
    }
    out.mig.push({ name: m.name, raw: m.raw, suppliers: d.suppliers.map((s) => [s.id, s.code === undefined ? null : s.code, s.name === undefined ? null : s.name]),
      refs: sup, deleted: d.deleted.map((x) => x.id) });
  }
  return strip(out);
}"""


def extra_lines() -> list[dict]:
    """기준정보에 없는 품번 · 품명 · 차종 · 협력사가 다른 입고 줄 (rcvDefect 의 '없으면 입고 줄 값' 길)."""
    base = {"kind": "line", "docNo": "T-9", "unit": "EA", "inspector": "검사자", "updatedAt": NOW}
    return [{"coll": "receipts", "id": i, "data": {**base, "id": i, **d}} for i, d in [
        ("X1", {"seq": 1, "date": "2026-12-01", "partNo": "ZZ-9", "partName": "없는 부품", "model": "M9", "supplierId": "sA", "qty": 12,
                "verdict": "불합격"}),
        ("X2", {"seq": 2, "date": "2026-12-31", "partNo": "ZZ-8", "partName": "", "model": "", "supplierId": "", "qty": "x"}),
        ("X3", {"seq": 3, "date": "2026-12-02", "partNo": "QP-1", "partName": "다른 이름", "model": "M1", "supplierId": "sB", "qty": 4}),
        ("X4", {"seq": 4, "date": "", "partNo": "  QP-2  ", "supplierId": "없는곳", "qty": 2.5}),
    ]]


def rcv_cases() -> list[dict]:
    q = [["qty", "1"], ["type", "치수"], ["desc", "입고 불량"]]
    return [{"id": i, "set": q} for i in ("L1", "L2", "L3", "L4", "L8", "L9", "rc16", "X1", "X2", "X3", "X4")] + [
        {"id": "L1", "set": [["qty", "999999"]]},                           # 입고수량보다 많음 → 저장 안 함
        {"id": "L2", "set": q, "sources": ["공정", "출하검사"]},             # 발생처 목록에 수입검사 없음
        {"id": "L5", "set": q, "sources": ["수입 검사", "공정"]},
        {"id": "없음", "set": q},
    ]


def mig_cases() -> list[dict]:
    S = [{"id": "a", "code": "DS100", "name": "대성"}, {"id": "b", "code": "", "name": "DS100: 대성정밀"},
         {"id": "c", "name": "[HI-2]：한일"}, {"id": "d", "code": "X1", "name": "AB: 이미 코드"}, {"id": "e", "name": "A: 짧음"},
         {"id": "f", "name": " hi-2 : 두번째 "}, {"id": "g", "name": "DS100:"}, {"id": "h", "name": 12345},
         {"id": "i", "code": 0, "name": "ZZ9: 영 코드"}, {"id": "j", "name": "HI-2: 셋째"}, {"id": "k", "name": "DS100 : 넷째\n둘째 줄"},
         {"id": "l", "code": 100, "name": "숫자 코드"}, {"id": "m", "name": "100: 숫자로 합침"}, {"id": "n", "name": "[QQ-1 : 괄호 하나"},
         {"id": "o", "name": "AB12 - 하이픈"}]
    refs = []
    for coll in ("parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections"):
        for n, sid in enumerate(["b", "j", "k", "m", "a", "f", "zz"]):
            r = {"id": f"{coll[:2]}{n}", "supplierId": sid}
            if coll == "defects":
                r["causeSupplierId"] = "m"
            if coll == "cases":
                r = {"id": r["id"], "SupplierId": sid}
            refs.append((coll, r))
    raw = {"suppliers": S}
    for coll, r in refs:
        raw.setdefault(coll, []).append(r)
    one = {"suppliers": [{"id": "p", "name": "PX-1: 하나"}, {"id": "q", "code": "PX-1", "name": "진짜"}], "parts": [{"id": "pp", "supplierId": "p"}]}
    none = {"suppliers": [{"id": "r", "code": "R1", "name": "보통"}], "defects": [{"id": "dd", "supplierId": "r"}]}
    return [{"name": "여러 가지", "raw": raw}, {"name": "뒤에 진짜", "raw": one}, {"name": "합칠 것 없음", "raw": none}]


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    rg = json.loads((ROOT / "tests" / "golden" / "rcv_v61.json").read_text(encoding="utf-8"))
    recs = next(s for s in rg["sets"] if s["name"] == "입고")["records"] + extra_lines()
    opts = {"rcv": rcv_cases(), "mig": mig_cases()}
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
                out = pg.evaluate(JS, [recs, opts])
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rest_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "records": recs, "out": out},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for o in out["rcv"]:
        print(" · rcv", o["case"]["id"], o.get("rcvId"), o.get("ret"), o.get("toast"), [(c[0], c[1]) for c in o.get("changes", [])])
    for o in out["mig"]:
        print(" · mig", o["name"], o["suppliers"], o["deleted"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
