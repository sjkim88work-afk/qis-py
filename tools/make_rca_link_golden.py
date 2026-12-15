"""RCA 건 창의 연결 · 판정 · 이력 골든 — v6.1 czLinkHTML (연결된 불량 · NCR), czVerdictBox (귀책 판정 반영), czHistHTML (이력 탭) 과
연결 · 해제 · 'NCR 발행' · 귀책 판정 (data-act linkDef · unlinkDef · linkNcr · unlinkNcr · issueNcr, czApplyVerdict) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rca_link_golden.py /경로/qis-desktop

기록 묶음은 RCA 건 창 골든 (tools/make_rca_case_golden.py) 과 같음. 결과: tests/golden/rca_link_v61.json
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
import golden_data
import make_rca_case_golden as M

PORT = 8801

JS = r"""async ([recs, opts]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  const fresh = () => {
    db = migrate(JSON.parse(JSON.stringify(raw)));
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev();
    czSyncAll();
  };
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  let toastMsg = '', seq = 0, asked = [], issued = null;
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  czSoft = () => {};
  toast = (m) => { toastMsg = String(m); };
  askConfirm = async (o) => { asked.push({ title: o.title, items: (o.items || []).map((x) => { const d = document.createElement('div'); d.innerHTML = x; return T(d); }),
    msg: o.msg ? (() => { const d = document.createElement('div'); d.innerHTML = o.msg; return T(d); })() : '', note: o.note || '', ok: o.ok || '' }); return true; };       // 판정 뒤 'NCR 발행' 물음까지 모두 '예'
  ncrFromDefect = (id, extra) => { issued = [id, extra || null]; };
  Math.random = () => { seq += 1; return (seq * 0.0137) % 1; };
  const html = (h) => { const d = document.createElement('div'); d.innerHTML = h; return d; };
  const linkView = (c) => {
    const d = html(czLinkHTML(c));
    const rows = d.querySelectorAll(':scope .lkbox > .row');
    const nr = rows[0];
    const a = nr.querySelector('a.bg');
    const o = { head: T(d.querySelector('.sec-t')) };
    if (a) {
      const bgs = [...nr.querySelectorAll(':scope > span.bg')];
      const mut = [...nr.querySelectorAll(':scope > span.muted')];
      o.ncr = { id: c.NcrId, no: T(a), st: T(bgs[0]), stCls: bgs[0].className, info: T(mut[0]),
        far: bgs[1] ? T(bgs[1]) : '', farCls: bgs[1] ? bgs[1].className : '', farVerdict: mut[1] ? T(mut[1]) : '', unlink: !!nr.querySelector('[data-act="unlinkNcr"]') };
    } else {
      const s = nr.querySelector('#czLinkN');
      o.candN = s ? [...s.options].slice(1).map((x) => [x.value, T(x)]) : [];
      o.issue = !!nr.querySelector('[data-act="issueNcr"]');
    }
    const tb = d.querySelector('table');
    o.defs = tb ? [...tb.querySelectorAll('tr')].map((tr) => ({ id: tr.querySelector('[data-act="unlinkDef"]').dataset.did,
      cells: [...tr.children].slice(0, 7).map(T), sevCls: tr.children[4].querySelector('.bg').className,
      stCls: [...tr.children[5].querySelectorAll('.bg')].map((x) => x.className) })) : [];
    o.sum = tb ? T(tb.nextElementSibling) : '';
    o.sumRed = tb ? !!tb.nextElementSibling.querySelector('span') : false;
    o.none = tb ? '' : T(d.querySelector('.lkbox > div.muted'));
    const sd = d.querySelector('#czLinkD');
    o.candD = sd ? [...sd.options].map((x) => [x.value, T(x)]) : null;
    return o;
  };
  const verdictView = (c) => {
    const h = czVerdictBox(c);
    if (!h) return null;
    const d = html(h);
    const det = d.querySelector('details');
    return { open: det.hasAttribute('open'), summary: T(det.querySelector('summary')), done: !!det.querySelector('summary .badge'),
      rows: [...d.querySelectorAll('.vrow')].map((r) => ({ id: r.querySelector('input').value, on: r.querySelector('input').checked,
        label: T(r.querySelector('span b')), sup: T(r.querySelector('span .muted')), badge: T(r.querySelector('.badge')), cls: r.querySelector('.badge').className })),
      sum: T(d.querySelector('.vsum')), noCause: d.querySelector('.vbtn button').disabled };
  };
  const histView = (c) => {
    const d = html(czHistHTML(c));
    return { bar: T(d.querySelector('.bar .muted')), rows: [...d.querySelectorAll('tbody tr')].map((tr) => {
      const td = tr.children;
      if (td.length === 1) return { empty: T(td[0]) };
      return { est: tr.classList.contains('muted'), date: T(td[0]), type: T(td[1]), cls: td[1].querySelector('.badge').className, text: T(td[2]), src: T(td[3]) };
    }) };
  };
  const views = [];
  fresh();
  const ids = db.cases.map((c) => c.id).slice(0, opts.maxCases);
  for (const id of ids) {
    const c = czById('cases', id);
    views.push({ id, link: linkView(c), verdict: verdictView(c), hist: histView(c) });
  }
  // ---- 하는 일 ----
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const snap = () => Object.fromEntries(['cases', 'defects', 'ncrs', 'actions'].map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))]));
  const diff = (a) => {
    const out = [];
    for (const k of ['cases', 'defects', 'ncrs', 'actions']) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    return out;
  };
  const run = async (id, fn) => {
    fresh();
    toastMsg = ''; seq = 0; asked = []; issued = null;
    czUi.caseId = id; czUi.tab = 'basic'; czUi.showGate = false;
    const s0 = snap();
    const st = window.setTimeout;
    window.setTimeout = (f) => { f(); return 0; };          // 판정 뒤 'NCR 발행' 물음 (350ms 뒤) 도 바로
    let ret;
    try { ret = await fn(czById('cases', id)); } finally { window.setTimeout = st; }
    await new Promise((r) => st(r, 0));                   // 판정 뒤 물음 · 'NCR 발행' 까지 끝나게
    czSyncAll();
    return { ret: ret === undefined ? null : ret, toast: toastMsg, asked, issued, changes: diff(s0) };
  };
  const act = (name, extra) => {
    const w = document.createElement('div'); w.className = 'cz';         // v6 클릭 처리는 .cz 안에서만
    const el = document.createElement('button');
    el.dataset.act = name;
    Object.assign(el.dataset, extra || {});
    w.appendChild(el);
    document.body.appendChild(w);
    el.click();
    w.remove();
  };
  const sel = (id, v) => {
    const s = document.createElement('select'); s.id = id;
    const o = document.createElement('option'); o.value = v; o.textContent = v; s.appendChild(o); s.value = v;
    document.body.appendChild(s);
    return s;
  };
  const ops = [];
  for (const id of ids.slice(0, opts.opCases)) {
    fresh();
    const c0 = czById('cases', id);
    const lv = linkView(c0);
    for (const [did] of (lv.candD || []).slice(1, 1 + opts.nLink)) {
      ops.push({ id, op: 'linkDef', did, ...(await run(id, () => { const s = sel('czLinkD', did); try { act('linkDef'); } finally { s.remove(); } })) });
    }
    for (const x of lv.defs.slice(0, 2)) ops.push({ id, op: 'unlinkDef', did: x.id, ...(await run(id, () => act('unlinkDef', { did: x.id }))) });
    for (const [nid] of (lv.candN || []).slice(0, opts.nLink)) {
      ops.push({ id, op: 'linkNcr', nid, ...(await run(id, () => { const s = sel('czLinkN', nid); try { act('linkNcr'); } finally { s.remove(); } })) });
    }
    if (lv.ncr) ops.push({ id, op: 'unlinkNcr', ...(await run(id, () => act('unlinkNcr'))) });
    ops.push({ id, op: 'issueNcr', ...(await run(id, () => act('issueNcr'))) });
    const vv = verdictView(c0);
    if (vv) {
      const picks = [['기본', vv.rows.filter((r) => r.on).map((r) => r.id)], ['전부', vv.rows.map((r) => r.id)], ['없음', []]];
      for (const v of ['사내', '협력사', '공동', '원인 불명']) {
        for (const [pn, pk] of (v === '협력사' ? picks : picks.slice(0, 1))) {
          for (const share of (v === '공동' ? ['30', '', '150'] : [''])) {
            ops.push({ id, op: 'verdict', v, pick: pk, share, ...(await run(id, async (c) => {
              const box = html(czVerdictBox(c)); box.id = 'czVBox';
              document.body.appendChild(box);
              try {
                box.querySelectorAll('.vlist input').forEach((x) => { x.checked = pk.includes(x.value); });
                const sh = box.querySelector('#czShare'); if (sh) sh.value = share;
                await czApplyVerdict(c.id, v);
              } finally { box.remove(); }
            })) });
          }
        }
      }
    }
  }
  return { views, ops };
}"""


def bundle(recs: list[dict]) -> list[dict]:
    """'묶음' — 앞 RCA 다섯 건의 연결 불량을 한 협력사 · NCR 없음 · 귀책 미정으로 (판정 뒤 여러 불량을 한 NCR 로 묶는 물음)."""
    recs = copy.deepcopy(recs)
    by = {(r["coll"], r["id"]): r["data"] for r in recs}
    cases = [r["data"] for r in recs if r["coll"] == "cases"][:5]
    for c in cases:
        ds = [by[("defects", i)] for i in c.get("DefectIds") or [] if ("defects", i) in by]
        for j, d in enumerate(ds):
            d["supplierId"] = c.get("SupplierId") or "s1"
            d["ncrId"] = ""
            d["resp"] = "미정"
            d["partNo"] = d.get("partNo") or ("" if j else "QP-1")
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in M.LIST["sets"]}
    sets = [("기본", by["기본"]["records"], {"maxCases": 99, "opCases": 30, "nLink": 2}),
            ("적음", by["적음"]["records"], {"maxCases": 99, "opCases": 3, "nLink": 2}), ("손", by["손"]["records"], {"maxCases": 99, "opCases": 2, "nLink": 2}),
            ("묶음", bundle(by["기본"]["records"]), {"maxCases": 5, "opCases": 5, "nLink": 1})]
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
                pg.clock.set_fixed_time(M.LIST["now"].replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == M.LIST["today"]
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                out = []
                for name, recs, o in sets:
                    out.append({"name": name, "out": pg.evaluate(JS, [recs, o])})
                    if name == "묶음":
                        out[-1]["records"] = recs          # 나머지 묶음의 기록은 rca_list_v61.json
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rca_link_v61.json"
    dst.write_text(json.dumps({"today": M.LIST["today"], "now": M.LIST["now"], "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 창", len(o["views"]), "| 일", len(o["ops"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
