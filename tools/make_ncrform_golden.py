"""NCR 발행 · 수정 창 골든 — v6.1 NCR 창(editNcr · ncrFromDefect)에 같은 조작을 한 결과 (qis-server · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_ncrform_golden.py /경로/qis-server

장면마다: 창을 연 직후의 칸 값(FormData 그대로) · 꺼진 칸 · 처음 화면, 물음(askConfirm), 저장 결과(안내 · 서버로 보내는 묶음 · 늦게 뜨는 안내),
진행 기록을 바로 저장할 때의 묶음. 그리고 문서 번호(genDocNo) 몇 가지.
시험 데이터 = sample_v6 + form_extra + costlog_extra + ncrlog_extra + ncrform_extra. 결과: tests/golden/ncrform_v61.json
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
import make_costlog_golden as mk  # noqa: E402
import ncrform_cases as nc  # noqa: E402

PORT = 8798
SCENE = r"""async (c) => {
  await new Promise((r) => setTimeout(r, 900));     // 열 때 한 번 하는 서버 맞춤(800ms 뒤)이 지나간 다음에 시작
  srvSync = async () => {};          // 장면끼리 섞이지 않게 서버에는 보내지 않음 (묶음은 srvCollect 로 봄)
  const T = [], A = [], O = [];
  const toast0 = toast;
  toast = (m, ...r) => { T.push(String(m)); return toast0(m, ...r); };
  offerAction = (m) => { O.push(String(m)); };
  let answers = [];
  askConfirm = async (o) => { A.push(o.title); return answers.length ? answers.shift() : true; };
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { opened: false, logChanges: null };
  const snap = () => {
    const f = $('#mf');
    return { raw: Object.fromEntries(new FormData(f)), disabled: [...f.elements].filter((e) => e.name && e.disabled).map((e) => e.name),
             mode: ncrModeCur, keys: Object.keys(gather()), links: [...curLinks] };
  };
  for (const op of c.ops) {
    const k = op[0];
    if (k === 'open') { editNcr(op[1], null, op[2] || undefined); out.open = snap(); }
    else if (k === 'preset') { editNcr(null, op[1]); out.open = snap(); }
    else if (k === 'fromDefect') {
      answers = [...op[3]];
      await ncrFromDefect(op[1], op[2]);
      await wait(60);
      out.asked = [...A];
      if (!$('#mf') || !$('#ncrTabs')) { out.open = null; break; }
      out.open = snap();
    }
    else if (k === 'set') { const el = $('#mf')[op[1]]; el.value = op[2]; fire(el); }
    else if (k === 'stock') { curStock = JSON.parse(JSON.stringify(op[1])); renderStock(); }
    else if (k === 'draft') {
      ncrTab('d'); lgOpen();
      const el = $('#lgText'); el.value = op[1]; fire(el);
      if (op[2]) { const d = $('#lgAtD'); d.value = op[2]; fire(d); }
    }
    else if (k === 'draftv') {        // 진행 기록 칸 여러 개 (text · party · result · date) — 내용 없이 상대방 · 결과만 쓰는 경우
      ncrTab('d'); lgOpen();
      const ID = { text: 'lgText', party: 'lgParty', result: 'lgResult', date: 'lgAtD' };
      for (const [kk, v] of Object.entries(op[1])) { const el = $('#' + ID[kk]); el.value = v; fire(el); }
    }
    else if (k.startsWith('ev')) {     // 대책서 평가 — 화면의 단추 · 칸을 그대로 누르고 씀
      const b = $('#evalBox'), btn = (t) => [...b.querySelectorAll('button')].find((x) => x.textContent.trim() === t);
      const row = (kk) => b.querySelectorAll('tbody tr')[evItems(curEvals[curEvIdx]).findIndex((it) => it.k === kk)];
      if (k === 'evAdd') (btn('대책서 평가 시작') || btn('+ 재제출 평가')).click();
      else if (k === 'evClick') row(op[1]).querySelectorAll('button.evb')[op[2]].click();
      else if (k === 'evIdx') b.querySelector('.row').querySelectorAll('button')[op[1]].click();
      else if (k === 'evCm') { const el = row(op[1]).querySelector('input'); el.value = op[2]; fire(el); }
      else if (k === 'evSet') {
        const el = op[1] === 'date' ? b.querySelector('.row input[type=date]') : op[1] === 'by' ? b.querySelector('.row input[list=dlOwners]')
          : b.querySelector('tfoot tr:last-child input');
        el.value = op[2]; fire(el);
      }
      else if (k === 'evDel') { answers = [op[1]]; A.length = 0; btn('이 회차 삭제').click(); await wait(60); out.evAsked = [...A]; }
      else if (k === 'evView') {
        let v;
        if (!b.querySelector('table')) v = { msg: b.querySelector('.muted').textContent, start: !!b.querySelector('button') };
        else {
          const r0 = b.querySelector('.row');
          v = { tabs: [...r0.querySelectorAll('button')].map((x) => x.textContent.trim()), cur: curEvIdx,
                date: r0.querySelector('input[type=date]').value, by: r0.querySelector('input[list=dlOwners]').value,
                rows: [...b.querySelectorAll('tbody tr')].map((tr) => ({ t: tr.children[0].textContent, w: tr.children[1].textContent,
                  c: tr.children[2].textContent, on: [...tr.querySelectorAll('button.evb')].findIndex((x) => /\bon\d/.test(x.className)),
                  score: tr.children[4].textContent, ph: tr.querySelector('input').placeholder, cm: tr.querySelector('input').value,
                  must: !!tr.querySelector('.bg.bad') })),
                total: b.querySelector('tfoot td.n').textContent, foot: b.querySelector('tfoot tr td:last-child').textContent.trim(),
                note: b.querySelector('tfoot tr:last-child input').value, rule: b.querySelector('tfoot .muted').textContent };
        }
        (out.evViews = out.evViews || []).push(v);
      }
    }
    else if (k === 'cancel') {
      T.length = 0;
      await closeModal();
      await wait(300);
      clearTimeout(srvTimer);
      out.cancelChanges = JSON.parse(JSON.stringify(srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }))));
      out.closed = !$('#mf');
    }
    else if (k === 'link') { curLinks.push(op[1]); refreshLinks(); }
    else if (k === 'unlink') { curLinks = curLinks.filter((x) => x !== op[1]); refreshLinks(); }
    else if (k === 'fillReq') fillReq();
    else if (k === 'log') {
      ncrTab('d'); lgOpen();
      const el = $('#lgText'); el.value = op[1]; fire(el);
      T.length = 0;
      addLog();
      clearTimeout(srvTimer);
      out.logChanges = JSON.parse(JSON.stringify(srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }))));   // 그때의 값 (뒤에 창을 저장하면 같은 객체가 바뀜)
      out.logToast = T.join(' | ');
    }
    else if (k === 'save') {
      T.length = 0; O.length = 0;
      out.ret = saveNcr(ncrCurId);
      out.toast = T[0] || '';
      await wait(1100);
      out.notes = [...T.slice(1), ...O];
      clearTimeout(srvTimer);
      out.changes = JSON.parse(JSON.stringify(srvCollect().map((x) => ({ coll: x.coll, id: x.id, data: x.data }))));
    }
  }
  return JSON.parse(JSON.stringify(out));
}"""
DOCNO = r"""(cases) => cases.map(([f, r, d]) => { const S = db.settings, f0 = S.ncrFormat, r0 = S.ncrReset;
  S.ncrFormat = f; S.ncrReset = r; const no = genNcrNo(d); S.ncrFormat = f0; S.ncrReset = r0; return no; })"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    recs = []
    for name in ("sample_v6.json", "form_extra.json", "costlog_extra.json", "ncrlog_extra.json", "ncrform_extra.json"):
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
                pg.clock.set_fixed_time(nc.NOW.replace(".000Z", ""))
                url = f"http://127.0.0.1:{PORT}/"
                ready = "typeof dataReady!=='undefined'&&dataReady"
                pg.goto(url)
                pg.wait_for_function(ready)
                assert pg.evaluate("today()") == nc.TODAY
                pg.evaluate("async () => { save(); await srvSync(); }")
                pg.wait_for_function("srvState.pend===0 && !srvBusy")
                time.sleep(0.5)
                con = sqlite3.connect(str(data / "qis.db"))
                base = [{"coll": c, "id": i, "data": json.loads(d)} for c, i, d in
                        con.execute("SELECT coll,id,data FROM records WHERE deleted=0 ORDER BY seq")]
                con.close()
                for case in nc.CASES:
                    pg.goto(url)
                    pg.wait_for_function(ready)
                    out.append({"name": case["name"], **pg.evaluate(SCENE, case)})
                pg.goto(url)
                pg.wait_for_function(ready)
                docno = pg.evaluate(DOCNO, [list(x) for x in nc.DOCNO])
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "ncrform_v61.json"
    dst.write_text(json.dumps({"source": f"qis-server {rev}", "today": nc.TODAY, "now": nc.NOW, "base": base, "cases": out, "docno": docno},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"썼습니다: {dst} — 장면 {len(out)}개 · 번호 {docno}")
    for o in out:
        print(" ·", o["name"], "|", o.get("ret"), "|", o.get("toast"), "|", o.get("notes"), "| 물음", o.get("asked"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
