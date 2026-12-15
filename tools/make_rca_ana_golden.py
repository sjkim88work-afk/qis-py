"""RCA 분석 도구 골든 — v6.1 27b (causeHTML 의 도구 고르기 · 워크시트 wsHTML, anaClick, 'ana' 칸 고치기) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rca_ana_golden.py /경로/qis-desktop

기록 묶음: 기본 · 적음 (RCA 목록 골든과 같은 기록) · 분석 (기본 + 워크시트 9가지를 고루 채운 RCA). 결과: tests/golden/rca_ana_v61.json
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
import make_rca_case_golden as M

PORT = 8802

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
  const own = (e) => (e ? [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').replace(/\s+/g, ' ').trim() : '');
  let toastMsg = '', seq = 0, asked = [], answer = true;
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  czSoft = () => {};
  toast = (m) => { toastMsg = String(m); };
  takeSnap = async () => null;
  offerUndo = (s, m) => { toastMsg = String(m); };
  askConfirm = async (o) => { asked.push({ title: o.title || '', note: o.note || '', ok: o.ok || '' }); return answer; };
  Math.random = () => { seq += 1; return (seq * 0.0137) % 1; };
  const draw = (c) => {
    czUi.caseId = c.id; czUi.tab = 'cause'; czUi.showGate = false;
    const d = document.createElement('div');
    d.innerHTML = czCaseHTML(c);
    return [...d.children].filter((e) => e.classList.contains('card')).pop();
  };
  // ---- 보이는 것 ----
  const ctl = (e) => {
    if (e.tagName === 'SELECT') return { p: e.dataset.path, v: e.value, o: [...e.options].map((x) => [x.value, x.textContent]), st: e.getAttribute('style') || '' };
    if (e.type === 'checkbox') return { p: e.dataset.path, ck: e.checked };
    return { p: e.dataset.path, v: e.value, ph: e.getAttribute('placeholder') || '' };
  };
  const C = (root) => [...root.querySelectorAll('[data-scope="ana"]')].map(ctl);
  const btn = (b) => [b.dataset.act, b.dataset.kind || '', b.dataset.parent || '', b.dataset.list || '', b.dataset.i || '', b.dataset.cat || '', b.dataset.src || '', b.dataset.to || '', T(b)];
  const tree = (root) => [...root.querySelectorAll('.tnode')].map((n) => ({ d: Math.round(parseFloat(n.style.marginLeft || '0') / 26), leaf: !!n.querySelector('.badge'), c: C(n) }));
  const body = (a, b) => {
    const tabs = [...b.querySelectorAll(':scope > table, :scope > div > table, :scope > .two > table')];
    const rows = (t) => [...t.querySelectorAll('tr')].slice(1);
    switch (a.tool) {
      case '5why': {
        const ch = [...b.querySelectorAll('.two table')].map((t) => rows(t).map((tr) => ({ q: T(tr.children[1]), c: C(tr) })));
        return { problem: C(b.querySelector('.fld'))[0], occ: ch[0], esc: ch[1], evidence: C(b.querySelectorAll(':scope > .fld')[1])[0] };
      }
      case 'isnot': return { rows: rows(tabs[0]).map((tr) => ({ g: T(tr.children[0]), q: T(tr.children[1]), c: C(tr) })), cands: rows(tabs[1]).map((tr) => ({ n: T(tr.children[0]), c: C(tr) })) };
      case 'timeline': return { period: C(b.querySelector('.fld'))[0], rows: rows(tabs[0]).map(C), changes: rows(tabs[1]).map(C) };
      case 'change': return { items: rows(tabs[0]).map((tr) => ({ cat: T(tr.children[0]), c: C(tr) })) };
      case 'fishbone': return { effect: C(b.querySelector('.fld'))[0], cats: [...b.querySelectorAll('.fbc')].map((x) => ({ h: T(x.querySelector('.fbh')), rows: [...x.querySelectorAll('.tnode')].map(C) })) };
      case 'fta': {
        const g = b.querySelector('.grid');
        return { top: C(g)[0], gate: C(g)[1], p: T(g.querySelector('.calcv')), pNote: T(g.querySelector('.calc .muted')), tree: tree(b), empty: T(b.querySelector(':scope > div > .muted')) };
      }
      case 'logic': {
        const g = b.querySelector('.grid');
        return { head: C(g), tree: tree(b), empty: T(b.querySelector(':scope > div > .muted')), mece: C(b.querySelector('.checks')) };
      }
      case 'cem': {
        const t = b.querySelector('table');
        const hr = t.querySelector('tr');
        return { ys: [...hr.querySelectorAll('th')].filter((th) => th.querySelector('[data-scope]')).map((th) => ({ c: C(th), del: !!th.querySelector('[data-act="anaDel"]') })),
          xs: rows(t).map((tr) => { const n = tr.querySelectorAll('td.num'); return { c: C(tr), tot: T(n[0]), rank: T(n[1]), one: !!n[1].querySelector('.calcv') }; }) };
      }
      case 'eta': {
        const ts = b.querySelectorAll('table');
        return { head: C(b.querySelector('.grid')), sfs: rows(ts[0]).map((tr) => ({ n: T(tr.children[0]), c: C(tr) })), sec: T(b.querySelectorAll('.sec-t')[0]),
          paths: rows(ts[1]).map((tr) => ({ t: [...tr.children].map(T), out: !!tr.getAttribute('style') })) };
      }
    }
    return {};
  };
  const wsView = (c, a, w) => {
    if (!w) return null;
    const h = w.querySelector('.ws-h');
    const b = w.querySelector('.ws-b');
    const o = { id: String(a.id), name: T(h.querySelector('b')), sub: T(h.querySelector('.muted')), head: [...h.querySelectorAll('button')].map(btn) };
    if (!b) return o;
    const how = b.querySelector(':scope > .how');
    o.how = how ? [...how.querySelectorAll('li')].map(T) : null;
    const cc = b.querySelector(':scope > .concl');
    o.concl = cc ? C(cc) : [];
    o.btns = [...b.querySelectorAll('button')].map(btn);
    const bb = b.cloneNode(true);
    bb.querySelectorAll(':scope > .how, :scope > .concl').forEach((x) => x.remove());
    o.body = body(a, bb);
    return o;
  };
  const view = (c) => {
    const card = draw(c);
    const secs = [...card.querySelectorAll(':scope > .sec-t')];
    const o = { id: c.id, secs: secs.map(T) };
    const g = card.querySelector(':scope > .guide');
    o.guide = g ? [...g.querySelectorAll('.chip')].map((x) => [T(x), x.dataset.tool]) : null;
    const t = card.querySelector(':scope > .tools');
    o.tools = t ? [...t.querySelectorAll('.tool')].map((x) => ({ key: x.dataset.tool, rec: !!x.querySelector('.rec'), nm: own(x.querySelector('.nm')), lv: T(x.querySelector('.lv')), wh: T(x.querySelector('.wh')) })) : null;
    o.ws = (c.Analyses || []).map((a) => wsView(c, a, card.querySelector('#ws_' + CSS.escape(String(a.id)))));
    return o;
  };
  const views = [];
  fresh();
  const ids = db.cases.map((c) => c.id).slice(0, opts.maxCases);
  for (const id of ids) views.push(view(czById('cases', id)));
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
    toastMsg = ''; seq = 0; asked = []; answer = true;
    czUi.caseId = id; czUi.tab = 'cause'; czUi.showGate = false;
    const s0 = snap();
    await fn(czById('cases', id));
    czSyncAll();
    return { toast: toastMsg, asked, changes: diff(s0) };
  };
  const click = async (act, ds) => { await anaClick(act, { dataset: ds }); };
  const change = (aid, path, value, check) => {
    const w = document.createElement('div'); w.className = 'cz';
    const el = document.createElement('input');
    if (check !== undefined) { el.type = 'checkbox'; el.checked = check; } else el.value = value;
    Object.assign(el.dataset, { scope: 'ana', aid, path });
    w.appendChild(el);
    document.body.appendChild(w);
    el.dispatchEvent(new Event('change', { bubbles: true }));
    w.remove();
  };
  const ops = [];
  const push = async (id, o, fn) => ops.push({ id, ...o, ...(await run(id, fn)) });
  for (const id of ids.slice(0, opts.opCases)) {
    fresh();
    const c0 = strip(czById('cases', id));
    for (const k of opts.addTools) await push(id, { op: 'addAna', tool: k }, () => click('addAna', { tool: k }));
    for (const a of (c0.Analyses || []).slice(0, opts.maxWs)) {
      const aid = String(a.id);
      const v = views.find((x) => x.id === id).ws.find((x) => x && x.id === aid) || {};
      await push(id, { op: 'anaToggle', aid, k: 'hideHow' }, () => click('anaToggle', { aid, k: 'hideHow' }));
      await push(id, { op: 'anaToggle', aid, k: 'collapsed' }, () => click('anaToggle', { aid, k: 'collapsed' }));
      for (const ans of [true, false]) await push(id, { op: 'anaDelWs', aid, answer: ans }, async () => { answer = ans; await click('anaDel', { aid }); });
      await push(id, { op: 'anaAdd', aid, kind: 'none' }, () => click('anaAdd', { aid, kind: 'zz' }));
      if (!v.btns) continue;
      const seen = new Set();
      for (const [act, kind, parent, list, i, cat, src, to] of v.btns) {
        const key = [act, kind, parent, list, i, cat, src, to].join('|');
        if (seen.has(key)) continue;
        seen.add(key);
        const ds = { aid };
        if (kind) ds.kind = kind; if (parent) ds.parent = parent; if (list) ds.list = list; if (i) ds.i = i; if (cat) ds.cat = cat; if (src) ds.src = src; if (to) ds.to = to;
        if (act === 'anaDel' && !list) continue;
        await push(id, { op: act, aid, ds }, () => click(act, ds));
      }
      const ctls = [];
      const walk = (x) => { if (x && typeof x === 'object') { if (typeof x.p === 'string') ctls.push(x); else Object.values(x).forEach(walk); } };
      walk(v.body); walk(v.concl);
      const step = Math.max(1, Math.floor(ctls.length / opts.maxSet));
      for (let j = 0; j < ctls.length; j += step) {
        const x = ctls[j];
        if ('ck' in x) { await push(id, { op: 'set', aid, path: x.p, check: !x.ck }, () => change(aid, x.p, '', !x.ck)); continue; }
        const nv = x.o ? (x.o.find((o) => o[0] !== x.v) || ['z'])[0] : (j % 3 === 0 ? '' : '새 값 ' + j);
        await push(id, { op: 'set', aid, path: x.p, value: nv }, () => change(aid, x.p, nv));
      }
      for (const p of opts.extraPaths[a.tool] || []) await push(id, { op: 'set', aid, path: p, value: '9' }, () => change(aid, p, '9'));
    }
    await push(id, { op: 'set', aid: 'zz', path: 'problem', value: 'x' }, () => change('zz', 'problem', 'x'));
  }
  return { views, ops };
}"""

