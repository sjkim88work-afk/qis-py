"""기준정보 골든 (6단계-마1) — v6.1 20-master-data.js msSupTable · msPartTable · renderMaster (윗줄 · 거르기 목록) · editSup (칸 · 연락처 ·
주담당 · 해제 · 복귀 · 삭제 · 담당자 교체 · 변경 이력) · saveSup · delSup · editPart (칸 · 환율 안내 · 저장) · delPart,
18-supplier.js exportContactsCSV (xlsx 바이트) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_master_golden.py /경로/qis-desktop

기록 묶음
- 기본: tools/golden_data.py 의 무작위 기록 (협력사 5 · 부품 30 · BOM — 표기가 다른 품번).
- 기준: 기본 + make_sup_golden.enrich (연락처 · 옛 형식 · 이름 순서) + 약어 · 국가 · 국외 · 단가 (통화 · 환율 있음/없음 · 소수 넷째 자리 반올림) ·
  안전특성 · C/O · 없는 협력사 · 제품 (레벨 0) 품번 · 12개를 넘는 제품 · 꼭 12개 제품.
- 빈: 협력사 · 부품 · BOM 없음.
uid 는 Math.random 을 정해진 값으로 바꿔 만든 것 (만든 순서대로 uids 에 적음). 저장 · 그리기 · 되돌리기는 막고 바뀐 기록을 적음.
결과: tests/golden/master_v61.json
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
import make_sup_golden  # noqa: E402

PORT = 8808
NOW = golden_data.TODAY + "T09:00:00.000Z"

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
  const txt = (td) => {
    const x = document.createElement('div');
    x.innerHTML = td.innerHTML.replace(/<br>/g, '\n').replace(/<\/(span|div|a|b|button)>/g, '</$1> ');
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
  };
  const bgs = (el) => [...el.querySelectorAll('span.bg, a.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.trim(), s.title || '']);
  let toastMsg = [], seq = 0, asked = [], answers = [], offers = [], uids = [], dl = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = (m) => { toastMsg.push(String(m)); };
  takeSnap = async () => null;
  offerUndo = (s, m) => { offers.push(String(m)); };
  download = (n, b) => { dl.push([n, b]); };
  askConfirm = async (o) => {
    asked.push({ title: o.title || '', msg: o.msg || '', items: (o.items || []).map(String), ok: o.ok || '', note: o.note || '' });
    return answers.length ? answers.shift() : true;
  };
  const ST = window.setTimeout;
  window.setTimeout = (f, ms, ...a) => (ms === 900 ? f(...a) : ST(f, ms, ...a));     // 부품 저장의 환율 알림 (0.9초 뒤) 을 바로
  const R0 = Math.random;
  Math.random = () => { seq += 1; const r = (seq * 0.0137) % 1; uids.push(Date.now().toString(36) + r.toString(36).slice(2, 9)); return r; };
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const K = ['suppliers', 'parts', 'defects', 'ncrs', 'receipts', 'cases', 'actions'];
  const snap = () => Object.fromEntries(K.map((k) => [k, Object.fromEntries((db[k] || []).map((x) => [x.id, JSON.stringify(x)]))]));
  const diff = (a) => {
    const out = [];
    for (const k of K) {
      for (const x of db[k] || []) if (a[k][x.id] !== JSON.stringify(x)) out.push([k, x.id, strip(x)]);
      for (const i of Object.keys(a[k])) if (!(db[k] || []).some((x) => x.id === i)) out.push([k, i, null]);
    }
    return out;
  };
  const b64 = async (b) => { const u = new Uint8Array(await b.arrayBuffer()); let s = ''; for (const c of u) s += String.fromCharCode(c); return btoa(s); };
  const begin = (ans) => { toastMsg = []; seq = 0; asked = []; offers = []; uids = []; dl = []; answers = [...(ans || [])]; };
  const rowsOf = (tb) => [...tb.querySelectorAll(':scope > tr')].map((tr) => { const tds = [...tr.querySelectorAll(':scope > td')];
    return { cells: tds.map(txt), badges: tds.map(bgs), cs: tds.length === 1 ? tds[0].getAttribute('colspan') : null,
      links: [...tr.querySelectorAll('a[onclick]')].map((a) => [T(a), a.getAttribute('onclick')]),
      hrefs: [...tr.querySelectorAll('a[href]')].map((a) => a.getAttribute('href')), muted: [...tr.querySelectorAll('span.muted')].map((s) => [T(s), s.title || '']) }; });
  const table = (html) => { const div = document.createElement('div'); div.innerHTML = html;
    return { n: T(div.querySelector(':scope > .muted')), ths: [...div.querySelectorAll('thead th')].map((th) => [T(th), th.title || '']),
      rows: rowsOf(div.querySelector('tbody')) }; };
  const out = { sup: [], part: [], page: [], edit: [], del: [], pedit: [], pdel: [], exp: [] };
  // ---- 표 ----
  fresh();
  for (const [q, k, d] of opts.sup) {
    msState.sq = q; msState.sup = { k, d };
    out.sup.push({ q, k, d, ...table(msSupTable()) });
  }
  for (const [q, psup, pmodel, pbom, k, d] of opts.part) {
    msState.pq = q; msState.psup = psup; msState.pmodel = pmodel; msState.pbom = pbom; msState.part = { k, d };
    out.part.push({ q, psup, pmodel, pbom, k, d, ...table(msPartTable()) });
  }
  for (const [q, psup, pmodel, pbom] of opts.page) {
    msState.sq = ''; msState.pq = q; msState.psup = psup; msState.pmodel = pmodel; msState.pbom = pbom;
    msState.sup = { k: 'name', d: 1 }; msState.part = { k: 'partNo', d: 1 };
    const div = document.createElement('div');
    div.innerHTML = renderMaster();
    out.page.push({ q, psup, pmodel, pbom, after: msState.psup, h3: [...div.querySelectorAll('.card > h3')].map((h) => [T(h), [...h.querySelectorAll('button')].map(T)]),
      ph: [...div.querySelectorAll('input[placeholder]')].map((i) => i.placeholder).slice(0, 2),
      sels: [...div.querySelectorAll('select')].map((s) => [...s.options].map((o) => [o.value, o.textContent, o.selected])),
      clear: [...div.querySelectorAll('button')].some((b) => T(b) === '필터 해제') });
  }
  // ---- 협력사 창 ----
  const formView = () => {
    const mf = $('#mf');
    const logT = [...$('#mbody').querySelectorAll('table')].find((t) => [...t.querySelectorAll('th')].some((th) => T(th) === '적용일'));
    return { title: $('#mt').textContent,
      vals: [...mf.elements].filter((e) => e.name && e.name !== 'ctPrim').map((e) => [e.name, e.value]),
      region: [...mf.elements.region.options].map((o) => [o.textContent, o.selected]),
      ct: [...$('#ctBox').querySelectorAll('tbody tr')].map((tr) => { const tds = [...tr.querySelectorAll('td')]; const sel = tr.querySelector('select');
        const rb = tr.querySelector('input[type=radio]');
        return { n: tds.length, txt: tds.map(T), radio: rb ? rb.checked : null, role: sel ? [sel.value, [...sel.options].map((o) => o.textContent)] : null,
          inp: [...tr.querySelectorAll('input:not([type=radio])')].map((i) => i.value), op: tr.getAttribute('style') || '',
          btns: [...tr.querySelectorAll('button')].map(T), bg: bgs(tr) }; }),
      secs: [...$('#mbody').querySelectorAll('.sec')].map(T),
      log: logT ? [...logT.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map(T)) : null,
      logNone: T([...$('#mbody').querySelectorAll(':scope form > .muted, #mf > .muted')].pop()),
      cur: strip(curContacts), ev: strip(curEvents) };
  };
  for (const c of opts.edit) {
    fresh();
    const r0 = (raw.suppliers || []).find((s) => s.id === c.id);
    const legacy = c.id && r0 && !Array.isArray(r0.contacts) ? (supById(c.id).contacts[0] || {}).id || null : null;
    begin(c.ans);
    const s0 = snap();
    editSup(c.id || undefined);
    const v0 = formView();
    const steps = [];
    for (const a of c.acts) {
      const t0 = toastMsg.length;
      let rp = null;
      if (a[0] === 'add') addContact();
      else if (a[0] === 'set') { curContacts[a[1]][a[2]] = a[3]; renderContacts(); }     // 칸에 쓴 것처럼 (입력 칸 값이 따라옴)
      else if (a[0] === 'prim') setPrimary(a[1]);
      else if (a[0] === 'deact') await deactivate(a[1]);
      else if (a[0] === 'react') reactivate(a[1]);
      else if (a[0] === 'remove') await removeContact(a[1]);
      else if (a[0] === 'inactive') { showInactive = !showInactive; renderContacts(); }
      else if (a[0] === 'field') { $('#mf').elements[a[1]].value = a[2]; }
      else if (a[0] === 'country') { const e = $('#mf').elements.country; e.value = a[1]; e.dispatchEvent(new Event('input', { bubbles: true })); }
      else if (a[0] === 'region') { const e = $('#mf').elements.region; e.value = a[1]; e.dispatchEvent(new Event('change', { bubbles: true })); }
      else if (a[0] === 'replace') {
        openReplace();
        if ($('#rpOld')) {
          rp = { opts: [...$('#rpOld').options].map((o) => [o.value, o.textContent, o.selected]), date: $('#rpDate').value };
          const o = a[1];
          if (o.old != null) $('#rpOld').value = String(o.old);
          $('#rpDate').value = o.date ?? $('#rpDate').value;
          for (const [k, id] of [['name', 'rpName'], ['dept', 'rpDept'], ['phone', 'rpPhone'], ['mobile', 'rpMobile'], ['email', 'rpEmail']]) $('#' + id).value = o[k] || '';
          $('#rpKeep').checked = !!o.keep;
          applyReplace();
          rp.open = !!$('#rpOld');
        }
      }
      steps.push({ a, toast: toastMsg.slice(t0), rp, cur: strip(curContacts), ev: strip(curEvents) });
    }
    const v1 = formView();
    const t1 = toastMsg.length;
    if (c.save) saveSup(c.id || undefined);
    out.edit.push({ c, legacy, v0, v1, steps, toast: toastMsg.slice(t1), asked: strip(asked), uids: [...uids], changes: diff(s0),
      open: $('#modal').classList.contains('on') });
    closeModal(true);
  }
  // ---- 협력사 삭제 ----
  for (const [id, ans] of opts.del) {
    fresh(); begin([ans]);
    const s0 = snap();
    await delSup(id);
    out.del.push({ id, ans, asked: strip(asked), offers, toast: toastMsg, changes: diff(s0) });
  }
  // ---- 부품 창 ----
  for (const c of opts.pedit) {
    fresh(); begin([]);
    const s0 = snap();
    editPart(c.id || undefined);
    const mf = $('#mf');
    const view = () => ({ vals: [...mf.elements].filter((e) => e.name).map((e) => [e.name, e.value]),
      sels: [...mf.querySelectorAll('select')].map((s) => [s.name, [...s.options].map((o) => [o.value, o.textContent, o.selected])]),
      fx: $('#partFx').textContent });
    const v0 = { title: $('#mt').textContent, ...view() };
    for (const [k, v] of c.set || []) { mf.elements[k].value = v; }
    partFxHint();
    const v1 = view();
    let t0 = toastMsg.length;
    if (c.save) [...$('#mfoot').querySelectorAll('button')].find((b) => T(b) === '저장').click();
    out.pedit.push({ c, v0, v1, toast: toastMsg.slice(t0), uids: [...uids], changes: diff(s0), open: $('#modal').classList.contains('on') });
    closeModal(true);
  }
  for (const [id, ans] of opts.pdel) {
    fresh(); begin([ans]);
    const s0 = snap();
    await delPart(id);
    out.pdel.push({ id, ans, asked: strip(asked), offers, toast: toastMsg, changes: diff(s0) });
  }
  // ---- 연락망 엑셀 ----
  fresh(); begin([]);
  exportContactsCSV();
  for (const [n, b] of dl) out.exp.push([n, await b64(b)]);
  Math.random = R0;
  window.setTimeout = ST;
  return out;
}"""


