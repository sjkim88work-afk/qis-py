"""엑셀 (.xlsx) · CSV 읽기와 xlsx 만들기 — v6.1 core/16-excel-import.js (readXlsx · parseCSV · decodeText) 와
core/29-xlsx-export.js (xlsxBlob · downloadXlsx) 를 그대로 옮김. 외부 라이브러리를 쓰지 않음 (v6 도 같음).

읽기 (read_xlsx): zip 을 풀어 workbook · 관계 · 공유 문자열 · 시트 XML 을 읽음. 셀 값은 v6 과 같게
  t="s" → 공유 문자열 (rPh 읽는 소리 글자까지 이어 붙임), inlineStr → 그 글자, b → 'TRUE' · 'FALSE', 숫자 (t 없음 · n) → 숫자,
  그 밖 (str · e · d) → <v> 글자 그대로. 날짜 서식은 보지 않음 (날짜 칸은 숫자 — 가져오기에서 엑셀 날짜 번호로 읽음).
  시트 이름 순서는 v6 의 Object.keys 와 같음 (숫자 이름 '2024' 등이 앞으로).
만들기 (xlsx_bytes): v6 과 같은 바이트 — 압축하지 않은 zip (STORE · 고정 날짜), 글자는 inlineStr, 숫자는 숫자 칸,
  머리글 굵게 · 고정 · 자동 필터, 줄바꿈 칸은 줄바꿈 표시, 열 너비는 내용에 맞춤.

안전 (v6 에 없는 것 — 파일이 이상하면 읽지 않고 안내만 함, 기록에는 아무것도 쓰지 않음):
  파일 크기 · 압축 푼 크기 · 시트 행 수 · 칸 수 상한, 망가진 zip · XML, DOCTYPE (외부 엔티티 · 엔티티 폭탄) 이 있는 XML.
"""
from __future__ import annotations

import io
import math
import re
import struct
import zipfile
import zlib
from xml.etree import ElementTree as ET

from .js import _JS_WS, js_trim, number

MAX_FILE = 50 * 1024 * 1024          # 올리는 파일 크기
MAX_PART = 200 * 1024 * 1024         # zip 안 파일 하나를 푼 크기
MAX_TOTAL = 400 * 1024 * 1024        # 읽는 파일들을 푼 크기의 합
MAX_ROWS = 200_000                   # 시트의 행 번호
MAX_COLS = 16_384                    # 엑셀의 열 수 (XFD)
MAX_CELLS = 5_000_000                # 시트 모두의 칸 수
MAX_RATIO = 200                      # 압축률 (zip 폭탄)


class XlsxError(Exception):
    """읽을 수 없는 파일 — 글은 화면에 그대로 보임 ('파일 읽기 실패: …')."""


# ---- JavaScript 숫자 → 글자 (String(n)) ----
def js_num(x) -> str:
    """Number.prototype.toString() 과 같은 글자 (1e-7 · 1e+21 · 0.00001 · 123.45)."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        x = float(x) if abs(x) >= 10 ** 21 else x
        if isinstance(x, int):
            return str(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    neg, s = x < 0, repr(abs(x))
    m = re.match(r"^(\d+)(?:\.(\d+))?(?:e([+-]\d+))?$", s)
    ip, fp, ex = m.group(1), m.group(2) or "", int(m.group(3) or 0)
    allds = ip + fp
    lz = len(allds) - len(allds.lstrip("0"))
    ds = allds.lstrip("0").rstrip("0")
    n = len(ip) + ex - lz
    k = len(ds)
    if k <= n <= 21:
        out = ds + "0" * (n - k)
    elif 0 < n <= 21:
        out = ds[:n] + "." + ds[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + ds
    else:
        e = n - 1
        out = (ds[0] + ("." + ds[1:] if k > 1 else "")) + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return ("-" if neg else "") + out


def js_s(v) -> str:
    """String(v) — 시트 칸 값 (글자 · 숫자) 을 글자로."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return js_num(v)
    return str(v)


