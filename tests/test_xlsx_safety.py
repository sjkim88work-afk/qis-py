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
