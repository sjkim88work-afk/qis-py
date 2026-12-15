"""신속대응 골든 — v6.1 목록 (renderQrqc · 윗줄 · 회의록 · 오늘 챙길 일) 과 등록 · 상세 창 (editQrqc · saveQrqc · qqShow · 항목 적기 ·
기록 · 삭제 · 불량 등록 · 이슈 처리 방향 '신속대응') (qis-server · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_qrqc_golden.py /경로/qis-server

목록: tools/golden_data.py 의 무작위 기록에 신속대응을 무작위로 더해 (seed 고정) v6 화면 안에서 거르기마다 그린 줄 · 칸 글 · 배지 · 늦은 줄,
윗줄 네 칸, 건마다 진행현황 · 봉쇄 미완료 · 다음 계획일 · 기록 수 · 화면 상태, 회의록 글, '오늘 챙길 일' 을 적는다.
창: 장면(tests/qrqc_cases.py)마다 v6 화면의 칸 · 단추를 그대로 쓰고 누른다. 적는 것: 창의 처음 칸 값, 상세 창에 보이는 것, 항목 칸,
물음, 안내, 불량 창의 처음 칸 값, 서버로 보내는 묶음. 시험 데이터: fixtures/sample_v6.json + fixtures/qrqc_extra.json.
결과: tests/golden/qrqc_v61.json
"""
from __future__ import annotations

import json
import os
import random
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
import golden_data  # noqa: E402
import make_costlog_golden as mk  # noqa: E402
import qrqc_cases as qc  # noqa: E402

PORT = 8798
NOW = golden_data.TODAY + "T09:00:00.000Z"
FILTERS = [{"status": st} for st in ["open", "cont", "", "closed"]] + [
    {"status": "", "ov": "R"}, {"status": "", "ov": "Y"}, {"status": "", "ov": "G"}, {"status": "open", "ov": "G"}, {"status": "cont", "ov": "R"},
    {"status": "", "q": "qrqc-0"}, {"status": "", "q": "라인"}, {"status": "", "q": "선별"}, {"status": "", "q": "qp-3"}, {"status": "", "q": "<b>"},
    {"status": "closed", "q": "생산"}]
LIST_JS = r"""async ([recs, filters]) => {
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
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const bgs = (td) => [...td.querySelectorAll('span.bg')].map((s) => [s.className.replace(/^bg ?/, '').replace(/ ?qqs$/, ''), s.textContent.trim(), s.title || '']);
  const draw = (f) => {
    state.qqf = { status: '', ov: '', q: '', ...f };
    const div = document.createElement('div');
    div.innerHTML = renderQrqc();
    const trs = [...div.querySelectorAll('tbody tr')];
    const rows = trs.filter((tr) => tr.querySelector('a.lk')).map((tr) => {
      const tds = [...tr.querySelectorAll('td')];
      return { id: tr.querySelector('a.lk').getAttribute('onclick').match(/qqOpen\('([^']*)'\)/)[1], cells: tds.map(txt), badges: tds.map(bgs),
               tips: tds.map((td) => td.title || ''), lateD: tds.map((td) => !!td.querySelector('.qqd.late')), late: tr.classList.contains('late') };
    });
    const kpis = [...div.querySelectorAll('.kpi')].map((k) => ({ l: k.querySelector('.l').textContent, v: k.querySelector('.v').textContent,
      s: k.querySelector('.s').textContent, cls: k.className.replace(/^kpi go ?/, '') }));
    return { rows, kpis, empty: rows.length ? '' : div.querySelector('tbody td').textContent };
  };
  const filt = filters.map((f) => { const r = draw(f); return { f, ids: r.rows.map((x) => x.id), empty: r.empty }; });
  const all = draw({ status: '' });
  const per = db.qrqcs.map((r) => ({ id: r.id, ov: qqOverall(r), done: qqDone(r), cont: qqContWait(r), next: qqNext(r), logN: qqLogN(r),
    shown: QQ_CRIT.map((c) => qqShown(r, c)), title: qqTitle(r), files: qqFileIds(r).length }));
  const dl = document.createElement('ul');
  dl.innerHTML = qqDashItems();
  const dash = [...dl.querySelectorAll('li')].map((li) => { const b = li.querySelector('span.bg'), a = li.querySelector('a');
    const m = a.getAttribute('onclick').match(/qqOpen\('([^']*)','([^']*)'\)/);
    return { tag: b.textContent, id: m[1], k: m[2], link: a.textContent, text: li.textContent.slice(b.textContent.length + 1 + a.textContent.length) }; });
  let minutes = null;
  const cb = navigator.clipboard;
  Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { minutes = t; } }, configurable: true });
  await qqMinutes();
  Object.defineProperty(navigator, 'clipboard', { value: cb, configurable: true });
  const ord = qqList().map((r) => r.id);
  return { filt, rows: all.rows, kpis: all.kpis, per, dash, minutes, redN: qqRedN(), stored: JSON.parse(JSON.stringify(db.qrqcs)), ord };
}"""

