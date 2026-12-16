"""정기검사 골든 — v6.1 12a-insp.js (renderInsp · inspHistory · editInsp · inspPartFill · saveInsp · inspToDefect · inspAfterDefect ·
delInsp · inspModelCycles · inspSaveModelCycles · inspPartCycle · inspSavePartCycle) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_insp_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록 (부품 30 · BOM · 정기검사 기록 · 차종 주기).
- 검사: 기본 + 검사 항목 · 성적서 첨부 · 비고 (줄바꿈 · 꺾쇠) · 주기 없는 부품 · 같은 날 두 번 검사 · 재검사 (열린 / 닫힌 NCR) 를 고루.
- 빈: 부품 · 차종 주기 없음 (빈 목록 안내).
첨부 기록 (FILES) 은 v6 photoGetMany 를 바꿔 끼워 돌려주고, 시험은 같은 기록을 data/files 에 둔다.
결과: tests/golden/insp_v61.json
"""
from __future__ import annotations

import copy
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

PORT = 8804
NOW = golden_data.TODAY + "T09:00:00.000Z"

FILES = {
    "fA1": {"id": "fA1", "kind": "doc", "name": "외관 성적서.pdf", "mime": "application/pdf"},
    "fA2": {"id": "fA2", "kind": "doc", "name": "재질 성적서.xlsx", "mime": ""},
    "fA3": {"id": "fA3", "kind": "doc", "name": "중금속.hwp", "mime": ""},
    "fA4": {"id": "fA4", "name": "사진.jpg", "mime": "image/jpeg"},
    "fA5": {"id": "fA5", "caption": "캡션만 있는 사진"},
    "fA6": {"id": "fA6", "kind": "doc", "name": "<b>보고서</b>.docx", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    "fA7": {"id": "fA7", "kind": "doc", "name": "발표.pptx", "mime": ""},
    "fA8": {"id": "fA8", "kind": "doc", "name": "그림.png", "mime": "image/png"},
    "fA9": {"id": "fA9", "kind": "doc", "name": "기타.zip", "mime": ""},
    "fB1": {"id": "fB1", "kind": "doc", "name": "보고", "mime": "application/pdf"},
    "fB2": {"id": "fB2", "kind": "doc", "name": "스캔.PDF", "mime": ""},
    "fB3": {"id": "fB3", "kind": "doc", "name": "이름.pdf", "mime": "application/octet-stream"},
}

JS = r"""async ([recs, files, opts]) => {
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
    for (const k of Object.keys(inspPh)) delete inspPh[k];
  };
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const txt = (td) => {
    const x = document.createElement('div');
    x.innerHTML = td.innerHTML.replace(/<br>/g, '\n').replace(/<\/(span|div|a|b)>/g, '</$1> ');
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const bgs = (el) => [...el.querySelectorAll('span.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.trim(), s.title || '']);
  const btns = (el) => [...el.querySelectorAll('button')].map((b) => T(b));
  let toastMsg = [], seq = 0, asked = [], answers = [], offers = [], uids = [], dpre = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = (m) => { toastMsg.push(String(m)); };
  takeSnap = async () => null;
  offerUndo = (s, m) => { offers.push(['되돌리기', String(m)]); };
  offerAction = (m, l) => { offers.push([String(l), String(m)]); };
  attStore = () => { throw new Error('attStore'); };
  let dropped = [];
  attDrop = (ids) => { dropped.push(...ids); };
  srvPhotoGetMany = async (ids) => ids.map((i) => files[i]).filter(Boolean).map((x) => JSON.parse(JSON.stringify(x)));
  editDefect = (id, cp, pre) => { dpre.push(JSON.parse(JSON.stringify(pre || null))); };
  askConfirm = async (o) => {
    asked.push({ title: o.title || '', msg: o.msg || '', items: (o.items || []).map(String), ok: o.ok || '' });
    return answers.length ? answers.shift() : true;
  };
  const R0 = Math.random;
  Math.random = () => { seq += 1; const r = (seq * 0.0137) % 1; uids.push(Date.now().toString(36) + r.toString(36).slice(2, 9)); return r; };
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const K = ['inspections', 'parts', 'defects'];
  const snap = () => ({ ...Object.fromEntries(K.map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))])),
    settings: JSON.stringify(db.settings) });
  const diff = (a) => {
    const out = [];
    for (const k of K) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    if (JSON.stringify(db.settings) !== a.settings) {
      const s0 = JSON.parse(a.settings), o = {};
      for (const k of new Set([...Object.keys(s0), ...Object.keys(db.settings)])) if (JSON.stringify(s0[k]) !== JSON.stringify(db.settings[k])) o[k] = strip(db.settings[k] ?? null);
      out.push(['settings', '', o]);
    }
    return out;
  };
  const begin = () => { toastMsg = []; seq = 0; asked = []; offers = []; uids = []; dpre = []; dropped = []; inspPend = null; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const run = async (ans, fn) => {
    fresh();
    begin();
    answers = [...ans];
    const s0 = snap();
    const ret = await fn();
    return { ret: ret === undefined ? null : ret, toast: toastMsg, asked, offers, uids, dpre, dropped, changes: diff(s0), open: $('#modal').classList.contains('on') };
  };
  const out = { lists: [], hist: [], forms: [], fills: [], saves: [], toDef: [], dels: [], mc: [], pc: [] };
  // ---- 목록 ----
  fresh();
  const draw = (f) => {
    state.ipf = { status: '', q: '', model: '', ...f };
    const div = document.createElement('div');
    div.innerHTML = renderInsp();
    const rows = [...div.querySelectorAll('tbody tr')].map((tr) => {
      if (tr.classList.contains('grp')) return { grp: txt(tr.querySelector('td')), badges: bgs(tr) };
      const tds = [...tr.querySelectorAll('td')];
      if (tds.length === 1) return { empty: T(tds[0]) };
      const a = tr.querySelector('a.lk');
      return { part: JSON.parse(a.getAttribute('onclick').match(/inspHistory\((.*)\)$/)[1].replace(/&quot;/g, '"')), late: tr.classList.contains('late'),
        cells: tds.slice(0, -1).map(txt), badges: tds.slice(0, -1).map(bgs), tips: tds.slice(0, -1).map((td) => [...td.querySelectorAll('[title]')].map((e) => e.title)),
        btns: btns(tds[tds.length - 1]) };
    });
    const kpis = [...div.querySelectorAll('.kpi')].map((k) => ({ l: T(k.querySelector('.l')), v: T(k.querySelector('.v')), s: T(k.querySelector('.s')),
      cls: k.className.replace(/^kpi go ?/, '') }));
    const sels = [...div.querySelectorAll('select')].map((s) => ({ opts: [...s.options].map((o) => [o.value, o.textContent]), v: s.value }));
    return { f, rows, kpis, sels, hint: T(div.querySelector('.card .row .muted')), head: btns(div.querySelector('.row')) };
  };
  for (const f of opts.filters) out.lists.push(draw(f));
  // ---- 이력 ----
  const modalSnap = () => {
    const mb = $('#mbody');
    return { title: $('#mt').textContent, head: txt(mb.querySelector('.row')), headBadges: bgs(mb.querySelector('.row')),
      rows: [...mb.querySelectorAll('tbody tr')].map((tr) => { const tds = [...tr.querySelectorAll('td')];
        return tds.length === 1 ? { empty: T(tds[0]) } : { cells: tds.map(txt), badges: tds.map(bgs), btns: tds.map(btns) }; }),
      foot: [...$('#mfoot').querySelectorAll('button')].map((b) => T(b)) };
  };
  for (const pn of opts.hist) {
    const r = await run([], async () => { $('#modal').classList.remove('on'); inspHistory(pn); await wait(30); });
    out.hist.push({ part: pn, ...(r.open ? modalSnap() : { none: true }) });
  }
  // ---- 등록 · 수정 창 ----
  const formSnap = () => {
    const f = $('#mf');
    const v = {};
    ['partNo', 'date', 'inspector', 'note', 'it_look', 'it_mat', 'it_hm'].forEach((k) => { v[k] = f[k] ? f[k].value : null; });
    v.max = f.date.getAttribute('max');
    v.info = T($('#inspPartInfo'));
    v.title = $('#mt').textContent;
    v.files = Object.fromEntries(['look', 'mat', 'hm', ''].map((k) => [k, [...$('#inspF_' + k).querySelectorAll('.row')].map((d) => T(d.querySelector('span')))]));
    v.selOpts = [...f.it_look.options].map((o) => o.value);
    v.foot = [...$('#mfoot').querySelectorAll('button')].map((b) => T(b));
    return v;
  };
  for (const [id, pre] of opts.forms) {
    const r = await run([], async () => { $('#modal').classList.remove('on'); editInsp(id, pre); await wait(30); });
    out.forms.push({ id, pre, ...(r.open ? formSnap() : { none: true }) });
  }
  for (const pn of opts.fills) {
    fresh(); begin();
    editInsp(null);
    $('#mf').partNo.value = pn;
    inspPartFill();
    out.fills.push({ pn, info: T($('#inspPartInfo')) });
  }
  // ---- 저장 ----
  for (const s of opts.saves) {
    const r = await run(s.ans || [], async () => {
      editInsp(s.id, s.pre);
      await wait(20);
      const f = $('#mf');
      for (const [k, v] of Object.entries(s.form || {})) f[k].value = v;
      if (s.gone) db.inspections = db.inspections.filter((x) => x.id !== s.id);
      await saveInsp(s.id);
      let after = null;
      if (inspPend && s.afterDef) after = inspAfterDefect({ id: s.afterDef });
      return { after, pend: inspPend };
    });
    out.saves.push({ s, ...r });
  }
  // ---- 불량 등록 (불합격 → 불량 창) ----
  for (const id of opts.toDef) {
    const r = await run([], async () => { inspToDefect(id); return inspPend; });
    out.toDef.push({ id, ...r });
  }
  // ---- 삭제 ----
  for (const [id, ans] of opts.dels) {
    const r = await run([ans], async () => { await delInsp(id); });
    out.dels.push({ id, ans, ...r });
  }
  // ---- 차종 주기 ----
  for (const vals of opts.mc) {
    const r = await run([], async () => {
      inspModelCycles();
      const rows = [...$('#mbody').querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => { const i = td.querySelector('input');
        return i ? ['input', i.dataset.model, i.value, i.placeholder] : T(td); }));
      const help = T($('#mbody .help'));
      if (vals) document.querySelectorAll('#mf input[data-model]').forEach((el) => { if (el.dataset.model in vals) el.value = vals[el.dataset.model]; });
      if (vals) inspSaveModelCycles();
      return { rows, help, title: $('#mt').textContent };
    });
    out.mc.push({ vals, ...r });
  }
  // ---- 부품 예외 주기 ----
  for (const [pn, vals] of opts.pc) {
    const r = await run([], async () => {
      inspPartCycle(pn);
      const f = $('#mf');
      const init = { partNo: f.partNo.value, inspCycle: f.inspCycle.value, title: $('#mt').textContent };
      if (vals) { f.partNo.value = vals[0]; f.inspCycle.value = vals[1]; inspSavePartCycle(); }
      return init;
    });
    out.pc.push({ pn, vals, ...r });
  }
  Math.random = R0;
  return out;
}"""


def enrich(recs: list[dict], seed: int = 11) -> list[dict]:
    """'검사' 묶음: 검사 항목 · 첨부 · 비고 · 주기 없는 부품 · 같은 날 두 번 · 재검사."""
    rnd = random.Random(seed)
    pick = rnd.choice
    recs = copy.deepcopy(recs)
    st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")["data"]
    st["owners"] = ["홍길동", "김검사"]
    fids = list(FILES)
    for r in recs:
        if r["coll"] != "inspections":
            continue
        d = r["data"]
        if rnd.random() < 0.7:
            d["items"] = {k: {"s": pick(["합격", "합격", "불합격", "해당없음", "", "x"]), **({"certDocs": rnd.sample(fids, rnd.randint(0, 2))} if rnd.random() < 0.6 else {})}
                          for k in ("look", "mat", "hm") if rnd.random() < 0.9}
        if rnd.random() < 0.4:
            d["note"] = pick(["외경 12.02 (규격 12±0.05)", "두 줄\n비고", "<b>꺾쇠</b> & 따옴표 \"", "  앞뒤 공백  "])
        if rnd.random() < 0.3:
            d["reportDocs"] = rnd.sample(fids, rnd.randint(1, 2))
        if rnd.random() < 0.1:
            d["inspector"] = "김검사"
    by = {(r["coll"], r["id"]): r["data"] for r in recs}
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    add("parts", "p90", {"id": "p90", "partNo": "QP-90", "name": "<주기 없음>", "model": "", "supplierId": "s1"})
    add("parts", "p91", {"id": "p91", "partNo": "QP-91", "name": "공용 부품", "model": "C/O", "supplierId": "s2"})
    add("parts", "p92", {"id": "p92", "partNo": "QP-92", "name": "예외 주기", "model": "A1", "supplierId": "s3", "inspCycle": 2})
    # 같은 날 두 번 (createdAt 순), 재검사: 불합격 → 불량 → NCR (열림 · 닫힘)
    add("inspections", "x1", {"id": "x1", "partNo": "QP-92", "date": "2026-12-01", "result": "합격", "createdAt": "2026-12-01T01:00:00Z"})
    add("inspections", "x2", {"id": "x2", "partNo": "QP-92", "date": "2026-12-01", "result": "불합격", "createdAt": "2026-12-01T05:00:00Z",
                              "items": {"look": {"s": "불합격", "certDocs": ["fA1"]}, "mat": {"s": "합격"}, "hm": {"s": "해당없음"}}, "note": "외경 초과",
                              "defectId": "dx1", "inspector": "김검사"})
    dfs = [r["data"] for r in recs if r["coll"] == "defects"]
    ncrs = [r["data"] for r in recs if r["coll"] == "ncrs"]
    d1 = {**copy.deepcopy(dfs[0]), "id": "dx1", "partNo": "QP-92", "ncrId": "nx1"}
    d1.pop("caseId", None)
    add("defects", "dx1", d1)
    sup = ncrs[0]["supplierId"]
    add("ncrs", "nx1", {"id": "nx1", "no": "NCR-X1", "issueDate": "2026-12-01", "supplierId": sup, "reqType": "8D 보고서", "defectIds": ["dx1"],
                        "notifyDate": "2026-12-01", "requestDate": "2026-12-02", "dueDate": "2026-12-10", "replyDate": "2026-12-08",
                        "validity": "적정", "approvedDate": "2026-12-09", "verifyDue": "2026-12-20"})
    # 닫힌 NCR 에 이어진 불합격 (재검사 합격해도 유효성 검증 안내 없음)
    add("parts", "p93", {"id": "p93", "partNo": "QP-93", "name": "닫힌 NCR", "model": "B2", "supplierId": sup})
    d2 = {**copy.deepcopy(dfs[1]), "id": "dx2", "partNo": "QP-93", "ncrId": ""}
    d2.pop("caseId", None)
    add("defects", "dx2", d2)
    add("ncrs", "nx2", {"id": "nx2", "no": "NCR-X2", "issueDate": "2026-11-01", "supplierId": sup, "reqType": "8D 보고서", "defectIds": ["dx2"],
                        "notifyDate": "2026-11-01", "requestDate": "2026-11-02", "dueDate": "2026-11-10", "replyDate": "2026-11-08",
                        "validity": "적정", "approvedDate": "2026-11-09", "verifyDue": "2026-11-20", "verifyDate": "2026-11-25", "verifyResult": "유효"})
    add("inspections", "x4", {"id": "x4", "partNo": "QP-93", "date": "2026-11-01", "result": "불합격", "createdAt": "2026-11-01T01:00:00Z",
                              "items": {"look": {"s": "불합격"}}, "defectId": "dx2"})
    add("inspections", "x3", {"id": "x3", "partNo": "QP-91", "date": "2026-11-20", "result": "불합격", "createdAt": "2026-11-20T01:00:00Z",
                              "items": {"look": {"s": "합격"}, "mat": {"s": "불합격"}, "hm": {"s": "불합격", "certDocs": ["fA3", "zz-없음"]}},
                              "reportDocs": ["fA6", "fA9"]})
    add("inspections", "x5", {"id": "x5", "partNo": "QP-94", "date": "2026-06-01", "result": "합격", "createdAt": "2026-06-01T01:00:00Z"})  # 지연
    # 차종 미정 묶음 (부품 예외 주기만) · 한글 차종 (정렬) · 소문자 품번 (정렬)
    add("parts", "p94", {"id": "p94", "partNo": "QP-94", "name": "차종 없음", "model": "", "supplierId": "s1", "inspCycle": 3})
    add("parts", "p95", {"id": "p95", "partNo": "QP-95", "name": "한글 차종", "model": "가나10", "supplierId": "s1"})
    add("parts", "p97", {"id": "p97", "partNo": "QP-97", "name": "한글 차종 2", "model": "가나9", "supplierId": "s1"})
    add("parts", "p96", {"id": "p96", "partNo": "qp-96", "name": "소문자", "model": "A1", "supplierId": "s2"})
    add("parts", "p98", {"id": "p98", "partNo": "QP 98", "name": "띄어 쓴 품번", "model": "B2", "supplierId": "s2"})
    add("parts", "p99", {"id": "p99", "partNo": "qp-05", "name": "소문자 앞", "model": "A1", "supplierId": "s1"})
    add("inspections", "x6", {"id": "x6", "partNo": "QP-95", "date": "2026-10-01", "result": "불합격", "createdAt": "2026-10-01T01:00:00Z",
                              "inspector": "박검사", "items": {"mat": {"s": "불합격", "certDocs": ["fB1", "fB2", "fB3"]}}})
    # 차종 여섯을 쓰는 공용 부품 (차종 글 '외 N')
    bom = by[("doc", "bom")]
    for k, mdl in enumerate(["M1", "M2", "M3", "M4", "M5", "M6"]):
        bom["fg"][f"FG-M{k}"] = {"model": mdl}
        bom["rows"].append({"fgNo": f"FG-M{k}", "fgName": "제품", "model": mdl, "seq": 900 + k, "partNo": "QP-91", "level": 1, "qty": 1})
    # 띄어쓰기 · 기호 · 숫자가 섞인 차종 이름 (v6 kcmp — ICU 'ko' 순서: 공백 · 기호 → 숫자 → 한글 → 영문)
    names = ["-가", "(주)가", "1가", "가 나", "가_1", "가-1", "가1", "가9", "가10", "가나", "아이오닉 6", "아이오닉5", "a1", "Z-9", "Z-10", "가#1", "가.1"]
    for k, mdl in enumerate(names):
        add("parts", f"pn{k}", {"id": f"pn{k}", "partNo": f"QN-{k:02d}", "name": f"차종 {mdl}", "model": mdl, "supplierId": "s1"})
    add("parts", "pnc", {"id": "pnc", "partNo": "QN-CO", "name": "기호 차종 공용", "model": "C/O", "supplierId": "s2"})
    for k, mdl in enumerate(["아이오닉5", "가-1", "(주)가", "가 나", "아이오닉 6"]):
        bom["fg"][f"FG-N{k}"] = {"model": mdl}
        bom["rows"].append({"fgNo": f"FG-N{k}", "fgName": "제품", "model": mdl, "seq": 950 + k, "partNo": "QN-CO", "level": 1, "qty": 1})
    by[("doc", "settings")]["inspCycles"] = {**by[("doc", "settings")].get("inspCycles", {}), "X9": 24, "C3": 3, "가나10": 6, "가나9": 12, "b2": 5, "M3": 4,
                                         "가 나": 6, "(주)가": 3, "아이오닉 6": 12, "아이오닉5": 12, "-가": 1, "가_1": 2}
    return recs


def empty(recs: list[dict]) -> list[dict]:
    out = [copy.deepcopy(r) for r in recs if r["coll"] not in ("parts", "inspections")]
    for r in out:
        if r["coll"] == "doc" and r["id"] == "settings":
            r["data"]["inspCycles"] = {}
    return out


def plan(recs: list[dict], big: bool) -> dict:
    parts = [r["data"] for r in recs if r["coll"] == "parts"]
    ins = [r["data"] for r in recs if r["coll"] == "inspections"]
    pns = [p["partNo"] for p in parts]
    filters = [{"status": st} for st in ["", "due", "late", "ng", "ok", "none", "soon"]]
    filters += [{"model": m} for m in ["A1", "B2", "C3", "X9", "없는차종"]] + [{"status": "due", "model": "A1"}, {"status": "ng", "model": "B2"}]
    filters += [{"q": q} for q in ["qp-1", "부품", "홍길동", "협력사s2", "a1", "<b>", "김검사", "zzz", "가나", " ", "QP-9"]]
    filters += [{"model": "가나9"}, {"model": "b2"}, {"status": "none", "q": "qp"}]
    if not big:
        filters = filters[:3] + [{"q": "x"}]
    hist = pns + ["NOPE"] if big else pns[:3] + ["NOPE"]
    forms = [[None, None], [None, {"partNo": pns[0] if pns else "QP-1"}], [None, {"partNo": "NOPE"}], ["zz", None]]
    forms += [[r["id"], None] for r in ins[: (40 if big else 3)]]
    fills = ["", " ", "NOPE", "qp-1"] + pns[: (12 if big else 2)]
    tgt = [p["partNo"] for p in parts][: (14 if big else 2)]
    F = lambda pn, d="2026-12-10", **k: {"partNo": pn, "date": d, **k}  # noqa: E731
    saves = [
        {"id": None, "pre": None, "form": F("")},
        {"id": None, "pre": None, "form": F("NOPE")},
        {"id": None, "pre": None, "form": F(" " + (pns[0] if pns else "QP-1") + " ")},
        {"id": None, "pre": None, "form": F(pns[0] if pns else "QP-1", "")},
        {"id": None, "pre": None, "form": F(pns[0] if pns else "QP-1", "2026-12-16")},
        {"id": None, "pre": None, "form": F(pns[0] if pns else "QP-1", "2026-12-15", inspector="새 검사자", note="  메모\n둘째 줄  ")},
    ]
    for i, pn in enumerate(tgt):
        saves.append({"id": None, "pre": {"partNo": pn}, "form": {"date": "2026-12-0" + str(1 + i % 9), "inspector": ["홍길동", "", "김검사"][i % 3]}})
        res = ["불합격", "합격", "해당없음"]
        saves.append({"id": None, "pre": {"partNo": pn}, "ans": [i % 2 == 0], "afterDef": "DNEW1",
                      "form": {"it_look": res[i % 3], "it_mat": res[(i + 1) % 3], "it_hm": res[(i + 2) % 3], "note": ["", "외경 초과"][i % 2]}})
    if any(r["id"] == "x2" for r in ins):
        saves.append({"id": None, "pre": {"partNo": "QP-90"}, "form": {}})                     # 주기 없는 부품 → 12개월 예외
        saves.append({"id": None, "pre": {"partNo": "QP-92"}, "form": {}})                     # 불합격 뒤 재검사 합격 → NCR 유효성 검증
        saves.append({"id": None, "pre": {"partNo": "QP-91"}, "form": {}})                     # 불합격 (NCR 없음) 뒤 합격
        saves.append({"id": None, "pre": {"partNo": "QP-93"}, "form": {}})                     # 불합격 (닫힌 NCR) 뒤 합격
        saves.append({"id": None, "pre": {"partNo": "QP-92"}, "form": {"it_hm": "불합격"}, "ans": [True], "afterDef": "DNEW2"})
        saves.append({"id": None, "pre": {"partNo": "QP-95"}, "form": {"it_look": "x", "it_mat": "불합격", "inspector": "김검사"}, "ans": [True]})
        saves.append({"id": None, "pre": {"partNo": "QP-95"}, "form": {"it_look": "x"}})
        saves.append({"id": "x2", "pre": None, "form": {"it_look": "합격"}})                    # 불합격 → 합격으로 고침 (불량 연결 그대로)
        saves.append({"id": "x3", "pre": None, "form": {"note": "고침"}, "ans": [False]})
        saves.append({"id": "x3", "pre": None, "form": {"note": "고침"}, "gone": True})
    for r in ins[: (25 if big else 2)]:
        saves.append({"id": r["id"], "pre": None, "form": {"inspector": "김검사"}, "ans": [False]})
    fails = [r["id"] for r in ins if r.get("result") == "불합격"][: (30 if big else 2)] + [x for x in ("x3", "x6") if any(r["id"] == x for r in ins)] + ["zz"] + [r["id"] for r in ins if r.get("result") == "합격"][:2]
    dels = [[r["id"], True] for r in ins[: (30 if big else 2)]] + [[r["id"], False] for r in ins[:2]] + [["zz", True]]
    mc = [None, {}, {"A1": "3"}, {"A1": "", "B2": "0", "C3": "-1"}, {"X9": "2.5", "A1": "x", "B2": "121"}, {"A1": " 6 "}]
    pc = [["", None], [pns[0] if pns else "QP-1", None], ["QP-92", None], ["NOPE", None],
          ["", [pns[0] if pns else "QP-1", "4"]], ["", ["QP-92", ""]], ["", ["NOPE", "3"]], ["", [" " + (pns[1] if len(pns) > 1 else "QP-2") + " ", "5"]],
          ["", [pns[2] if len(pns) > 2 else "QP-3", "0"]], ["", [pns[3] if len(pns) > 3 else "QP-4", "abc"]], ["", [pns[4] if len(pns) > 4 else "QP-5", "2.5"]]]
    return {"filters": filters, "hist": hist, "forms": forms, "fills": fills, "saves": saves, "toDef": fails, "dels": dels, "mc": mc, "pc": pc}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    sets = [("기본", base, plan(base, True)), ("검사", ex, plan(ex, True)), ("빈", empty(base), plan(empty(base), False))]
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
                for name, recs, o in sets:
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [recs, FILES, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "insp_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "files": FILES, "sets": out},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in o.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
