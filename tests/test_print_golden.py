"""통보서 · 8D 보고서 출력 골든 — v6.1 printNotice · print8D 가 만든 HTML 과 이 프로그램(qis/domain/ncr_print.py)의 HTML 이 글자 그대로 같은지.

첨부(사진 · 통보서 · 대책서 파일)는 v6 첨부 저장소 모양(data/files/<앞 2글자>/<id>.json)으로 두고 qis/files.py 로 읽는다.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

import pytest

from print_cases import CASES
from qis.domain import Db
from qis.domain import ncr_print as P
from qis.files import Files

G = json.loads((Path(__file__).parent / "golden" / "print_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    for f in G["files"]:
        p = d / "files" / f["id"][:2] / f"{f['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    return Files(d)


def _diff(a: str, b: str) -> str:
    return "\n".join(list(difflib.unified_diff(a.split("\n"), b.split("\n"), "v6", "py", lineterm="", n=1))[:40])


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_print_same_as_v6(case, files, monkeypatch):
    monkeypatch.setattr(P, "BILINGUAL", False)           # 영문 병기는 v6.1 에 없음
    want = BY[case["name"]]
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    if case.get("settings"):
        db.settings.update(json.loads(json.dumps(case["settings"])))
    k, nid = case["op"]
    r = (P.notice_html if k == "notice" else P.eightd_html)(db, nid, files.get_many)
    assert r["fname"] == want["fname"]
    assert ([r["toast"]] if r["toast"] else []) == want["toasts"]
    assert r["html"] == want["html"], _diff(want["html"], r["html"])


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_bilingual_only_adds(case, files):
    """영문 병기 — 한국어 글은 하나도 빠지지 않고, 표의 항목 이름마다 영문이 있음."""
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    if case.get("settings"):
        db.settings.update(json.loads(json.dumps(case["settings"])))
    k, nid = case["op"]
    h = (P.notice_html if k == "notice" else P.eightd_html)(db, nid, files.get_many)["html"]
    body, old = (re.sub(r"<style>.*?</style>", "", x, flags=re.S) for x in (h, BY[case["name"]]["html"]))
    left = re.findall("[가-힣]+", body)
    for w in re.findall("[가-힣]+", old):
        assert w in left, w
        left.remove(w)
    for th in re.findall(r"<th[^>]*>(.*?)</th>", body, re.S):
        assert not re.search("[가-힣]", th) or re.search("[A-Za-z]{2}", th), th


def test_bilingual_pdf_fits(qapp, tmp_path, files):
    """영문을 넣어도 통보서는 A4 한 쪽."""
    from qis.ui.report_pdf import html_to_pdf, pdf_info
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    nid = CASES[0]["op"][1]
    ok, err = html_to_pdf(P.notice_html(db, nid, files.get_many)["html"], tmp_path / "n.pdf", P.NOTICE_MARGIN_MM)
    assert ok, err
    i = pdf_info(tmp_path / "n.pdf")
    assert i["pages"] == 1 and "Issue Date" in i["text"] and "발행일" in i["text"]


def test_golden_covers():
    hs = [c["html"] for c in G["cases"]]
    assert sum("<figure>" in h for h in hs) >= 3 and any("대책서 평가 3차" in h for h in hs) and any('class="nop"' in h for h in hs)


def test_pdf_render(qapp, tmp_path):
    """같은 HTML 을 QtWebEngine 으로 PDF 로 — 통보서는 A4 한 쪽, 8D 는 여러 쪽. 글자가 들어 있는지."""
    from qis.ui.report_pdf import html_to_pdf, pdf_info
    n = BY[CASES[0]["name"]]
    ok, err = html_to_pdf(n["html"], tmp_path / "n.pdf", P.NOTICE_MARGIN_MM)
    assert ok, err
    i = pdf_info(tmp_path / "n.pdf")
    assert i["pages"] == 1 and "Non-conformance Report (External)" in i["text"] and "QNCN-2026-210" in i["text"] and "인쇄 미리보기" not in i["text"]
    e = BY[next(c["name"] for c in CASES if c["op"] == ["8d", "p10"])]
    ok, err = html_to_pdf(e["html"], tmp_path / "e.pdf", P.REPORT_MARGIN_MM)
    assert ok, err
    i = pdf_info(tmp_path / "e.pdf")
    assert i["pages"] >= 2 and "8D Report — QNCN-2026-210" in i["text"] and "조사 · 진행 경과" in i["text"]
    # A4 · 여백 (v6 인쇄 CSS 의 @page: 통보서 8mm, 8D 11mm + 본문 여백 24px) — 첫 글자의 위치로 봄
    from PySide6.QtPdf import QPdfDocument
    for f, lo, hi in (("n.pdf", 24, 34), ("e.pdf", 45, 53)):
        d = QPdfDocument()
        d.load(str(tmp_path / f))
        sz, r = d.pagePointSize(0), d.getAllText(0).boundingRectangle()
        assert abs(sz.width() - 595) < 2 and abs(sz.height() - 842) < 2 and lo < r.x() < hi, (f, r.x())
        d.close()
    ok, err = html_to_pdf(e["html"], tmp_path / "없는 폴더" / "x.pdf", 11)
    assert not ok and err


def test_pdf_replaces_only_when_done(qapp, tmp_path, monkeypatch):
    """검토 후속 (PR #29): PDF 는 같은 폴더의 임시 파일에 쓰고 다 쓰면 바꿔 넣음. 시간이 넘으면 있던 PDF 는 그대로, 임시 파일도 남지 않음."""
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from qis.ui import report_pdf as R
    html = BY[CASES[0]["name"]]["html"]
    dst = tmp_path / "n.pdf"
    dst.write_bytes(b"old pdf")
    ok, err = R.html_to_pdf(html, dst, P.NOTICE_MARGIN_MM, timeout_ms=1)       # 그리기 전에 시간 초과
    assert not ok and err == "시간 초과" and dst.read_bytes() == b"old pdf"
    import uuid as _u
    fixed = _u.UUID(int=0xABCDEF12 << 96)
    monkeypatch.setattr(R.uuid, "uuid4", lambda: fixed)
    part = tmp_path / f".n.pdf.{fixed.hex[:8]}.part"
    part.write_bytes(b"%PDF- half")                                     # 쓰다 만 임시 파일이 있어도 실패면 바꿔 넣지 않고 지움
    ok, err = R.html_to_pdf(html, dst, P.NOTICE_MARGIN_MM, timeout_ms=1)
    assert not ok and dst.read_bytes() == b"old pdf" and not part.exists()
    monkeypatch.undo()
    loop = QEventLoop()                                                  # 늦은 쓰기가 있어도 덮어쓰지 않음
    QTimer.singleShot(1500, loop.quit)
    loop.exec()
    QApplication.processEvents()
    assert dst.read_bytes() == b"old pdf" and sorted(p.name for p in tmp_path.iterdir()) == ["n.pdf"]
    ok, err = R.html_to_pdf(html, dst, P.NOTICE_MARGIN_MM)               # 다 쓰면 바꿔 넣음
    assert ok, err
    assert dst.read_bytes()[:5] == b"%PDF-" and sorted(p.name for p in tmp_path.iterdir()) == ["n.pdf"]
    before = dst.read_bytes()
    monkeypatch.setattr(R.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("열려 있음")))
    ok, err = R.html_to_pdf(html, dst, P.NOTICE_MARGIN_MM)               # 바꿔 넣기 실패 (다른 프로그램이 열고 있음)
    assert not ok and "바꿔 넣지" in err and dst.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == ["n.pdf"]


