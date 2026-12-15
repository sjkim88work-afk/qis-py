"""RCA 건 창 골든 — v6.1 czCaseHTML (머리 · 단계 · 게이트 · 탭 · 칸 · 조치 탭) 과 창에서 하는 일
(czSetField · czStageNext · 되돌림 · czReopen · 조치 고치기 · 추가 · 지우기 · 기본 항목 줄 · 봉쇄 표) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rca_case_golden.py /경로/qis-desktop

기록 묶음: RCA 목록 골든 (tests/golden/rca_list_v61.json) 의 기본 · 적음 · 손 묶음과, 기본 묶음에 단계 조건을 고루 채운 RCA 를 더한 '채움' 묶음.
결과: tests/golden/rca_case_v61.json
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
import golden_data

PORT = 8800
LIST = json.loads((ROOT / "tests" / "golden" / "rca_list_v61.json").read_text(encoding="utf-8"))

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
  const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3 || (n.tagName !== 'SMALL' && !n.classList.contains('gc'))).map((n) => n.textContent).join('').replace(/\s+/g, ' ').trim();
  // 그리지 않음 · 저장하지 않음 · 안내는 적어 둠 · 물음은 정해 둔 답 · 번호는 정해 둔 난수로
  let toastMsg = '', answer = true, seq = 0;
  window.fetch = () => new Promise(() => {});      // 서버로 보내지 않음 (늦게 온 답의 안내가 섞이지 않게)
  save = () => {};
  render = () => {};
  czSoft = () => {};
  toast = (m) => { toastMsg = String(m); };
  askConfirm = async () => answer;
  Math.random = () => { seq += 1; return (seq * 0.0137) % 1; };       // uid 를 정해 둠 (const 라 바꿀 수 없음)
  const OT = [], OM = new Map();          // 고르기 목록은 한 번만 적고 번호로 씀
  const oi = (arr) => { const k = JSON.stringify(arr); if (!OM.has(k)) { OM.set(k, OT.length); OT.push(arr); } return OM.get(k); };
  const opts0 = (s) => oi([...s.options].map((o) => [o.value, T(o)]));
  const fld = (f) => {
    const inp = f.querySelector('[data-scope="case"]:not(table *)'),
      lab = f.querySelector(':scope > label') || f.querySelector(':scope > .ctl'),
      calc = f.querySelector(':scope > .calc'),
      hint = f.querySelector(':scope > .hint');
    const o = { label: lab ? own(lab) : '', miss: f.classList.contains('miss'), w: f.classList.contains('w4') ? 4 : f.classList.contains('w2') ? 2 : 1,
      hint: T(hint), calc: calc ? T(calc) : null };
    if (calc && calc.querySelector('.badge')) o.calcBadge = calc.querySelector('.badge').className;
    if (calc && calc.querySelector('.hint')) o.calcHint = T(calc.parentNode.querySelector('.calc .hint'));
    if (calc && calc.querySelector('span[style]')) o.calcSpan = calc.querySelector('span[style]').getAttribute('style');
    const ct = f.querySelector('#czCt');
    if (ct) {
      o.key = 'Contain';
      o.ct = [...ct.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('input,select')].map((x) => x.value));
      o.linked = [...f.querySelectorAll(':scope > .ctl')].slice(1).map(T);
      o.linkedRows = [...f.querySelectorAll('table.ctro')].map((t) => [...t.querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(T)));
      o.hint = [...f.querySelectorAll(':scope > .hint')].map(T).join(' | ');
      return o;
    }
    const sd = f.querySelector('table.sdt');
    if (sd) {
      o.key = 'StdDocs';
      o.sd = [...sd.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('[data-f]')].map((x) => [x.dataset.f, x.value]));
      return o;
    }
    if (inp) {
      o.key = inp.dataset.f;
      o.type = inp.tagName === 'SELECT' ? 'select' : inp.tagName === 'TEXTAREA' ? 'textarea' : inp.type;
      o.value = inp.value;
      if (inp.tagName === 'SELECT') o.opts = opts0(inp);
      if (inp.getAttribute('list')) o.list = inp.getAttribute('list');
      if (inp.dataset.combo) o.combo = inp.dataset.combo;
      const h2 = f.querySelector(':scope > .hint b');
      if (h2) o.hintB = T(h2);
    }
    return o;
  };
  const draw = (c, tab, gate) => {
    czUi.caseId = c.id; czUi.tab = tab; czUi.showGate = gate;
    const d = document.createElement('div');
    d.innerHTML = czCaseHTML(c);
    return d;
  };
  const head = (d) => {
    const r1 = d.querySelector('.chead .r1');
    const flow = d.querySelector('.chead .flow');
    const g = d.querySelector('.chead .gate');
    return {
      chips: [...r1.querySelectorAll(':scope > span')].map((e) => ({ t: T(e), cls: e.className, title: e.title || '' })),
      h2: T(r1.querySelector('h2')), status: r1.querySelector('select').value, statusOpts: opts0(r1.querySelector('select')),
      btns: [...r1.querySelectorAll(':scope > button')].map((b) => ({ t: T(b), act: b.dataset.act || 'prog' })),
      lnk: [...d.querySelectorAll('.chead .lnk > *')].map((e) => ({ t: T(e), cls: e.className })),
      stages: [...d.querySelectorAll('.stages .stg')].map((e) => ({ t: own(e), cls: e.className, sub: T(e.querySelector('small')), gc: T(e.querySelector('.gc')), title: e.title || '', gate: e.dataset.act === 'showGate' })),
      ball: flow.querySelector('[data-f="Ball"]').value, ballMiss: flow.querySelector('[data-f="Ball"]').classList.contains('miss'),
      next: flow.querySelector('[data-f="NextAction"]').value, recheck: flow.querySelector('[data-f="RecheckDate"]').value,
      gate: g ? { b: T(g.querySelector('b')), items: [...g.querySelectorAll('li a')].map((a) => ({ tab: a.dataset.tab, f: a.dataset.f, t: T(a) })) } : null,
      tabs: [...d.querySelectorAll('.tabs .tab')].map((e) => ({ id: e.dataset.tab, t: T(e), on: e.classList.contains('on'), dot: !!e.querySelector('.dot') })),
    };
  };
  const body = (d, tab) => {
    const card = [...d.children].filter((e) => e.classList.contains('card')).pop();
    const o = { notes: [...card.querySelectorAll(':scope > .note')].map(T), vf: T(card.querySelector('#czVfState')),
      vfCls: card.querySelector('#czVfState .bg') ? card.querySelector('#czVfState .bg').className : '' };
    if (tab === 'actions') {
      o.intro = T(card.querySelector('.bar .muted'));
      o.rows = [...card.querySelectorAll('table.t tbody tr')].map((tr) => {
        if (tr.classList.contains('ghost')) {
          const g = tr.querySelector('[data-scope="ghost"]');
          return { ghost: g.dataset.cat, ph: g.placeholder, due: tr.querySelector('[data-scope="ghostdue"]').value, badge: tr.querySelector('.badge').className,
            me: T(tr.children[2]), note: T(tr.children[6]) };
        }
        const td = tr.querySelectorAll('td');
        if (td.length === 1) return { empty: T(td[0]) };
        const val = (k) => { const e = tr.querySelector(`[data-f="${k}"]`); return e ? e.value : null; };
        return { id: tr.querySelector('[data-act="delAct"]').dataset.id, late: (tr.querySelector('[data-f="DueDate"]').getAttribute('style') || '').includes('var(--red)'),
          ...Object.fromEntries(['Title', 'Category', 'Assignee', 'ExternalOwner', 'DueDate', 'DoneDate', 'ActionStatus'].map((k) => [k, val(k)])),
          catOpts: opts0(tr.querySelector('[data-f="Category"]')), stOpts: opts0(tr.querySelector('[data-f="ActionStatus"]')) };
      });
      return o;
    }
    if (tab === 'cause') o.escBtn = !!card.querySelector('[data-act="escActs"]');
    o.fields = [...card.querySelectorAll('.grid > .fld')].filter((f) => !f.closest('.ws')).map(fld);      // 워크시트 (분석 도구, 가3) 칸은 빼고
    return o;
  };
  const views = [];
  fresh();
  const ids = db.cases.map((c) => c.id).slice(0, opts.maxCases);
  for (const id of ids) {
    const c = czById('cases', id);
    const tabs = CZ_TABS.filter((t) => !t.showTab || t.showTab(c)).map((t) => t.id).filter((t) => t !== 'hist');
    const v = { id, head: head(draw(c, 'basic', false)), headGate: head(draw(c, 'basic', true)), tabs: {} };
    for (const t of tabs) v.tabs[t] = body(draw(c, t, true), t);
    views.push(v);
  }
  // ---- 창에서 하는 일 ----
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const dif = (a, b) => {         // 바뀐 칸만: set (새 값) · del (없어진 칸)
    const o = { set: {}, del: [] };
    for (const k of Object.keys(b)) if (JSON.stringify(a[k]) !== JSON.stringify(b[k])) o.set[k] = b[k];
    for (const k of Object.keys(a)) if (!(k in b)) o.del.push(k);
    return o;
  };
  const run = async (id, fn) => {
    fresh();
    toastMsg = ''; answer = true; seq = 0;
    const c = czById('cases', id);
    const c0 = strip(c), a0 = strip(db.actions.filter((a) => a.CaseId === id));
    czUi.caseId = id; czUi.tab = 'basic'; czUi.showGate = false;
    const ret = await fn(c);
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    czSyncAll();
    const cc = czById('cases', id), aa = strip(db.actions.filter((a) => a.CaseId === id));
    return { ret: ret === undefined ? null : ret, toast: toastMsg, tab: czUi.tab, gate: czUi.showGate, case: cc ? dif(c0, strip(cc)) : null,
      acts: { del: a0.filter((a) => !aa.some((b) => b.id === a.id)).map((a) => a.id),
        put: aa.filter((b) => { const a = a0.find((x) => x.id === b.id); return !a || JSON.stringify(a) !== JSON.stringify(b); }) } };
  };
  const ops = [];
  const parts = db.parts.slice(0, 2).map((p) => p.partNo);
  const sets = [['PartId', parts[0] || 'X'], ['PartId', 'NOPE-404'], ['PartId', ''], ['SevS', '5'], ['ImpI', '5'], ['SevS', ''], ['ImpI', '1'],
    ['Tier', 'TIER 0'], ['Status', '보류'], ['Status', '종결'], ['Status', '진행중'], ['Status', '취소'], ['Title', '새 제목'], ['Disposition', '특채'],
    ['RecheckDate', '2026-12-20'], ['Ball', '협력사'], ['NextAction', '회신 확인'], ['FMEAUpdate', '해당없음'], ['Response', 'FAR'], ['RcaScope', '유출']];
  for (const id of ids.slice(opts.from || 0, (opts.from || 0) + opts.opCases)) {
    ops.push({ id, op: 'next', ...(await run(id, (c) => czStageNext())) });
    ops.push({ id, op: 'prev', ...(await run(id, async (c) => {
      const ps = czPrev(c);
      if (!ps) return 'none';
      answer = '원인 재분석';
      const from = c.Stage;
      c.Stage = ps; czUi.showGate = false;
      czLog(c, '되돌림', `${from} → ${ps} — 원인 재분석`, { from, to: ps, reason: '원인 재분석' });
      touch(c);
      return ps;
    })) });
    ops.push({ id, op: 'reopen', ...(await run(id, async (c) => { answer = '재발'; if (c.Status !== '종결' && c.Status !== '취소') return 'open'; await czReopen(c); return 'done'; })) });
    for (const [k, v] of sets) {
      ops.push({ id, op: 'set', k, v, ...(await run(id, async (c) => {
        answer = '고객 추가 요청';
        const r = czSetField(c, k, v);
        if (r !== false) touch(c);
        return r === false ? false : true;
      })) });
    }
    ops.push({ id, op: 'esc', ...(await run(id, (c) => {
      const p = czPart(c), pn = p ? p.partNo : '';
      czCreateAction({ CaseId: c.id, Category: '유출대책', Title: `수입검사기준서 개정 — ${pn} 검사 항목 · 샘플링 · 측정 방법 재검토`, DueDate: addDays(today(), 14) });
      czCreateAction({ CaseId: c.id, Category: '문서개정', Title: `한도견본 · 검사원 교육 · 유사 부품 수평전개 — ${pn}`, DueDate: addDays(today(), 21) });
      touch(c); czUi.tab = 'actions'; toast('유출 대책 2건을 조치에 추가했습니다.');
    })) });
    ops.push({ id, op: 'addAct', ...(await run(id, (c) => { czCreateAction({ CaseId: c.id }); })) });
    for (const cat of ['발생대책', '유출대책', '효과검증']) {
      ops.push({ id, op: 'ghost', cat, ...(await run(id, (c) => {
        const t = cat + ' 내용';
        if (czActs(c).some((a) => a.Category === cat && a.Title === t)) return 'dup';
        const g = czGhostRows(c);
        const div = document.createElement('tbody'); div.innerHTML = g;
        const due = div.querySelector(`[data-scope="ghostdue"][data-cat="${cat}"]`);
        const na = czCreateAction({ CaseId: c.id, Category: cat, Title: t, DueDate: (due && due.value) || addDays(today(), 7) });
        czLog(c, '조치', `조치 등록 — ${na.Category}: ${t}`, { actId: na.id });
        touch(c);
        toast(`${cat} 조치를 등록했습니다.`);
        return due ? due.value : null;
      })) });
    }
    const acts0 = (fresh(), czActs(czById('cases', id)).map((a) => a.id));
    for (const aid of acts0.slice(0, 3)) {
      for (const [f, v] of [['ActionStatus', '완료'], ['ActionStatus', '진행'], ['ActionStatus', '취소'], ['DoneDate', '2026-12-10'], ['DoneDate', ''], ['Title', '고친 조치'],
        ['Title', ''], ['Category', '교육'], ['DueDate', '2026-12-01']]) {
        ops.push({ id, op: 'act', aid, f, v, ...(await run(id, (c) => {
          const a = czById('actions', aid);
          const old = a[f], wasDone = a.ActionStatus === '완료';
          a[f] = v;
          if (f === 'ActionStatus') { if (v === '완료' && !has(a.DoneDate)) a.DoneDate = today(); if (v !== '완료' && wasDone) a.DoneDate = ''; }
          if (f === 'DoneDate') { if (has(v) && a.ActionStatus !== '취소') a.ActionStatus = '완료'; else if (!has(v) && wasDone) a.ActionStatus = '진행'; }
          const isDone = a.ActionStatus === '완료';
          const n0 = (c.Log || []).length;
          if (!wasDone && isDone) czLog(c, '조치 완료', `${a.Category} — ${a.Title || ''}`, { actId: a.id });
          else if (wasDone && !isDone) czLog(c, '조치', `완료 해제 — ${a.Category}: ${a.Title || ''} (${a.ActionStatus})`, { actId: a.id });
          else if (f === 'Title' && !has(old) && has(v)) czLog(c, '조치', `조치 등록 — ${a.Category}: ${v}`, { actId: a.id });
          if ((c.Log || []).length > n0) touch(c);
          touch(a);
        })) });
      }
      ops.push({ id, op: 'delAct', aid, ...(await run(id, (c) => {
        const a = czById('actions', aid);
        if (a.Title) { czLog(c, '조치', `조치 삭제 — ${a.Category}: ${a.Title}`, { actId: a.id }); touch(c); }
        removeRec('actions', aid);
      })) });
    }
    for (const [name, fn] of [['add', () => czCtAdd()], ['set0', () => czCtSet(0, 'target', '12')], ['set0act', () => czCtSet(0, 'act', '폐기')], ['del0', () => czCtDel(0)]]) {
      ops.push({ id, op: 'ct', name, ...(await run(id, (c) => { fn(); })) });
    }
  }
  return { views, ops, opts: OT };
}"""


