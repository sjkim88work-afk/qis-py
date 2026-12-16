"""xlsx 읽기 · 만들기의 안전장치 (v6 에 없는 것) 와 만든 파일이 엑셀 형식으로 열리는지.

- DOCTYPE · ENTITY (외부 엔티티 · 엔티티 폭탄, UTF-16 으로 쓴 것 포함) → 거절.
- zip 폭탄 (압축률) · 푼 크기 · 파일 크기 · 행 · 열 · 칸 수 상한 → 거절. 망가진 압축 자료 → '손상'.
- xlsx_bytes 로 만든 파일을 read_xlsx 로 다시 읽으면 같은 값 · openpyxl 이 있으면 openpyxl 로도 열림 (선택).
"""
from __future__ import annotations

import io
import zipfile

import pytest

from qis.domain import xlsx as X

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
WB = (f'<workbook xmlns="{MAIN}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
      '<sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
RELS = '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'


def book(sheet: str | bytes, wb: str | bytes = WB, extra: dict | None = None, deflate: bool = True) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED) as z:
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", RELS)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return b.getvalue()


def sheet(rows: str) -> str:
    return f'<worksheet xmlns="{MAIN}"><sheetData>{rows}</sheetData></worksheet>'


def test_plain_book_reads():
    assert X.read_xlsx(book(sheet('<row r="1"><c r="A1"><v>1</v></c><c r="B1" t="inlineStr"><is><t>가</t></is></c></row>'))) == {"S": [[1, "가"]]}


@pytest.mark.parametrize("xml", [
    '<?xml version="1.0"?><!DOCTYPE w [<!ENTITY x SYSTEM "file:///etc/passwd">]><worksheet>&x;</worksheet>',
    '<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><worksheet>&b;</worksheet>',
    '<?xml version="1.0"?><!DOCTYPE worksheet SYSTEM "http://example.invalid/x.dtd"><worksheet/>',
])
def test_doctype_rejected(xml):
    with pytest.raises(X.XlsxError, match="DOCTYPE"):
        X.read_xlsx(book(xml))
    with pytest.raises(X.XlsxError, match="DOCTYPE"):
        X.read_xlsx(book(sheet(""), wb=xml))


def test_doctype_utf16_rejected():
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE w [<!ENTITY x "y">]><worksheet>&x;</worksheet>'.encode("utf-16")
    assert b"<!DOCTYPE" not in xml
    with pytest.raises(X.XlsxError, match="DOCTYPE"):
        X.read_xlsx(book(xml))


def test_zip_bomb_ratio_rejected():
    big = sheet("") + " " * 12_000_000                    # 12MB 공백 → 압축하면 아주 작음
    with pytest.raises(X.XlsxError, match="너무 큽니다"):
        X.read_xlsx(book(big))


def test_unpacked_size_limits(monkeypatch):
    s = sheet('<row r="1"><c r="A1"><v>1</v></c></row>' * 50)
    monkeypatch.setattr(X, "MAX_PART", 500)
    with pytest.raises(X.XlsxError, match="너무 큽니다"):
        X.read_xlsx(book(s, deflate=False))
    monkeypatch.setattr(X, "MAX_PART", 10 ** 9)
    monkeypatch.setattr(X, "MAX_TOTAL", 600)
    with pytest.raises(X.XlsxError, match="너무 큽니다"):
        X.read_xlsx(book(s))


def test_file_size_limit(monkeypatch):
    b = book(sheet(""))
    monkeypatch.setattr(X, "MAX_FILE", len(b) - 1)
    with pytest.raises(X.XlsxError, match="파일이 너무 큽니다"):
        X.read_xlsx(b)
    with pytest.raises(X.XlsxError, match="파일이 너무 큽니다"):
        X.read_file("a.csv", b)


def test_row_col_cell_limits(monkeypatch):
    with pytest.raises(X.XlsxError, match="열이 너무 많습니다"):
        X.read_xlsx(book(sheet('<row r="1"><c r="XFE1"><v>1</v></c></row>')))
    with pytest.raises(X.XlsxError, match="행이 너무 많습니다"):
        X.read_xlsx(book(sheet('<row r="200001"><c r="A200001"><v>1</v></c></row>')))
    monkeypatch.setattr(X, "MAX_CELLS", 5)
    with pytest.raises(X.XlsxError, match="칸이 너무 많습니다"):
        X.read_xlsx(book(sheet('<row r="1"><c r="F1"><v>1</v></c></row>')))


