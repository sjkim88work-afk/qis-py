"""설정 화면 골든 (6단계-사1) — v6.1 22-settings-backup.js 의 renderData (옵션 탭 여덟 — 글 · 칸 · 값) 와
setS · setFx · setImpact (칸을 바꾸면 바로 저장되는 설정 · 안내) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_settings_golden.py /경로/qis-desktop

화면은 칸 묶음 (.sgh 제목 · .srow 줄) 마다 제목 · 설명 (innerHTML 그대로) 과 .sc 안의 요소 나무 (태그 · 속성 몇 개 · 보이는 값 · 고른 항목) 로 적는다.
바꾸기는 그 화면을 실제로 그린 뒤 onchange 글로 칸을 찾아 값을 넣고 change 를 보냄 (브라우저가 type=number 칸에서 거른 값 그대로).
결과: tests/golden/settings_v61.json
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

PORT = 8812
NOW = golden_data.TODAY + "T09:00:00.000Z"
TABS = ["general", "brand", "defect", "sev", "ncr", "docno", "eval", "sup"]

JS = r"""async ([recs, opts]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  let toasts = [];
  const fresh = () => {
    db = migrate(JSON.parse(JSON.stringify(raw)));
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev(); czSyncAll();
    toasts = []; state.setTab = 'general';
  };
  window.fetch = () => new Promise(() => {});
  save = () => {}; render = () => {};
  toast = (m) => { toasts.push(String(m)); };
  document.querySelectorAll('.set-host').forEach((e) => e.remove());
  const host = document.createElement('div'); host.className = 'set-host'; document.body.appendChild(host);
  const KEEP = ['class', 'type', 'min', 'max', 'step', 'placeholder', 'onchange', 'onclick', 'title', 'accept', 'style', 'src', 'alt'];
  const node = (n) => {
    if (n.nodeType === 3) { const t = n.textContent.trim(); return t ? t : null; }
    if (n.nodeType !== 1) return null;
    const tag = n.tagName.toLowerCase(), a = {};
    for (const k of KEEP) if (n.hasAttribute(k)) a[k] = n.getAttribute(k);
    const o = { tag, a };
    if (tag === 'input' || tag === 'textarea' || tag === 'select') o.v = n.value;
    if (tag === 'select') o.o = [...n.options].map((x) => [x.value, x.textContent, x.selected]);
    else if (tag !== 'textarea') o.k = kids(n);
    return o;
  };
  const kids = (n) => [...n.childNodes].map(node).filter((x) => x !== null);
  const view = (tab) => {
    state.setTab = tab;
    host.innerHTML = renderData();
    const pane = host.querySelector('.spane');
    const groups = [...pane.querySelectorAll(':scope > .sgrp')].map((g) => {
      const p = g.previousElementSibling;
      return { h: p && p.classList.contains('sgh') ? p.innerHTML : null,
        rows: [...g.querySelectorAll(':scope > .srow')].map((r) => ({ blk: r.classList.contains('blk'), t: r.querySelector('.st').innerHTML,
          d: r.querySelector('.sd') ? r.querySelector('.sd').innerHTML : null, c: kids(r.querySelector('.sc')) })) };
    });
    return { title: pane.querySelector('h2').textContent, nav: [...host.querySelectorAll('.snav button')].map((b) => [b.textContent, b.className]),
      help: pane.querySelector(':scope > .help').textContent, groups };
  };
  const out = { views: [], acts: [] };
  for (const tab of opts.tabs) { fresh(); out.views.push({ tab, view: view(tab) }); }
  for (const [tab, steps] of opts.acts) {
    fresh();
    const typed = [];
    for (const [needle, v] of steps) {
      view(tab);
      const el = [...host.querySelectorAll('[onchange]')].find((e) => e.getAttribute('onchange').includes(needle));
      if (!el) { typed.push(null); continue; }
      el.value = v;
      typed.push([el.getAttribute('onchange'), el.value]);
      el.dispatchEvent(new Event('change'));
    }
    out.acts.push({ tab, steps, typed, toasts, settings: JSON.parse(JSON.stringify(db.settings)) });
  }
  return out;
}"""

SET_CUSTOM = {
    "company": '한빛 <오토> & "Co"', "dept": "품질", "issuerPhone": "031-000-0000", "issuerEmail": "qa@x.com",
    "owners": ["홍길동", "김철수", "O'Neil"], "approver": "박승인", "signs": {"김철수": "data:image/png;base64,iVBORw0KGgo="},
    "logo": "data:image/png;base64,AAAA",
    "defectTypes": ["치수", "이물", "기타", '<새>&"유형"'], "impactMap": {"치수": 4, '<새>&"유형"': 1},
    "fx": {"USD": 1350, "EUR": "abc", "JPY": 9.3}, "fxDate": "2026-11-30", "photoOrig": 1, "ppmJoint": 0,
    "ncrFormat": "Q{YYYY}-{SEQ4}", "ncrReset": "year", "rcaFormat": "R-{YY}{MM}", "rcaReset": "auto", "issFormat": "", "qrqcReset": "month",
    "sevA": 10, "sevB": 10, "gradeA": 500, "gradeB": 500, "evalPass": 60, "evalCond": 70, "laborRate": 12345.5, "ppmScar": 0,
}
SET_ODD = {
    "owners": ["홍길동", "", "홍길동", None, "김"], "laborRate": "abc", "sevA": None, "fx": [1, 2], "impactMap": [], "ncrReset": "xx", "photoOrig": "0",
    "ppmJoint": None, "fxDate": "abc", "company": 123, "dept": "품질\n2팀", "approver": "홍길동", "signs": {"홍길동": "data:image/png;base64,QQ==", "김": ""},
    "dispositions": [], "gradeC": "2000", "verifyLots": "3.5", "ncrQty": " 12",
}
ACTS = [
    ["general", [["setS('company'", "  한빛 <오토> & co  "]]],
    ["general", [["setS('owners'", "홍길동\n\n 김철수 \r\n홍길동\n"]]],
    ["general", [["setS('owners'", "  \n "]]],
    ["defect", [["setS('defectTypes'", " \n"]]],
    ["defect", [["setS('sources'", "고객사 라인\n공정"]]],
    ["defect", [["setS('laborRate'", "abc"]]],
    ["defect", [["setS('laborRate'", "-5"]]],
    ["defect", [["setS('laborRate'", "1e3"]]],
    ["defect", [["setS('photoOrig'", "1"]]],
    ["defect", [["setS('photoOrig'", "0"]]],
    ["defect", [["setS('photoMax'", "100"]]],
    ["defect", [["setS('photoQ'", "99.5"]]],
    ["defect", [["setFx('USD'", "1350.5"]]],
    ["defect", [["setFx('EUR'", ""]]],
    ["defect", [["setFx('JPY'", "-1"]]],
    ["defect", [["setFx('VND'", "0"]]],
    ["defect", [["setS('fxDate'", "2026-12-01"]]],
    ["sev", [["setS('sevA'", "20"]]],
    ["sev", [["setS('sevA'", "7"]]],
    ["sev", [["setS('repeatWindow'", "3"]]],
    ["sev", [["setImpact(", "4"]]],
    ["sev", [['setImpact("<새>', "3"]]],
    ["sev", [["setS('sevB'", "13"], ["setS('sevA'", "14"]]],
    ["ncr", [["setS('reply8D'", "61"]]],
    ["ncr", [["setS('rcaT0'", "0"]]],
    ["ncr", [["setS('verifyLots'", "0"]]],
    ["ncr", [["setS('farDays'", "2.5"]]],
    ["docno", [["setS('ncrFormat'", "   "]]],
    ["docno", [["setS('rcaFormat'", " R-{YY}-{SEQ2} "]]],
    ["docno", [["setS('ncrReset'", "day"]]],
    ["docno", [["setS('qrqcFormat'", "Q-{YYYY}{MM}{DD}"]]],
    ["eval", [["setS('evalCond'", "85"]]],
    ["eval", [["setS('escCount'", "11"]]],
    ["eval", [["setS('evalCond'", "80"]]],
    ["sup", [["setS('gradeB'", "50"]]],
    ["sup", [["setS('ppmJoint'", "0"]]],
    ["sup", [["setS('ppmScar'", ""]]],
    ["sup", [["setS('ppmScarMonths'", "1e1"]]],
    ["brand", [["setS('approver'", " 이승인 "]]],
]


def sets() -> list[tuple[str, dict]]:
    return [("기본", {}), ("설정", SET_CUSTOM), ("이상", SET_ODD)]


# 이번 달 번호가 있는 기록 — '다음 발행 번호' 가 이어지는지 (NCR · 이슈 · 신속대응 · RCA)
EXTRA = [("ncrs", {"id": "nx", "no": "NCR-2612-007", "issueDate": "2026-12-03"}),
         ("issues", {"id": "ix", "no": "ISS-2612-004", "at": "2026-12-10T08:00:00.000Z", "title": "이번 달 이슈"}),
         ("qrqcs", {"id": "qx", "no": "QRQC-26-12-03", "date": "2026-12-01", "title": "이번 달 신속대응"}),
         ("cases", {"id": "cx", "CaseNo": "RCA-20261215-0002", "Created": "2026-12-15", "Status": "진행중", "Stage": "접수"})]


def records(settings: dict) -> list[dict]:
    out = golden_data.make(seed=7, n_def=40, n_ncr=20, n_case=6, settings=settings)
    for coll, d in EXTRA:
        out.append({"coll": coll, "id": d["id"], "rev": 1, "seq": len(out) + 1, "data": dict(d)})
    return out


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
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
                for name, st in sets():
                    out.append({"name": name, "settings": st, "out": pg.evaluate(JS, [records(st), {"tabs": TABS, "acts": ACTS}])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "settings_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "tabs": TABS, "acts": ACTS, "sets": out},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