# ---- CSV ----
def decode_text(buf: bytes) -> str:
    """v6 decodeText — UTF-8 (앞의 BOM 은 뺌) 이 아니면 EUC-KR (CP949)."""
    try:
        t = buf.decode("utf-8")
        return t.removeprefix("﻿").removeprefix("﻿")   # TextDecoder 가 BOM 하나를 빼고, v6 이 하나 더 뺌
    except UnicodeDecodeError:
        return buf.decode("cp949", errors="replace")


def parse_csv(t: str) -> list[list[str]]:
    """v6 parseCSV — 첫 줄에 탭이 있으면 탭, 아니면 쉼표. 따옴표 · "" · 줄바꿈 칸. 빈 행은 뺌."""
    rows, row, cur, q = [], [], [], False
    sep = "\t" if "\t" in (re.split(r"\r?\n", t)[0] if t else "") else ","
    i, n = 0, len(t)
    while i < n:
        ch = t[i]
        if q:
            if ch == '"':
                if i + 1 < n and t[i + 1] == '"':
                    cur.append('"')
                    i += 1
                else:
                    q = False
            else:
                cur.append(ch)
        elif ch == '"':
            q = True
        elif ch == sep:
            row.append("".join(cur))
            cur = []
        elif ch in "\n\r":
            if ch == "\r" and i + 1 < n and t[i + 1] == "\n":
                i += 1
            row.append("".join(cur))
            rows.append(row)
            row, cur = [], []
        else:
            cur.append(ch)
        i += 1
    if cur or row:
        row.append("".join(cur))
        rows.append(row)
    return [r for r in rows if any(js_trim(c) != "" for c in r)]


def parse_rows(t: str) -> list[list[str]]:
    """v6 parseRows (붙여넣기) — 칸마다 앞뒤 공백을 빼고 빈 행은 뺌."""
    return [r for r in ([js_trim(c) for c in row] for row in parse_csv(t or "")) if any(r)]


# ---- xlsx 읽기 ----
def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, *a):                   # UTF-16 등 글자로 찾지 못한 DOCTYPE 도 여기서 거절
        raise XlsxError(_DOCTYPE)


_DOCTYPE = "엑셀 파일 안에 허용하지 않는 내용 (DOCTYPE · ENTITY) 이 있습니다"


