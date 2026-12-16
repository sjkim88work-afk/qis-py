"""기준정보 골든 2 (6단계-마2) — v6.1 20-master-data.js 엑셀 가져오기 (openMasterImport · miSet · miAutoMap · miData · miDiff · miRender ·
miTable · miOff · miOffAll · miApply · importContact · miTemplate · miCur · miPrice · miSafety · miCountry · miRegion · mkey · mname · mnear) 와
21-bom.js (bomTable · bomTreeHTML · bomToggle · bomFold · exportBomCSV · bomClear · openBomImport · bomSet · bomAutoMap · bomData · bomRenderMap ·
bomApply · bomQ) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_master2_golden.py /경로/qis-desktop

기록 묶음
- 기준: make_master_golden.enrich (협력사 22 · 부품 50 · BOM) + 비슷한 품번 (81842-BE100 · BE200) + 다단계 BOM (FG-M1 · 레벨 3까지 · 옛 1단계 줄 ·
  글자 소요량 · 빈 소요량 · 표기가 다른 seq).
- 빈: 협력사 · 부품 · BOM 없음.
uid 는 Math.random 을 정해진 값으로 바꿔 만든 것 (만든 순서대로 uids 에 적음). 저장 · 그리기 · 되돌리기는 막고 바뀐 기록 · BOM 을 적음.
v6 이 읽을 때 옛 형식 협력사에 만드는 연락처의 번호는 legacy 에 적음 (협력사 → 연락처 번호들).
결과: tests/golden/master2_v61.json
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
import make_master_golden  # noqa: E402

PORT = 8809
NOW = golden_data.TODAY + "T09:00:00.000Z"

JS = r"""async ([recs, opts]) => {
  const raw = {};
  for (const r of recs) {
    if (r.coll === 'doc') { if (r.id === 'settings' || r.id === 'bom') raw[r.id] = JSON.parse(JSON.stringify(r.data)); continue; }
    (raw[r.coll] = raw[r.coll] || []).push(JSON.parse(JSON.stringify(r.data)));
  }
  let legacy = {};
  const fresh = () => {
    db = migrate(JSON.parse(JSON.stringify(raw)));
    sevMemo = null; pcMemo = null; _bomIx = null; _bpIx = null;
    lockSev();
    czSyncAll();
    bomCol.clear(); msState.bq = ''; msState.bomSel = '';
    legacy = {};
    for (const s of raw.suppliers || []) if (!Array.isArray(s.contacts)) legacy[s.id] = (supById(s.id).contacts || []).map((c) => c.id);
  };
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const lines = (el) => (el ? el.innerHTML.split('<br>').map((h) => { const d = document.createElement('div'); d.innerHTML = h; return T(d); }) : null);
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
  const sels = (box) => [...box.querySelectorAll('.fg > label')].filter((l) => l.querySelector('select')).map((l) => {
    const s = l.querySelector('select'), c = l.cloneNode(true); c.querySelector('select').remove();
    return [T(c), s.value, [...s.options].map((o) => o.textContent)]; });
  const out = { help: {}, mi: [], bi: [], view: [], exp: [], tpl: [], clear: [] };
  // ---- 도움 함수 ----
  if (opts.help) {
    const H = opts.help;
    out.help.cur = H.cur.map((v) => miCur(v));
    out.help.price = H.price.map(([v, c]) => strip(miPrice(v, c)));
    out.help.safety = H.safety.map((v) => miSafety(v));
    out.help.country = H.country.map((v) => miCountry(v));
    out.help.region = H.region.map((v) => miRegion(v));
    out.help.mkey = H.keys.map((v) => mkey(v));
    out.help.mname = H.keys.map((v) => mname(v));
    out.help.mnear = H.near.map(([a, b]) => mnear(a, b));
    out.help.role = H.role.map((v) => roleOfDept(v));
    out.help.bomq = H.bomq.map((v) => bomQ(v));
    out.help.mapSup = H.heads.map((h) => miAutoMap('sup', h));
    out.help.mapPart = H.heads.map((h) => miAutoMap('part', h));
    out.help.mapBom = H.heads.map((h) => bomAutoMap(h));
  }
  // ---- 협력사 · 부품 가져오기 ----
  const miView = () => {
    const mm = $('#miMap');
    const ban = mm.querySelector(':scope > .help, :scope > .banner');
    const tb = mm.querySelector('table.mip');
    const v = { html0: mm.querySelector('.sec') ? null : T(mm), sec: T(mm.querySelector('.sec')), sels: sels(mm),
      buy: (() => { const c = mm.querySelector('.fg input[type=checkbox]'); return c ? [T(c.parentElement), c.checked] : null; })(),
      ban: ban ? [ban.className, lines(ban)] : null };
    if (tb) {
      const row = tb.closest('.tw').previousElementSibling;
      v.chips = [...row.querySelectorAll('button')].map((b) => [T(b), b.classList.contains('p')]);
      v.offinfo = T(row.querySelector('span.muted'));
      v.ths = [...tb.querySelectorAll('thead th')].map(T);
      v.all = tb.querySelector('thead input').checked;
      v.rows = [...tb.querySelectorAll('tbody tr')].map((tr) => { const tds = [...tr.querySelectorAll(':scope > td')];
        return { chk: tds[0].querySelector('input').checked, dim: tr.getAttribute('style') || '', badge: [tds[1].querySelector('span').className, T(tds[1])],
          cells: tds.slice(2).map((td) => { const c = td.cloneNode(true); const divs = [...c.querySelectorAll('div')].map(T); c.querySelectorAll('div').forEach((d) => d.remove());
            return [T(c), td.className, td.title || '', divs]; }) }; });
      v.after = [...tb.closest('.tw').parentElement.querySelectorAll(':scope > div.muted')].map(T);
    }
    return v;
  };
  for (const c of opts.mi || []) {
    fresh(); begin(c.ans);
    const s0 = snap();
    openMasterImport(c.kind);
    miSet(c.rows, c.name || '붙여넣기');
    const auto = { hdr: mi.hdr, map: strip(mi.map) };
    for (const [k, i] of c.set || []) { if (i === null) delete mi.map[k]; else mi.map[k] = i; }
    if (c.buy === false) mi.buyOnly = false;
    for (const k of c.off || []) mi.off.add(k);
    if (c.filt) mi.filt = c.filt;
    if (mi.rows.length) miRender();
    if (c.offall) { mi.filt = c.offall[0]; miOffAll(c.offall[1]); }
    const view = miView();
    let data = null;
    if (mi.rows.length && mi.map[MIMP[c.kind].key] != null) {
      const { L, skip } = miData();
      data = { skip, L: L.map((x) => ({ key: x.key, st: x.st, ex: x.ex ? x.ex.id : null, diff: strip(x.diff), sim: (x.sim || []).map((p) => p.id) })) };
    }
    let res = null;
    if (c.apply) {
      const t0 = toastMsg.length;
      miApply();
      res = { toast: toastMsg.slice(t0), offers, uids: [...uids], changes: diff(s0), open: $('#modal').classList.contains('on') };
    }
    out.mi.push({ c, legacy, auto, off: [...(mi.off || [])], view, data, res });
    closeModal(true);
  }
  // ---- BOM 가져오기 ----
  for (const c of opts.bi || []) {
    fresh(); begin([]);
    openBomImport();
    const ph = $('#bomPaste').value;
    bomSet(c.rows, c.name || '붙여넣기');
    const auto = { hdr: bi.hdr, map: strip(bi.map) };
    for (const [k, i] of c.set || []) { if (i === null) delete bi.map[k]; else bi.map[k] = i; }
    if (c.mode) bi.mode = c.mode;
    if (bi.rows.length) bomRenderMap();
    const bm = $('#bomMap');
    const ban = bm.querySelector(':scope > .help, :scope > .banner');
    const view = { html0: bm.querySelector('.sec') ? null : T(bm), sec: T(bm.querySelector('.sec')), sels: sels(bm), ban: ban ? [ban.className, lines(ban)] : null,
      prev: [...bm.querySelectorAll('table.mip tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => [T(td), td.getAttribute('style') || ''])),
      ths: [...bm.querySelectorAll('table.mip thead th')].map(T), more: [...bm.querySelectorAll(':scope > div.muted')].map(T) };
    const D = bi.rows.length ? bomData() : null;
    let res = null;
    if (c.apply) {
      const t0 = toastMsg.length;
      bomApply();
      res = { toast: toastMsg.slice(t0), offers, bom: strip(db.bom), sel: msState.bomSel, open: $('#modal').classList.contains('on') };
    }
    out.bi.push({ c, ph, auto, view, data: D ? { rows: strip(D.rows), fg: strip(D.fg), keys: Object.keys(D.fg), noRoot: D.noRoot, metaOnly: !!D.metaOnly } : null, res });
    closeModal(true);
  }
  // ---- BOM 구성현황 ----
  for (const c of opts.view || []) {
    fresh();
    msState.bq = c.q || ''; msState.bomSel = c.sel || '';
    for (const [f, s] of c.col || []) bomToggle(f, s);
    if (c.fold) bomFold(c.fold[0], c.fold[1]);
    msState.bomSel = c.fold ? c.fold[0] : (c.col && c.col.length ? c.col[c.col.length - 1][0] : msState.bomSel);
    const div = document.createElement('div');
    div.innerHTML = bomTable();
    const left = div.querySelector('.bomL');
    const R = div.querySelector('#bomR');
    out.view.push({ c, sel: msState.bomSel, empty: left ? null : T(div), help: T(div.querySelector(':scope > .help')),
      left: left ? [...left.querySelectorAll('tbody tr')].map((tr) => ({ fg: tr.dataset.fg ?? null, on: tr.classList.contains('on'),
        cells: [...tr.querySelectorAll('td')].map((td) => [T(td), td.getAttribute('rowspan'), td.title || '']) })) : null,
      head: R ? [...R.querySelectorAll(':scope > .row > *')].map((e) => [e.tagName, e.className, T(e)]) : null,
      fold: R ? [...R.querySelectorAll(':scope > .row a.lk')].map((a) => [T(a), a.getAttribute('onclick')]) : null,
      tree: R && R.querySelector('table') ? [...R.querySelectorAll('tbody tr')].map((tr) => ({ cls: tr.className,
        cells: [...tr.querySelectorAll('td')].map((td) => [T(td), td.title || '']), pad: tr.querySelector('td').style.paddingLeft,
        tog: (() => { const a = tr.querySelector('.btg'); return a ? [a.tagName, T(a), a.getAttribute('onclick')] : null; })() })) : null,
      pick: R && !R.querySelector('table') ? T(R) : null });
  }
  // ---- BOM 엑셀 · 양식 · 전체 삭제 ----
  fresh(); begin([]);
  exportBomCSV();
  for (const [n, b] of dl) out.exp.push([n, await b64(b)]);
  for (const k of ['sup', 'part']) {
    fresh(); begin([]);
    mi = { kind: k };
    miTemplate();
    for (const [n, b] of dl) out.tpl.push([k, n, await b64(b)]);
  }
  for (const ans of opts.clear || []) {
    fresh(); begin([ans]);
    await bomClear();
    out.clear.push({ ans, asked: strip(asked), offers, bom: strip(db.bom) });
  }
  Math.random = R0;
  return out;
}"""


def enrich(recs: list[dict]) -> list[dict]:
    recs = make_master_golden.enrich(recs)
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    add("parts", "p51", {"id": "p51", "partNo": "81842-BE100", "name": "브래킷 A", "model": "NX4", "supplierId": "s1"})
    add("parts", "p52", {"id": "p52", "partNo": "81842-BE200", "name": "브래킷 B", "model": "", "supplierId": "s2"})
    add("parts", "p53", {"id": "p53", "partNo": "SA-1", "name": "서브 조립", "supplierId": "s6"})
    bom = next(r for r in recs if r["coll"] == "doc" and r["id"] == "bom")["data"]
    n = 900
    rows = [("FG-M1", 1, "SA-1", "", 2, "반제품", "생산", "EA"), ("FG-M1", 2, "QP-1", "부품1", "3", "원자재", "구매", "EA"),
            ("FG-M1", 3, "QP-2", "", "", "", "", ""), ("FG-M1", 2, "QP-3", "", 0.5, "", "", "KG"), ("FG-M1", 1, "QP-4", "", "abc", "", "", ""),
            ("FG-M1", 2, "QP-5", "", 1.23456, "", "", ""), ("FG-M1", None, "QP-6", "옛 줄", 4, "", "", ""), ("FG-M1", 1, "81842-BE100", "", 1, "", "구매", "EA")]
    for k, (fg, lv, pn, nm, q, ty, pr, un) in enumerate(rows):
        r = {"fgNo": fg, "fgName": "다단계 제품", "model": "M1", "partNo": pn, "partName": nm, "qty": q, "parentNo": "", "type": ty, "proc": pr,
             "unit": un, "pmodel": "PM" if k == 1 else "", "seq": n + 10 - k}      # seq 를 거꾸로 (seq 로 정렬하는지)
        if lv is not None:
            r["level"] = lv
        bom["rows"].append(r)
    bom["fg"]["FG-M1"] = {"name": "", "model": "M1", "type": "완제품", "proc": "생산", "date": "2026-01-01"}
    bom["fg"]["100"] = {"model": "N"}                                     # 숫자 같은 이름 (Object.keys 에서 앞으로)
    tree = [(1, 1, "T-F"), (3, 2, "T-G"), (1, "", "T-A"), (2, 2, "T-B"), (1, 3, "T-C"), (2, 4, "T-D"), ("", 1, "T-E"), (0, 5, "T-Z"), (1, 2, "T-Y")]
    for k, (lv, q, pn) in enumerate(tree):                                # 접기 · 빈 레벨 · 빈 소요량 · 레벨 0 · 레벨 건너뜀 (v6 은 정수가 아닌 레벨이면 멈춤)
        bom["rows"].append({"fgNo": "FG-T1", "model": "T", "partNo": pn, "level": lv, "qty": q, "seq": 1000 + k})
    sups = {r["id"]: r["data"] for r in recs if r["coll"] == "suppliers"}
    sups["s12"]["contacts"] = [                                           # 같은 역할 둘 — 주담당이 둘째
        {"id": "c121", "role": "품질 담당", "name": "갑", "phone": "02-1", "primary": False, "active": True},
        {"id": "c122", "role": "품질 담당", "name": "을", "phone": "02-2", "primary": True, "active": True}]
    sups["s12"]["contactLog"] = []
    return recs


def empty(recs: list[dict]) -> list[dict]:
    return make_master_golden.empty(recs)


SUP_HEAD = ["거래처코드", "거래처명", "약칭", "국가", "국내외", "주소", "주요품목", "담당부서", "담당자", "연락처", "E-mail"]
SUP_ROWS = [
    ["거래처 목록 (2026-12)", "", ""], [], SUP_HEAD,
    ["S1", "협력사s1", "S1약", "CN", "국외", "", "브래킷 · <볼트>", "품질팀/과장", "김품질", "010-1234-5678", "q@s1.co.kr"],
    ["s2 ", "협력사S2", "", "KR: 한국", "", "서울", "하네스", "품질팀장", "신담당", "010-5555-6666", "new@s2"],
    ["", "ABC정밀", "", "독일", "OUT", "", "", "영업", "Kim", "02-111-2222", ""],
    ["S4", "협력사s4", "", "", "", "", "", "품질팀장", "최팀장", "010-7777-8888", ""],
    ["S4", "협력사s4 중복", "", "", "", "", "", "", "", "", ""],
    ["", "", "", "KR", "", "", "", "", "이름없음", "", ""],
    ["N-1", "㈜새협력", "새", "vn", "해외", "하노이", "사출", "구매팀", "Nguyen", "+84 90", "n@x"],
    ["S5", "협력사s5", "", "", "", "", "", "영업", "육담당", "", "y2@s5"],
    ["S8", "가나산업", "", "", "", "", "", "", "", "", ""],
    ["", "가나 산업", "", "", "", "", "", "품질", "박", "02-1", ""],
    ["S13", "옛 전화만", "", "", "", "", "", "", "옛사람", "02-1", ""],
    ["S6", "ABC 정밀", "ABC 정밀", "DE", "국외", "", "사출", "", "", "", ""],
    ["s7", "abc 정밀", "", "", "", "", "", "품질팀장", "팀장", "010-1111-2222", ""],
    ["S3", "협력사s3", "", "", "", "", "", "QA", "종료만", "+82 10-1234-5678", ""],
    ["", "주식회사 가람", "", "", "", "", "", "", "", "", ""],
    ["S12", "영점 공업", "", "미국", "", "", "", "개발", "", "", ""],
    ["S11", "기록 없음", "", "", "domestic", "", "", "생산", "공장장", "031-1", "f@x"],
    ["S10", "Z-9", "", "", "", "", "", "", "", "", ""],
    ["", "", "", "", "", "", "", "", "", "", ""],
]
PART_HEAD = ["품번", "품명", "차종", "업체코드", "업체명", "단가", "통화", "특별특성", "조달구분"]
PART_ROWS = [
    PART_HEAD,
    ["QP-1", "새이름", "B2", "S4", "", "", "", "", ""],
    ["qp 2", "부품2", "", "", "협력사s1", "1,200", "", "S", "구매"],
    ["QP-3", "부품3", "", "", "", "$12.5", "", "CC", "외주"],
    ["QP-4", "", "A1", "", "새업체", "€8", "", "", "구매"],
    ["QP-5", "", "", "", "S1: 협력사s1", "35元", "", "R", "구매"],
    ["QP-6", "", "", "", "", "100", "GBP", "", ""],
    ["QP-7", "부품7", "A1", "", "", "200", "usd", "N", "구매"],
    ["QP-8", "", "", "", "", "", "원", "", ""],
    ["FG-100", "완제품", "A1", "", "", "", "", "", "생산"],
    ["NEW-1", "신규부품", "Z1", "N-9", "신업체", "1e3", "", "", ""],
    ["NEW-2", "", "", "", "신업체", "₩5,000", "", "x", "P"],
    ["QP-100", "부품2", "", "", "", "", "", "", ""],
    ["81842-BE110", "브래킷 A", "NX4", "", "", "", "", "", ""],
    ["81842 be100", "브래킷 A", "", "s1", "", "", "", "", ""],
    ["QP-9", "", "", "", "", "", "", "", ""],
    ["qp-9", "이름채움", "C1", "", "abc 정밀", "", "", "", ""],
    ["", "품번없음", "", "", "", "", "", "", ""],
    ["UP-1", "달러", "", "", "", "USD 1,234.56789", "", "안전", "구매"],
    ["UP-2", "유로", "", "", "", "77", "EUR", "해당없음", ""],
    ["UP-8", "음수", "", "", "", "-5", "", "", ""],
    ["UP-9", "", "", "", "", "12.5", "CNY", "", ""],
    ["UP-3", "", "", "S6", "", "0", "", "법규", ""],
    ["fg 3", "", "", "", "[S2]: 협력사s2", "-0", "", "", ""],
    ["UP-14", "", "", "", "", "9", "", "", ""],
    ["UP-12", "", "", "", "", "", "JPY", "", ""],
]


def _big(n: int) -> list[list[str]]:
    return [["협력사명", "담당자"]] + [[f"대량 협력사 {k:03d}", f"담당{k}" if k % 3 else ""] for k in range(n)]


MI = [
    {"kind": "sup", "rows": SUP_ROWS, "name": "거래처.xlsx", "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "set": [["code", None]], "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "filt": "비슷함", "off": ["n:ABC정밀"], "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "offall": ["갱신", False], "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "offall": ["", False], "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "filt": "같음"},
    {"kind": "sup", "rows": SUP_ROWS, "set": [["name", None]], "apply": True},
    {"kind": "sup", "rows": SUP_ROWS, "set": [["phone", 2], ["email", None], ["region", 0]], "apply": True},
    {"kind": "sup", "rows": [SUP_HEAD], "apply": True},
    {"kind": "sup", "rows": [["협력사명"], ["   "], [""]], "apply": True},
    {"kind": "sup", "rows": [["이름", "x"], ["가", "나"]], "apply": True},
    {"kind": "sup", "rows": _big(405), "apply": False},
    {"kind": "sup", "rows": _big(12), "apply": True},
    {"kind": "sup", "rows": [["Vendor Name", "Vendor Code", "Country", "Contact", "Phone", "Mail", "Dept"],
                             ["협력사s1", "", "", "김품질", "02-123-4567", "", ""], ["협력사s1", "", "", "새사람", "02 123 4567", "", "Sales"],
                             ["Z-10", "S9", "us", "", "", "", ""]], "apply": True},
    {"kind": "part", "rows": PART_ROWS, "name": "품목.xlsx", "apply": True},
    {"kind": "part", "rows": PART_ROWS, "buy": False, "apply": True},
    {"kind": "part", "rows": PART_ROWS, "set": [["proc", None], ["cur", None]], "apply": True},
    {"kind": "part", "rows": PART_ROWS, "filt": "비슷함", "apply": True, "off": ["QP100"]},
    {"kind": "part", "rows": PART_ROWS, "filt": "신규"},
    {"kind": "part", "rows": PART_ROWS, "set": [["partNo", None]], "apply": True},
    {"kind": "part", "rows": PART_ROWS, "set": [["supCode", None], ["sup", 3]], "apply": True},
    {"kind": "part", "rows": [["자재코드", "자재명", "Maker", "Price", "Currency", "Safety"], ["QP-1", "", "", "10", "", ""], ["QP-1", "", "협력사s2", "", "", ""],
                              ["QP-2", "", "S9", "", "EUR", "sc"]], "apply": True},
    {"kind": "part", "rows": [["품번", "업체명"], ["QP-1", "S1약"], ["QP-2", "S2: 다른 이름"], ["QP-3", "N7: 새회사"]], "apply": True},
    {"kind": "part", "rows": [["품번", "업체코드"], ["QP-1", "S2"], ["QP-2", "S9"]], "apply": True},
    {"kind": "sup", "rows": [["협력사명", "협력사코드", "약칭", "담당자", "연락처", "부서", "주요품목"],
                             ["협력사s1", "S1", "", "김품질", "02-123-4567", "", "새 품목"], ["영점 공업", "S12", "", "병", "02-3", "품질", ""],
                             ["새이름X", "", "S1약", "", "", "", "약칭으로"], ["협 (가)", "", "", "", "", "", ""], ["협력사(주)s1", "", "", "", "", "", ""],
                             ["협력사", "", "", "", "", "", ""]], "apply": True},
    {"kind": "sup", "rows": [[f"메모 {k + 1}"] for k in range(14)] + [SUP_HEAD] + SUP_ROWS[3:6], "apply": True},     # 제목행이 꼭 15번째 줄 (찾는 끝)
    {"kind": "sup", "rows": [[f"메모 {k + 1}"] for k in range(15)] + [SUP_HEAD] + SUP_ROWS[3:6], "apply": True},     # 16번째 줄 — 찾지 못함
    {"kind": "part", "rows": [["품번", "업체코드", "업체명"], ["QP-1", "N8", "새회사8"], ["NEW-9", "N8", ""]], "apply": True},   # 코드 · 이름이 다 있는 새 협력사
]
MI_EMPTY = [{"kind": "part", "rows": PART_ROWS[:6] + [["NEW-1", "신규부품", "Z1", "N-9", "신업체", "1e3", "", "", ""]], "apply": True},
            {"kind": "sup", "rows": SUP_ROWS[:8], "apply": True}]

MES_ROWS = [["레벨", "선택", "품목유형", "조달구분", "차종", "품번", "", "품명", "", "소요단위", "U/S"],
            ["0", "", "완제품", "생산", "A1", "FG-100", "", "프론트 모듈", "", "EA", "1"],
            ["1", "", "반제품", "생산", "A1", "SA-1", "", "서브", "", "EA", "2"],
            ["2", "", "원자재", "구매", "", "QP-1", "", "부품1", "", "EA", "3"],
            ["2", "", "원자재", "구매", "", "QP-2", "", "부품2", "", "EA", "0.5"],
            ["1", "", "원자재", "구매", "", "QP-3", "", "부품3", "", "EA", "1,000"],
            ["3", "", "", "", "", "DEEP", "", "", "", "", ""],
            ["", "", "", "", "", "", "", "", "", "", ""],
            ["0", "", "완제품", "", "B2", "FG-1", "", "", "", "EA", "1"],
            ["1", "", "", "", "", "QP-4", "", "", "", "EA", "abc"],
            ["Lv.1", "", "", "", "", "QP-5", "", "", "", "", "2"],
            ["x", "", "", "", "", "QP-6", "", "", "", "", "2"],
            ["1", "", "", "", "", "", "", "품번없음", "", "", "2"]]
NOROOT = [MES_ROWS[0]] + [["1", "", "", "", "", "QP-7", "", "", "", "", "1"], ["2", "", "", "", "", "QP-8", "", "", "", "", "1"]] + MES_ROWS[1:4]
ONE = [["모품번", "모품명", "자품번", "자품명", "소요량", "차종", "적용일"],
       ["FG-1", "제품 새이름", "QP-1", "부품1", "2", "A1", "2026-03-01"], ["", "", "QP-2", "", "1", "", ""], ["", "", "QP-1", "", "3", "", ""],
       ["", "", "QP-3", "", "", "", ""], ["FG-1", "", "FG-1", "", "1", "", ""], ["FG-500", "", "QP-1", "", "1.5", "", ""], ["FG-500", "", "QP-1", "", "x", "", ""],
       ["300", "", "QP-9", "", "1", "", ""], ["20", "숫자", "QP-9", "", "1", "C", ""]]
META = [["차종", "품번", "품명", "적용일자"], ["A1", "FG-1", "제품 하나", "2026-05-01"], ["", "FG-2", "", "2026-06-01"], ["B9", "FG-NEW", "새 제품", ""],
        ["", "", "이름만", ""], ["", "FG-2", "두 번째", ""]]
WITH_FG = [["레벨", "모품번", "모품명", "자품번", "자품명", "U/S"], ["1", "FG-A", "에이", "QP-1", "", "1"], ["2", "", "", "QP-2", "", "2"],
           ["1", "FG-B", "비", "QP-3", "", "1"], ["0", "FG-C", "", "FG-C0", "씨", ""], ["1", "", "", "QP-4", "", "1"], ["1", "FG-C", "", "QP-5", "", "1"]]
BI = [
    {"rows": MES_ROWS, "apply": True},
    {"rows": MES_ROWS, "mode": "all", "apply": True},
    {"rows": NOROOT, "apply": True},
    {"rows": ONE, "name": "정전개.csv", "apply": True},
    {"rows": ONE, "mode": "all", "apply": True},
    {"rows": META, "apply": True},
    {"rows": WITH_FG, "apply": True},
    {"rows": MES_ROWS, "set": [["partNo", None]], "apply": True},
    {"rows": MES_ROWS, "set": [["level", None]], "apply": True},
    {"rows": MES_ROWS, "set": [["level", None], ["fgNo", 7]], "apply": True},
    {"rows": [MES_ROWS[0]], "apply": True},
    {"rows": [MES_ROWS[0], ["1", "", "", "", "", "QP-1", "", "", "", "", "1"]], "apply": True},
    {"rows": [["품번", "x"], ["", ""], ["a", ""]], "apply": True},
    {"rows": [MES_ROWS[0], ["00", "", "", "", "", "FG-Z", "", "", "", "", ""], ["01", "", "", "", "", "QP-1", "", "", "", "", "2"],
              ["02", "", "", "", "", "QP-2", "", "", "", "", "3"], ["10", "", "", "", "", "QP-3", "", "", "", "", "1"]], "apply": True},
    {"rows": [["레벨", "모품명", "자품번", "자품명", "U/S"], ["0", "제품 이름", "FG-Y", "", ""], ["1", "", "QP-1", "", "2"]], "apply": True},
    {"rows": [MES_ROWS[0], ["0", "", "", "", "", "FG-M1", "", "", "", "", ""], ["1", "", "", "", "", "QP-9", "", "", "", "", "1"]], "apply": True},
]
BI_EMPTY = [{"rows": MES_ROWS, "apply": True}, {"rows": META, "apply": True}]

VIEW = [
    {}, {"sel": "FG-2"}, {"sel": "FG-M1"}, {"sel": "없는것"}, {"q": "qp-1"}, {"q": "  QP-1   A1 "}, {"q": "m1 부품1", "sel": "FG-M1"}, {"q": "없는말"},
    {"col": [["FG-M1", 906]]}, {"col": [["FG-M1", 907], ["FG-M1", 909]]}, {"col": [["FG-M1", 906], ["FG-M1", 906]]}, {"col": [["FG-M1", 907], ["FG-M1", 906]]},
    {"fold": ["FG-M1", True]}, {"fold": ["FG-M1", False], "col": [["FG-M1", 906]]}, {"q": "pm"}, {"sel": "FG-9"}, {"sel": "100"},
    {"sel": "FG-T1"}, {"sel": "FG-T1", "col": [["FG-T1", 1002]]}, {"fold": ["FG-T1", True]},
]
HELP = {
    "cur": ["", "USD 12", "us$5", "$", "12 달러", "dollar", "EUR", "€", "유로", "CNY", "rmb", "35元", "위안", "人民币", "JPY", "100円", "엔", "MXN", "peso",
            "페소", "INR", "₹", "루피", "VND", "₫", "동", "5000동", "동해", "KRW", "₩", "원", "1만원", "GBP", "usd eur", None, 12],
    "price": [["12.5", ""], ["USD 12.5", ""], ["$12.5", "KRW"], ["1,234.5", "eur"], ["", "USD"], ["abc", ""], ["1.2.3", ""], ["-", ""], ["-5", ""],
              ["5-", ""], [".5", ""], ["5.", ""], ["1e3", ""], ["12", "GBP"], ["12", "  "], ["0", ""], ["-0", ""], [None, None], [12, ""],
              ["₩1,000원", ""], ["100", "￦"]],
    "safety": ["", "안전-S", "법규-R", "중요-C", "해당없음", "기타특성", "안전", "s", "S", "SC", "S-1", "S1", "s c", "법규", "R", "r/1", "RX", "중요", "C", "CC", "c-",
               "CX", "없음", "-", "N", "no", "na", "x", "  안전  ", None],
    "country": ["", "KR", "kr: 한국", "KOR", "KR1", "한국", "대한민국", "중국 상해", "  us  ", "미국", "U", "베트남", "vn", "슬로바키아", "체코슬로바키아", "모름", None],
    "region": ["", "국내", "국외", "해외", "OUT", "out", "in", "IN", "INDIA", "domestic", "local", "import", "overseas", "foreign", "모름", "국내외", "  in  ", "IN/OUT", "국내 해외",
               "local import"],
    "keys": ["81842-BE110", "81842 be110", "８１８４２－ＢＥ１１０", "a_b.c·d", "a‐b–c—d―e", "  가  나  ", "Ａｂｃ", None, 12, "ß", "ｶﾞ"],
    "near": [["81842-BE100", "81842-BE110"], ["81842-BE100", "81842-BE111"], ["81842-BE100", "81842-BF111"], ["81842-BE100", "81842-BE100"],
             ["8184-BE10", "8185-BE10"], ["ABCDE1", "ABCDE2"], ["ABCD1", "ABCD2"], ["", "A"], ["abcde-12", "ABCDE 13"], ["abcdef", "abcdefg"]],
    "role": ["", "품질", "품질팀장", "QA", "qc팀", "SQE", "quality manager", "영업", "Sales", "account", "SCM", "구매", "purchasing", "logistics",
             "물류", "supply", "planner", "개발", "R&D", "engineer", "설계", "생산", "공장", "plant", "production", "대표", "CEO", "사장", "총무", None],
    "bomq": ["", None, 0, 1, "2", 1.23456, 1.23455, 0.00005, 0.00004, 2.00005, -1.5, "abc", "1e3", 1e21, 123456789.123456, 0.1 + 0.2, True, -0.00001],
    "heads": [SUP_HEAD, PART_HEAD, MES_ROWS[0], ONE[0], META[0], WITH_FG[0],
              ["Vendor Name", "Vendor Code", "Country", "Contact", "Phone", "Mail", "Dept"],
              ["자재코드", "자재명", "Maker", "Price", "Currency", "Safety"],
              ["Part No", "Part Name", "Supplier Code", "Supplier", "Unit Price", "Cur.", "CC/SC", "Make/Buy", "Vehicle"],
              ["부품명", "부품번호", "상위품번", "상위품명", "투입품번", "투입품명", "LEVEL", "QTY", "UOM", "적용일자", "TYPE"],
              ["구분", "국내", "code", "name", "part", "curr", "cur.", "us", "date", "일자", "lv1", "depth", "QPA"],
              ["", "  ", "  협 력 사  ", "E - Mail", "업체 번호"]],
}


def plan(recs: list[dict], big: bool) -> dict:
    if not big:
        return {"mi": MI_EMPTY, "bi": BI_EMPTY, "view": [{}], "clear": []}
    return {"help": HELP, "mi": MI, "bi": BI, "view": VIEW, "clear": [True, False]}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    sets = [("기준", ex, plan(ex, True)), ("빈", empty(base), plan(empty(base), False))]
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
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [copy.deepcopy(recs), o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "master2_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "sets": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in s["out"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
