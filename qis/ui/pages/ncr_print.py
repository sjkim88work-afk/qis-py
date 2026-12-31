"""NCR 통보서 · 8D 보고서 (그리고 대시보드 주간 · 월간 보고 — save_report) 를 PDF 파일로 저장 — v6.1 과 같은 HTML (qis/domain/ncr_print.py) 을 QtWebEngine 으로 PDF 로 (qis/ui/report_pdf.py).

v6.1 은 HTML 을 새 창에 띄워 인쇄 창에서 'PDF로 저장'을 고르게 한다. 이 프로그램은 저장할 곳을 묻고 PDF 를 바로 쓴 뒤, 열어 볼지 묻는다.
파일 이름은 v6 과 같게 (NCR_번호 · 8D_번호) 끝만 .pdf. ask_path · ask_open 을 바꿔 끼우면 시험에서 창 없이 쓸 수 있다.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from ...domain import Db
from ...domain import ncr_print as P
from ...remote import RemoteError
from ..report_pdf import html_to_pdf

_last_dir: list[str] = []          # 마지막에 저장한 폴더 (프로그램을 켜 둔 동안)


_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(fname: str) -> str:
    """파일 이름에 쓸 수 없는 글자 (/ \\ : * ? " < > | 와 제어 문자) 를 _ 로 — 번호에 '/' 가 있어도 폴더로 갈라지지 않게 (검토 PR #29).
    끝의 점 · 빈칸은 지움 (윈도), 윈도 예약 이름 (CON 등) 은 앞에 _."""
    s = _BAD.sub("_", str(fname)).strip().rstrip(". ")
    stem = s.split(".")[0].upper()
    return ("_" + s if stem in _RESERVED else s) or "_"


def default_path(fname: str) -> Path:
    base = _last_dir[-1] if _last_dir else QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
    return Path(base) / safe_name(fname[:-5] + ".pdf" if fname.endswith(".html") else fname)


def _ask_path(parent, default: Path) -> str:
    return QFileDialog.getSaveFileName(parent, "PDF 로 저장", str(default), "PDF (*.pdf)")[0]


def _ask_open(parent, path: str) -> bool:
    return QMessageBox.question(parent, "PDF 저장", f"PDF 로 저장했습니다.\n{path}\n\n지금 열어 볼까요?") == QMessageBox.Yes


ask_path: Callable[[object, Path], str] = _ask_path
ask_open: Callable[[object, str], bool] = _ask_open


_busy: list[bool] = [False]          # PDF 를 만드는 중 (그리는 동안에도 이벤트가 돌아 단추가 다시 눌릴 수 있음)


def busy() -> bool:
    return _busy[0]


def save_pdf(parent, db: Db, kind: str, nid: str, notify: Callable[[str], None] = lambda m: None) -> str:
    """kind: 'notice' (통보서) · '8d' (8D 보고서). 돌려줌: 저장한 PDF 경로 (취소 · 실패 · 다른 출력 중이면 '')."""
    if _busy[0]:
        return ""
    _busy[0] = True
    try:
        return _save_pdf(parent, db, kind, nid, notify)
    finally:
        _busy[0] = False


def _save_pdf(parent, db: Db, kind: str, nid: str, notify: Callable[[str], None]) -> str:
    r = _built(parent, lambda: (P.notice_html if kind == "notice" else P.eightd_html)(db, nid, db.files.get_many))
    if not r:
        return ""
    if r["toast"]:
        notify(r["toast"])
    return _write(parent, r, notify)


def _built(parent, build: Callable[[], dict]) -> dict | None:
    """build() 의 결과. 서버에서 첨부를 받지 못하면 알리고 None — 사진이 빠진 출력을 저장하지 않음."""
    try:
        return build()
    except RemoteError as e:
        QMessageBox.critical(parent, "PDF 를 저장하지 못했습니다", f"첨부를 불러오지 못해 보고서를 만들지 않았습니다 — {e}")
        return None


def save_defect_pdf(parent, db: Db, kind: str, did: str, notify: Callable[[str], None] = lambda m: None) -> str:
    """불량의 출력 — kind: 'far' (FAR 요청서) · 'ica' (사내 대책서). 돌려줌: 저장한 경로 ('' = 취소 · 실패)."""
    from ...domain import def_print as DP
    build = DP.far_html if kind == "far" else DP.ica_html
    return save_report(parent, lambda: build(db, did, db.files.get_many), notify) if db.by_id("defects", did) else ""


def save_report(parent, build: Callable[[], dict], notify: Callable[[str], None] = lambda m: None) -> str:
    """다른 보고 (대시보드 주간 · 월간 보고 등): build() → {html, fname, margin_mm} 를 같은 방법으로 PDF 로. 돌려줌: 저장한 경로 ('' = 취소 · 실패)."""
    if _busy[0]:
        return ""
    _busy[0] = True
    try:
        r = _built(parent, build)
        return _write(parent, r, notify) if r else ""
    finally:
        _busy[0] = False


def _write(parent, r: dict, notify: Callable[[str], None]) -> str:
    """저장할 곳을 묻고 HTML → PDF, 열어 볼지 물음."""
    path = ask_path(parent, default_path(r["fname"]))
    if not path:
        return ""
    if not path.lower().endswith(".pdf"):
        path += ".pdf"
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        ok, err = html_to_pdf(r["html"], path, r["margin_mm"], page_size=r.get("page", "A4"), landscape=r.get("landscape", False))
    finally:
        QApplication.restoreOverrideCursor()
    if not ok:
        QMessageBox.critical(parent, "PDF 를 저장하지 못했습니다", err)
        return ""
    _last_dir.append(str(Path(path).parent))
    notify(f"PDF 로 저장했습니다: {path}")
    if ask_open(parent, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    return path