def enrich(recs: list[dict]) -> list[dict]:
    recs = make_sup_golden.enrich(recs)
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")["data"]
    st["fx"] = {"USD": 1350.5, "JPY": "9.1", "CNY": 0}
    sups = {r["id"]: r["data"] for r in recs if r["coll"] == "suppliers"}
    sups["s1"].update({"short": "S1약", "country": "CN", "region": "국외", "address": "上海 <1>", "note": "메모\n둘째 줄"})
    sups["s6"].update({"short": "ABC 정밀", "country": "DE", "region": "국외"})
    sups["s8"].update({"country": "kr", "region": "국내"})
    sups["s9"].update({"region": "국외"})
    sups["s10"].update({"country": "ZZ", "region": "해외"})                       # 목록에 없는 국가 · 국내외 값
    sups["s4"].update({"contacts": [
        {"id": "c41", "role": "품질 팀장", "name": "최팀장", "dept": "품질", "phone": "", "mobile": "", "email": "boss@s4", "primary": False, "active": True},
        {"id": "c42", "role": "기획", "name": "정기획", "dept": "", "phone": "070-1", "mobile": "010-2", "email": "", "primary": True, "active": True,
         "since": "2025-01-01", "until": "", "note": "x"},
        {"id": "c43", "role": "영업 담당", "name": "한영업", "phone": "02-9", "active": False, "until": "2026-01-31"}],
        "contactLog": [{"id": "l1", "at": "2026-01-31", "ts": "2026-01-31T00:00:00.000Z", "text": "[담당 해제] 한영업 (영업 담당)\n둘째 줄", "reason": "<퇴사>"}]})
    sups["s5"].update({"country": "JP", "contacts": [                     # 국내외 없음 (국가로) · 주담당 없음 · active 칸 없음
        {"id": "c51", "role": "품질 담당", "name": "오담당", "phone": "02-5"},
        {"id": "c52", "role": "영업 담당", "name": "육담당", "active": True, "primary": False, "email": "y@s5"}]})
    extra = [("p31", {"partNo": "FG-1", "name": "제품 품번", "model": "A1", "supplierId": "s1"}),
             ("p32", {"partNo": "UP-1", "name": "달러", "price": 1234.56789, "currency": "USD", "supplierId": "s1", "safety": "안전-S"}),
             ("p33", {"partNo": "UP-2", "name": "유로", "price": "77", "currency": "EUR", "supplierId": "s2", "safety": "해당없음"}),
             ("p34", {"partNo": "UP-3", "price": 0, "safety": "기타특성", "supplierId": "s6"}),
             ("p35", {"partNo": "UP-4", "price": "", "model": "C/O", "supplierId": "s404"}),
             ("p36", {"partNo": "UP-5", "price": 1500000, "currency": "JPY", "model": "B2", "supplierId": "s9", "inspCycle": 6}),
             ("p37", {"partNo": "UP-6", "price": 0.00005, "currency": "USD", "supplierId": "s7"}),
             ("p38", {"partNo": "UP-7", "price": 2.00005, "currency": "USD", "supplierId": "s7"}),
             ("p39", {"partNo": "UP-8", "price": -5, "name": "음수", "supplierId": "s8"}),
             ("p40", {"partNo": "fg 3", "name": "제품 표기 다름"}),
             ("p41", {"partNo": "UP-9", "price": "12.5", "currency": "CNY", "supplierId": "s8"}),
             ("p42", {"partNo": "up-10", "name": "가 부품", "model": "a1"}),
             ("p43", {"partNo": "UP-11", "price": "abc", "currency": "KRW", "model": "X9"}),
             ("p44", {"partNo": "UP-12", "price": "", "currency": "USD"}), ("p45", {"partNo": "UP-13", "price": 0, "currency": "JPY"}),
             ("p46", {"partNo": "UP-14", "price": 10, "currency": "GBP", "supplierId": "s5"}),
             ("p47", {"partNo": "UP-15", "inspCycle": "x"}), ("p48", {"partNo": "UP-16", "inspCycle": 0}),
             ("p49", {"partNo": "FG-4", "name": "줄에만 있는 제품"}), ("p50", {"partNo": "fg-9", "name": "목록에만 있는 제품"})]
    for i, x in extra:
        add("parts", i, {"id": i, **x})
    bom = next(r for r in recs if r["coll"] == "doc" and r["id"] == "bom")["data"]
    n = len(bom["rows"])
    for k in range(14):                                                   # 제품 13개를 넘는 품번 (풍선 도움말은 12개까지 + …)
        bom["rows"].append({"fgNo": f"FG-{30 + k}", "model": "Z" + str(k % 3), "seq": n + k, "partNo": "UP-1" if k % 2 else "up 1", "level": 1, "qty": 1})
    bom["rows"].append({"fgNo": "UP-2", "model": "A1", "seq": n + 20, "partNo": "UP-2", "level": 1, "qty": 1})    # 자기 자신은 제품에서 뺌
    for k in range(12):                                                   # 꼭 12개 제품 (풍선 도움말에 … 없음 — 경계)
        bom["rows"].append({"fgNo": f"FG-{50 + k}", "model": "Y", "seq": n + 30 + k, "partNo": "UP-3", "level": 1, "qty": 1})
    bom["fg"]["FG-9"] = {"model": "Z9"}                                  # 줄 없이 제품 목록에만 있는 제품
    return recs