TOOLS = ["5why", "isnot", "timeline", "change", "fishbone", "fta", "logic", "cem", "eta"]
R5 = ["", "", "", "", ""]


def _blank(key: str) -> dict:
    D = {
        "5why": {"problem": "", "occ": list(R5), "esc": list(R5), "evidence": ""},
        "isnot": {"rows": {}, "cands": [{"cause": "", "basis": "", "method": "", "result": ""}]},
        "timeline": {"period": "", "rows": [{"t": "", "ev": "", "who": "", "st": "정상", "note": ""}], "changes": [{"t": "", "what": "", "m4": "", "impact": "", "cause": ""}]},
        "change": {"items": [{"cat": c, "item": i, "before": "", "after": "", "impact": "", "check": ""} for c, i in [
            ("사람", "작업자"), ("사람", "숙련도 · 교대"), ("설비", "설비 · 금형 · 치구"), ("설비", "공정 파라미터"), ("자재", "원자재 Lot"),
            ("자재", "원자재 협력사 · 2차 협력사"), ("방법", "작업 방법 · 순서"), ("방법", "검사 기준 · 방법"), ("환경", "온도 · 습도")]]},
        "fishbone": {"effect": "", "rows": []},
        "fta": {"top": "", "gate": "OR", "nodes": [], "nid": 0},
        "logic": {"problem": "", "basis": "4M+1E", "nodes": [], "nid": 0, "mece1": False, "mece2": False},
        "cem": {"ys": [{"name": "불량률", "w": "10"}, {"name": "고객 영향", "w": "9"}, {"name": "재발 가능성", "w": "8"}],
                "xs": [{"name": "", "s": ["", "", ""]} for _ in range(3)]},
        "eta": {"ie": "", "pie": "", "sfs": [{"name": "공정 내 검사", "pf": ""}, {"name": "출하검사", "pf": ""}, {"name": "고객 수입검사", "pf": ""}]},
    }
    return copy.deepcopy(D[key])