def test_corrupt_deflate_data():
    b = bytearray(book(sheet('<row r="1"><c r="A1"><v>1</v></c></row>' * 30)))
    i = b.index(b"xl/worksheets/sheet1.xml") + len("xl/worksheets/sheet1.xml")
    for k in range(i + 5, i + 40):
        b[k] ^= 0x5A
    with pytest.raises(X.XlsxError):
        X.read_xlsx(bytes(b))


def test_broken_xml():
    with pytest.raises(X.XlsxError, match="손상"):
        X.read_xlsx(book("<worksheet><sheetData><row></sheetData>"))


def test_not_zip_and_no_workbook():
    with pytest.raises(X.XlsxError, match="xlsx 형식이 아닙니다"):
        X.read_xlsx(b"hello")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(X.XlsxError, match="통합문서"):
        X.read_xlsx(b.getvalue())


ROWS = [["협력사", "월", "입고수량", "비고"], ["(주)대성", "2026-09", 12000, "두 줄\n둘째"], ["한일", "2026-10", 1.5, None],
        ["<b>&</b>", "", -3, True], ["x" * 40000, 0, 1e21, "\x01제어"]]


def test_written_book_reads_back():
    fn, b = X.download_xlsx("입고수량_2026-12-15.csv", ROWS)
    assert fn == "입고수량_2026-12-15.xlsx"
    sh = X.read_xlsx(b)
    assert list(sh) == ["입고수량"]
    r = sh["입고수량"]
    assert r[0] == ROWS[0] and r[1] == ["(주)대성", "2026-09", 12000, "두 줄\n둘째"] and r[2] == ["한일", "2026-10", 1.5]
    assert r[3] == ["<b>&</b>", "", -3, "예"] and r[4][0] == "x" * 32764 + "…" and r[4][2] == 1e21 and r[4][3] == "제어"


def test_written_book_opens_in_openpyxl():
    openpyxl = pytest.importorskip("openpyxl")          # 선택 — 있으면 엑셀 형식으로 열리는지 한 번 더
    _, b = X.download_xlsx("양식.csv", ROWS)
    wb = openpyxl.load_workbook(io.BytesIO(b))
    ws = wb["양식"]
    assert ws["A1"].value == "협력사" and ws["C2"].value == 12000 and ws["D2"].value == "두 줄\n둘째"
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:D5"
    assert ws["A1"].font.b


# ---- 큰 파일 · 이상한 파일 (검토 지적: 나무를 다 만든 뒤에 세면 메모리가 수 GB 까지 늘었음) ----
# 파일을 조금씩 써서 만들고, 읽기는 따로 띄운 파이썬에서 해 걸린 시간 · 최대 메모리를 잼.
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

READER = r"""
import json, sys, time
t0 = time.time()
from qis.domain import xlsx as X
try:
    X.read_file(sys.argv[1], open(sys.argv[1], "rb").read())
    out = "OK"
except X.XlsxError as e:
    out = "XlsxError: " + str(e)
rss = None
try:                                   # 이 프로세스의 최대 메모리 (VmHWM — ru_maxrss 는 띄운 쪽의 값이 섞일 수 있어 쓰지 않음)
    for ln in open("/proc/self/status"):
        if ln.startswith("VmHWM:"):
            rss = int(ln.split()[1]) // 1024
except OSError:
    pass
print(json.dumps({"out": out, "sec": time.time() - t0, "rss": rss}, ensure_ascii=False))
"""


def _stream_book(path, sheet_parts, ss_parts=None, method=zipfile.ZIP_DEFLATED):
    """시트 (와 공유 문자열) 를 조각으로 써서 xlsx 를 만듦 — 만드는 쪽도 메모리를 쓰지 않게."""
    with zipfile.ZipFile(path, "w", method, compresslevel=1 if method == zipfile.ZIP_DEFLATED else None) as z:
        z.writestr("xl/workbook.xml", WB)
        z.writestr("xl/_rels/workbook.xml.rels", RELS)
        with z.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as f:
            for p in sheet_parts:
                f.write(p)
        if ss_parts is not None:
            with z.open("xl/sharedStrings.xml", "w", force_zip64=True) as f:
                for p in ss_parts:
                    f.write(p)