def empty(recs: list[dict]) -> list[dict]:
    out = [copy.deepcopy(r) for r in recs if r["coll"] not in ("suppliers", "parts")]
    for r in out:
        if r["coll"] == "doc" and r["id"] == "bom":
            r["data"] = {"updatedAt": "", "fg": {}, "rows": []}
    return out


SK = ["code", "name", "items", "nParts", "contact"]
PK = ["partNo", "name", "model", "supCode", "sup", "price", "bom"]


def plan(recs: list[dict], big: bool) -> dict:
    sids = [r["id"] for r in recs if r["coll"] == "suppliers"]
    pids = [r["id"] for r in recs if r["coll"] == "parts"]
    sup = [[q, "name", 1] for q in ("", "s1", "김품질", "Q@S1", "010", "undefined", "중국", "국외", "cn", "  abc  ", "ABC 정밀", "없는말", "(주)", "옛담당")]
    sup += [["", k, d] for k in SK for d in (1, -1)]
    part = [[q, "", "", "", "partNo", 1] for q in ("", "qp-1", "QP 1", "a1", "협력사s2", "S2", "부품 없음", "S1약", "c/o", "제품", "  ")]
    part += [["", s, "", "", "partNo", 1] for s in ("s1", "s404", "s7", "없음")]
    part += [["", "", m, "", "partNo", 1] for m in ("A1", "a1", "C/O", "X9", "Z1")]
    part += [["", "", "", b, "partNo", 1] for b in ("y", "n")]
    part += [["", "", "", "", k, d] for k in PK for d in (1, -1)]
    part += [["qp", "s1", "A1", "y", "price", -1]]
    page = [["", "", "", ""], ["qp", "s1", "A1", "y"], ["", "s404", "", ""], ["", "", "", "n"]]
    if not big:
        return {"sup": sup[:2] + [["", "code", -1]], "part": part[:2] + [["", "", "", "y", "price", 1]], "page": page[:2], "edit": EDIT_EMPTY,
                "del": [["없는것", True]], "pedit": PEDIT_EMPTY, "pdel": [["없는것", True]]}
    return {"sup": sup, "part": part, "page": page, "edit": EDIT if "s13" in sids else EDIT_BASE, "del": DEL if "s13" in sids else DEL_BASE,
            "pedit": PEDIT if "p43" in pids else PEDIT_BASE, "pdel": PDEL}


