"""엑셀 (.xlsx) · CSV 읽기와 xlsx 만들기 — v6.1 core/16-excel-import.js (readXlsx · parseCSV · decodeText) 와
core/29-xlsx-export.js (xlsxBlob · downloadXlsx) 를 그대로 옮김. 외부 라이브러리를 쓰지 않음 (v6 도 같음).

읽기 (read_xlsx): zip 을 풀어 workbook · 관계 · 공유 문자열 · 시트 XML 을 읽음. 셀 값은 v6 과 같게
  t="s" → 공유 문자열 (rPh 읽는 소리 글자까지 이어 붙임), inlineStr → 그 글자, b → 'TRUE' · 'FALSE', 숫자 (t 없음 · n) → 숫자,
  그 밖 (str · e · d) → <v> 글자 그대로. 날짜 서식은 보지 않음 (날짜 칸은 숫자 — 가져오기에서 엑셀 날짜 번호로 읽음).
  시트 이름 순서는 v6 의 Object.keys 와 같음 (숫자 이름 '2024' 등이 앞으로).
만들기 (xlsx_bytes): v6 과 같은 바이트 — 압축하지 않은 zip (STORE · 고정 날짜), 글자는 inlineStr, 숫자는 숫자 칸,
  머리글 굵게 · 고정 · 자동 필터, 줄바꿈 칸은 줄바꿈 표시, 열 너비는 내용에 맞춤.

안전 (v6 에 없는 것 — 파일이 이상하면 읽지 않고 안내만 함, 기록에는 아무것도 쓰지 않음):
  파일 크기 · 압축 푼 크기 · 압축률 · 시트 행 수 · 칸 수 · 공유 문자열 수 · 글자 수 · XML 깊이 상한, 망가진 zip · XML,
  DOCTYPE (외부 엔티티 · 엔티티 폭탄) 이 있는 XML. XML 은 나무를 만들지 않고 조금씩 읽으며 세므로 큰 파일도 메모리가 늘지 않음.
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
MAX_PART = 50 * 1024 * 1024          # zip 안 파일 하나를 푼 크기
MAX_TOTAL = 120 * 1024 * 1024        # 읽는 파일들을 푼 크기의 합
MAX_ROWS = 200_000                   # 시트의 행 번호
MAX_COLS = 16_384                    # 엑셀의 열 수 (XFD)
MAX_CELLS = 2_000_000                # 시트 모두의 칸 수 (<c> 요소 수 · v6 식으로 센 칸 수 둘 다)
MAX_STRINGS = 1_000_000              # 공유 문자열 수
MAX_CHARS = 60_000_000               # 칸 · 공유 문자열로 모은 글자 수의 합
MAX_DEPTH = 64                       # XML 깊이 (엑셀이 만드는 시트는 7 정도)
MAX_RATIO = 100                      # 압축률 (zip 폭탄) — 푼 크기가 MIN_RATIO_SIZE 를 넘는 파일에
MIN_RATIO_SIZE = 1024 * 1024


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
# XML 은 나무 (ElementTree) 를 만들지 않고 조금씩 읽음 (expat 에 64KB 씩 넣고, 필요한 칸만 모으고, 행이 끝나면 바로 정리).
# 읽는 동안 푼 크기 · 깊이 · 칸 · 공유 문자열 · 글자 수를 세다가 넘으면 그 자리에서 멈춤 — 큰 파일도 메모리가 늘지 않음.
_CHUNK = 64 * 1024
_TOO_BIG = "엑셀 파일이 너무 큽니다 (압축을 풀면 크기가 너무 커짐)"
_DOCTYPE = "엑셀 파일 안에 허용하지 않는 내용 (DOCTYPE · ENTITY) 이 있습니다"


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


class _Limits:
    """한 파일을 읽는 동안의 셈 (푼 크기 합 · 칸 · 공유 문자열 · 모은 글자 수)."""

    def __init__(self):
        self.total = 0
        self.cells = 0          # 시트의 <c> 요소 수 (이상한 파일이 한 행에 칸을 쌓지 못하게)
        self.cells_v6 = 0       # v6 식으로 센 칸 수 (행마다 마지막 칸 번호 + 1)
        self.chars = 0

    def add_chars(self, n: int) -> None:
        self.chars += n
        if self.chars > MAX_CHARS:
            raise XlsxError("엑셀 파일의 글자가 너무 많습니다")


class _Target:
    """expat 받는 쪽의 바탕 — 깊이 상한 · DOCTYPE 거절 · 모으는 글 (열린 v · t 의 글 모음) 에 글 나눠 주기."""

    def __init__(self, lim: _Limits):
        self.lim = lim
        self.depth = 0
        self.col: list = []          # 지금 열려 있는 글 모음 (None = 모으지 않는 자리)

    def start(self, tag, attrib):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise XlsxError("엑셀 파일이 손상되었습니다 (XML 이 너무 깊음)")
        self.on_start(_local(tag), attrib)

    def end(self, tag):
        self.depth -= 1
        self.on_end(_local(tag))

    def data(self, text):
        live = [b for b in self.col if b is not None]
        if live:
            self.lim.add_chars(len(text) * len(live))
            for b in live:
                b.append(text)

    def doctype(self, *a):                   # UTF-16 등 글자로 찾지 못한 DOCTYPE 도 여기서 거절
        raise XlsxError(_DOCTYPE)

    def close(self):
        return None

    def on_start(self, name, attrib):
        pass

    def on_end(self, name):
        pass


class _Rels(_Target):
    def __init__(self, lim):
        super().__init__(lim)
        self.rels: dict = {}

    def on_start(self, name, attrib):
        if name == "Relationship" and self.depth > 1:          # getElementsByTagNameNS — 맨 위 요소는 빼고
            t = attrib.get("Target") or ""
            self.rels[attrib.get("Id")] = t[1:] if t.startswith("/") else "xl/" + t


class _Book(_Target):
    def __init__(self, lim):
        super().__init__(lim)
        self.sheets: list[dict] = []

    def on_start(self, name, attrib):
        if name == "sheet" and self.depth > 1:
            self.sheets.append(dict(attrib))


class _Strings(_Target):
    """공유 문자열 — <si> 마다 그 안의 모든 <t> 글 (읽는 소리 rPh 안의 것도) 을 이어 붙임. <si> 시작 순서."""

    def __init__(self, lim):
        super().__init__(lim)
        self.ss: list = []
        self.open: list = []          # 열린 si (자리 번호, t 글 모음 목록)

    def on_start(self, name, attrib):
        if self.depth == 1:
            return
        if name == "si":
            if len(self.ss) >= MAX_STRINGS:
                raise XlsxError("엑셀 파일의 공유 문자열이 너무 많습니다")
            self.ss.append("")
            self.open.append((len(self.ss) - 1, []))
        if name == "t" and self.open:
            b: list = []
            for _i, ts in self.open:
                ts.append(b)
            self.col.append(b)
        else:
            self.col.append(None)

    def on_end(self, name):
        if self.depth == 0:
            return
        self.col.pop()
        if name == "si":
            i, ts = self.open.pop()
            self.ss[i] = "".join("".join(b) for b in ts)


class _Row:
    __slots__ = ("r", "cells", "done")

    def __init__(self, r):
        self.r, self.cells, self.done = r, [], False


class _Cell:
    __slots__ = ("r", "t", "v", "ts", "val")

    def __init__(self, r, t):
        self.r, self.t, self.v, self.ts, self.val = r, t, None, [], ""


class _Sheet(_Target):
    """시트 — 행을 시작 순서대로, 행이 끝나면 바로 v6 규칙으로 칸 값을 만들고 버림."""

    def __init__(self, lim, ss: list):
        super().__init__(lim)
        self.ss = ss
        self.queue: list[_Row] = []        # 시작했지만 아직 정리하지 않은 행 (보통 하나)
        self.rows_open: list[_Row] = []
        self.cells_open: list = []         # 열린 c (_Cell, 행 밖이면 None)
        self.need_v: list[_Cell] = []      # 아직 첫 <v> 를 못 만난 열린 칸
        self.rows: dict[int, list] = {}
        self.length = 0

    def on_start(self, name, attrib):
        if self.depth == 1:
            return
        if name == "row":
            r = _Row(attrib.get("r"))
            self.queue.append(r)
            self.rows_open.append(r)
        elif name == "c":
            self.lim.cells += 1
            if self.lim.cells > MAX_CELLS:
                raise XlsxError("엑셀 파일의 칸이 너무 많습니다")
            if self.rows_open:
                c = _Cell(attrib.get("r"), attrib.get("t"))
                for r in self.rows_open:
                    if len(r.cells) >= MAX_COLS:         # 한 행의 <c> 가 엑셀 열 수보다 많음 — 쌓기 전에 멈춤
                        raise XlsxError("엑셀 시트의 열이 너무 많습니다")
                    r.cells.append(c)
                self.cells_open.append(c)
                self.need_v.append(c)
            else:
                self.cells_open.append(None)
        if name in ("v", "t"):
            live = [c for c in self.cells_open if c is not None]
            b: list | None = None
            if name == "v" and self.need_v:
                b = []
                for c in self.need_v:
                    c.v = b
                self.need_v = []
            elif name == "t" and live:
                b = []
                for c in live:
                    c.ts.append(b)
            self.col.append(b)

    def on_end(self, name):
        if self.depth == 0:
            return
        if name in ("v", "t"):
            self.col.pop()
        if name == "c":
            c = self.cells_open.pop()
            if c is not None:
                if c in self.need_v:
                    self.need_v.remove(c)
                c.val = self._value(c)
                c.v = c.ts = None
        elif name == "row":
            self.rows_open.pop().done = True
            while self.queue and self.queue[0].done:
                self._row(self.queue.pop(0))

    def _value(self, c: _Cell):
        t = c.t
        val: object = "".join(c.v) if c.v is not None else ""
        if t == "s":
            n = number(val)
            ss = self.ss
            return ss[int(n)] if n is not None and not isinstance(n, bool) and float(n).is_integer() and 0 <= n < len(ss) else ""
        if t == "inlineStr":
            return "".join("".join(b) for b in c.ts)
        if t == "b":
            return "TRUE" if val == "1" else "FALSE"
        if (not t or t == "n") and val != "":
            n = number(val)
            return float("nan") if n is None else n
        return val

    def _row(self, r: _Row) -> None:
        pi = _parse_int(r.r)
        ri = (pi if pi else self.length + 1) - 1
        row: dict[int, object] = {}
        for k, c in enumerate(r.cells):
            ci = _col_idx(c.r) if c.r else k
            if ci < 0:
                continue                         # v6: row[-1] — 배열 칸이 아니라 버려짐
            if ci >= MAX_COLS:
                raise XlsxError("엑셀 시트의 열이 너무 많습니다")
            row[ci] = c.val
        if ri < 0:
            return                               # v6: rows[-1] — 버려짐
        if ri >= MAX_ROWS:
            raise XlsxError(f"엑셀 시트의 행이 너무 많습니다 ({MAX_ROWS:,}행 까지)")
        self.lim.cells_v6 += (max(row) + 1) if row else 0
        if self.lim.cells_v6 > MAX_CELLS:
            raise XlsxError("엑셀 파일의 칸이 너무 많습니다")
        self.rows[ri] = [row.get(i, "") for i in range(max(row) + 1)] if row else []
        self.length = max(self.length, ri + 1)

    def close(self):
        return [self.rows.get(i, []) for i in range(self.length)]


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
    def __init__(self, buf: bytes, lim: _Limits):
        try:
            self.z = zipfile.ZipFile(io.BytesIO(buf))
        except (zipfile.BadZipFile, ValueError):
            raise XlsxError("xlsx 형식이 아닙니다 (구버전 .xls는 엑셀에서 “다른 이름으로 저장 → .xlsx” 후 사용하세요)") from None
        self.names = {i.filename: i for i in self.z.infolist()}       # 같은 이름이면 뒤의 것 (v6 과 같음)
        self.lim = lim

    def has(self, name: str) -> bool:
        """파일이 있고 비어 있지 않음 (v6: 빈 글이면 없는 것과 같음)."""
        i = self.names.get(name)
        return i is not None and i.file_size > 0

    def parse(self, name: str, target: _Target):
        """zip 안 파일을 조금씩 풀어 바로 XML 로 읽음 — 크기 · 압축률 · DOCTYPE 을 읽는 동안 봄."""
        i = self.names[name]
        if i.file_size > MAX_PART or (i.file_size > MIN_RATIO_SIZE and i.file_size / max(1, i.compress_size) > MAX_RATIO):
            raise XlsxError(_TOO_BIG)
        p = ET.XMLParser(target=target)
        tail, n = b"", 0
        try:
            with self.z.open(i) as f:
                while True:
                    chunk = f.read(_CHUNK)
                    if not chunk:
                        break
                    n += len(chunk)
                    self.lim.total += len(chunk)
                    if n > MAX_PART or self.lim.total > MAX_TOTAL:
                        raise XlsxError(_TOO_BIG)
                    w = tail + chunk
                    if b"<!DOCTYPE" in w or b"<!ENTITY" in w:
                        raise XlsxError(_DOCTYPE)
                    tail = chunk[-9:]
                    p.feed(chunk)
            return p.close()
        except ET.ParseError as e:
            raise XlsxError(f"엑셀 파일이 손상되었습니다 ({e})") from None
        except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, zlib.error, RuntimeError) as e:
            raise XlsxError(f"엑셀 파일이 손상되었습니다 ({e})") from None


def read_xlsx(buf: bytes) -> dict[str, list[list]]:
    """v6 readXlsx — {시트 이름: 행 목록}. 칸 값은 글자 또는 숫자 (빈 칸은 '')."""
    if len(buf) > MAX_FILE:
        raise XlsxError(f"파일이 너무 큽니다 ({len(buf) // (1024 * 1024)}MB — {MAX_FILE // (1024 * 1024)}MB 까지)")
    try:
        return _read_xlsx(buf)
    except MemoryError:
        raise XlsxError("엑셀 파일이 너무 커서 읽을 수 없습니다 (메모리 부족)") from None


def _read_xlsx(buf: bytes) -> dict[str, list[list]]:
    lim = _Limits()
    z = _Zip(buf, lim)
    if not z.has("xl/workbook.xml"):
        raise XlsxError("엑셀 통합문서를 찾을 수 없습니다")
    rels: dict = {}
    if z.has("xl/_rels/workbook.xml.rels"):
        t = _Rels(lim)
        z.parse("xl/_rels/workbook.xml.rels", t)
        rels = t.rels
    ss: list = []
    if z.has("xl/sharedStrings.xml"):
        t = _Strings(lim)
        z.parse("xl/sharedStrings.xml", t)
        ss = t.ss
    bk = _Book(lim)
    z.parse("xl/workbook.xml", bk)
    order, sheets = [], {}
    RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    for sh in bk.sheets:
        rid = sh.get(RID) or sh.get("r:id")
        path = rels.get(rid, "") if rid is not None else ""
        if not z.has(path):
            continue
        rows = z.parse(path, _Sheet(lim, ss))
        name = sh.get("name")
        name = "null" if name is None else name
        if name not in sheets:
            order.append(name)
        sheets[name] = rows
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