def _read_bounded(path) -> dict:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-c", READER, str(path)], capture_output=True, text=True, timeout=120,
                       cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    assert r.returncode == 0, r.stderr
    import json
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert time.time() - t0 < 60
    assert o["rss"] is None or o["rss"] < 400, o           # 메가바이트
    return o


def _mem_checked(o: dict) -> None:
    """최대 메모리는 /proc/self/status 가 있는 리눅스에서만 잼 — 없으면 (윈도우 · 맥) 시간 · 거절만 확인하고 건너뜀을 드러냄."""
    if o["rss"] is None:
        pytest.skip("최대 메모리 확인은 리눅스 (/proc) 에서만 — 이 환경에서는 시간 · 거절만 확인함")


def _cells_sheet(target: int):
    """검토의 cells.xlsx 와 같은 모양 — 숫자 칸 100개짜리 행을 target 바이트까지 (압축률 약 150)."""
    row = "".join(f"<c><v>{c}</v></c>" for c in range(100))
    yield f'<worksheet xmlns="{MAIN}"><sheetData>'.encode()
    size, ri, buf = 0, 0, []
    while size < target:
        ri += 1
        s = f'<row r="{ri}">{row}</row>'
        buf.append(s)
        size += len(s)
        if len(buf) >= 2000:
            yield "".join(buf).encode()
            buf = []
    yield ("".join(buf) + "</sheetData></worksheet>").encode()


def test_hostile_many_cells_190mb(tmp_path):
    p = tmp_path / "cells.xlsx"
    _stream_book(p, _cells_sheet(190_000_000))
    o = _read_bounded(p)
    assert o["out"].startswith("XlsxError: 엑셀 파일이 너무 큽니다") and o["sec"] < 10
    _mem_checked(o)


def test_hostile_shared_strings_9m(tmp_path):
    p = tmp_path / "ss.xlsx"
    ss = ([f'<sst xmlns="{MAIN}">'.encode()] + ["".join(f"<si><t>{i}</t></si>" for i in range(k, k + 100_000)).encode() for k in range(0, 9_000_000, 100_000)]
          + [b"</sst>"])
    _stream_book(p, [sheet("").encode()], ss)
    o = _read_bounded(p)
    assert o["out"].startswith("XlsxError: 엑셀 파일이 너무 큽니다") and o["sec"] < 10
    _mem_checked(o)


def test_counts_stop_while_reading(tmp_path, monkeypatch):
    """크기 · 압축률 상한 안쪽이어도 읽는 동안 세다가 바로 멈춤 — 칸 수 (<c> 요소) · 공유 문자열 수 · 한 행의 칸 · 깊이."""
    # 칸 260만 개 (압축하지 않은 40MB) — 칸 상한 200만에서 멈춤
    p = tmp_path / "c.xlsx"
    row = "<c/>" * 10_000
    _stream_book(p, [f'<worksheet xmlns="{MAIN}"><sheetData>'.encode()] + [f"<row>{row}</row>".encode()] * 260 + [b"</sheetData></worksheet>"],
                 method=zipfile.ZIP_STORED)
    o = _read_bounded(p)
    assert o["out"] == "XlsxError: 엑셀 파일의 칸이 너무 많습니다"
    # 공유 문자열 110만 개 (압축하지 않은 6MB)
    p = tmp_path / "s.xlsx"
    _stream_book(p, [sheet("").encode()], [f'<sst xmlns="{MAIN}">'.encode()] + [b"<si/>" * 100_000] * 11 + [b"</sst>"], method=zipfile.ZIP_STORED)
    o = _read_bounded(p)
    assert o["out"] == "XlsxError: 엑셀 파일의 공유 문자열이 너무 많습니다"
    # 한 행에 <c> 가 엑셀 열 수보다 많음
    with pytest.raises(X.XlsxError, match="열이 너무 많습니다"):
        X.read_xlsx(book(sheet("<row>" + "<c/>" * 16_385 + "</row>"), deflate=False))
    # 깊이
    with pytest.raises(X.XlsxError, match="손상"):
        X.read_xlsx(book(sheet('<row r="1"><c><v>' + "<x>" * 100 + "1" + "</x>" * 100 + "</v></c></row>"), deflate=False))
    # 글자 수
    monkeypatch.setattr(X, "MAX_CHARS", 100)
    with pytest.raises(X.XlsxError, match="글자가 너무 많습니다"):
        X.read_xlsx(book(sheet('<row r="1"><c t="inlineStr"><is><t>' + "가" * 101 + "</t></is></c></row>")))