SCENE = r"""async (c) => {
  await new Promise((r) => setTimeout(r, 900));
  srvSync = async () => {};
  const T = [], A = [], O = [], L = [];
  const toast0 = toast;
  toast = (m, ...r) => { T.push(String(m)); return toast0(m, ...r); };
  offerAction = (m, l) => { O.push(String(m)); L.push(String(l)); };
  offerUndo = (snap, m) => { O.push(String(m)); L.push('되돌리기'); };
  let answers = [];
  askConfirm = async (o) => {
    A.push({ title: o.title || '', msg: o.msg || '', items: (o.items || []).map(String), ok: o.ok || '' });
    const a = answers.length ? answers.shift() : true;
    return o.input ? (a ? String(a) : null) : !!a;
  };
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const txt = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const out = { forms: [], views: [], drafts: [], dforms: [] };
  const F = ['date', 'partNo', 'part', 'model', 'line', 'recur', 'dept', 'owner', 'issue', 'action', 'fc', 'ac', 'cc', 'issueId'];
  const formSnap = () => {
    const f = $('#mf'), v = {};
    F.forEach((k) => { v[k] = f[k].value; });
    v.recurs = [...f.recur.options].map((o) => o.value);
    v.issues = [...f.issueId.options].map((o) => [o.value, o.textContent]);
    v.lines = [...$('#qqLines').options].map((o) => o.value); v.depts = [...$('#qqDepts').options].map((o) => o.value);
    v.title = $('#mt').textContent;
    v.foot = [...$('#mfoot').querySelectorAll('button')].map((b) => b.textContent);
    return v;
  };
  const viewSnap = () => {
    const mb = $('#mbody'), c0 = mb.querySelector('.card');
    return {
      title: $('#mt').textContent,
      head: [...c0.querySelector('.row').children].map(txt),
      kv: [...c0.children[1].children].map((d) => [...d.children].map(txt)),
      issue: txt(c0.querySelector('div[style*="var(--mut)"]')), action: txt(c0.querySelector('div[style*="var(--line)"]')),
      cards: [...mb.querySelectorAll('button.qqc')].map((b) => [...b.children].map(txt)),
      editor: !!$('#qqEd'),
      foot: [...$('#mfoot').querySelectorAll('button')].map((b) => b.textContent),
      logs: [...$('#logBox').querySelectorAll('ul.logs > li')].map((li) => ({ when: txt(li.querySelector('.lh b')), kind: txt(li.querySelector('.lh .bg')),
        text: txt(li.querySelector('.lt')), acts: !!li.querySelector('.la button, .la details') })),
    };
  };
  const draftSnap = () => { const d = state.qqDraft; return d ? { k: d.k, s: d.s, done: d.done, checker: d.checker, note: d.note, dirty: d.dirty } : null; };
  for (const op of c.ops) {
    const k = op[0];
    if (k === 'new') { editQrqc(); out.forms.push(formSnap()); }
    else if (k === 'edit') { editQrqc(op[1]); out.forms.push(formSnap()); }
    else if (k === 'issRoute') { await issRoute(op[1], 'qrqc'); out.forms.push(formSnap()); }
    else if (k === 'set') { const el = $('#mf')[op[1]]; el.value = op[2]; fire(el); }
    else if (k === 'partFill') { const el = $('#mf').partNo; el.value = op[1]; qqPartFill(); }
    else if (k === 'save') { const bs = [...$('#mfoot').querySelectorAll('button')]; bs[bs.length - 1].click(); await wait(300); }
    else if (k === 'open') { if (op[1]) qqOpen(op[1]); await wait(30); out.views.push(viewSnap()); }
    else if (k === 'pick') { await qqPick(op[1]); out.drafts.push(draftSnap()); }
    else if (k === 'cset') { qqSet(op[1], op[2]); out.drafts.push(draftSnap()); }
    else if (k === 'csave') { qqCritSave(state.qqId); await wait(300); }
    else if (k === 'saveAll') { qqSaveAll(state.qqId); await wait(300); }
    else if (k === 'log') {
      if (!$('#lgText')) lgOpen();
      out.logDraft = { date: $('#lgAtD').value, band: $('#lgAtB').value, time: $('#lgAtT').value, kind: $('#lgKind').value,
                       kinds: [...$('#lgKind').options].map((o) => o.value) };
      for (const [kk, v] of Object.entries(op[1])) { const el = $('#lg' + kk[0].toUpperCase() + kk.slice(1)); el.value = v; fire(el); }
      addLog();
      await wait(300);
    }
    else if (k === 'logEdit') {
      const i = tl.own.findIndex((x) => x.id === op[1]);
      lgEdit(i);
      $('#leText').value = op[2];
      if ($('#leReason')) $('#leReason').value = op[3];
      saveLog(i);
      await wait(300);
    }
    else if (k === 'del') { answers = [op[1]]; await delQrqc(state.qqId); await wait(300); }
    else if (k === 'todef') {
      qqToDefect(state.qqId);
      await wait(50);
      const f = $('#mf'), v = {};
      ['date', 'source', 'partNo', 'partName', 'supplierId', 'model', 'qty', 'desc', 'containment', 'owner', 'resp', 'type'].forEach((kk) => { v[kk] = f[kk] ? f[kk].value : null; });
      out.dforms.push(v);
    }
    else if (k === 'dset') { const el = $('#mf')[op[1]]; el.value = op[2]; fire(el); }
    else if (k === 'dsave') { [...$('#mfoot').querySelectorAll('button')].find((b) => b.textContent === '저장').click(); await wait(400); }
  }
  await wait(300);
  clearTimeout(srvTimer);
  out.asked = A; out.toasts = T; out.offers = O; out.offerLabels = L;
  out.changes = JSON.parse(JSON.stringify(srvCollect().map((y) => ({ coll: y.coll, id: y.id, data: y.data }))));
  return out;
}"""