def _fill(c: dict, rnd: random.Random, acts: list, parts: list, ncr_ok: list, full: bool = False) -> None:
    """단계 조건을 고루 채움 (어떤 칸은 일부러 비움). full: 모든 조건을 채움 (단계가 실제로 넘어가고 종결되게)."""
    p = (lambda x=0.88: True) if full else (lambda x=0.88: rnd.random() < x)
    pick = (lambda L: L[0]) if full else rnd.choice
    T = golden_data.TODAY
    vals = {
        "Title": "브래킷 용접 불량", "PartId": pick(parts)["id"] if parts else "", "DefectType": "치수", "DefectQty": "40", "Description": "용접 위치 2mm 벗어남",
        "SevS": pick(["5", "4", "3", "2", "1"]), "ImpI": pick(["5", "3", "1"]), "Ball": "나", "NextAction": "현장 확인", "RecheckDate": T,
        "ContainDate": "2026-12-01", "ContainMethod": "적색라벨", "Disposition": pick(["선별", "재작업", "특채", "수리", "폐기"]), "CustNotify": pick(["불필요", "필요", "완료"]),
        "CustNotifyReason": "사내 발견", "DeviationNo": "DV-1", "CustApprover": "고객 김", "CustApproveDate": "2026-12-02",
        "RcaScope": pick(["발생", "없음", "유출", "발생+유출"]), "CauseOccur": "금형 마모", "CauseEscape": "검사 누락", "CauseSystem": "점검 주기 없음",
        "PokaYoke": pick(["적용완료", "미적용", "검토중"]), "PokaYokeReason": "설비 한계", "VerifyStart": "2026-12-03", "VerifyEnd": "2026-12-10",
        "RateBefore": "3.2", "RateAfter": "0.1", "Recurred": "없음", "VerifyResult": pick(["합격", "조건부", "미검증", "불합격"]),
        "FMEAUpdate": pick(["완료", "해당없음", "필요"]), "CPUpdate": pick(["완료", "해당없음"]), "WSUpdate": pick(["완료", "해당없음", ""]),
        "InspUpdate": pick(["완료", "해당없음"]), "DocNAReason": "해당 공정 아님", "Yokoten": pick(["해당없음", "완료", "검토중"]), "CloseApprover": "팀장",
        "Retention": "5년", "Response": pick(["RCA", "현장조치", "간이 대책서", "8D", "FAR"]), "Origin": pick(["수입검사", "공정", "고객사", "필드"]),
        "CustNotify2": None,
    }
    vals.pop("CustNotify2")
    for k, v in vals.items():
        if p():
            c[k] = v
    if full:
        c["Analyses"] = [{"id": 1, "tool": "5why", "created": "2026-12-01", "problem": "", "occ": [""] * 5, "esc": [""] * 5, "evidence": ""}]
    if c.get("SevS") and c.get("ImpI") and p(0.8):
        s = int(c["SevS"]) * int(c["ImpI"])
        c["Tier"] = "TIER 3" if s >= 20 else "TIER 2" if s >= 10 else "TIER 1" if s >= 5 else "TIER 0"
    elif p(0.5):
        c["Tier"] = pick(["TIER 0", "TIER 1", "TIER 2", "TIER 3"])
        if p(0.5):
            c["TierReason"] = "고객 요청"
    if full or p(0.6):
        c["Contain"] = [{"loc": "사내 재고", "target": "20" if full else pick(["0", "20", ""]), "sorted": "20", "ng": "2", "act": "선별", "done": "2026-12-02"}]
    if c.get("Response") == "FAR" and p(0.7):
        c["D7Reply"], c["D7Score"], c["D3Score"], c["D14Score"] = "2026-12-05", pick(["0", "4", "7", "10"]), pick(["4", "10"]), pick(["0", "10"])
        c["FARIssueDate"] = "2026-11-28"
    if not full and p(0.4):
        c["NcrId"] = pick(ncr_ok)
    for cat in ("발생대책", "유출대책", "재작업·재검사", "불합격조치", "효과검증"):
        if full or rnd.random() < 0.55:
            acts.append({"id": f"{c['id']}_{cat}", "CaseId": c["id"], "Title": f"{cat} 실행", "Category": cat, "Assignee": pick(["홍길동", ""]),
                         "ExternalOwner": pick(["", "협력사 박"]), "DueDate": pick(["2026-12-20", "", "2026-12-01"]),
                         "DoneDate": "", "ActionStatus": pick(["완료", "진행", "대기", "취소"])})
    if full:
        c["SevS"], c["ImpI"], c["Tier"] = "3", "5", "TIER 2"