def _tree(rnd: random.Random, fta: bool) -> tuple[list, int]:
    n = rnd.choice([0, 1, 3, 5, 7])
    nodes = []
    for i in range(1, n + 1):
        par = "TOP" if i <= 2 or rnd.random() < 0.3 else rnd.choice([str(rnd.randint(1, i - 1)), rnd.randint(1, i - 1)])
        nodes.append({"id": i, "parent": par, "label": rnd.choice(["", f"원인 {i}", "금형 <마모>"]), "gate": rnd.choice(["OR", "AND", ""]),
                      "p": rnd.choice(["10", "0.5", "", "0.001", "100", "50", "abc", "2.5", "0"]) if fta else "",
                      "likely": rnd.choice(["", "상", "중", "하", "?"]), "v": rnd.choice(["", "원인확인", "기각", "보류"])})
    if n and rnd.random() < 0.2:
        nodes.append({"id": n + 1, "parent": "99", "label": "고아", "gate": "OR", "p": "5", "likely": "", "v": ""})       # 부모가 없는 칸 (보이지 않음)
        n += 1
    return nodes, n


def _fill(rnd: random.Random, key: str, a: dict) -> None:
    t = lambda *xs: rnd.choice(list(xs))
    if key == "5why":
        a["problem"] = t("", "래치 작동력 초과")
        for k in ("occ", "esc"):
            m = rnd.randint(0, 5)
            a[k] = [t(f"답 {k}{i}", "", "공백 뒤 답 ", "<태그>", "두 줄\n답") if i < m else "" for i in range(5)]
        a["evidence"] = t("", "측정 데이터")
    elif key == "isnot":
        for k in rnd.sample(["what", "what2", "where", "when2", "much"], rnd.randint(0, 4)):
            a["rows"][k] = {f: t("", f"{k}-{f}") for f in rnd.sample(["is", "isnot", "diff", "cause"], rnd.randint(1, 4))}
        a["cands"] = [{"cause": t("", "C1"), "basis": t("", "B"), "method": t("", "재현"), "result": t("", "○", "×", "?")} for _ in range(rnd.randint(0, 3))]
    elif key == "timeline":
        a["period"] = t("", "10/01 ~ 10/15")
        a["rows"] = [{"t": t("", "10/02"), "ev": t("", "금형 교체"), "who": t("", "김"), "st": t("정상", "이상", "불량", "기타", ""), "note": t("", "n")} for _ in range(rnd.randint(0, 3))]
        a["changes"] = [{"t": t("", "10/03"), "what": t("", "로트 변경"), "m4": t("", "사람", "자재", "기타"), "impact": t("", "상", "하", "?"), "cause": t("", "c")}
                        for _ in range(rnd.randint(0, 2))]
    elif key == "change":
        for x in a["items"]:
            x["after"] = t("", "변화 없음", "신규 작업자")
            x["impact"] = t("", "상", "중", "하", "?")
            x["check"] = t("", "○ 원인")
        for _ in range(rnd.randint(0, 3)):
            a["items"].pop(rnd.randrange(len(a["items"])))
        if rnd.random() < 0.3:
            a["items"].append({"cat": "측정", "item": "게이지", "before": "", "after": "", "impact": "", "check": ""})
    elif key == "fishbone":
        a["effect"] = t("", "작동력 상한 초과")
        a["rows"] = [{"cat": t("사람", "설비", "자재", "방법", "측정", "환경", "기타"), "text": t("", "원인"), "flag": t("", "검증-원인", "기각", "?")}
                     for _ in range(rnd.randint(0, 7))]
    elif key in ("fta", "logic"):
        a["nodes"], a["nid"] = _tree(rnd, key == "fta")
        if key == "fta":
            a["top"] = t("", "고객 유출")
            a["gate"] = t("OR", "AND", "")
        else:
            a["problem"] = t("", "치수 불량")
            a["basis"] = t("4M+1E", "공정 단계", "기타", "새 기준")
            a["mece1"], a["mece2"] = rnd.random() < 0.5, t(True, False, 1, 0, "")
    elif key == "cem":
        a["ys"] = [{"name": t("", "Y"), "w": t("10", "5", "1", "", "2.5", "11")} for _ in range(rnd.randint(1, 5))]
        a["xs"] = [{"name": t("", "X"), "s": [t("", "0", "1", "3", "9", "2") for _ in range(rnd.randint(0, len(a["ys"])))]} for _ in range(rnd.randint(0, 5))]
    elif key == "eta":
        a["ie"] = t("", "그리스 부족")
        a["pie"] = t("", "2", "0", "5.5", "100", "0.001")
        a["sfs"] = [{"name": t("", "검사"), "pf": t("", "30", "100", "0", "0.5")} for _ in range(rnd.randint(0, 3))]
    a["concl"] = t("", "", "확인된 원인", "  공백  ", "금형 마모", "\n앞 줄바꿈")
    a["hideHow"] = rnd.random() < 0.25
    a["collapsed"] = rnd.random() < 0.12