PARTS = ["도어래치", "", "브라켓", "<b>하네스</b>", "  공백  품명 "]
LINES = ["조립 2라인", "", "프레스 3", "도장 라인"]
KINDS = ["현장 조치", "선별 · 격리", "원인 조사", "회의 · 협의", "기타", "등록", "상태 변경"]


def qrqcs(recs: list[dict], seed: int, n: int) -> list[dict]:
    rnd = random.Random(seed)
    pick = rnd.choice
    T = golden_data.TODAY
    keys = ["cont", "rca", "act", "ep", "lpa", "ver", "pfmea", "sw", "ll"]
    for k in range(n):
        date = pick([golden_data._d(T, rnd, -25, 0), golden_data._d(T, rnd, -6, 0), "", T])
        crit = {}
        for c in keys:
            r = rnd.random()
            if r < 0.15:
                continue
            x = {"s": pick(["R", "Y", "G", "G", "NA", "", "g", None])}
            if rnd.random() < 0.5:
                x["done"] = pick([golden_data._d(T, rnd, -20, 0), ""])
            if rnd.random() < 0.3:
                x["checker"] = pick(["김철수", ""])
            if rnd.random() < 0.3:
                x["note"] = pick(["선별 완료\n이상 없음", "", "대책 적용"])
            if rnd.random() < 0.1:
                x["photos"] = ["p1", "p2"]
            crit[c] = x
        if rnd.random() < 0.15:
            crit = {c: {"s": pick(["G", "NA"])} for c in keys}
        if rnd.random() < 0.05:
            crit = None
        logs = []
        for j in range(rnd.randint(0, 4)):
            kd = pick(KINDS)
            lg = {"id": f"ql{k}_{j}", "date": pick([T, golden_data._d(T, rnd, -10, 0)]), "time": pick(["", "10:30"]), "kind": kd,
                  "text": pick(["선별 300EA", "회의\n결정 사항", "", None]), "result": pick(["", "불량 2개", None]), "party": pick(["", "생산팀"])}
            if kd in ("등록", "상태 변경"):
                lg["sys"] = True
            if rnd.random() < 0.15:
                lg["void"] = {"reason": "잘못 씀", "at": NOW}
            logs.append(lg)
        q = {"id": f"q{k}", "no": pick([f"QRQC-{k:03d}", f"QRQC-26-12-{k % 30:02d}"]), "date": date, "part": pick(PARTS),
             "partNo": pick(["QP-1", "QP-3", "", None]), "model": pick(["NE1", "", None]), "line": pick(LINES), "issue": pick(["공정 문제\n두 번째 줄", "", "버 발생"]),
             "owner": pick(["홍길동", "김철수", "", None]), "dept": pick(["생산", "품질", ""]), "action": pick(["봉쇄: 선별\n원인: 지그", "", None]),
             "recur": pick(["재발", "일시", "", None]), "fc": pick([golden_data._d(T, rnd, 0, 20), "", None]),
             "cc": pick(["", golden_data._d(T, rnd, 0, 20)]), "crit": crit, "logs": logs if rnd.random() > 0.05 else None}
        if rnd.random() < 0.18:
            q["ac"] = pick([T, golden_data._d(T, rnd, -30, -1), T[:7] + "-01"])
        recs.append({"coll": "qrqcs", "id": q["id"], "data": q})
    return recs