def test_ratio_checked_above_1mb():
    """압축률은 푼 크기가 1MB 를 넘으면 봄 (전에는 10MB · 200 — 숫자 칸 XML 은 150 배라 지나갔음)."""
    big = sheet('<row r="1"><c r="A1"><v>1</v></c></row>') + " " * 2_000_000
    with pytest.raises(X.XlsxError, match="너무 큽니다"):
        X.read_xlsx(book(big))
    assert X.read_xlsx(book(big, deflate=False)) == {"S": [[1]]}          # 압축하지 않은 같은 내용은 읽음


def test_memory_error_is_user_message(monkeypatch):
    def boom(buf):
        raise MemoryError
    monkeypatch.setattr(X, "_read_xlsx", boom)
    with pytest.raises(X.XlsxError, match="메모리"):
        X.read_xlsx(book(sheet("")))
    with pytest.raises(X.XlsxError, match="메모리"):
        X.read_file("a.xlsx", book(sheet("")))


def _tree_ref(sheet_xml: str, ss: list) -> list:
    """전의 방식 (나무를 다 만들고 getElementsByTagNameNS 처럼 자손 모두) — 작은 시트에서 새 방식과 견줌."""
    from xml.etree import ElementTree as ET
    loc = lambda tag: tag.rsplit("}", 1)[-1]                                   # noqa: E731
    al = lambda el, n: [x for x in el.iter() if x is not el and loc(x.tag) == n]  # noqa: E731
    tx = lambda el: "".join(el.itertext())                                     # noqa: E731
    rows, length = {}, 0
    for r in al(ET.fromstring(sheet_xml), "row"):
        pi = X._parse_int(r.get("r"))
        ri = (pi if pi else length + 1) - 1
        row = {}
        for k, c in enumerate(al(r, "c")):
            ci = X._col_idx(c.get("r")) if c.get("r") else k
            if ci < 0:
                continue
            t, vs = c.get("t"), al(c, "v")
            val = tx(vs[0]) if vs else ""
            if t == "s":
                n = X.number(val)
                val = ss[int(n)] if n is not None and float(n).is_integer() and 0 <= n < len(ss) else ""
            elif t == "inlineStr":
                val = "".join(tx(e) for e in al(c, "t"))
            elif t == "b":
                val = "TRUE" if val == "1" else "FALSE"
            elif (not t or t == "n") and val != "":
                n = X.number(val)
                val = float("nan") if n is None else n
            row[ci] = val
        if ri < 0:
            continue
        rows[ri] = [row.get(i, "") for i in range(max(row) + 1)] if row else []
        length = max(length, ri + 1)
    return [rows.get(i, []) for i in range(length)]


@pytest.mark.parametrize("body", [
    '<row r="1"><c r="A1"><v>1</v></c><row r="3"><c r="B3"><v>2</v></c></row><c r="C1"><v>3<x>4</x></v><c r="D1" t="inlineStr"><is><t>가<t>나</t></t></is></c></c></row>',
    '<row><c><v>1</v><v>2</v></c><c t="inlineStr"><is><r><t>앞</t></r><rPh><t>읽기</t></rPh></is><v>9</v></c></row><row r="-1"><c><v>5</v></c></row>',
    '<row r="2"><c r="B2" t="s"><v>1</v></c><c t="s"><v>0</v><c t="b"><v>1</v></c></c></row><row><c r="a1"><v>7</v></c><c><v> x </v></c></row>',
    '<x><row><y><c><z><v>8</v></z></c></y></row></x><c><v>outside</v></c><row r="5"/>',
])
def test_stream_matches_tree(body):
    """나무를 만들지 않아도 v6 (getElementsByTagNameNS — 자손 모두, 시작 순서) 과 같게: 행 안의 행 · 칸 안의 칸 · 여러 v · 맨 위 요소는 빼고."""
    xml = sheet(body)
    ss = ["영", "일"]
    sst = f'<sst xmlns="{MAIN}"><si><t>영</t></si><si><t>일</t></si></sst>'
    got = X.read_xlsx(book(xml, extra={"xl/sharedStrings.xml": sst}))["S"]
    assert repr(got) == repr(_tree_ref(xml, ss))
