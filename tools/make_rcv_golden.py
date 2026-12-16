"""입고 가져오기 · 입력 · 내보내기 골든 (6단계-다2) — v6.1 의 readXlsx · parseCSV · decodeText · sheetFile (파일 읽기),
openRcvLineImport · rlSet · rlRender · rlApply (입고 내역 가져오기), openRcvImport · riSet · riRenderMap · riPreview · riCommit
(월별 입고수량 가져오기), editReceipts (직접 입력 · 수정), rcvLinesCard (입고 내역 표), exportSupCSV · exportRcvLinesCSV · 양식 내려받기
(xlsx 바이트) 의 결과를 적는다 (qis-desktop v6.1.0 · 크롬 · openpyxl 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_rcv_golden.py /경로/qis-desktop

견본 파일은 이 도구가 만든다 (openpyxl 로 만든 xlsx · 손으로 짠 xlsx (공유 문자열 · 읽는 소리 · inlineStr · 참/거짓 · 오류 칸 ·
r 없는 행 · 칸 · 절대 경로 관계 · 숫자 시트 이름 · 같은 시트 이름 · 접두어 이름공간) · CSV (UTF-8 BOM · CP949 · 탭) · 붙여넣기 글).
파일 바이트는 골든에 같이 적어 시험이 같은 바이트를 읽는다 (시험에는 openpyxl 이 필요 없음).
결과: tests/golden/rcv_v61.json
"""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PORT = 8806
NOW = golden_data.TODAY + "T09:00:00.000Z"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEAD = "선택\t사업장\t협력사\t거래명세서번호\t순번\t입고일자\t검사번호\t차종\t품번\t품명\t입고량\t단위\t판정\t검사자\t비고\t관리자확인\t확인일자"


# ---- 견본 파일 ----
FIXED_DT = (2026, 1, 1, 0, 0, 0)      # zip 안 파일 날짜를 고정 — 다시 만들어도 같은 바이트


def zipx(files: dict, deflate: bool = True) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items():
            zi = zipfile.ZipInfo(n, date_time=FIXED_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, d.encode("utf-8") if isinstance(d, str) else d)
    return b.getvalue()


def hand_xlsx(deflate: bool = True) -> bytes:
    """손으로 짠 xlsx — 읽기 규칙의 구석을 고루."""
    wb = (f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
          '<sheet name="원본" sheetId="1" r:id="rId1"/><sheet name="10" sheetId="2" r:id="rId2"/><sheet name="2" sheetId="3" r:id="rId3"/>'
          '<sheet name="없는시트" sheetId="4" r:id="rId9"/><sheet name="데이터" sheetId="5" r:id="rId4"/><sheet name="데이터" sheetId="8" r:id="rId5"/>'
          '<sheet sheetId="6" r:id="rId3"/><sheet name="관계 없음" sheetId="7"/></sheets></workbook>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="/xl/worksheets/s2.xml"/>'
            '<Relationship Id="rId3" Target="worksheets/sheet3.xml"/><Relationship Id="rId4" Target="worksheets/sheet4.xml"/>'
            '<Relationship Id="rId5" Target="worksheets/sheet5.xml"/></Relationships>')
    ss = (f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{MAIN}"><si><t>협력사</t></si>'
          '<si><r><t>대성</t></r><r><rPr><b/></rPr><t xml:space="preserve"> 정밀</t></r></si>'
          '<si><t>漢字</t><rPh sb="0" eb="2"><t>かんじ</t></rPh></si><si><t/></si><si><t>a&amp;b&lt;c "q"</t></si>'
          '<si><t xml:space="preserve">  앞뒤 공백  </t></si><si><t>두 줄\n둘째</t></si></sst>')
    s1 = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData>'
          '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>월</t></is></c><c r="C1" t="str"><v>수량</v></c></row>'
          '<row r="3"><c r="A3" t="s"><v>1</v></c><c r="C3"><v>1.5E3</v></c><c r="D3" t="b"><v>1</v></c><c r="E3" t="b"><v>0</v></c>'
          '<c r="F3" t="e"><v>#DIV/0!</v></c></row>'
          '<row><c t="s"><v>2</v></c><c><v>45992</v></c><c/><c t="n"><v></v></c><c t="d"><v>2026-12-01T00:00:00</v></c></row>'
          '<row r="2"><c r="B2" t="s"><v>99</v></c><c r="a2"><v>5</v></c><c r="AA2"><v>-0.5</v></c><c r="C2" t="s"><v></v></c></row>'
          '<row r="0"><c r="A0"><v>7</v></c></row><row r="-2"><c r="A1"><v>8</v></c></row>'
          '<row r="6x"><c r="B6"><v>abc</v></c><c r="C6"><v> 12 </v></c><c r="D6"><v>0x1F</v></c><c r="E6"><v>1e400</v></c>'
          '<c r="F6" t="s"><v>1.0</v></c><c r="G6" t="s"><v>4</v></c><c r="H6" t="s"><v>5</v></c><c r="I6" t="s"><v>6</v></c>'
          '<c r="J6"><v>0.1</v></c><c r="K6"><v>1E-7</v></c><c r="L6"><v>123456789012345678901234</v></c><c r="M6"><v>-0</v></c></row>'
          '<row r="8"><c r="C8"><f>SUM(C3:C6)</f></c><c r="D8" t="str"><f>A1</f><v>협력사</v></c><c r="E8" t="s"><v>-1</v></c></row>'
          '</sheetData></worksheet>')
    s2 = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData/></worksheet>'
    s3 = (f'<?xml version="1.0" encoding="UTF-8"?><x:worksheet xmlns:x="{MAIN}"><x:sheetData><x:row r="1"><x:c r="A1" t="inlineStr"><x:is>'
          '<x:r><x:t>앞</x:t></x:r><x:r><x:t>뒤</x:t></x:r></x:is></x:c><x:c r="B1"><x:v>3</x:v></x:c></x:row>'
          '<x:row r="2"><x:c r="A2"><x:v>4</x:v></x:c></x:row></x:sheetData></x:worksheet>')
    s4 = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData><row r="1"><c r="B1"><v>9</v></c></row></sheetData></worksheet>'
    s5 = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData><row r="2"><c r="A2" t="inlineStr"><is><t>이름</t></is></c></row>'
          '<row r="3"><c r="C3"><v>1</v></c></row></sheetData></worksheet>')
    return zipx({"[Content_Types].xml": "<Types/>", "xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels, "xl/sharedStrings.xml": ss,
                 "xl/worksheets/sheet1.xml": s1, "xl/worksheets/s2.xml": s2, "xl/worksheets/sheet3.xml": s3, "xl/worksheets/sheet4.xml": s4,
                 "xl/worksheets/sheet5.xml": s5, "xl/worksheets/": b""}, deflate)


