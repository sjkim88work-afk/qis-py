"""이슈 등록 · 상세 창 골든 — v6.1 editIssue · saveIssue · issShow · issRoute · issReopen · delIssue · 기록 · issAfterDefect · ncrAfterClose
(qis-server · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_issueform_golden.py /경로/qis-server

장면(tests/issue_cases.py)마다 v6 화면의 칸 · 단추를 그대로 쓰고 누른다. 적는 것: 창의 처음 칸 값, 물음(제목 · 글 · 줄 · 입력 안내),
안내(toast · offerAction 과 단추 글), 상세 창에 보이는 것, 불량 창의 처음 칸 값, 서버로 보내는 묶음.
시험 데이터: fixtures/sample_v6.json + fixtures/issue_extra.json. 결과: tests/golden/issueform_v61.json
"""
from __future__ import annotations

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
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))
import issue_cases as ic  # noqa: E402
import make_costlog_golden as mk  # noqa: E402

PORT = 8797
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
    A.push({ title: o.title || '', msg: o.msg || '', items: (o.items || []).map(String), note: o.note || '', ph: o.input ? o.input.ph || '' : '',
             label: o.input ? o.input.label || '' : '', ok: o.ok || '' });
    const a = answers.length ? answers.shift() : true;
    return o.input ? (a === true ? 'x' : a ? a.trim() || null : null) : !!a;
  };
  czOpenCase = () => {};
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const txt = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const out = { forms: [], views: [], dforms: [] };
  let cur = null;
  const formSnap = () => {
    const f = $('#mf');
    const v = {};
    ['title', 'source', 'loc', 'owner', 'desc', 'partNo', 'qty', 'urg', 'containText'].forEach((k) => { v[k] = f[k].value; });
    v.shareTo = f.shareTo ? f.shareTo.value : null;
    v.special = f.special.checked; v.contain = f.contain.checked;
    v.date = $('#iatD').value; v.band = $('#iatB').value; v.time = $('#iatT').value;
    v.sources = [...f.source.options].map((o) => o.value); v.urgs = [...f.urg.options].map((o) => o.value);
    v.foot = [...$('#mfoot').querySelectorAll('button')].map((b) => b.textContent);
    return v;
  };
  const viewSnap = () => {
    const mb = $('#mbody'), c0 = mb.querySelector('.card');
    const fc = [...mb.querySelectorAll('.card')].find((x) => /^후속 건/.test(txt(x.querySelector('h3'))));
    return {
      head: [...c0.querySelector('.row').children].map(txt),
      kv: [...c0.children[1].children].map((d) => [...d.children].map(txt)),
      desc: txt(c0.querySelector('div[style*="var(--mut)"]')),
      route: state.issRoute,
      routes: [...mb.querySelectorAll('button.isr')].map((b) => [txt(b.querySelector('b')), txt(b.querySelector('.muted')), b.classList.contains('on')]),
      prev: [...mb.querySelectorAll('.isprev li')].map(txt), warn: txt(mb.querySelector('.isprev div[style*="warn"]')),
      cta: txt(mb.querySelector('.isprev button')),
      follow: [...mb.querySelectorAll('a.isf')].map((a) => [...a.children].map(txt)),
      note: txt([...fc.children].slice(1).filter((x) => x.tagName === 'DIV' && x.classList.contains('muted')).pop()),
      foot: [...$('#mfoot').querySelectorAll('button')].map((b) => b.textContent),
      logs: [...$('#logBox').querySelectorAll('ul.logs > li')].map((li) => ({ when: txt(li.querySelector('.lh b')), kind: txt(li.querySelector('.lh .bg')),
        src: txt(li.querySelector('.lh .bg.mut[style]')), text: txt(li.querySelector('.lt')), acts: !!li.querySelector('.la button, .la details') })),
      composer: !!$('#lgText'),
    };
  };
  for (const op of c.ops) {
    const k = op[0];
    if (k === 'new') { editIssue(); out.forms.push(formSnap()); }
    else if (k === 'edit') { cur = op[1]; editIssue(op[1]); out.forms.push(formSnap()); }
    else if (k === 'set') {
      const el = $('#mf')[op[1]] || $('#' + op[1]);
      el.value = op[2];
      if (op[1] === 'iatB') dtpBand('iat'); else fire(el);
    }
    else if (k === 'chk') { const el = $('#mf')[op[1]]; el.checked = op[2]; fire(el); }
    else if (k === 'save') {
      answers = [...op[2]];
      [...$('#mfoot').querySelectorAll('button')].find((b) => b.textContent === op[1]).click();
      await wait(300);
      const m = $('#modal');
      if (m.dataset.iss && m.classList.contains('on')) cur = m.dataset.iss;
    }
    else if (k === 'open') { if (op[1]) { cur = op[1]; issOpen(op[1]); } await wait(30); out.views.push(viewSnap()); }
    else if (k === 'route') {
      answers = [...op[2]];
      state.issRoute = op[1]; render(); await wait(30);
      $('#mbody').querySelector('.isprev button').click();
      await wait(300);
      if (op[1] === 'defect') {
        const f = $('#mf');
        const v = {};
        ['date', 'source', 'partNo', 'partName', 'supplierId', 'model', 'qty', 'desc', 'containment', 'owner', 'resp', 'type'].forEach((kk) => { v[kk] = f[kk] ? f[kk].value : null; });
        v.special = !!curSev.special;
        v.banner = txt($('#mbody').querySelector('.banner'));
        out.dforms.push(v);
      }
    }
    else if (k === 'reopen') { answers = [op[1]]; await issReopen(cur); await wait(300); }
    else if (k === 'del') { answers = [op[1]]; await delIssue(cur); await wait(300); }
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
    else if (k === 'dset') { const el = $('#mf')[op[1]]; el.value = op[2]; fire(el); }
    else if (k === 'dsave') { [...$('#mfoot').querySelectorAll('button')].find((b) => b.textContent === '저장').click(); await wait(400); }
    else if (k === 'ncrClose') {
      editNcr(op[1], null, 'verify');
      const f = $('#mf');
      f.verifyDate.value = today(); fire(f.verifyDate);
      f.verifyResult.value = '유효'; fire(f.verifyResult);
      await wait(50);
      [...$('#mfoot').querySelectorAll('button')].find((b) => b.textContent === '저장').click();
      await wait(400);
    }
  }
  await wait(300);
  clearTimeout(srvTimer);
  out.asked = A; out.toasts = T; out.offers = O; out.offerLabels = L;
  out.changes = JSON.parse(JSON.stringify(srvCollect().map((y) => ({ coll: y.coll, id: y.id, data: y.data }))));
  return out;
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    recs = []
    for name in ("sample_v6.json", "issue_extra.json"):
        recs += json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))["records"]
    load = [{"coll": r["coll"], "id": r["id"], "data": r["data"]} for r in recs]
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        env = {**os.environ, "QIS_DATA_DIR": str(data), "PYTHONPATH": str(desk)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        r = subprocess.run([sys.executable, "-c", mk.LOAD, str(data)], input=json.dumps(load, ensure_ascii=False), text=True,
                           capture_output=True, env=env, cwd=str(desk))
        if r.returncode:
            raise SystemExit(r.stderr)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out = []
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
                pg.clock.set_fixed_time(ic.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                ready = "typeof dataReady!=='undefined'&&dataReady"
                pg.goto(url)
                pg.wait_for_function(ready)
                assert pg.evaluate("today()") == ic.TODAY and pg.evaluate("nowMin()") == ic.NOW_MIN
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for case in ic.CASES:
                    pg.goto(url)
                    pg.wait_for_function(ready)
                    try:
                        out.append({"name": case["name"], **pg.evaluate(SCENE, case)})
                    except Exception as e:      # 장면이 v6 에서 돌지 않음 — 이름과 함께 알림
                        raise SystemExit(f"장면 실패: {case['name']}: {str(e)[:300]}")
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "issueform_v61.json"
    dst.write_text(json.dumps({"source": f"qis-server {rev}", "today": ic.TODAY, "now": ic.NOW, "nowMin": ic.NOW_MIN, "base": base, "cases": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개")
    for o in out:
        print(" ·", o["name"], "|", o["toasts"], o["offers"], o["offerLabels"], "| 물음", [a["title"] for a in o["asked"]], "| 바뀜",
              [(x["coll"], x["id"], x["data"] is None) for x in o["changes"]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