def test_pdf_reads_no_local_files(qapp, tmp_path):
    """검토 후속 (PR #17): 보고서는 data URL 사진만 씀 — HTML 안의 file:// 경로는 읽지 않음 (data URL 사진은 그대로 들어감)."""
    import base64
    import random
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    from qis.ui.report_pdf import html_to_pdf
    rnd = random.Random(3)
    img = QImage(160, 160, QImage.Format_RGB32)
    for y in range(160):
        for x in range(160):
            img.setPixelColor(x, y, QColor(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    png = tmp_path / "secret.png"
    assert img.save(str(png))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    data = "data:image/png;base64," + base64.b64encode(bytes(ba)).decode()
    size = {}
    for k, src in (("none", ""), ("file", png.as_uri()), ("data", data)):
        tag = '<img src="' + src + '" width=300>' if src else ""
        html = "<!DOCTYPE html><html><body><p>사진</p>" + tag + "</body></html>"
        ok, err = html_to_pdf(html, tmp_path / f"{k}.pdf", 11)
        assert ok, err
        size[k] = (tmp_path / f"{k}.pdf").stat().st_size
    assert size["data"] > size["none"] + 20000 and size["file"] < size["none"] + 5000, size


def test_reader_without_data_dir(tmp_path, monkeypatch):
    """검토 후속 (PR #17): 데이터 폴더를 모르면 첨부는 없는 것 — 현재 폴더의 files/ 를 읽지 않음."""
    from qis.files import reader
    f = G["files"][0]
    p = tmp_path / "files" / f["id"][:2] / f"{f['id']}.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert reader(None)([f["id"]]) == [] and reader("")([f["id"]]) == []
    assert [x["id"] for x in reader(tmp_path)([f["id"]])] == [f["id"]]


def test_bilingual_values(files):
    """정해진 값은 사전의 영문을 붙이고, 사용자가 만든 값은 그대로. 자동으로 넣는 요구 사항 중 한국어로만 된 줄은 저장된 NCR 도 병기."""
    assert P._val("재작업") == "재작업 (Rework)" and P._val("우리만의 유형 <1>") == "우리만의 유형 &lt;1&gt;" and P._val(None) == ""
    recs = [{**r, "data": {**r["data"], "reqType": "단순 통보", "requirements": ""}} if r["coll"] == "ncrs" and r["id"] == "p12" else r for r in G["base"]]
    h = P.notice_html(Db.from_records(recs, today=G["today"], now=G["now"]), "p12", files.get_many)["html"]
    assert P.WATCH_EN in h