def opx(sheets: list[tuple[str, list[list]]]) -> bytes:
    """openpyxl 로 만든 xlsx (공유 문자열 · 날짜 서식 숫자 · 참/거짓 · 수식)."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets:
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.properties.created = wb.properties.modified = datetime(2026, 1, 1)
    b = io.BytesIO()
    wb.save(b)
    with zipfile.ZipFile(io.BytesIO(b.getvalue())) as z:          # openpyxl 이 넣는 지금 시각 · zip 날짜를 고정해 다시 묶음
        files = {i.filename: z.read(i) for i in z.infolist()}
    if "docProps/core.xml" in files:                                # 저장할 때 openpyxl 이 modified 를 지금 시각으로 바꿈
        files["docProps/core.xml"] = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", files["docProps/core.xml"])
    return zipx(files)


D = datetime


def mes_rows() -> list[list]:
    """MES 거래명세서현황 — 제목 2줄 뒤에 제목행."""
    h = HEAD.split("\t")
    R = [["거래명세서현황"], [None], h]
    data = [
        ["", "P1: 본사", "DS100: (주)대성정밀", "DOC-1", 1, D(2026, 12, 1), "IN-001", "A1", "QP-1", "부품1", 1200, "EA: 개별", "G: 합격", "홍길동", "", "Y", "2026-12-05"],
        ["", "P1: 본사", "대성", "DOC-1", 2, "2026.12.02", "", "A1", "RP-100", "브래킷", "1,500", "KG", "B: 불합격", "김검사", "외관", "", D(2026, 12, 6)],
        ["", "본사", "(주) 한일 스프링", "DOC-2", 10, "12/3", "IN-003", "B2", "QP-2", "", "2,000 EA", "", "NG", "", "", "N", "2026-13-01"],
        ["", "", "ALPHA TECH", "가-10", "", 46360, "IN-004", "", "QP-3", "스프링", 300, "EA", "특채", "", "비고\n줄", "", ""],
        ["", "", "미등록상사", "DOC-3", 1, "2026-12-04", "IN-005", "", "QP-4", "", 50, "", "OK", "", "", "", ""],
        ["", "", "", "DOC-3", 2, "2026-12-04", "", "", "QP-5", "", 60, "", "Pass", "", "", "", ""],
        ["", "", "", "DOC-3", 3, "2026-12-04", "", "", "ZZ-999", "", 70, "", "보류", "", "", "", ""],
        ["", "", "대성", "DOC-4", 1, "2026-02-30", "IN-006", "", "QP-6", "", 10, "", "", "", "", "", ""],
        ["", "", "대성", "DOC-4", 2, "", "IN-007", "", "QP-6", "", 10, "", "", "", "", "", ""],
        ["", "", "대성", "DOC-4", 3, "2026-12-07", "IN-008", "", "QP-6", "", 0, "", "", "", "", "", ""],
        ["", "", "대성", "DOC-4", 4, "2026-12-07", "IN-009", "", "QP-6", "", "abc", "", "", "", "", "", ""],
        ["", "", "대성", "DOC-4", 5, "2026-12-07", "IN-010", "", "QP-6", "", -5, "", "N", "", "", "", ""],
        ["", "", "DS100: (주)대성정밀", "DOC-1", 1, D(2026, 11, 28), "IN-001", "A1", "QP-1", "부품1 (다시)", 1300, "EA", "G: 합격", "", "", "", ""],
        ["", "", "al-01", "DOC-5", 1, "2026-11-30", "", "", "", "품번 없음", 10, "", "", "", "", "", ""],
        ["", "", "  ", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
        ["", "", "V-200", "DOC-6", "02", "20261201", "", "", "QP-7", "", 1.5, "", "reject", "", "", "", 46361],
        ["", "", "㈜서울금속", "DOC-6", "1", "26.12.2", "", "", "QP-8", "", "1e3", "", "조건부", "", "", "", ""],
        ["", "", "미등록상사", "DOC-7", 1, "2026-12-08", "IN-011", "", "QP-9", "", 5, "", "", "", "", "", ""],
        ["", "", "미등록상사", "DOC-8", 1, "2026-12-09", "IN-012", "", "ZZ-100", "", 5, "", "", "", "", "", ""],
        ["", "", "X1: 새상사", "DOC-8", 2, "2026-12-09", "", "", "ZZ-101", "", 6, "", "", "", "", "", ""],
        ["", "", "협력사S1", "DOC-8", 3, "2026-12-09", "", "", "ZZ-102", "", 7, "", "", "", "", "", ""],
    ]
    return R + data


def mes_xlsx() -> bytes:
    return opx([("표지", [["입고 내역"]]), ("거래명세서현황", mes_rows()), ("빈 시트", [])])


def mes_paste() -> str:
    lines = [HEAD]
    for r in mes_rows()[3:9]:
        lines.append("\t".join("" if c is None else c.strftime("%Y-%m-%d") if isinstance(c, datetime) else str(c).replace("\n", " ") for c in r))
    return "\n".join(lines) + "\n"


MANY = "협력사\t품번\t입고일\t수량\t검사번호\n" + "".join(f"상사{k}\tZZ-{k}\t2026-12-0{1 + k}\t{k + 1}\tM-{k}\n" for k in range(8)) + "상사0\tZZ-9\t2026-12-01\t1\tM-9\n"


def rl_csv_cp949() -> bytes:
    t = "협력사 코드,입고일,부품번호,입고수량,판정 결과,검사no\r\nDS100,2026-12-10,QP-10,\"1,000\",합격,K-1\r\nS2,2026-12-11,QP-11,20,불합격,K-2\r\n,2026-12-12,QP-12,5,,K-3\r\n"
    return t.encode("cp949")


def ri_detail_xlsx() -> bytes:
    rows = [["입고 실적"], ["입고일자", "협력사", "품번", "수량", "비고"],
            [D(2026, 10, 3), "(주)대성정밀", "RP-100", 100, ""], [D(2026, 10, 20), "대성정밀", "RP-100", 50, ""],
            ["2026-11-02", "한일스프링", "QP-2", "1,200", ""], ["2026.11.15", "  한일스프링 ", "QP-2", 300, ""],
            ["2026-11-05", "", "QP-3", 70, "협력사 없음 → 품번"], ["2026-11-06", "", "ZZ-1", 80, "모르는 품번"],
            ["2026-11-07", "새상사", "", 90, ""], ["", "한일스프링", "", 10, "날짜 없음"], ["2026-02-30", "한일스프링", "", 10, "없는 날짜"],
            ["2026-11-08", "한일스프링", "", 0, "수량 0"], ["2026-11-09", "협력사s1", "", 5, ""], ["2026-11-09", "협력사S1", "", 6, ""],
            [None, None, None, None, None], ["2026-12-01", "Alpha Tech", "", 1.25, ""]]
    return opx([("Sheet1", rows)])


def ri_month_csv() -> bytes:
    t = ("﻿협력사,월,입고수량\r\n(주)대성정밀,2026-09,12000\r\n한일스프링,2026.10,8000\r\n한일스프링,26년 11월,\"9,000\"\r\n"
         "Alpha Tech,9월,100\r\n새상사,2026-09,50\r\n협력사s2,abc,10\r\n협력사s3,2026-13,10\r\n협력사s4,2026-11,20\r\n협력사s4,2026-11,30\r\n협력사s4,2026-10,5\r\n,,\r\n")
    return t.encode("utf-8")


def ri_wide_xlsx() -> bytes:
    h = ["업체명"] + [f"{m}월" for m in range(1, 13)] + ["합계"]
    rows = [["2026 입고 (가로형)"], h,
            ["(주)대성정밀"] + [100 * m for m in range(1, 13)] + [7800],
            ["한일스프링", 0, "", "1,000", None, 5, 6, 7, 8, 9, 10, 11, 12, 99],
            ["새상사", 1, 2],
            ["협력사s5"] + [1000] * 12 + [12000]]
    h2 = ["협력사"] + list(range(1, 13))
    rows2 = [h2, ["한일스프링"] + [10] * 12, ["협력사s2", 5]]
    h3 = ["거래처", "2026-01", "2026.02", "202603", "26년 4월", 46327]
    rows3 = [h3, ["협력사s3", 1, 2, 3, 4, 5]]
    return opx([("월별", rows), ("숫자 제목", rows2), ("연월 제목", rows3)])


def ri_code_csv() -> bytes:
    return "협력사코드\t년월\t수량\nDS100\t202611\t10\nds100\t202612\t20\nV-200\t2026/11\t5\nnope\t202611\t3\n".encode()


def ri_part_xlsx() -> bytes:
    rows = [["자재번호", "전기일", "입고량"], ["QP-1", 46330, 10], ["QP-1", 46331, 20], ["QP-2", "2026-11-03", 5], ["ZZ-9", "2026-11-04", 7],
            ["", "2026-11-05", 9], [46000, "2026-11-06", 3]]
    return opx([("자재", rows)])


FILES: dict[str, bytes] = {}


def files() -> dict[str, bytes]:
    if not FILES:
        FILES.update({
            "손_xlsx.xlsx": hand_xlsx(), "손_저장.xlsx": hand_xlsx(False), "거래명세서현황.xlsx": mes_xlsx(), "입고_cp949.csv": rl_csv_cp949(),
            "입고상세.xlsx": ri_detail_xlsx(), "월합계.csv": ri_month_csv(), "가로형.xlsx": ri_wide_xlsx(), "코드.txt": ri_code_csv(),
            "품번.XLSX": ri_part_xlsx(), "적음.csv": "협력사,월,수량\n".encode(),
            "망가짐.xlsx": b"PK\x03\x04 not really a zip", "글.xlsx": "협력사,월\n".encode(), "통합문서없음.xlsx": zipx({"a.txt": "x"}),
            "구버전.xls": b"\xd0\xcf\x11\xe0", "빈.csv": b"", "bom2.csv": "﻿﻿협력사,월,입고수량\r\nA,2026-01,1\r\n".encode(),
            "탭따옴표.csv": 'a\t"b\tc"\t"줄\n바꿈"\r\n"x""y"\t2\t\r\n\r\n  \t \n마지막'.encode(),
            "깨진utf8.csv": b"\xc7\xd1\xc0\xcf,\xbf\xf9\n\xff\xfe,1\n",
        })
    return FILES


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


# ---- 브라우저에서 돌리는 것 ----
JS = r"""async ([recs, F, opts]) => {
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
  const bytes = (b) => Uint8Array.from(atob(b), (c) => c.charCodeAt(0));
  const file = (n) => new File([bytes(F[n])], n);
  const T = (e) => (e ? e.textContent.replace(/\s+/g, ' ').trim() : '');
  const ln = (el) => {
    if (!el) return [];
    const x = document.createElement('div');
    x.innerHTML = el.innerHTML.replace(/<br>/g, '\n');
    return x.textContent.split('\n').map((s) => s.replace(/\s+/g, ' ').trim()).filter(Boolean);
  };
  const bgs = (el) => [...el.querySelectorAll('span.bg, a.bg')].map((s) => [s.className.replace(/^bg ?/, ''), s.textContent.trim()]);
  const cell = (v) => (typeof v === 'number' ? ['n', String(v)] : v);
  const sheetsOut = (sh) => Object.keys(sh).map((k) => [k, sh[k].map((r) => r.map(cell))]);
  let toastMsg = [], seq = 0, asked = [], answers = [], offers = [], uids = [], dl = [];
  window.fetch = () => new Promise(() => {});
  save = () => {};
  render = () => {};
  toast = (m) => { toastMsg.push(String(m)); };
  takeSnap = async () => null;
  offerUndo = (s, m) => { offers.push(['되돌리기', String(m)]); };
  download = (n, b) => { dl.push([n, b]); };
  askConfirm = async (o) => {
    asked.push({ title: o.title || '', msg: o.msg || '', items: (o.items || []).map(String), ok: o.ok || '', note: o.note || '' });
    return answers.length ? answers.shift() : true;
  };
  const R0 = Math.random;
  Math.random = () => { seq += 1; const r = (seq * 0.0137) % 1; uids.push(Date.now().toString(36) + r.toString(36).slice(2, 9)); return r; };
  const strip = (x) => JSON.parse(JSON.stringify(x));
  const K = ['suppliers', 'receipts'];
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
  const out = { read: [], rl: [], ri: [], edit: [], card: [], exp: [], fn: {} };
  if (opts.fn) {
    fresh();
    const F = opts.fn, sp = (s) => (s ? s.id : null);
    out.fn = { dates: F.dates.map((v) => [v, parseDateAny(v)]), months: F.months.map(([v, y]) => [v, y, parseMonthAny(v, y)]),
      normh: F.normh.map((v) => [v, normH(v)]), numc: F.numc.map((v) => [v, cell(numC(v))]), verdict: F.verdict.map((v) => [v, rlVerdict(v)]),
      unit: F.unit.map((v) => [v, rlUnit(v)]), code: F.code.map((v) => [v, rlCode(v)]), supfind: F.supfind.map((v) => [v, sp(supFind(v))]),
      findsup: F.findsup.map(([n, c]) => [n, c, sp(findSupplier(n, c))]),
      automap: F.automap.map(([h, y]) => { ri.year = y; return [h, y, rcvAutoMap(h)]; }), rlmap: F.rlmap.map((h) => [h, rlAutoMap(h)]) };
  }
  // ---- 파일 읽기 ----
  for (const n of opts.read) {
    const o = { name: n };
    try {
      const buf = bytes(F[n]).buffer;
      if (/\.xlsx$/i.test(n)) {
        const sh = await readXlsx(buf), names = Object.keys(sh);
        o.sheets = sheetsOut(sh);
        o.first = names.find((k) => sh[k].length > 1) || names[0] || null;
      } else if (/\.xls$/i.test(n)) o.err = 'xls';
      else { const t = decodeText(buf); o.text = t; o.csv = parseCSV(t); o.rows = parseRows(t); }
    } catch (e) { o.err = String(e.message); }
    out.read.push(o);
  }
  // ---- 입고 내역 가져오기 ----
  const rlView = () => {
    const m = $('#rlMap');
    const ban = m.querySelector('.help, .banner');
    const sel = m.querySelector('select');
    const tb = m.querySelector('tbody');
    return { rl: { hdr: rl.hdr, map: strip(rl.map), name: rl.name, n: rl.rows.length },
      head: sel ? [...sel.options].slice(1).map((o) => o.textContent) : [],
      sels: [...m.querySelectorAll('select')].map((s) => s.value),
      cls: ban ? ban.className : '', lines: ban ? ln(ban) : ln(m),
      cols: [...m.querySelectorAll('thead th')].map((t) => T(t)),
      rows: tb ? [...tb.querySelectorAll('tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => [T(td), bgs(td), td.querySelector('span[style]') ? 'bad' : ''])) : [],
      more: T(m.querySelector('.tw + .muted')), sheet: T($('#rlSheet')), sheetOpts: [...$('#rlSheet').querySelectorAll('option')].map((o) => [o.textContent, o.selected]) };
  };
  for (const c of opts.rl) {
    fresh(); begin(c.ans);
    openRcvLineImport();
    const s0 = snap();
    if (c.file) await rlFile(file(c.file));
    if (c.sheet) rlSet(rl.sheets[c.sheet], c.file);
    if (c.paste != null) { $('#rlPaste').value = c.paste; rlSet(parseRows(c.paste), '붙여넣기'); }
    for (const [k, v] of c.map || []) { if (v === null) delete rl.map[k]; else rl.map[k] = v; }
    rl.addSup = !!c.addSup;
    if ((c.map || c.addSup) && $('#rlMap').querySelector('select')) rlRender();
    const view = rlView();
    let ap = null;
    const t0 = [...toastMsg];
    if (c.apply) {
      toastMsg = [];
      await rlApply();
      ap = { toast: toastMsg, offers, uids, changes: diff(s0) };
    }
    out.rl.push({ c, view, toast0: t0, ap });
  }
  // ---- 월별 입고수량 가져오기 ----
  const riView = () => {
    const f = $('#mf'), b = $('#mfoot .p'), p = $('#riPrev');
    return { ri: { hdr: ri.hdr, map: [...ri.map], name: ri.name, year: ri.year, n: ri.rows.length },
      name: $('#riName').textContent, sheet: T($('#riSheet')), sheetOpts: [...$('#riSheet').querySelectorAll('option')].map((o) => [o.textContent, o.selected]),
      mapHead: T($('#riMap .sec')),
      cols: [...$('#riMap').querySelectorAll('label')].map((l) => { const s = l.querySelector('select');
        return [l.firstChild.textContent, s.value, [...s.options].map((o) => [o.value, o.textContent])]; }),
      banner: T(p.querySelector('.banner')), badges: bgs(p.querySelector('.row') || document.createElement('div')),
      src: T(p.querySelector('.row .muted')),
      rows: [...p.querySelectorAll('tbody tr')].map((tr) => [[...tr.querySelectorAll('td')].map((td) => T(td)), tr.getAttribute('style') || '', bgs(tr)]),
      btn: [b.textContent, b.disabled], defMonth: f.defMonth.value, years: [...f.year.options].map((o) => o.value) };
  };
  for (const c of opts.ri) {
    fresh(); begin(c.ans);
    openRcvImport();
    const f = $('#mf');
    const s0 = snap();
    if (c.year) { f.year.value = c.year; ri.year = c.year; }
    if (c.defMonth != null) f.defMonth.value = c.defMonth;
    if (c.mode) f.mode.value = c.mode;
    f.addSup.checked = !!c.addSup;
    if (c.file) await riFile(file(c.file));
    if (c.sheet) riSet(ri.sheets[c.sheet], c.file);
    if (c.paste != null) riSet(parseCSV(c.paste), '붙여넣기');
    for (const [i, v] of c.map || []) ri.map[i] = v;
    if ((c.map || []).length) { riRenderMap(); riPreview(); }
    const view = riView();
    let cm = null;
    const t0 = [...toastMsg];
    if (c.commit) {
      toastMsg = [];
      await riCommit();
      cm = { asked, offers, uids, changes: diff(s0), toast: toastMsg, open: $('#modal').classList.contains('on') };
    }
    out.ri.push({ c, view, toast0: t0, cm });
  }
  // ---- 직접 입력 · 수정 ----
  for (const c of opts.edit) {
    fresh(); begin(c.ans);
    const s0 = snap();
    editReceipts(c.month);
    const f = $('#mf');
    const rows = [...$('#mbody').querySelectorAll('tbody tr')].map((tr) => { const tds = [...tr.querySelectorAll('td')]; const i = tr.querySelector('input');
      return tds.length === 1 ? { empty: T(tds[0]) } : { cells: tds.map((td) => T(td)), input: i ? [i.name, i.value] : null, badges: bgs(tr), tip: tds[2] ? tds[2].title : '' }; });
    const month = f.month.value;
    if (c.setMonth != null) f.month.value = c.setMonth;
    for (const [sid, v] of Object.entries(c.vals || {})) { const i = f['r_' + sid]; if (i) i.value = v; }
    const vals = Object.fromEntries([...f.querySelectorAll('input[name^="r_"]')].map((i) => [i.name.slice(2), i.value]));
    let sv = null;
    if (c.save) {
      await $('#mfoot .p').onclick();
      sv = { asked, toast: toastMsg, uids, changes: diff(s0), open: $('#modal').classList.contains('on') };
    }
    out.edit.push({ c, month, title: $('#mt').textContent, help: T($('#mbody .help')), rows, vals, sv });
  }
  // ---- 입고 내역 표 ----
  for (const f of opts.card) {
    fresh(); begin();
    state.rl = f ? { ...f } : undefined;
    const div = document.createElement('div');
    div.innerHTML = rcvLinesCard();
    const tb = div.querySelector('tbody');
    out.card.push({ f, st: state.rl ? strip(state.rl) : null, sum: T(div.querySelector('summary')), muted: T(div.querySelector('.muted')),
      sels: [...div.querySelectorAll('select')].map((s) => ({ v: s.value, opts: [...s.options].map((o) => [o.value, o.textContent]) })),
      ph: (div.querySelector('input') || {}).placeholder || '',
      head: [...div.querySelectorAll('thead th')].map((t) => T(t)),
      rows: tb ? [...tb.querySelectorAll('tr')].map((tr) => ({ ng: !!tr.getAttribute('style'), cells: [...tr.querySelectorAll('td')].map((td) => T(td)), badges: bgs(tr),
        link: (tr.querySelector('a.bg') || {}).textContent || '' })) : [],
      more: T(div.querySelector('details > .muted')) });
  }
  // ---- 엑셀 내보내기 ----
  for (const e of opts.exp) {
    fresh(); begin();
    if (e.kind === 'sup') { state.supFrom = e.from; state.supTo = e.to; exportSupCSV(); }
    else if (e.kind === 'lines') exportRcvLinesCSV();
    else { openRcvImport(); [...$('#mf').querySelectorAll('button')].find((b) => b.textContent === '양식 내려받기').click(); }
    const files = [];
    for (const [n, b] of dl) files.push([n, await b64(b)]);
    out.exp.push({ e, files });
  }
  Math.random = R0;
  return out;
}"""


def enrich(recs: list[dict]) -> list[dict]:
    """'입고' 묶음: 협력사 이름 · 코드 · 약어, 입고 내역 줄 (갱신 · 표 · 불량 연결), 월 합계 (덮어쓰기 · 더하기)."""
    recs = copy.deepcopy(recs)
    add = lambda c, i, x: recs.append({"coll": c, "id": i, "rev": 1, "seq": len(recs) + 1, "data": x})  # noqa: E731
    add("suppliers", "sA", {"id": "sA", "name": "(주)대성정밀", "code": "DS100", "short": "대성", "items": "브래킷"})
    add("suppliers", "sB", {"id": "sB", "name": "한일스프링", "code": "", "short": "HIS", "items": "스프링"})
    add("suppliers", "sC", {"id": "sC", "name": "Alpha Tech", "code": "al-01"})
    add("suppliers", "sD", {"id": "sD", "name": "㈜ 서울금속", "code": "V-200", "items": "<b>판재</b>"})
    add("suppliers", "sE", {"id": "sE", "name": "한일 스프링", "code": "HI-2"})
    add("parts", "pR1", {"id": "pR1", "partNo": "RP-100", "name": "브래킷", "supplierId": "sA"})
    add("parts", "pR2", {"id": "pR2", "partNo": "RP-200", "name": "협력사 없음", "supplierId": ""})
    lines = [
        ("L1", "sA", "2026-11-20", "DOC-0", "1", "IN-001", "QP-1", 500, "합격"),
        ("L2", "sA", "2026-11-21", "DOC-0", "2", "", "RP-100", "1,000", "불합격"),
        ("L3", "sB", "2026-12-02", "DOC-1", "2", "", "QP-2", 40, "특채"),
        ("L4", "sC", "2026-12-03", "가-10", "", "", "QP-3", 30, ""),
        ("L5", "s1", "2026-12-03", "B-2", "10", "", "QP-4", 7, "합격"),
        ("L6", "s1", "2026-12-03", "B-2", "9", "", "QP-5", 8, "합격"),
        ("L7", "s1", "2026-12-03", "a-2", "", "", "QP-6", 9, "합격"),
        ("L8", "sZ", "2026-10-01", "", "", "IN-X", "QP-7", 1, "합격"),
    ]
    for i, sid, d, doc, sq, ins, pn, q, v in lines:
        add("receipts", i, {"id": i, "kind": "line", "supplierId": sid, "month": d[:7], "date": d, "docNo": doc, "seq": sq, "inspNo": ins,
                            "model": "A1", "partNo": pn, "partName": "품명 " + pn, "qty": q, "unit": "EA", "verdict": v, "inspector": "홍길동",
                            "src": "옛 파일.xlsx", "createdAt": "2026-11-01T00:00:00Z"})
    add("receipts", "L9", {"id": "L9", "kind": "line", "supplierId": "sB", "month": "2026-12", "partNo": "QP-2", "qty": 3})
    # 월 합계 (같은 달 두 줄 — 덮어쓰면 하나만 남음)
    add("receipts", "M1", {"id": "M1", "supplierId": "sA", "month": "2026-09", "qty": 11000})
    add("receipts", "M2", {"id": "M2", "supplierId": "sB", "month": "2026-10", "qty": 3000})
    add("receipts", "M3", {"id": "M3", "supplierId": "sB", "month": "2026-10", "qty": "2,000"})
    add("receipts", "M4", {"id": "M4", "supplierId": "sC", "month": "2026-09", "qty": 100})
    add("receipts", "M5", {"id": "M5", "supplierId": "sD", "month": "2026-11", "qty": 5})
    dfs = [r for r in recs if r["coll"] == "defects"]
    dfs[0]["data"]["rcvId"] = "L2"
    dfs[1]["data"]["rcvId"] = "L2"
    dfs[2]["data"]["rcvId"] = "L5"
    return recs


def big_lines(recs: list[dict]) -> list[dict]:
    """500줄 넘는 입고 내역 (표의 '500줄 표시')."""
    recs = copy.deepcopy(recs)
    for k in range(520):
        i = f"B{k}"
        recs.append({"coll": "receipts", "id": i, "rev": 1, "seq": len(recs) + 1,
                     "data": {"id": i, "kind": "line", "supplierId": f"s{1 + k % 5}", "month": "2026-12", "date": f"2026-12-{1 + k % 28:02d}",
                              "docNo": f"D{k % 7}", "seq": str(k % 13), "partNo": f"QP-{1 + k % 30}", "qty": k, "verdict": ["합격", "불합격", ""][k % 3]}})
    return recs


def empty(recs: list[dict]) -> list[dict]:
    return [copy.deepcopy(r) for r in recs if r["coll"] not in ("suppliers", "receipts")]


def plan(kind: str) -> dict:
    if kind == "빈":
        return {"read": [], "rl": [{"file": "거래명세서현황.xlsx"}, {"file": "거래명세서현황.xlsx", "addSup": True, "apply": True}],
                "ri": [{"file": "월합계.csv"}, {"file": "월합계.csv", "addSup": True, "commit": True}],
                "edit": [{"month": ""}, {"month": "2026-11", "save": True}], "card": [None],
                "exp": [{"kind": "lines"}, {"kind": "sup", "from": "2026-01-01", "to": "2026-12-15"}]}
    if kind == "많음":
        return {"read": [], "rl": [], "ri": [], "edit": [],
                "card": [{"m": "2026-12", "sup": "", "v": "", "q": ""}, {"m": "all", "sup": "s2", "v": "", "q": ""}], "exp": [{"kind": "lines"}]}
    rl = [
        {"file": "거래명세서현황.xlsx"},
        {"file": "거래명세서현황.xlsx", "apply": True},
        {"file": "거래명세서현황.xlsx", "addSup": True, "apply": True},
        {"file": "거래명세서현황.xlsx", "sheet": "표지"},
        {"file": "거래명세서현황.xlsx", "sheet": "빈 시트"},
        {"file": "거래명세서현황.xlsx", "map": [["sup", None]]},
        {"file": "거래명세서현황.xlsx", "map": [["sup", None], ["supCode", 2]], "apply": True},
        {"file": "거래명세서현황.xlsx", "map": [["date", None], ["qty", None]]},
        {"file": "거래명세서현황.xlsx", "map": [["inspNo", None]], "addSup": True, "apply": True},
        {"file": "거래명세서현황.xlsx", "map": [["qty", 4], ["date", 16]], "apply": True},
        {"file": "입고_cp949.csv", "apply": True},
        {"file": "입고_cp949.csv", "map": [["supCode", 99]], "apply": True},
        {"file": "손_xlsx.xlsx"},
        {"file": "망가짐.xlsx"},
        {"file": "구버전.xls"},
        {"file": "적음.csv"},
        {"paste": mes_paste()},
        {"paste": mes_paste(), "addSup": True, "apply": True},
        {"paste": HEAD + "\n"},
        {"paste": "가\t나\n1\t2\n"},
        {"paste": "", "apply": True},
        {"paste": "협력사\t품번\t입고일\t수량\n대성\tQP-1\t2026-12-01\t5\n대성\tQP-1\t2026-12-01\t6\n"},
        {"paste": MANY},
        {"paste": MANY, "addSup": True, "apply": True},
    ]
    ri = [
        {"file": "입고상세.xlsx"},
        {"file": "입고상세.xlsx", "commit": True},
        {"file": "입고상세.xlsx", "addSup": True, "commit": True},
        {"file": "입고상세.xlsx", "mode": "add", "commit": True},
        {"file": "입고상세.xlsx", "map": [[0, ""]], "defMonth": "2026-08"},
        {"file": "입고상세.xlsx", "map": [[0, ""]], "defMonth": "", "commit": True},
        {"file": "입고상세.xlsx", "map": [[3, ""]]},
        {"file": "입고상세.xlsx", "map": [[1, ""], [2, ""]]},
        {"file": "월합계.csv"},
        {"file": "월합계.csv", "commit": True, "ans": [False]},
        {"file": "월합계.csv", "commit": True, "ans": [True]},
        {"file": "월합계.csv", "addSup": True, "mode": "add", "commit": True},
        {"file": "월합계.csv", "year": "2025", "commit": True},
        {"file": "가로형.xlsx"},
        {"file": "가로형.xlsx", "commit": True},
        {"file": "가로형.xlsx", "addSup": True, "mode": "add", "commit": True},
        {"file": "가로형.xlsx", "year": "2025", "commit": True},
        {"file": "가로형.xlsx", "sheet": "숫자 제목", "commit": True},
        {"file": "가로형.xlsx", "sheet": "숫자 제목", "year": "2025"},
        {"file": "가로형.xlsx", "sheet": "연월 제목", "commit": True},
        {"file": "가로형.xlsx", "map": [[13, "qty"]]},
        {"file": "코드.txt", "commit": True},
        {"file": "품번.XLSX", "commit": True},
        {"file": "품번.XLSX", "addSup": True, "commit": True},
        {"file": "적음.csv"},
        {"file": "망가짐.xlsx"},
        {"file": "손_xlsx.xlsx"},
        {"file": "손_xlsx.xlsx", "sheet": "2"},
        {"paste": "협력사\t월\t수량\n한일스프링\t2026-07\t77\n대성\t2026-07\t1\n", "commit": True},
        {"paste": "협력사,수량\n한일스프링,5\n", "defMonth": "2026-06", "commit": True},
        {"paste": "a,b\n1,2\n"},
    ]
    sids = ["s1", "s2", "sA", "sB", "sC", "sD"]
    edit = [
        {"month": ""}, {"month": "2026-12"}, {"month": "2026-10"}, {"month": "2026-11"}, {"month": "2027-01"},
        {"month": "2026-10", "vals": {"sB": "4500"}, "save": True},
        {"month": "2026-10", "vals": {"sB": ""}, "save": True, "ans": [False]},
        {"month": "2026-10", "vals": {"sB": "", "s1": ""}, "save": True, "ans": [True]},
        {"month": "2026-09", "vals": {"sA": "1,000", "sC": "-5", "sD": "2.5", "s2": "1e3"}, "save": True},
        {"month": "2027-01", "vals": {s: str(100 + k) for k, s in enumerate(sids)}, "save": True},
        {"month": "2026-12", "vals": {}, "save": True},
        {"month": "2026-11", "setMonth": "", "save": True},
    ]
    E = {"m": "all", "sup": "", "v": "", "q": ""}
    card = [None, {**E, "m": ""}, E, {**E, "m": "2026-11"}, {**E, "m": "2099-01"}, {**E, "sup": "sA"}, {**E, "v": "불합격"},
            {**E, "q": "qp"}, {**E, "q": "  품명   QP-1 "}, {**E, "q": "협력사s1"}, {**E, "q": "가-10"}, {**E, "q": "없는말"}, {**E, "sup": "s9"}]
    exp = [{"kind": "sup", "from": "2026-01-01", "to": "2026-12-15"}, {"kind": "sup", "from": "2026-11-01", "to": "2026-11-30"},
           {"kind": "lines"}, {"kind": "tpl"}]
    return {"read": list(files()), "rl": rl, "ri": ri, "edit": edit, "card": card, "exp": exp, "fn": FN}


FN = {
    "dates": [45000, "45000", "45000.5", 45000.99999999, 45000.999999995, "45000.999999995", 45001.0000001, 20000, 20001, 79999, 80000, "20000", "80000", "045000", 20261215, "20261215",
              "2026.3.5", "2026. 3. 5.", "2026년 3월 5일", "2026-3-5 10:00", "26.3.5", "26/3/5", "26.3.5.", "3/5", "3.5", "12-31", "13/1",
              "2026-02-29", "2024-02-29", "2026-02-30", "2026-13-01", "2026-00-10", "2026-01-00", "0050-01-01", "0100-01-01", "0099-12-31",
              "", None, "x", 2026, 0, -45000, " 2026-01-05 ", "２０２６-01-05", "2026/1/5", "20261301", "1e5"],
    "months": [[45000, "2026"], [202609, ""], [202613, ""], [200001, ""], [200000, ""], [209912, ""], [209913, ""], [3, "2026"], [3, ""], [3.5, "2026"],
               [12, "2025"], [13, "2026"], [0, "2026"], ["2026.9", ""], ["2026년 9월", ""], ["2026 - 9월", ""], ["2026-13", ""], ["26-9", ""], ["26년9월", ""],
               ["9월", "2026"], ["9월", ""], ["0월", "2026"], ["13월", "2026"], ["12 월", "2025"], ["202609", ""], ["202613", ""], ["202600", ""],
               ["2026-09-15", ""], ["Sep", "2026"], ["", "2026"], [None, "2026"], ["2026.9.", ""], ["9", "2026"]],
    "normh": ["협력사:", "입고 수량(EA)", "[품번]", "P/N", "Q.T.Y", "a_b-c#d*e", "  ", 12, None, "ＱＴＹ", "Month"],
    "numc": ["1,000", "1,000 EA", "12개", "", "abc", "1e3", "-5", " 7 ", "0x10", "Infinity", "1.5ea", 3, 2.5, None, "١٢"],
    "verdict": ["G: 합격", "B: 불합격", "NG", "ng", "N", "N:불합격", "Nope", "B", "Bad", "OK", "ok", "Pass", "G", "Good", "특채", "조건부 합격",
                "concession", "X: 보류", "보류", "", "  ", "REJECT", "합격(재)", "Ng-1"],
    "unit": ["EA: 개별", "ea: 개별", "KG", " kg : 킬로", "", "1: 하나", "SET"],
    "code": ["G: 합격", "P1: 본사", "본사", "A-1: x", " AB12 : 가 ", "", "가: 나"],
    "supfind": ["DS100", "ds100", "DS100: 아무개", "[DS100] - 아무개", "XX: (주)대성정밀", "대성", "HIS", "his", "Alpha Tech", "alpha tech", "al-01",
                "AL-01", "한일스프링", "한일 스프링", "(주) 대성정밀", "", "  ", "S1", "협력사s1"],
    "findsup": [["한일 스프링", ""], ["한일스프링", ""], ["한일  스프링", ""], ["(주)한일스프링", ""], ["", "hi-2"], ["아무개", "DS100"], ["대성정밀", ""],
                ["", ""], ["서울금속", ""], ["주식회사 서울금속", ""], ["x", "nope"]],
    "automap": [[["협력사", "월", "1월"], "2026"], [["협력사", "2026-01-05 입고수량", "합계"], "2026"], [["업체명", "입고월", "수량"], "2026"],
                [["협력사명", "협력사코드", "부품번호", "입고일시", "합격수량"], "2026"], [["vendor", "Vendor Code", "Material", "Date", "QTY"], "2026"],
                [["거래처", "1월", "2월", 3, 4.0, "202605", "26년 6월"], "2025"], [["", "협력사", "", "수량"], "2026"], [["협력사", "협력사"], "2026"],
                [["업체(코드)", "입고 일자", "입고수량(EA)"], "2026"]],
    "rlmap": [["협력사 코드", "거래처", "입고일", "부품번호", "입고수량", "No.", "확인", "확인일자", "LOT", "Vendor Code"],
              ["업체", "업체코드", "일자", "품번", "수량", "seq1", "관리자 확인", "결과", "uom", "메모"], ["", "  ", "part", "Description", "Plant"]],
}


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    base = golden_data.make(seed=7)
    ex = enrich(base)
    F = {k: b64(v) for k, v in files().items()}
    sets = [("입고", ex, plan("입고")), ("많음", big_lines(ex), plan("많음")), ("빈", empty(base), plan("빈"))]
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
                    out.append({"name": name, "records": recs, "plan": o, "out": pg.evaluate(JS, [recs, F, o])})
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    dst = ROOT / "tests" / "golden" / "rcv_v61.json"
    dst.write_text(json.dumps({"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "files": F, "sets": out},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for s in out:
        o = s["out"]
        print(" ·", s["name"], "|", " · ".join(f"{k} {len(v)}" for k, v in o.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
