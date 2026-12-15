"""대시보드 골든 — v6.1 대시보드 (첫 화면) 의 윗줄 (dashAreaCards 영역 카드 셋 + 이번 달 발생), 메뉴 옆 숫자,
'할 일' 표 (todoCard — 오늘 챙길 일 + 기한 임박 + 정체) (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_dash_golden.py /경로/qis-desktop

v6.1 은 qis-desktop (태그 v6.1.0 = 6fe15b7) 이다 — 예전 '메인' 은 대시보드에 합쳐졌다 (qis-server 에는 아직 따로 있음).

tools/golden_data.py 의 무작위 기록(불량 · NCR · RCA · 정기검사 · 입고)에 이슈 · 신속대응을 무작위로 더해 (seed 고정) v6 화면 안에서
그린 것을 적는다. 누르면 하는 일(onclick)은 글 그대로 적는다 — 시험이 함수 이름과 인자로 나눠 비교한다.
결과: tests/golden/dash_v61.json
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
import make_issuelist_golden as mi  # noqa: E402
import make_qrqc_golden as mq  # noqa: E402

PORT = 8799
NOW = golden_data.TODAY + "T09:00:00.000Z"
MONTHS = ["2026-12", "2026-11", "2026-01", "2025-06"]
JS = r"""([recs, months]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();
  czSyncAll();
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const oc = (e) => (e ? e.getAttribute('onclick') || '' : '');
  const bg = (e) => (e ? { cls: e.className.replace(/^bg ?/, ''), t: T(e), title: e.title || '' } : null);
  const kpi = (k) => { const l = T(k.querySelector('.l')), s = T(k.querySelector('.s'));
    return { l: l.slice(0, l.length - s.length).trim(), s, v: T(k.querySelector('.v')), cls: k.className.replace(/^kpi ?/, '').replace(/ ?go$/, '').replace(/^go ?/, ''),
             go: oc(k), title: k.title || '' }; };
  // 메뉴 옆 숫자 (renderInner 가 쓰는 함수)
  const nav = { case: czBadgeN(), prog: progBadgeN(), defect: invLateN(), issue: issWaitN(), qrqc: qqRedN(), insp: inspLateN() };
  // 대시보드 윗줄 — 영역 카드 셋 + 이번 달 발생 (기준월마다)
  const kp = months.map((m) => {
    state.dashMonth = m;
    const d = document.createElement('div');
    d.innerHTML = renderDash();
    const top = d.querySelector('.pldtop');
    return { m, top: T(top.querySelector('.muted')), topBtns: [...top.querySelectorAll('button')].map((b) => ({ t: T(b), go: oc(b) })),
      groups: [...d.querySelectorAll('.kgs .kg')].map((g) => ({ h: T(g.querySelector('h4')), kpis: [...g.querySelectorAll('.kpi')].map(kpi),
        btns: [...g.querySelectorAll('button')].map((b) => ({ t: T(b), go: oc(b) })) })) };
  });
  // 할 일 표 (모두 펼침 · 줄여 보기)
  const todo = (all) => {
    state.dashAll = all;
    state.dashMonth = months[0];
    const d = document.createElement('div');
    d.innerHTML = renderDash();
    const c = d.querySelector('.card.pc1');
    const h3 = c.querySelector('h3');
    const rows = [...c.querySelectorAll('table.todot tbody tr')].map((tr) => {
      const [k, w, t, a] = tr.querySelectorAll('td');
      const kb = k.querySelector('.bg'), wa = w.querySelector('a, b');
      return { kind: bg(kb), who: wa ? { t: T(wa), go: oc(wa), tag: wa.tagName.toLowerCase() } : null, text: T(t),
        links: [...t.querySelectorAll('a')].map((x) => ({ t: T(x), go: oc(x) })),
        btns: [...a.querySelectorAll('button')].map((b) => ({ t: T(b), go: oc(b) })) };
    });
    return { head: [...h3.querySelectorAll('.bg')].map(bg), headGo: oc(h3.querySelector('button.bg')), cnt: [...h3.querySelectorAll('.cnt')].map(T),
      toggle: T([...h3.querySelectorAll('button')].find((b) => /보기/.test(b.textContent) && !/진행/.test(b.textContent))),
      rows, more: T(c.querySelector(':scope > div.muted')) };
  };
  const tAll = todo(true), tShort = todo(false);
  state.dashAll = false;
  return { nav, kp, todo: tAll, short: tShort };
}"""


def ball_me(recs: list[dict]) -> list[dict]:
    """무작위 RCA 몇 건의 공을 '나' 로 — 'RCA 재확인' 줄이 나오게."""
    n = 0
    for r in recs:
        if r["coll"] == "cases" and r["data"].get("RecheckDate") and n < 4:
            r["data"]["Ball"] = "나"
            n += 1
    return recs


def hand() -> list[dict]:
    """손으로 만든 경우 — 무작위로는 잘 안 나오는 줄: PPM 초과 · 미회수 30일+ · D3 봉쇄 지연 · N일 정체 · 기한 임박 (D-1 · 오늘)."""
    out: list[dict] = []

    def add(coll, rid, data):
        out.append({"coll": coll, "id": rid, "rev": 1, "seq": len(out) + 1, "data": {"id": rid, **data} if coll != "doc" else data})
    add("doc", "settings", {"owners": ["홍길동"], "ppmScar": 100, "ppmScarMonths": 1})
    add("suppliers", "s1", {"name": "협력사가", "code": "S1"})
    add("suppliers", "s2", {"name": "협력사나", "code": "S2"})
    add("receipts", "r1", {"supplierId": "s1", "month": "2026-11", "qty": 1000})
    add("receipts", "r2", {"supplierId": "s2", "month": "2026-11", "qty": 100000})
    add("defects", "h1", {"date": "2026-11-10", "supplierId": "s1", "partNo": "P-1", "partName": "브래킷", "qty": 50, "type": "치수",
                          "source": "수입검사", "resp": "협력사", "doneDate": "2026-11-12", "costs": [{"amt": 50000, "cat": "선별"}],
                          "claim": {"reqDate": "2026-11-01", "reqAmt": 50000}})
    add("defects", "h2", {"date": "2026-12-01", "supplierId": "s2", "partNo": "P-2", "qty": 3, "type": "외관(스크래치)", "source": "공정",
                          "resp": "고객", "logs": [{"date": "2026-11-28", "text": "고객 협의 중 — 다음 주 회신 예정 (샘플 3EA 송부 완료, 재측정 결과 대기)"}]})
    add("ncrs", "hn1", {"no": "NCR-H1", "supplierId": "s2", "issueDate": "2026-11-20", "notifyDate": "2026-11-20", "requestDate": "2026-11-20",
                        "reqType": "8D 보고서", "d3Due": "2026-11-23", "dueDate": "2026-12-16", "defectIds": [], "logs": [{"date": "2026-11-20", "text": "통보"}]})
    add("ncrs", "hn2", {"no": "NCR-H2", "supplierId": "s2", "issueDate": "2026-12-10", "notifyDate": "2026-12-10", "requestDate": "2026-12-10",
                        "reqType": "간이 대책서", "dueDate": "2026-12-15", "defectIds": []})
    add("cases", "hc1", {"CaseNo": "RCA-H1", "Title": "정체 건", "Status": "진행중", "Stage": "원인분석", "Created": "2026-11-20", "DefectIds": []})
    add("cases", "hc2", {"CaseNo": "RCA-H2", "Title": "", "Status": "진행중", "Stage": "대책", "Created": "2026-10-01", "DefectIds": [],
                         "TargetClose": "2026-12-16"})
    return out


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [("기본", ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=71), 5, 60), 7, 40))),
            ("최근 · PPM", ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=72, n_def=200, n_ncr=80, recent=True,
                                                                         settings={"ppmScar": 1, "ppmScarMonths": 1}), 6, 30), 8, 20))),
            ("적음", golden_data.make(seed=73, n_def=12, n_ncr=4, n_case=3)),
            ("손", hand()),
            ("빈 DB", [])]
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
                except Exception:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page(timezone_id="UTC")
                pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == golden_data.TODAY
                out = [{"name": name, "records": recs, "out": pg.evaluate(JS, [recs, MONTHS])} for name, recs in sets]
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "dash_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "months": MONTHS, "sets": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        kinds: dict[str, int] = {}
        for r in o["todo"]["rows"]:
            k = (r["kind"] or {}).get("t", "(없음)")
            kinds[k] = kinds.get(k, 0) + 1
        print(" ·", s["name"], "| 메뉴", o["nav"], "| 할 일", len(o["todo"]["rows"]), "줄 / 줄여 보기", len(o["short"]["rows"]), "|", kinds)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
