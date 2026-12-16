"""보고서 HTML → PDF 파일 (QtWebEngine — 크롬과 같은 그리기라 v6 출력의 CSS grid · flex A4 양식이 그대로 나옴).

v6.1 은 보고서 HTML 을 새 창에 띄우고 사용자가 인쇄 창에서 'PDF로 저장'을 고른다.
이 프로그램은 같은 HTML 을 앱 안에서 바로 PDF 로 저장한다 (용지 · 방향 · 여백은 v6 인쇄 CSS 의 @page 와 같게 — 보통 A4 세로, A3 보고서는 A3 가로).
HTML 은 임시 파일로 써서 연다 (setHtml 은 2MB 까지라 사진이 많으면 잘림). 자바스크립트는 끈다 (보고서의 인쇄 막대 · 자동 인쇄는 PDF 에 필요 없음).
PDF 는 같은 폴더의 임시 파일 (.part) 에 쓰고, 다 쓰면 그때 바꿔 넣는다 — 시간이 넘거나 실패하면 있던 PDF 는 그대로 (늦게 덮어쓰지도 않음).
"""
from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

from PySide6.QtCore import QEventLoop, QMarginsF, QTimer, QUrl
from PySide6.QtGui import QPageLayout, QPageSize


def html_to_pdf(html: str, dst: str | Path, margin_mm: float = 11, timeout_ms: int = 60000, page_size: str = "A4",
                landscape: bool = False) -> tuple[bool, str]:
    """돌려줌: (성공, 실패 이유). 끝날 때까지 기다림 (이벤트는 계속 돎). page_size: 'A4' · 'A3' (A3 보고서는 A3 가로 — v6 @page 와 같게)."""
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    dst = Path(dst)
    part = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.part")
    fd, tmp = tempfile.mkstemp(suffix=".html", prefix="qis_report_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(html)
    profile = QWebEngineProfile()                     # 기록이 남지 않는 프로필 (쿠키 · 캐시를 디스크에 쓰지 않음)
    page = QWebEnginePage(profile)
    page.settings().setAttribute(QWebEngineSettings.JavascriptEnabled, False)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, False)   # 보고서는 data URL 만 씀 (다른 파일을 읽지 않게)
    loop = QEventLoop()
    st = {"ok": False, "err": "시간 초과"}

    def loaded(ok: bool) -> None:
        if not ok:
            st["err"] = "보고서를 그리지 못했습니다"
            loop.quit()
            return
        lay = QPageLayout(QPageSize(getattr(QPageSize, page_size)), QPageLayout.Landscape if landscape else QPageLayout.Portrait, QMarginsF(margin_mm, margin_mm, margin_mm, margin_mm), QPageLayout.Millimeter)
        page.printToPdf(str(part), lay)

    def printed(path: str, ok: bool) -> None:
        st["ok"], st["err"] = ok, "" if ok else "PDF 파일을 쓰지 못했습니다 (폴더 · 권한 확인)"
        loop.quit()
    page.loadFinished.connect(loaded)
    page.pdfPrintingFinished.connect(printed)
    QTimer.singleShot(timeout_ms, loop.quit)
    try:
        page.load(QUrl.fromLocalFile(tmp))
        loop.exec()
    finally:
        import shiboken6
        shiboken6.delete(page)                        # 페이지를 먼저 지우고 프로필을 지움 (거꾸로면 Qt 경고)
        shiboken6.delete(profile)
        try:
            os.unlink(tmp)
        except OSError:
            pass
    try:
        if st["ok"] and part.exists():
            os.replace(part, dst)                     # 다 쓴 것만 바꿔 넣음 (같은 폴더라 한 번에)
        elif st["ok"]:
            st["ok"], st["err"] = False, "PDF 파일을 쓰지 못했습니다 (폴더 · 권한 확인)"
    except OSError:
        st["ok"], st["err"] = False, "PDF 파일을 바꿔 넣지 못했습니다 (다른 프로그램이 열고 있는지 확인)"
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
    return st["ok"] and dst.exists(), st["err"]


def pdf_info(path: str | Path) -> dict:
    """PDF 의 쪽수와 글자 (시험 · 점검용 — QtPdf)."""
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    doc.load(str(path))
    n = doc.pageCount()
    text = "\n".join(doc.getAllText(i).text() for i in range(n))
    doc.close()
    return {"pages": n, "text": text}
