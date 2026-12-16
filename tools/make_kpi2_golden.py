"""KPI 추가 · 수정 · 삭제 · 예시 골든 (6단계-바2) — v6.1 19a-kpi.js 의 kpiEdit (창 글 · 칸 · 값 · 단추) · kpiSave (저장한 settings.kpi · 안내) ·
kpiDel (물음 · 저장) · kpiPreset (물음 · 저장) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_kpi2_golden.py /경로/qis-desktop

기록은 tools/make_kpi_golden.py 와 같은 base 에 묶음마다 settings.kpi 만 다름 (기본: 없음 · 설정 · 이상1: 배열).
uid 는 Math.random 을 정해진 값으로 바꿔 만든 것 (만든 순서대로 uids 에 적어 파이썬에 넘김). 결과: tests/golden/kpi2_v61.json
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
import golden_data  # noqa: E402
import make_kpi_golden as MK  # noqa: E402

PORT = 8811
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async ([recs, opts]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  let n = 0, toasts = [], asks = [], answer = true, modal = null, closed = 0;
  const fresh = () => {
    db = migrate(JSON.parse(JSON.stringify(raw)));
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev(); czSyncAll();
    n = 0; uids = []; toasts = []; asks = []; modal = null; closed = 0; state.kpiSel = undefined;
  };
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  window.fetch = () => new Promise(() => {});
  save = () => {}; render = () => {};
  toast = (m) => { toasts.push(String(m)); };
  let uids = [];
  Math.random = () => { n += 1; const r = (n * 0.0137) % 1; uids.push(Date.now().toString(36) + r.toString(36).slice(2, 9)); return r; };
  takeSnap = async () => null; offerUndo = (s, m) => { toasts.push(String(m)); };
  askConfirm = async (o) => { asks.push([o.title, o.msg, o.ok]); return answer; };
  closeModal = () => { closed++; };
  document.querySelectorAll('.kpi2-host').forEach((e) => e.remove());      // 앞 묶음의 창을 지움 (kpiSave 는 첫 #mf 를 읽음)
  const host = document.createElement('div'); host.className = 'kpi2-host'; document.body.appendChild(host);
  openModal = (title, body, btns) => { host.innerHTML = `<form id="mf">${body}</form>`; modal = { title, btns: btns.map((b) => [b.label, b.cls || '']) }; };
  const form = () => {
    const f = host.querySelector('#mf');
    return { title: modal.title, btns: modal.btns, help: T(f.querySelector('.help')), h4: T(f.querySelector('h4')),
      labels: [...f.querySelectorAll('label')].map((l) => T(l)),
      inputs: [...f.querySelectorAll('input')].map((i) => [i.name, i.type, i.type === 'checkbox' ? i.checked : i.value, i.placeholder || '']),
      selects: [...f.querySelectorAll('select')].map((s) => [s.name, [...s.options].map((o) => [o.value, o.textContent, o.selected])]),
      shown: [['kpiM', f.querySelector('#kpiM') ? f.querySelector('#kpiM').style.display : null], ['kpiQ', f.querySelector('#kpiQ') ? f.querySelector('#kpiQ').style.display : null]] };
  };
  const kpi = () => JSON.parse(JSON.stringify(db.settings.kpi === undefined ? null : db.settings.kpi));
  const out = { edits: [], saves: [], dels: [], presets: [] };
  for (const [y, key] of opts.edits) {
    fresh(); state.kpiYear = y;
    kpiEdit(key === null ? undefined : key);
    out.edits.push({ y, key, form: modal ? form() : null });
  }
  for (const [y, key, vals] of opts.saves) {
    fresh(); state.kpiYear = y;
    kpiEdit(key === null ? undefined : key);
    const f = host.querySelector('#mf');
    for (const [k, v] of Object.entries(vals)) {
      const el = f.elements[k];
      if (el.type === 'checkbox') el.checked = !!v; else el.value = v;
      if (k === 'period') kpiPerSw(el);
    }
    const isNew = modal.title === 'KPI 추가';
    const sv = modal.btns.find((b) => b[0] === '저장');
    kpiSave(key === null ? undefined : key, isNew);
    out.saves.push({ y, key, vals, typed: [...f.querySelectorAll('input')].map((i) => [i.name, i.type === 'checkbox' ? i.checked : i.value]),
      kpi: kpi(), uids: [...uids], toasts, closed, sel: state.kpiSel === undefined ? null : state.kpiSel, shown: [f.querySelector('#kpiM') ? f.querySelector('#kpiM').style.display : null,
        f.querySelector('#kpiQ') ? f.querySelector('#kpiQ').style.display : null], btn: !!sv });
  }
  for (const [id, ans] of opts.dels) {
    fresh(); answer = ans;
    await kpiDel(id);
    out.dels.push({ id, ans, asks, kpi: kpi(), toasts, closed });
  }
  for (const ans of opts.presets) {
    fresh(); answer = ans;
    await kpiPreset();
    out.presets.push({ ans, asks, kpi: kpi(), uids: [...uids], toasts });
  }
  return out;
}"""

EDITS = [["2026", "ppm"], ["2026", "claim"], ["2026", "c_a"], ["2026", "c_b"], ["2025", "c_b"], ["2026", None], ["2026", "c_d"], ["2026", "없는것"],
         ["2026", "ncr8d"], ["2026", "c_e"], ["2030", "c_c"]]
SAVES = [
    ["2026", "ppm", {"weight": "30", "period": "q", "target": "400", "group": "전략과제", "hide": True}],
    ["2026", "claim", {"hide": False, "target": "", "weight": "150"}],
    ["2026", "c_a", {"q2": "", "q3": "5.5", "name": "  새 이름  ", "unit": " 회 ", "dir": "down", "agg": "avg", "weight": "-5"}],
    ["2026", "c_b", {"period": "q", "q1": "3", "target": "1e2", "group": ""}],
    ["2026", "c_b", {"m01": "", "m02": "-2", "m05": "0", "m12": "1.25", "weight": "abc"}],
    ["2025", "c_b", {"target": "70", "m06": "65"}],
    ["2026", None, {"name": "신규 KPI", "unit": "%", "dir": "up", "agg": "last", "m01": "1", "m03": "2.5", "target": "90", "weight": "12.5", "group": "고유업무"}],
    ["2026", None, {"name": "분기 신규", "period": "q", "q1": "4", "q4": "0", "m01": "9"}],
    ["2026", None, {"name": "   "}],
    ["2026", "ncr8d", {"period": "mc", "target": "0", "weight": "100"}],
    ["2026", "c_d", {"dir": "up", "agg": "sum", "period": "m"}],
]
DELS = [["c_a", True], ["c_b", False], ["ppm", True], ["없는것", True], ["c_f", True]]
PRESETS = [True, False]


def sets() -> list[tuple[str, dict]]:
    return [("기본", {"edits": [["2026", "ppm"], ["2026", None]], "saves": [SAVES[0], SAVES[6]], "dels": [], "presets": PRESETS}),
            ("설정", {"kpi": MK.KPI, "edits": EDITS, "saves": SAVES, "dels": DELS, "presets": PRESETS}),
            ("이상1", {"kpi": MK.ODD[0], "edits": [["2026", None]], "saves": [SAVES[6]], "dels": [["c_a", True]], "presets": [True]}),
            ("이상2", {"kpi": MK.ODD[1], "edits": [["2026", "ppm"]], "saves": [SAVES[0]], "dels": [], "presets": [True]})]


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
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
                for name, o in sets():
                    out.append({"name": name, "plan": o, "out": pg.evaluate(JS, [MK.records(base, o), o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "kpi2_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