def start(desk: Path, data: Path, load: list | None) -> subprocess.Popen:
    env = {**os.environ, "QIS_DATA_DIR": str(data), "PYTHONPATH": str(desk)}
    subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
    subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
    if load:
        r = subprocess.run([sys.executable, "-c", mk.LOAD, str(data)], input=json.dumps(load, ensure_ascii=False), text=True,
                           capture_output=True, env=env, cwd=str(desk))
        if r.returncode:
            raise SystemExit(r.stderr)
    srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
            break
        except Exception:
            time.sleep(0.15)
    return srv


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    def only(rs):           # 목록에는 신속대응 · 설정만 있으면 됨
        return [r for r in rs if r["coll"] == "qrqcs" or (r["coll"] == "doc" and r["id"] == "settings")]
    sets = [("기본", only(qrqcs(golden_data.make(seed=61, n_def=20, n_ncr=5), 7, 90))), ("적음", only(qrqcs(golden_data.make(seed=62, n_def=20, n_ncr=5), 8, 12)))]
    recs = []
    for name in ("sample_v6.json", "qrqc_extra.json"):
        recs += json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))["records"]
    load = [{"coll": r["coll"], "id": r["id"], "data": r["data"]} for r in recs]
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
        url = f"http://127.0.0.1:{PORT}/"
        ready = "typeof dataReady!=='undefined'&&dataReady"
        # 목록 (빈 DB 에서 화면 안의 db 를 바꿔 그림)
        srv = start(desk, Path(tmp) / "a", None)
        try:
            pg = b.new_page(timezone_id="UTC")
            pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
            pg.goto(url)
            pg.wait_for_function(ready)
            assert pg.evaluate("today()") == golden_data.TODAY
            lists = [{"name": name, "records": rs, "out": pg.evaluate(LIST_JS, [rs, FILTERS])} for name, rs in sets]
            pg.close()
        finally:
            srv.terminate()
            srv.wait()
        # 창
        data = Path(tmp) / "b"
        srv = start(desk, data, load)
        out = []
        try:
            pg = b.new_page(timezone_id="UTC")
            pg.clock.set_fixed_time(qc.NOW.replace(".000Z", ""))
            pg.goto(url)
            pg.wait_for_function(ready)
            assert pg.evaluate("today()") == qc.TODAY and pg.evaluate("nowMin()") == qc.NOW_MIN
            pg.evaluate("async () => { save(); await srvSync(); }")
            pg.wait_for_function("srvState.pend===0 && !srvBusy")
            time.sleep(0.5)
            con = sqlite3.connect(str(data / "qis.db"))
            base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
            con.close()
            for case in qc.CASES:
                pg.goto(url)
                pg.wait_for_function(ready)
                try:
                    out.append({"name": case["name"], **pg.evaluate(SCENE, case)})
                except Exception as e:      # 장면이 v6 에서 돌지 않음 — 이름과 함께 알림
                    raise SystemExit(f"장면 실패: {case['name']}: {str(e)[:400]}")
        finally:
            srv.terminate()
            srv.wait()
        b.close()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "qrqc_v61.json"
    dst.write_text(json.dumps({"source": f"qis-server {rev}", "today": qc.TODAY, "now": qc.NOW, "nowMin": qc.NOW_MIN, "filters": FILTERS,
                               "lists": lists, "base": base, "cases": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — 목록 " + ", ".join(f"{s['name']} {len(s['out']['rows'])}건" for s in lists)
          + f", 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "|", o["toasts"], o["offers"], o["offerLabels"], "| 물음", [a["title"] for a in o["asked"]], "| 바뀜",
              [(x["coll"], x["id"], x["data"] is None) for x in o["changes"]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