# 협력사 창 — acts: add · set(i, 칸, 값) · prim(i) · deact(i) · react(i) · remove(i) · inactive · field(이름, 값) · country(값) · region(값) · replace({...})
EDIT = [
    {"id": "s1", "acts": [], "save": True},
    {"id": "s1", "acts": [["set", 0, "phone", "02-999-0000"], ["set", 0, "dept", ""], ["field", "chgReason", "  번호 변경 통보  "]], "save": True},
    {"id": "s1", "acts": [["deact", 0]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["deact", 0]], "ans": [False], "save": True},
    {"id": "s1", "acts": [["inactive"], ["react", 1]], "save": True},
    {"id": "s1", "acts": [["inactive"], ["inactive"]], "save": False},
    {"id": "s1", "acts": [["remove", 2]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["remove", 0]], "ans": [False], "save": True},
    {"id": "s1", "acts": [["remove", 0]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["add"], ["set", 3, "name", "  새 담당 "], ["set", 3, "phone", "02-1"], ["set", 3, "mobile", "010-1"], ["prim", 3]], "save": True},
    {"id": "s1", "acts": [["add"], ["set", 3, "email", "x@y"]], "save": True},
    {"id": "s1", "acts": [["add"], ["add"]], "save": True},
    {"id": "s1", "acts": [["replace", {"name": "후임", "date": "2026-12-01", "phone": " 02-5 ", "email": "n@s1"}]], "save": True},
    {"id": "s1", "acts": [["replace", {"old": 2, "name": "박후임", "keep": True, "dept": "물류팀"}]], "save": True},
    {"id": "s1", "acts": [["replace", {"name": "  "}]], "save": True},
    {"id": "s1", "acts": [["replace", {"name": "후임", "date": ""}], ["replace", {"old": 3, "name": "후후임"}]], "save": True},
    {"id": "s1", "acts": [["prim", 2]], "save": True},
    {"id": "s1", "acts": [["set", 2, "role", "대표"], ["set", 2, "note", "<비고>"], ["set", 0, "name", "  김품질  "]], "save": True},
    {"id": "s1", "acts": [["add"], ["remove", 3]], "save": True},
    {"id": "s1", "acts": [["add"], ["deact", 3]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["field", "name", " abc 정밀 "]], "save": True},
    {"id": "s1", "acts": [["field", "name", "  "]], "save": True},
    {"id": "s1", "acts": [["field", "name", "S1 새이름"], ["field", "code", " C1 "], ["country", " jp "], ["field", "items", " 사출 "],
                          ["field", "note", " 메모 "]], "save": True},
    {"id": "s1", "acts": [["region", ""], ["country", "kr"]], "save": True},
    {"id": "s3", "acts": [["replace", {"name": "누구"}], ["add"], ["set", 1, "name", "새사람"]], "save": True},
    {"id": "s3", "acts": [["inactive"], ["react", 0]], "save": True},
    {"id": "s2", "acts": [["field", "name", "협력사s2 변경"]], "save": True},
    {"id": "s13", "acts": [], "save": True},
    {"id": "s4", "acts": [], "save": False},
    {"id": "s4", "acts": [["deact", 1], ["inactive"], ["react", 2]], "ans": [True], "save": True},
    {"id": "s4", "acts": [["replace", {"name": "새기획", "keep": False}]], "save": True},
    {"id": "s10", "acts": [], "save": True},
    {"id": "s6", "acts": [["country", "us"]], "save": True},
    {"id": "s1", "acts": [["add"], ["replace", {"name": "이름없는 줄은 목록에 없음"}]], "save": True},
    {"id": "s1", "acts": [["replace", {"name": "후임"}], ["remove", 3]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["replace", {"name": "후임", "keep": True}], ["remove", 0]], "ans": [True], "save": True},
    {"id": "s1", "acts": [["replace", {"old": 2, "name": "박후임", "keep": True}], ["prim", 2]], "save": True},
    {"id": "s5", "acts": [], "save": True},
    {"id": None, "acts": [], "save": True},
    {"id": None, "acts": [["field", "name", "협력사s1"]], "save": True},
    {"id": None, "acts": [["field", "name", "  신규 협력  "], ["field", "code", " N1 "], ["country", " cn "], ["field", "items", "도장"],
                          ["set", 0, "name", "담당"], ["set", 0, "email", "a@n1"], ["field", "chgReason", "신규"]], "save": True},
    {"id": None, "acts": [["field", "name", "국가만"], ["country", "kr"], ["region", ""]], "save": True},
    {"id": None, "acts": [["field", "name", "두명"], ["set", 0, "name", "갑"], ["add"], ["set", 1, "name", "을"], ["prim", 1]], "save": True},
    {"id": None, "acts": [["field", "name", "빈연락처"], ["remove", 0]], "save": True},
]
EDIT_BASE = [{"id": "s1", "acts": [], "save": True}, {"id": "s1", "acts": [["add"], ["set", 0, "name", "첫 담당"]], "save": True},
             {"id": None, "acts": [["field", "name", "신규"]], "save": True}]