def analysed(recs: list[dict], seed: int, n: int = 16) -> list[dict]:
    """'분석' — 앞 RCA 여러 건에 워크시트 9가지를 고루 (빈 것 · 채운 것 · 접은 것 · 목록에 없는 값 · 부모가 없는 칸)."""
    recs = copy.deepcopy(recs)
    rnd = random.Random(seed)
    cases = [r["data"] for r in recs if r["coll"] == "cases"][:n]
    k = 0
    for i, c in enumerate(cases):
        L = []
        for j in range(1 + i % 3):
            key = TOOLS[k % len(TOOLS)]
            k += 1
            a = {"id": f"a{i}x{j}" if j % 2 == 0 else 1000 + i * 10 + j, "tool": key, "created": golden_data._d(golden_data.TODAY, rnd, -30, 0),
                 "updatedAt": "2026-12-01T00:00:00.000Z", "concl": "", "hideHow": False, "collapsed": False, **_blank(key)}
            if rnd.random() < 0.85:
                _fill(rnd, key, a)
            L.append(a)
        if i in (2, 7):                   # 기본원인 확률을 모두 넣은 FTA (계산 · 아주 작은 확률) 와 모두 넣은 ETA
            L.append({"id": f"fix{i}", "tool": "fta", "created": "2026-12-01", "concl": "", "top": "유출", "gate": "OR" if i == 2 else "AND", "nid": 5 if i == 2 else 9,
                      "nodes": [{"id": 1, "parent": "TOP", "label": "A", "gate": "AND", "p": "", "likely": "", "v": "원인확인"},
                                {"id": 2, "parent": "TOP", "label": "B", "gate": "OR", "p": "10" if i == 2 else "0.002", "likely": "", "v": ""},
                                {"id": 3, "parent": "1", "label": "A1", "gate": "OR", "p": "0.5" if i == 2 else "0.001", "likely": "", "v": ""},
                                {"id": 4, "parent": 1, "label": "A2", "gate": "OR", "p": "2.5", "likely": "", "v": "기각"},
                                {"id": 5, "parent": "4", "label": "A21", "gate": "OR", "p": "33.3333", "likely": "", "v": ""}]})
            L.append({"id": f"eta{i}", "tool": "eta", "created": "2026-12-01", "concl": "c", "ie": "부족", "pie": "2" if i == 2 else "0",
                      "sfs": [{"name": "공정", "pf": "30"}, {"name": "", "pf": "12.5"}]})
            L.append({"id": f"cem{i}", "tool": "cem", "created": "2026-12-01", "concl": "", "ys": [{"name": "Y1", "w": "10"}, {"name": "Y2", "w": "2.5"}][: 2 if i == 2 else 1],
                      "xs": [{"name": "X1", "s": ["3", "9"]}, {"name": "X2", "s": ["9", "0"]}, {"name": "X3", "s": ["", ""]}, {"name": "X4", "s": ["3", "9"]}, {"name": "X5", "s": ["1"]}]})
            L.insert(0, {"id": f"ftb{i}", "tool": "fta", "created": "2026-12-01", "concl": "", "top": "", "gate": "", "nid": "2",
                         "nodes": [{"id": 1, "parent": "TOP", "label": "", "p": "20"}, {"id": 2, "parent": "TOP", "label": "", "p": "50"}]})
            L.insert(1, {"id": f"etb{i}", "tool": "eta", "created": "2026-12-01", "concl": "", "ie": "", "pie": "4", "sfs": [{"name": "a", "pf": "50"}, {"name": "b", "pf": ""}]})
            c["CauseSystem"] = "점검 c 주기"          # ETA 결론 'c' 는 이미 들어 있음
        c["Analyses"] = L
        c["AnalysisTools"] = []
        if i % 4 == 1:
            c["CauseOccur"] = "[5 Why] 답 occ0"
        c["Tier"] = ["TIER 1", "TIER 2", "TIER 3", "TIER 0", ""][i % 5]
        if i % 7 == 3:
            c["RcaScope"] = "유출"
        if i % 9 == 4:
            c["RcaScope"] = "없음"
    return recs


