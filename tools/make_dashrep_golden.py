"""대시보드 아래쪽 · 보고 골든 — v6.1 대시보드의 그림표 (월별 막대 · 파레토 · 완성품), 월간 특이사항 · 검토 의견 카드 (접힘),
자동 요약 초안, 주간 보고 (weekReport) · 월간 보고 (dashReport) 의 HTML (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_dashrep_golden.py /경로/qis-desktop

기록 묶음은 tools/make_dash_golden.py 와 같고, 여기에 월간 검토 기록 · 완성품 번호 · 회사 이름 · 로고를 조금 더한다.
그림표는 v6 이 먼저 그리는 너비 (620) 와 칸 너비에 맞춰 다시 그릴 때의 너비 (900) 둘 다 적는다.
보고서는 reportShow 로 넘어가는 HTML 전체와 파일 이름을 적는다 (3단계-다3 의 출력 골든과 같은 방법).
결과: tests/golden/dashrep_v61.json
"""
from __future__ import annotations

import copy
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
import make_dash_golden as md  # noqa: E402
import make_issuelist_golden as mi  # noqa: E402
import make_qrqc_golden as mq  # noqa: E402

PORT = 8798
NOW = golden_data.TODAY + "T09:00:00.000Z"
MONTHS = ["2026-12", "2026-11", "2026-01"]
LOGO = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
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
  let H = null;
  reportWin = () => null;
  reportShow = (w, html, fname) => { H = { html, fname }; };
  const per = months.map((m) => {
    state.dashMonth = m;
    state.revOpen = false;
    const d = document.createElement('div');
    d.innerHTML = renderDash();
    const charts = [...d.querySelectorAll('.grid.g2 > .card')].map((c) => {
      const h3 = c.querySelector('h3'), ch = c.querySelector('.chart[data-ch]'), b = h3.querySelector('button');
      const draw = ch ? CHARTS.get(ch.dataset.ch) : null;
      return { h: T(h3).replace(T(b), '').trim(), btn: b ? { t: T(b), go: b.getAttribute('onclick') } : null,
        svg: ch ? ch.innerHTML : null, svg900: draw ? draw(900) : null, empty: ch ? null : c.querySelector('div.muted').outerHTML };
    });
    const rc = d.querySelector('details.revc');
    const ta = rc.querySelectorAll('textarea');
    const rev = { open: rc.hasAttribute('open'), h: T(rc.querySelector('summary h3')), saved: T(rc.querySelector('#revSaved')),
      issues: ta[0].value, opinion: ta[1].value, author: rc.querySelector('input').value,
      btns: [...rc.querySelectorAll('button')].map((b) => ({ t: T(b), go: b.getAttribute('onclick') })) };
    state.revOpen = true;
    const d2 = document.createElement('div');
    d2.innerHTML = renderDash();
    rev.openAfter = d2.querySelector('details.revc').hasAttribute('open');
    state.revOpen = false;
    H = null;
    dashReport();
    return { m, charts, rev, summary: autoSummary(m), report: H };
  });
  H = null;
  weekReport();
  // 대시보드에는 없는 모양 — 막대 두 묶음 (범례) · 숫자 이름 (Object.entries 순서) · 긴 이름 · 9개 넘는 항목
  const extra = { bar: barSvg(['1월', '2월', '3월'], [{ name: '건수', values: [3, 0, 5.5], color: '#111' }, { name: '수량 <합>', values: [10, 2, 0], color: '#222' }],
      { h: 200 }, 500),
    pareto: paretoSvg({ b: 5, 10: 3, a: 1, 2: 3, '아주긴협력사이름입니다': 7, c: 1, d: 1, e: 1, f: 1, g: 0.5 }, '개', 700) };
  return { months: per, week: H, extra };
}"""


def extra(recs: list[dict], seed: int) -> list[dict]:
    """월간 검토 기록 (여러 줄 · 특수 글자 · 작성자 없음 · 다른 달) · 완성품 번호 · 회사 · 부서 · 로고를 더함."""
    recs = copy.deepcopy(recs)
    n = len(recs)
    st = next((r for r in recs if r["coll"] == "doc" and r["id"] == "settings"), None)
    if st is None:
        st = {"coll": "doc", "id": "settings", "rev": 1, "seq": n + 1, "data": {}}
        recs.append(st)
    if seed == 1:
        st["data"].update({"company": "한국<정밀> & 주식회사", "dept": "품질팀", "logo": LOGO})
    elif seed == 2:
        st["data"].update({"company": "", "dept": ""})
    k = 0
    for r in recs:
        if r["coll"] == "defects" and seed == 1 and (r["data"].get("date") or "").startswith(("2026-12", "2026-11")):
            k += 1
            if k % 3 == 0:
                r["data"]["fgNo"] = f"FG-{k % 4}"
                if k % 2:
                    r["data"]["fgName"] = f"완성품{k % 5}"
    revs = []
    if seed == 1:
        revs = [{"id": "rv1", "month": "2026-12", "issues": "1) 브래킷 치수 <불량> 124개 & 금형 마모\n2) 회신 지연 \"2건\"",
                 "opinion": "11월 공정 감사\n독촉 공문", "author": "김품질", "createdAt": "2026-12-03T01:02:03.000Z",
                 "updatedAt": "2026-12-14T23:45:00.000Z"},
                {"id": "rv2", "month": "2026-11", "issues": "", "opinion": "의견만", "author": "", "updatedAt": "2026-11-30T08:00:00.000Z"}]
    elif seed == 2:
        revs = [{"id": "rv3", "month": "2026-12", "issues": "특이사항", "opinion": ""}]
    for i, rv in enumerate(revs):
        recs.append({"coll": "reviews", "id": rv["id"], "rev": 1, "seq": n + 10 + i, "data": rv})
    return recs


def hand_more() -> list[dict]:
    """손 묶음에 더함: PPM 이 등급 C 기준 (1000) 과 꼭 같은 협력사 · 오늘 + 7일 이 목표 종결일인 RCA (주간 보고 '다음 7일' 끝)."""
    recs = md.hand()
    n = len(recs)
    recs += [{"coll": "receipts", "id": "r3", "rev": 1, "seq": n + 1, "data": {"id": "r3", "supplierId": "s1", "month": "2026-12", "qty": 1000}},
             {"coll": "defects", "id": "h3", "rev": 1, "seq": n + 2, "data": {"id": "h3", "date": "2026-12-05", "supplierId": "s1", "partNo": "P-1",
                                                                              "qty": 1, "type": "치수", "source": "수입검사", "resp": "협력사"}},
             {"coll": "cases", "id": "hc3", "rev": 1, "seq": n + 3, "data": {"id": "hc3", "CaseNo": "RCA-H3", "Title": "7일 뒤", "Status": "진행중",
                                                                            "Stage": "대책", "Created": "2026-12-10", "DefectIds": [],
                                                                            "TargetClose": "2026-12-22"}}]
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [("기본", extra(md.ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=71), 5, 60), 7, 40)), 1)),
            ("최근 · PPM", extra(md.ball_me(mq.qrqcs(mi.issues(golden_data.make(seed=72, n_def=200, n_ncr=80, recent=True,
                                                                               settings={"ppmScar": 1, "ppmScarMonths": 1}), 6, 30), 8, 20)), 2)),
            ("적음", extra(golden_data.make(seed=73, n_def=12, n_ncr=4, n_case=3), 0)),
            ("손", extra(hand_more(), 0)),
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
    dst = ROOT / "tests" / "golden" / "dashrep_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "months": MONTHS, "sets": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "|", [(x["m"], len(x["charts"]), len(x["report"]["html"]), x["rev"]["saved"]) for x in o["months"]],
              "| 주간", len(o["week"]["html"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