EDIT_EMPTY = [{"id": None, "acts": [["field", "name", "첫 협력사"], ["country", "VN"]], "save": True}]
DEL = [["s1", True], ["s1", False], ["s11", True], ["s6", True], ["s12", True], ["s404", True]]
DEL_BASE = [["s1", True], ["s3", True]]
PDEL = [["p1", True], ["p1", False], ["p2", True], ["p404", True]]
PEDIT = [
    {"id": "p1", "save": True},
    {"id": None, "save": True},
    {"id": None, "set": [["partNo", "QP-1"]], "save": True},
    {"id": None, "set": [["partNo", " NEW-1 "], ["name", " 새 부품 "], ["model", " A1 "], ["supplierId", "s2"], ["price", "12.5"], ["currency", "USD"],
                         ["safety", "법규-R"], ["inspCycle", "6"]], "save": True},
    {"id": None, "set": [["partNo", "NEW-2"], ["price", "3"], ["currency", "EUR"]], "save": True},
    {"id": None, "set": [["partNo", "QP-2"], ["price", "3"], ["currency", "EUR"]], "save": True},
    {"id": None, "set": [["partNo", "NEW-3"], ["price", ""], ["currency", "EUR"], ["inspCycle", "0"]], "save": True},
    {"id": None, "set": [["partNo", "NEW-4"], ["price", "1e3"], ["inspCycle", "-3"]], "save": True},
    {"id": None, "set": [["partNo", "NEW-5"], ["price", "abc"], ["inspCycle", "2.5"]], "save": True},
    {"id": None, "set": [["partNo", "NEW-6"], ["price", "7"], ["currency", "CNY"]], "save": True},
    {"id": "p32", "save": True},
    {"id": "p32", "set": [["currency", "KRW"]], "save": True},
    {"id": "p33", "set": [["price", "80"]], "save": True},
    {"id": "p34", "save": True},
    {"id": "p35", "save": True},
    {"id": "p36", "set": [["inspCycle", ""]], "save": True},
    {"id": "p43", "save": True},
    {"id": "p39", "set": [["partNo", "UP-1"]], "save": True},
    {"id": "p40", "set": [["price", "0.5"], ["currency", "JPY"]], "save": False},
    {"id": "p46", "save": True},
    {"id": "p47", "save": True},
    {"id": "p48", "save": False},
    {"id": None, "set": [["partNo", "NEW-7"], ["price", " 5 "], ["inspCycle", " 3 "]], "save": True},
]
PEDIT_BASE = [{"id": "p1", "save": True}, {"id": None, "set": [["partNo", "NEW-1"], ["price", "100"]], "save": True}]
PEDIT_EMPTY = [{"id": None, "set": [["partNo", "첫 부품"]], "save": True}]


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    sets = [("기본", base, plan(base, True)), ("기준", ex, plan(ex, True)), ("빈", empty(base), plan(empty(base), False))]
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
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [recs, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "master_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