EXTRA = {"5why": ["occ.7"], "isnot": ["rows.new.is"], "cem": ["xs.0.s.4"], "fta": ["nodes.0.p"], "logic": ["mece1"], "eta": ["newlist.0", "sfs.5.name"]}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    by = {s["name"]: s for s in M.LIST["sets"]}
    base = {"maxCases": 99, "maxWs": 3, "maxSet": 14, "extraPaths": EXTRA}
    sets = [("기본", by["기본"]["records"], {**base, "opCases": 3, "addTools": TOOLS[:3]}),
            ("적음", by["적음"]["records"], {**base, "opCases": 2, "addTools": ["eta"]}),
            ("분석", analysed(by["기본"]["records"], 7, 26), {**base, "maxCases": 26, "opCases": 26, "addTools": TOOLS, "maxWs": 8})]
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
                    if name == "분석":
                        out[-1]["records"] = [r for r in recs if r["coll"] == "cases"][:26]      # 나머지 기록은 rca_list_v61.json 의 기본
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rca_ana_v61.json"
    dst.write_text(json.dumps({"today": M.LIST["today"], "now": M.LIST["now"], "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "| 창", len(o["views"]), "| 워크시트", sum(len(v["ws"]) for v in o["views"]), "| 일", len(o["ops"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