def _xml(data: bytes) -> ET.Element:
    """XML 읽기 — DOCTYPE (외부 엔티티 · 엔티티 폭탄) 이 있으면 거절. 망가진 XML 은 '손상' 오류."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise XlsxError(_DOCTYPE)
    p = ET.XMLParser(target=_NoDoctype())
    try:
        p.feed(data)
        return p.close()
    except ET.ParseError as e:
        raise XlsxError(f"엑셀 파일이 손상되었습니다 ({e})") from None


def _all(el: ET.Element, name: str) -> list[ET.Element]:
    """getElementsByTagNameNS('*', name) — 자손 모두 (자기 자신 빼고), 문서 순서."""
    return [x for x in el.iter() if x is not el and _local(x.tag) == name]


def _text(el: ET.Element) -> str:
    return "".join(el.itertext())


def _col_idx(ref: str) -> int:
    m = re.match(r"^([A-Z]+)", ref or "")
    if not m:
        return -1
    n = 0
    for ch in m.group(1):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _parse_int(s) -> int | None:
    """parseInt(s) — 앞의 공백 · 부호 · 숫자만 (없으면 None = NaN)."""
    m = re.match("^[" + _JS_WS + "]*([+-]?[0-9]+)", s or "")
    return int(m.group(1)) if m else None


def _is_index(k: str) -> bool:
    return re.fullmatch(r"0|[1-9]\d*", k) is not None and int(k) < 2 ** 32 - 1


def js_keys(names: list[str]) -> list[str]:
    """Object.keys 순서 — 배열 번호 같은 이름은 작은 수부터 먼저, 나머지는 넣은 순서 (같은 이름은 처음 자리)."""
    seen = list(dict.fromkeys(names))
    return sorted((k for k in seen if _is_index(k)), key=int) + [k for k in seen if not _is_index(k)]


class _Zip:
    def __init__(self, buf: bytes):
        try:
            self.z = zipfile.ZipFile(io.BytesIO(buf))
        except (zipfile.BadZipFile, ValueError):
            raise XlsxError("xlsx 형식이 아닙니다 (구버전 .xls는 엑셀에서 “다른 이름으로 저장 → .xlsx” 후 사용하세요)") from None
        self.names = {i.filename: i for i in self.z.infolist()}       # 같은 이름이면 뒤의 것 (v6 과 같음)
        self.total = 0

    def get(self, name: str) -> bytes | None:
        i = self.names.get(name)
        if i is None:
            return None
        if i.file_size > MAX_PART or (i.compress_size and i.file_size / max(1, i.compress_size) > MAX_RATIO and i.file_size > 10_000_000):
            raise XlsxError("엑셀 파일이 너무 큽니다 (압축을 풀면 크기가 너무 커짐)")
        self.total += i.file_size
        if self.total > MAX_TOTAL:
            raise XlsxError("엑셀 파일이 너무 큽니다 (압축을 풀면 크기가 너무 커짐)")
        try:
            with self.z.open(i) as f:
                data = f.read(MAX_PART + 1)
        except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, zlib.error, RuntimeError) as e:
            raise XlsxError(f"엑셀 파일이 손상되었습니다 ({e})") from None
        if len(data) > MAX_PART:
            raise XlsxError("엑셀 파일이 너무 큽니다 (압축을 풀면 크기가 너무 커짐)")
        return data


def read_xlsx(buf: bytes) -> dict[str, list[list]]:
    """v6 readXlsx — {시트 이름: 행 목록}. 칸 값은 글자 또는 숫자 (빈 칸은 '')."""
    if len(buf) > MAX_FILE:
        raise XlsxError(f"파일이 너무 큽니다 ({len(buf) // (1024 * 1024)}MB — {MAX_FILE // (1024 * 1024)}MB 까지)")
    z = _Zip(buf)
    wb = z.get("xl/workbook.xml")
    if not wb:
        raise XlsxError("엑셀 통합문서를 찾을 수 없습니다")
    rels = {}
    rx = z.get("xl/_rels/workbook.xml.rels")
    if rx:
        for r in _all(_xml(rx), "Relationship"):
            t = r.get("Target") or ""
            t = t[1:] if t.startswith("/") else "xl/" + t
            rels[r.get("Id")] = t
    ssx = z.get("xl/sharedStrings.xml")
    ss = ["".join(_text(t) for t in _all(si, "t")) for si in _all(_xml(ssx), "si")] if ssx else []
    order, sheets, cells = [], {}, 0
    RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    for sh in _all(_xml(wb), "sheet"):
        rid = sh.get(RID) or sh.get("r:id")
        x = z.get(rels.get(rid, "") if rid is not None else "")
        if not x:
            continue
        rows: dict[int, list] = {}
        length = 0
        for r in _all(_xml(x), "row"):
            pi = _parse_int(r.get("r"))
            ri = (pi if pi else length + 1) - 1
            row: dict[int, object] = {}
            for k, c in enumerate(_all(r, "c")):
                ref = c.get("r")
                ci = _col_idx(ref) if ref else k
                if ci < 0:
                    continue                         # v6: row[-1] — 배열 칸이 아니라 버려짐
                if ci >= MAX_COLS:
                    raise XlsxError("엑셀 시트의 열이 너무 많습니다")
                t = c.get("t")
                vs = _all(c, "v")
                val: object = _text(vs[0]) if vs else ""
                if t == "s":
                    n = number(val)
                    val = ss[int(n)] if n is not None and not isinstance(n, bool) and float(n).is_integer() and 0 <= n < len(ss) else ""
                elif t == "inlineStr":
                    val = "".join(_text(e) for e in _all(c, "t"))
                elif t == "b":
                    val = "TRUE" if val == "1" else "FALSE"
                elif (not t or t == "n") and val != "":
                    n = number(val)
                    val = float("nan") if n is None else n
                row[ci] = val
            if ri < 0:
                continue                             # v6: rows[-1] — 버려짐
            if ri >= MAX_ROWS:
                raise XlsxError(f"엑셀 시트의 행이 너무 많습니다 ({MAX_ROWS:,}행 까지)")
            cells += (max(row) + 1) if row else 0
            if cells > MAX_CELLS:
                raise XlsxError("엑셀 파일의 칸이 너무 많습니다")
            rows[ri] = [row.get(i, "") for i in range(max(row) + 1)] if row else []
            length = max(length, ri + 1)
        name = sh.get("name")
        name = "null" if name is None else name
        if name not in sheets:
            order.append(name)
        sheets[name] = [rows.get(i, []) for i in range(length)]
    return {k: sheets[k] for k in js_keys(order)}


def first_sheet(sheets: dict) -> str:
    """v6 sheetFile — 처음 고르는 시트: 행이 2개 이상인 첫 시트, 없으면 첫 시트."""
    names = list(sheets)
    return next((n for n in names if len(sheets[n]) > 1), names[0] if names else "")


def read_file(name: str, buf: bytes) -> tuple[dict | None, list | None]:
    """v6 sheetFile 의 읽기 — .xlsx 는 (시트들, None), .xls 는 오류, 그 밖은 (None, CSV 행)."""
    if len(buf) > MAX_FILE:
        raise XlsxError(f"파일이 너무 큽니다 ({len(buf) // (1024 * 1024)}MB — {MAX_FILE // (1024 * 1024)}MB 까지)")
    if re.search(r"\.xlsx$", name, re.IGNORECASE):
        sh = read_xlsx(buf)
        if not sh:
            raise XlsxError("읽을 수 있는 시트가 없습니다")
        return sh, None
    if re.search(r"\.xls$", name, re.IGNORECASE):
        raise XlsxError("구버전 .xls는 엑셀에서 .xlsx로 저장 후 선택하세요")
    return None, parse_csv(decode_text(buf))


# ---- xlsx 만들기 (v6 xlsxBlob) ----
_CTRL = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f￾￿]")


def _esc(s: str) -> str:
    return _CTRL.sub("", s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _col(i: int) -> str:
    s = ""
    i += 1
    while i > 0:
        m = (i - 1) % 26
        s = chr(65 + m) + s
        i = (i - m - 1) // 26
    return s


def _u16len(s: str) -> int:
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _u16slice(s: str, n: int) -> str:
    return s.encode("utf-16-le", "surrogatepass")[: 2 * n].decode("utf-16-le", "ignore")


def sheet_name(s, i: int) -> str:
    t = js_trim(re.sub(r"[\[\]:*?/\\]", " ", str(s if s else f"Sheet{i + 1}")))
    return _u16slice(t, 31) or f"Sheet{i + 1}"


def _width(s: str) -> int:
    return sum(2 if ord(ch) > 255 else 1 for ch in s)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def sheet_xml(rows: list[list]) -> str:
    ncol = max((len(r) for r in rows), default=0)
    w = [4] * ncol
    out = []
    for ri, r in enumerate(rows):
        cs = []
        for ci, v in enumerate(r):
            if v is None or v == "" and isinstance(v, str):
                continue
            ref = _col(ci) + str(ri + 1)
            if _is_num(v):
                st = "" if ri else ' s="1"'
                cs.append(f'<c r="{ref}"{st}><v>{js_num(v)}</v></c>')
                w[ci] = max(w[ci], len(js_num(v)))
            else:
                if isinstance(v, bool):
                    v = "예" if v else "아니오"
                v = js_s(v)
                if _u16len(v) > 32767:
                    v = _u16slice(v, 32764) + "…"
                ml = "\n" in v
                first = v.split("\n")[0] if ml else v
                w[ci] = max(w[ci], min(_width(first), 60))
                cs.append(f'<c r="{ref}" t="inlineStr" s="{(2 if ml else 0) if ri else 1}"><is><t xml:space="preserve">{_esc(v)}</t></is></c>')
        out.append(f'<row r="{ri + 1}">{"".join(cs)}</row>')
    cols = ("<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{min(x + 2, 62)}" customWidth="1"/>' for i, x in enumerate(w)) + "</cols>") if ncol else ""
    ref = f'<autoFilter ref="A1:{_col(ncol - 1)}{len(rows)}"/>' if ncol and len(rows) > 1 else ""
    view = '><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView>' if len(rows) > 1 else "/>"
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetViews><sheetView workbookViewId="0"{view}</sheetViews><sheetFormatPr defaultRowHeight="15"/>{cols}<sheetData>{"".join(out)}</sheetData>{ref}</worksheet>')


_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font><font><b/><sz val="11"/><name val="맑은 고딕"/></font></fonts>'
           '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF7"/></patternFill></fill></fills>'
           '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" applyFont="1" applyFill="1"/>'
           '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf></cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _zip(files: list[tuple[str, bytes]]) -> bytes:
    """v6 xlZip — 압축하지 않은 zip, 날짜는 2026-01-01 01:00 고정 (내용만 중요)."""
    dos_t, dos_d = 0x0800, ((2026 - 1980) << 9) | (1 << 5) | 1
    parts, cd, off = [], [], 0
    for name, d in files:
        n = name.encode("utf-8")
        crc = zlib.crc32(d) & 0xFFFFFFFF
        h = b"PK\x03\x04" + struct.pack("<HHHHHIIIHH", 20, 0x0800, 0, dos_t, dos_d, crc, len(d), len(d), len(n), 0) + n
        parts += [h, d]
        cd.append(b"PK\x01\x02" + struct.pack("<HHHHHHIIIHHHHHII", 20, 20, 0x0800, 0, dos_t, dos_d, crc, len(d), len(d), len(n), 0, 0, 0, 0, 0, off) + n)
        off += len(h) + len(d)
    cdb = b"".join(cd)
    return b"".join(parts) + cdb + b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(files), len(files), len(cdb), off, 0)


def _enc(s: str) -> bytes:
    return s.encode("utf-8", "replace")


def xlsx_bytes(sheets: list[dict]) -> bytes:
    """v6 xlsxBlob([{name, rows}]) — 같은 바이트."""
    S = [s for s in sheets if s and s.get("rows") is not None]
    names, named = set(), []
    for i, s in enumerate(S):
        n = b = sheet_name(s.get("name"), i)
        k = 2
        while n.lower() in names:
            n = _u16slice(b, 28) + " " + str(k)
            k += 1
        names.add(n.lower())
        named.append((n, s["rows"]))
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    for i in range(len(named))) + "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
          + "".join(f'<sheet name="{_esc(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, (n, _) in enumerate(named)) + "</sheets></workbook>")
    wrels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                       for i in range(len(named)))
             + f'<Relationship Id="rId{len(named) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    files = [("[Content_Types].xml", ct), ("_rels/.rels", rels), ("xl/workbook.xml", wb), ("xl/_rels/workbook.xml.rels", wrels), ("xl/styles.xml", _STYLES)]
    files += [(f"xl/worksheets/sheet{i + 1}.xml", sheet_xml(rows)) for i, (_, rows) in enumerate(named)]
    return _zip([(n, _enc(x)) for n, x in files])


def download_xlsx(name: str, sheets) -> tuple[str, bytes]:
    """v6 downloadXlsx(name, sheets) — (파일 이름, 바이트). 행 목록 하나면 시트 이름은 파일 이름에서 날짜를 뺀 것."""
    if isinstance(sheets, list) and (not sheets or isinstance(sheets[0], list)):
        nm = re.sub(r"_\d{8}$", "", re.sub(r"_\d{4}-\d{2}-\d{2}.*$", "", re.sub(r"\.(xlsx|csv)$", "", str(name), flags=re.IGNORECASE)))
        sheets = [{"name": nm, "rows": sheets}]
    fn = re.sub(r"\.csv$", "", str(name), flags=re.IGNORECASE)
    if not re.search(r"\.xlsx$", fn, re.IGNORECASE):
        fn += ".xlsx"
    return fn, xlsx_bytes(sheets)
