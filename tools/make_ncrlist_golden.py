"""NCR 목록 골든 — v6.1 화면이 '읽은 직후'(migrate → lockSev → 화면 그리기의 czSyncAll) 보이는 NCR 목록 (qis-desktop · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_ncrlist_golden.py /경로/qis-desktop

tools/golden_data.py 의 무작위 기록에 목록 칸에 쓰이는 값(평가 결과 · 첨부 수 · 독촉 기록 · 재발 · 현장 감사 · 차종)을 더한 뒤,
v6 화면 안에서 v6 이 여는 순서대로 돌리고 목록(거르기 결과 · 줄의 칸 글 · 단추 · 지연 줄 · 단계 막대)을 적는다.
읽은 직후의 판정(불량 등급 · 단계 · 등급 고정, NCR 의 FAR, RCA 의 공 · 다음 행동)도 함께 적는다 — 읽을 때의 동기화가 v6 과 같은지 보려고.
결과: tests/golden/ncrlist_v61.json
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

PORT = 8795
NOW = golden_data.TODAY + "T09:00:00.000Z"
FILTERS = [{"status": st} for st in ["open", "late", "replyLate", "verifyLate", "", "미통보", "발행", "대책요청", "대책서 검토", "보완요청",
                                     "승인(검증대기)", "검증 무효", "종결"]] + [
    {"status": "", "sup": "s2"}, {"status": "", "type": "간이 대책서"}, {"status": "", "type": "8D 보고서"}, {"status": "", "from": "2026-11-01"},
    {"status": "", "to": "2026-10-15"}, {"status": "open", "from": "2026-10-01", "to": "2026-11-30", "sup": "s1"}, {"status": "", "q": "ncr-01"},
    {"status": "", "q": "협력사S3"}, {"status": "", "q": "b2"}, {"status": "", "q": "qp-7"}, {"status": "open", "q": "홍길동"}]
JS = r"""([recs, filters]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  db = migrate(raw);
  sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
  lockSev();          // v6 이 열 때 하는 일 (bootReady) …
  czSyncAll();        // … 그리고 화면을 그릴 때 (renderInner)
  msState.ncr = { k: '', d: 1 };
  const txt = (td) => {
    const x = document.createElement('div');
    x.innerHTML = td.innerHTML.replace(/<br>/g, '\n').replace(/<\/(span|div|a|b)>/g, '</$1> ');
    x.querySelectorAll('button').forEach((b) => b.remove());
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const filt = filters.map((f) => {
    state.nf = { status: '', q: '', sup: '', type: '', from: '', to: '', ...f };
    return { f, ids: filteredNcrs().map((n) => n.id) };
  });
  state.nf = { status: '', q: '', sup: '', type: '', from: '', to: '' };
  const div = document.createElement('div');
  div.innerHTML = ncrTable();
  const order = filteredNcrs();
  const rows = [...div.querySelectorAll('tbody tr')].map((tr, i) => {
    const tds = [...tr.querySelectorAll('td')];
    const p = tds[13].querySelector('button.p');
    const bgs = (td) => [...td.querySelectorAll('span.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.replace(/\s+/g, ' ').trim()]);
    return { id: order[i].id, cells: tds.slice(0, 13).map(txt), badges: tds.slice(0, 13).map(bgs), buttons: [...tr.querySelectorAll('button')].map((b) => b.textContent),
             late: tr.classList.contains('late'), mode: p ? { '발행 정보': 'issue', 회신: 'reply', 검증: 'verify' }[p.textContent] : '' };
  });
  const sum = div.firstChild.textContent.trim();
  const steps = db.ncrs.map((n) => {
    const r = ncrSteps(n), x = document.createElement('div');
    x.innerHTML = ncrTrack(n);
    return { id: n.id, cur: r.cur, closed: r.closed, bad: r.bad, S: r.S.map((s, i) => ({ l: s.l, state: s.state, late: !!s.late, skip: !!s.skip,
      text: x.firstChild.children[i].querySelector('b').textContent })), models: ncrModels(n),
      mini: (() => { const m = document.createElement('div'); m.innerHTML = ncrMini(n); return [...m.querySelectorAll('i')].map((i) => i.className === 'on'); })() };
  });
  const read = {
    defects: db.defects.map((d) => ({ id: d.id, grade: sevOf(d).grade, stage: defStage(d).label, lock: d.sevLock ? d.sevLock.auto : null })),
    ncrs: db.ncrs.map((n) => ({ id: n.id, far: n.far || null })),
    cases: db.cases.map((c) => ({ id: c.id, st: c._ncrSt || null, ball: c.Ball || '', next: c.NextAction || '', qty: c.DefectQty == null ? null : c.DefectQty })),
  };
  return { filt, rows, sum, steps, read };
}"""


def extra(recs: list[dict], seed: int) -> list[dict]:
    """목록 칸에만 쓰이는 값을 더함 (seed 고정)."""
    rnd = random.Random(seed)
    for r in recs:
        d = r["data"]
        if r["coll"] == "ncrs":
            if d.get("evals") and rnd.random() < 0.7:
                d["evalVerdict"], d["evalScore"] = rnd.choice(["승인", "보완요청", "반려"]), rnd.choice([55, 72.5, 90])
            if rnd.random() < 0.2:
                d["noticeDocs"] = ["f1"] * rnd.randint(1, 2)
            if rnd.random() < 0.2:
                d["replyDocs"] = ["f2"] * rnd.randint(1, 3)
            if rnd.random() < 0.3:
                d["notifyMethod"] = rnd.choice(["메일", "협력사 포털"])
            if rnd.random() < 0.15:
                d["repeatOf"] = "NCR-000"
            if rnd.random() < 0.15:
                d["siteAudit"] = rnd.choice(["요청", "불요"])
            if rnd.random() < 0.3:
                d.setdefault("logs", []).extend({"date": golden_data.TODAY, "text": "독촉", "nudge": True, **({"void": {"reason": "x"}} if rnd.random() < 0.3 else {})}
                                                for _ in range(rnd.randint(1, 2)))
            if rnd.random() < 0.3:
                d["title"] = rnd.choice(["치수 불량", "외관  스크래치", ""])
            if rnd.random() < 0.1:
                d.pop("reqType", None)
            if rnd.random() < 0.15:
                d["partNo"] = "QP-3"
            if d.get("replyDate") and rnd.random() < 0.1:
                d["notifyDate"] = ""            # 열쇠가 없으면 읽을 때 채워지므로 빈 값으로 둠
        elif r["coll"] == "defects" and rnd.random() < 0.3:
            d["model"] = rnd.choice(["A1", "B2", "B10"])
    return recs


def hand(recs: list[dict]) -> list[dict]:
    """무작위로는 잘 안 나오는 경우를 손으로 더함."""
    def ncr(i, **kw):
        recs.append({"coll": "ncrs", "id": i, "data": {"id": i, "no": "NCR-" + i.upper(), "supplierId": "s1", "partNo": "QP-1", "title": "손으로 넣은 건",
                                                      "reqType": "8D 보고서", "owner": "홍길동", "defectIds": [], **kw}})
    for i, m in (("hx1", "B10"), ("hx2", "B2"), ("hx3", "A1")):
        recs.append({"coll": "defects", "id": i, "data": {"id": i, "date": "2026-12-01", "source": "공정", "partNo": "QP-1", "supplierId": "s1",
                                                          "type": "치수", "qty": 1, "resp": "협력사", "model": m, "ncrId": "hm", "photos": []}})
    ncr("hm", issueDate="2026-12-02", notifyDate="2026-12-02", requestDate="2026-12-02", dueDate="2026-12-30", defectIds=["hx1", "hx2", "hx3"])
    # D3 봉쇄만 지연 (회신 기한은 남음) · 회신 기한이 2일 · 3일 남음 · 오늘
    ncr("hd3", issueDate="2026-12-10", notifyDate="2026-12-10", requestDate="2026-12-10", dueDate="2026-12-20", d3Due="2026-12-12")
    ncr("hw2", issueDate="2026-12-10", notifyDate="2026-12-10", requestDate="2026-12-10", dueDate="2026-12-17")
    ncr("hw3", issueDate="2026-12-10", notifyDate="2026-12-10", requestDate="2026-12-10", dueDate="2026-12-18")
    ncr("hw0", issueDate="2026-12-10", notifyDate="2026-12-10", requestDate="2026-12-10", dueDate="2026-12-15", d3Due="2026-12-15")
    # 재회신 두 번 (보완요청 → 다시 검토) · 승인 뒤 검증 기한이 가까움
    ncr("hr2", issueDate="2026-11-10", notifyDate="2026-11-10", requestDate="2026-11-10", dueDate="2026-11-17", replyDate="2026-11-16",
        validity="보완요청", resubs=[{"date": "2026-11-25"}, {"date": "2026-12-05"}], resubPending=True)
    ncr("hv", issueDate="2026-11-01", notifyDate="2026-11-01", requestDate="2026-11-01", dueDate="2026-11-08", replyDate="2026-11-07",
        validity="적정", approvedDate="2026-11-09", verifyDue="2026-12-17")
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    sets = [("기본", hand(extra(golden_data.make(seed=41, n_def=220, n_ncr=140), 1))),
            ("최근 기록", extra(golden_data.make(seed=42, n_def=200, n_ncr=120, recent=True, settings={"approveDays": "5", "escCount": 1}), 2))]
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
    dst = ROOT / "tests" / "golden" / "ncrlist_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": f"qis-desktop {rev}", "sets": out}, ensure_ascii=False),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — " + ", ".join(f"{s['name']}: NCR {len(s['out']['rows'])}" for s in out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
