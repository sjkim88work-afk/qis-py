"""이슈 목록 골든 — v6.1 화면이 읽은 직후 보이는 이슈 목록 · 윗줄 숫자 · 상태 · 후속 건 · '오늘 챙길 일' (qis-server · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_issuelist_golden.py /경로/qis-server

tools/golden_data.py 의 무작위 기록(불량 · NCR · RCA)에 이슈 · 신속대응을 무작위로 더한 뒤 (seed 고정),
v6 화면 안에서 renderIssue 를 거르기마다 그려 줄(번호 순서 · 칸 글 · 배지 색 · 늦은 줄)과 윗줄 네 칸을 적는다.
이슈마다 issStatus · issOpenFollow · issLinks 수 · 분류 대기 · 2일 넘음 · 긴급 · 종결 대기, issDashItems 도 적는다.
결과: tests/golden/issuelist_v61.json
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PORT = 8796
NOW = golden_data.TODAY + "T09:00:00.000Z"
FILTERS = [{"status": st} for st in ["open", "wait", "", "closed"]] + [
    {"status": "", "src": "공정"}, {"status": "open", "src": "수입검사"}, {"status": "open", "hot": True}, {"status": "", "hot": True},
    {"status": "closed", "hot": True}, {"status": "", "q": "iss-2026-01"}, {"status": "", "q": "qp-3"}, {"status": "", "q": "라인"},
    {"status": "", "q": "재측정"}, {"status": "open", "q": "스크래치"}, {"status": "wait", "src": "공정", "hot": True}, {"status": "", "q": "<b>"}]
JS = r"""([recs, filters]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();
  czSyncAll();
  const txt = (td) => {
    const x = document.createElement('div');
    x.innerHTML = td.innerHTML.replace(/<br>/g, '\n').replace(/<\/(span|div|a|b)>/g, '</$1> ');
    x.querySelectorAll('button').forEach((b) => b.remove());
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const bgs = (td) => [...td.querySelectorAll('span.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.replace(/\s+/g, ' ').trim()]);
  const draw = (f) => {
    state.isf = { status: '', src: '', hot: false, q: '', ...f };
    const div = document.createElement('div');
    div.innerHTML = renderIssue();
    const trs = [...div.querySelectorAll('tbody tr')];
    const rows = trs.filter((tr) => tr.querySelector('a.lk')).map((tr) => {
      const tds = [...tr.querySelectorAll('td')];
      return { id: tr.querySelector('a.lk').getAttribute('onclick').match(/issOpen\('([^']*)'\)/)[1], cells: tds.map(txt), badges: tds.map(bgs),
               late: tr.classList.contains('late') };
    });
    const kpis = [...div.querySelectorAll('.kpi')].map((k) => ({ l: k.querySelector('.l').textContent, v: k.querySelector('.v').textContent,
      s: k.querySelector('.s').textContent, cls: k.className.replace(/^kpi go ?/, '') }));
    return { rows, kpis, empty: rows.length ? '' : div.querySelector('tbody td').textContent };
  };
  const filt = filters.map((f) => { const r = draw(f); return { f, ids: r.rows.map((x) => x.id), empty: r.empty }; });
  const all = draw({ status: '' });
  const per = db.issues.map((i) => { const L = issLinks(i); return { id: i.id, st: issStatus(i), follow: issOpenFollow(i),
    n: [L.ds.length, L.ns.length, L.cs.length, L.qs.length], wait: issWait(i), stale: issStale(i), hot: issHot(i), closeWait: issCloseWait(i) }; });
  const dl = document.createElement('ul');
  dl.innerHTML = issDashItems();
  const dash = [...dl.querySelectorAll('li')].map((li) => { const b = li.querySelector('span.bg'), a = li.querySelector('a');
    return { tag: b.textContent, cls: b.className.replace(/^bg ?/, ''), id: a.getAttribute('onclick').match(/issOpen\('([^']*)'\)/)[1],
             link: a.textContent, text: li.textContent.slice(b.textContent.length + 1 + a.textContent.length) }; });
  return { filt, rows: all.rows, kpis: all.kpis, per, dash, waitN: issWaitN() };
}"""

TITLES = ["도어 래치 스프링 미조립 의심", "라인 정지 — 토크 이상", "외관 스크래치", "  공백  많은   제목 ", "<b>꺾쇠</b> & 따옴표 \"x\"", "치수 이상"]
KINDS = ["발견", "격리", "공유", "인터뷰", "회의", "조사 · 측정", "기타", "분류", "종결", "다시 열기"]


def issues(recs: list[dict], seed: int, n: int) -> list[dict]:
    rnd = random.Random(seed)
    pick = rnd.choice
    T = golden_data.TODAY
    defs = [r["id"] for r in recs if r["coll"] == "defects"]
    cases = [r["id"] for r in recs if r["coll"] == "cases"]
    iss = []
    for k in range(n):
        r = rnd.random()
        day = golden_data._d(T, rnd, -40, 0)
        at = (day + "T" + f"{rnd.randint(0, 23):02d}:{pick(['00', '15', '45'])}") if r < 0.5 else day if r < 0.9 else ""
        i = {"id": f"is{k}", "no": f"ISS-2026-{rnd.randint(1, 140):03d}", "title": pick(TITLES), "at": at, "urg": pick(["긴급", "높음", "보통", "보통", "", None, "x"]),
             "source": pick(["공정", "수입검사", "출하검사", "고객(클레임)", "", "협력사 현장"]), "loc": pick(["조립 2라인", "", "창고 A"]),
             "owner": pick(["홍길동", "김철수", "", None]), "desc": pick(["확인한 사실", "", "QP-3 브라켓 재측정 필요"]),
             "partNo": pick(["QP-1", "QP-3", "", "없는품번"]), "qty": pick([0, "", 5, "1200", 3.5, None, 12345]),
             "special": rnd.random() < 0.25, "contain": rnd.random() < 0.4, "containText": pick(["", "재공 120EA 보류"]),
             "photos": [], "logs": [], "defectIds": [], "caseIds": [], "createdAt": golden_data._d(T, rnd, -45, 0) + "T01:00:00Z"}
        if at == "" and rnd.random() < 0.3:
            i.pop("createdAt")
        if at and len(at) == 10 and rnd.random() < 0.6:
            i["band"] = pick(["오전", "오후", "야간", "새벽"])
        for _ in range(rnd.randint(0, 4)):
            lg = {"id": f"l{k}_{_}", "date": day, "time": "", "kind": pick(KINDS), "text": pick(["재측정 결과 이상 없음", "라인 확인", "", None])}
            if rnd.random() < 0.2:
                lg["void"] = {"reason": "잘못 씀", "at": NOW}
            i["logs"].append(lg)
        f = rnd.random()
        if f < 0.45:
            i["defectIds"] = rnd.sample(defs, rnd.randint(1, 3)) + (["d_없음"] if rnd.random() < 0.1 else [])
        if f > 0.35 and rnd.random() < 0.4:
            i["caseIds"] = rnd.sample(cases, rnd.randint(1, 2)) + (["c_없음"] if rnd.random() < 0.1 else [])
        if rnd.random() < 0.3:
            i["closedAt"] = pick([T, golden_data._d(T, rnd, -30, -1), T[:7] + "-01"])
            i["closeReason"] = "후속 건으로 이관 완료"
        if rnd.random() < 0.08:
            i["logs"] = None
        iss.append(i)
    qq = []
    for k in range(n // 4):
        crit = {c: {"s": pick(["R", "Y", "G", "NA", "", "g"])} for c in ["cont", "rca", "act", "ep", "lpa", "ver", "pfmea", "sw", "ll"] if rnd.random() < 0.85}
        if rnd.random() < 0.3:
            crit = {c: {"s": pick(["G", "NA"])} for c in ["cont", "rca", "act", "ep", "lpa", "ver", "pfmea", "sw", "ll"]}
        q = {"id": f"q{k}", "no": f"QRQC-{k:03d}", "issueId": pick(iss)["id"] if rnd.random() < 0.85 else "", "date": golden_data._d(T, rnd, -20, 0),
             "crit": crit, "issue": "공정 문제\n두 번째 줄", "logs": []}
        if rnd.random() < 0.15:
            q["ac"] = T
        qq.append(q)
    for i in iss:
        recs.append({"coll": "issues", "id": i["id"], "data": i})
    for q in qq:
        recs.append({"coll": "qrqcs", "id": q["id"], "data": q})
    return recs


def hand(recs: list[dict]) -> list[dict]:
    """무작위로는 잘 안 나오는 경우: 후속 건이 모두 끝난 이슈 (종결 대기) · 신속대응만 있는 이슈 · 같은 발견 일시."""
    done_d = [r["id"] for r in recs if r["coll"] == "defects" and r["data"].get("doneDate") and r["data"].get("resp") == "사내"][:1]
    closed_c = [r["id"] for r in recs if r["coll"] == "cases" and r["data"].get("Status") == "종결"][:2]
    T = golden_data.TODAY

    def iss(i, **kw):
        recs.append({"coll": "issues", "id": i, "data": {"id": i, "no": "ISS-H-" + i, "title": "손으로 넣은 이슈", "at": "2026-12-10", "urg": "보통",
                                                         "source": "공정", "logs": [], "defectIds": [], "caseIds": [], **kw}})
    iss("hcw", caseIds=closed_c)                                      # RCA 가 모두 종결 → 종결 대기
    iss("hq", at="2026-12-14T08:00")
    recs.append({"coll": "qrqcs", "id": "hq1", "data": {"id": "hq1", "no": "QRQC-H1", "issueId": "hq", "date": "2026-12-14", "ac": T}})
    iss("hd", defectIds=done_d, at="2026-12-10")
    iss("hs1", at="2026-12-12", urg="긴급", contain=False)          # 2일 넘음 + 격리 없음
    iss("hs2", at="2026-12-13")                                      # 정확히 2일 — 아직 아님
    by_n: dict = {}
    for r in recs:
        if r["coll"] == "defects" and r["data"].get("ncrId"):
            by_n.setdefault(r["data"]["ncrId"], []).append(r["id"])
    two = next(v[:2] for v in by_n.values() if len(v) >= 2)
    iss("hn", defectIds=two)                                         # 불량 두 건이 같은 NCR → NCR 은 한 번
    iss("ht1", at="2026-12-11T10:00", logs=[{"kind": "회의", "text": "회의"}])
    iss("ht2", at="2026-12-11T10:00", logs=[{"kind": "기타", "text": "x", "void": {"reason": "r"}}])
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [("기본", hand(issues(golden_data.make(seed=51, n_def=160, n_ncr=90), 5, 90))),
            ("최근 기록", issues(golden_data.make(seed=52, n_def=120, n_ncr=70, recent=True), 6, 60))]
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
                out = [{"name": name, "records": recs, "out": pg.evaluate(JS, [recs, FILTERS])} for name, recs in sets]
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "issuelist_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": f"qis-server {rev}", "sets": out}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — " + ", ".join(f"{s['name']}: 이슈 {len(s['out']['rows'])}" for s in out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