def filled(recs: list[dict], seed: int) -> list[dict]:
    recs = copy.deepcopy(recs)
    rnd = random.Random(seed)
    parts = [r["data"] for r in recs if r["coll"] == "parts"]
    ncrs = [r["data"]["id"] for r in recs if r["coll"] == "ncrs"]
    acts: list = []
    stages = ["접수", "격리", "처분", "원인분석", "대책", "효과검증", "표준화"]
    for i in range(40):
        c = {"id": f"f{i}", "CaseNo": f"RCA-F{i:02d}", "Title": "", "Stage": stages[i % len(stages)], "Status": "진행중" if i % 9 else "보류",
             "Created": golden_data._d(golden_data.TODAY, rnd, -60, -1) if i % 11 else "2026-11-01", "Owner": "홍길동", "Ball": "", "DefectIds": [], "Log": []}
        if i % 13 == 5:
            c["Created"] = "2026-11-21"           # 작업표준 · 검사기준 판정 규칙 전 날
        if i % 3 == 0:
            c["Log"] = [{"type": "단계", "text": "접수 → 격리", "from": "접수", "to": c["Stage"], "date": golden_data._d(golden_data.TODAY, rnd, -20, 0), "by": "홍길동"}]
        _fill(c, rnd, acts, parts, ncrs or [""], full=i % 4 == 0)
        recs.append({"coll": "cases", "id": c["id"], "rev": 1, "seq": 9000 + i, "data": c})
    for j, a in enumerate(acts):
        recs.append({"coll": "actions", "id": a["id"], "rev": 1, "seq": 9500 + j, "data": a})
    return recs


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in LIST["sets"]}
    sets = [("기본", by["기본"]["records"], {"maxCases": 99, "opCases": 12}), ("채움", filled(by["기본"]["records"], 11), {"maxCases": 99, "opCases": 24, "from": 30}),
            ("적음", by["적음"]["records"], {"maxCases": 99, "opCases": 3}), ("손", by["손"]["records"], {"maxCases": 99, "opCases": 2})]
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
                pg.clock.set_fixed_time(LIST["now"].replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == LIST["today"]
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                out = []
                for name, recs, o in sets:
                    out.append({"name": name, "records": recs, "out": pg.evaluate(JS, [recs, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rca_case_v61.json"
    dst.write_text(json.dumps({"today": LIST["today"], "now": LIST["now"], "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 창", len(o["views"]), "| 일", len(o["ops"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
