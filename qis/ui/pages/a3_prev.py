"""A3 보고서 미리보기 창 — 저장하기 전에 보고, 글을 고치고, 넣을 사진을 고른 뒤 PDF 로 저장.

v6.1 은 A3 HTML 을 브라우저 새 창에 띄워 글자를 눌러 고친 뒤 인쇄했다 (contenteditable). v7 은 처음에 PDF 로 바로 저장해서
고칠 수가 없었다. 이 창은 같은 HTML 을 앱 안의 웹 보기 (QtWebEngine) 에 띄운다:
- 글자를 눌러 바로 고침 (v6 과 같음 — 고친 내용은 PDF 에만 들어가고 기록에는 저장되지 않음).
- 왼쪽 목록에서 넣을 사진을 고름 (불량 사진 · 진행 기록 사진). 사진 크기도 고름. 다시 그리지 않으므로 고친 글이 사라지지 않음.
- 'PDF 저장' 은 지금 보이는 내용 (고친 글 · 고른 사진) 을 그대로 A3 가로 PDF 로 씀 (qis/ui/report_pdf.py).
- 한 장을 넘으면 알려 줌.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
from typing import Callable

from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from ...domain import a3 as A
from ..fit import fit_dialog
from ..widgets import Combo

PAGE_MM = 400               # .pg 너비 (A3 가로 420mm − 여백) — 창 너비에 맞춰 줄이고 늘림
SIZES = [("small", "작게"), ("mid", "보통"), ("large", "크게")]

# 미리보기에서만: 위의 안내 막대 (v6 인쇄 단추) 는 이 창의 단추가 대신함
_JS_INIT = "(()=>{const b=document.querySelector('.bar'); if(b) b.remove(); return 1})()"
# 한 장을 넘는지: .pg 의 높이 (화면) 가 A3 가로 인쇄 영역 (297 − 9·2 mm) 보다 큰지
_JS_OVER = ("(()=>{const pg=document.querySelector('.pg'); if(!pg) return false; const m=document.createElement('div');"
            "m.style.cssText='position:absolute;visibility:hidden;height:279mm;width:1px'; document.body.appendChild(m);"
            "const lim=m.getBoundingClientRect().height; m.remove();"
            "const cs=getComputedStyle(pg); const h=pg.scrollHeight-parseFloat(cs.paddingTop)-parseFloat(cs.paddingBottom);"
            "return h>lim+1})()")
# 저장할 HTML: 지금 보이는 문서 그대로 (글자를 고치던 칸의 노란 바탕이 남지 않게 포커스를 뺌)
_JS_HTML = "(()=>{if(document.activeElement) document.activeElement.blur(); return '<!doctype html>'+document.documentElement.outerHTML})()"


def _thumb(src: str) -> QPixmap:
    pm = QPixmap()
    try:
        pm.loadFromData(base64.b64decode(src.split(",", 1)[1]))
    except Exception:
        pass
    return pm


class A3Preview(QDialog):
    """r = a3_html 의 결과, items = a3_photos. save_fn(parent, r) → 저장한 경로 (ncr_print._write)."""

    def __init__(self, parent, r: dict, items: list[dict], save_fn: Callable[[QWidget, dict], str]):
        super().__init__(parent)
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.r, self.items, self.save_fn = r, items, save_fn
        self.pick = A.a3_default_pick(items)
        self.size_key = "mid"
        self.saved = ""
        self.over = False
        self._tmp = ""
        self.setWindowTitle("A3 보고서 미리보기")
        self.setAttribute(Qt.WA_DeleteOnClose, False)

        root = QHBoxLayout(self)
        side = QVBoxLayout()
        root.addLayout(side, 0)
        side.addWidget(QLabel("<b>넣을 사진</b>", textFormat=Qt.RichText))
        self.ph_note = QLabel(objectName="muted", wordWrap=True)
        side.addWidget(self.ph_note)
        self.ph = QListWidget()
        self.ph.setIconSize(QSize(150, 100))
        self.ph.setFixedWidth(200)
        self.ph.setSpacing(2)
        for p in items:
            it = QListWidgetItem(QIcon(_thumb(p["src"])), "\n".join(x for x in (p["where"], p["caption"]) if x))
            it.setData(Qt.UserRole, p["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p["id"] in self.pick else Qt.Unchecked)
            it.setToolTip(p["caption"] or p["where"])
            self.ph.addItem(it)
        self.ph.itemChanged.connect(self._ph_changed)
        side.addWidget(self.ph, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("사진 크기"))
        self.size = Combo()
        for k, lab in SIZES:
            self.size.addItem(lab, k)
        self.size.setCurrentIndex(1)
        self.size.currentIndexChanged.connect(lambda _: self._set_size(self.size.currentData()))
        row.addWidget(self.size, 1)
        side.addLayout(row)
        if not items:
            self.ph_note.setText("이 건에는 사진이 없습니다. 불량 · 진행 기록에 사진을 붙이면 여기서 고를 수 있습니다.")
            self.ph.hide()
            self.size.setEnabled(False)
        else:
            self.ph_note.setText("체크한 사진이 '8 사진 자료' 칸에 들어갑니다. 사진 아래 설명도 눌러서 고칠 수 있습니다.")

        main = QVBoxLayout()
        root.addLayout(main, 1)
        top = QHBoxLayout()
        self.help = QLabel("글자를 눌러 바로 고칠 수 있습니다. 고친 내용은 PDF 에만 들어가고 기록에는 저장되지 않습니다.", objectName="muted",
                           wordWrap=True)
        top.addWidget(self.help, 1)
        self.warn = QLabel(objectName="attachWarn")
        self.warn.hide()
        top.addWidget(self.warn)
        self.b_reset = QPushButton("처음 내용으로")
        self.b_reset.setToolTip("고친 글 · 고른 사진을 모두 처음대로")
        self.b_reset.clicked.connect(self.reset)
        top.addWidget(self.b_reset)
        self.b_save = QPushButton("PDF 저장", objectName="primary")
        self.b_save.clicked.connect(self.save)
        top.addWidget(self.b_save)
        b_close = QPushButton("닫기")
        b_close.clicked.connect(self.reject)
        top.addWidget(b_close)
        main.addLayout(top)

        self.profile = QWebEngineProfile()                   # 기록이 남지 않는 프로필 (부모 없음 — 페이지를 먼저 지운 뒤 지움)
        self.view = QWebEngineView(self)
        self.wpage = QWebEnginePage(self.profile)
        st = self.wpage.settings()
        st.setAttribute(QWebEngineSettings.JavascriptEnabled, True)       # 글자 고치기 · 사진 켜고 끄기에 씀 (문서 안에 스크립트는 없음)
        st.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        st.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, False)
        self.view.setPage(self.wpage)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        main.addWidget(self.view, 1)
        self.ready = False
        self.wpage.loadFinished.connect(self._loaded)

        self._tick = QTimer(self)                             # 글을 고치다 한 장을 넘는지 가끔 봄
        self._tick.setInterval(1500)
        self._tick.timeout.connect(self.check_over)
        fit_dialog(self, 1500, 940, "a3_prev")
        self.finished.connect(lambda _r: self._cleanup())
        self.destroyed.connect(lambda *_a, pg=self.wpage, pf=self.profile: _free(pg, pf))
        self._load()

    # ---- 문서 ----
    def html(self) -> str:
        return A.a3_with_photos(self.r["html"], self.items, self.pick, self.size_key)

    def _load(self) -> None:
        self.ready = False
        self._drop_tmp()
        fd, self._tmp = tempfile.mkstemp(suffix=".html", prefix="qis_a3_")      # setHtml 은 2MB 까지 (사진이 많으면 잘림)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(self.html())
        self.wpage.load(QUrl.fromLocalFile(self._tmp))

    def _loaded(self, ok: bool) -> None:
        self._drop_tmp()
        if not ok:
            return
        self.wpage.runJavaScript(_JS_INIT, 0, lambda _r: None)
        self.ready = True
        self._fit_zoom()
        self.check_over()
        self._tick.start()

    def _fit_zoom(self) -> None:
        mm = self.logicalDpiX() / 25.4
        w = max(self.view.width() - 30, 300)
        self.view.setZoomFactor(max(0.3, min(1.5, w / ((PAGE_MM + 6) * mm))))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if getattr(self, "ready", False):
            self._fit_zoom()

    def js(self, code: str, timeout_ms: int = 10000):
        """스크립트를 돌리고 결과를 기다림 (이벤트는 계속 돎)."""
        loop = QEventLoop()
        out = {"v": None}

        def done(v) -> None:
            out["v"] = v
            loop.quit()
        self.wpage.runJavaScript(code, 0, done)
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        return out["v"]

    def wait_ready(self, timeout_ms: int = 20000) -> bool:
        if self.ready:
            return True
        loop = QEventLoop()
        self.wpage.loadFinished.connect(loop.quit)
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        return self.ready

    # ---- 사진 ----
    def _ph_changed(self, it: QListWidgetItem) -> None:
        pid = it.data(Qt.UserRole)
        on = it.checkState() == Qt.Checked
        self.pick = [p["id"] for p in self.items if (p["id"] == pid and on) or (p["id"] != pid and p["id"] in self.pick)]
        if self.ready:
            self.wpage.runJavaScript(
                f"(()=>{{const ids={json.dumps(self.pick)};"
                "document.querySelectorAll('#a3ph figure').forEach(f=>f.classList.toggle('off',!ids.includes(f.dataset.pid)));"
                "const s=document.getElementById('a3ph'); if(s) s.classList.toggle('off',!ids.length); return 1})()",
                0, lambda _r: self.check_over())

    def set_picked(self, ids: list[str]) -> None:
        """사진 고르기 (시험에서도 씀) — 목록의 체크와 같게."""
        for i in range(self.ph.count()):
            it = self.ph.item(i)
            want = Qt.Checked if it.data(Qt.UserRole) in ids else Qt.Unchecked
            if it.checkState() != want:
                it.setCheckState(want)

    def _set_size(self, key: str) -> None:
        self.size_key = key
        if self.ready:
            self.wpage.runJavaScript(
                f"(()=>{{const s=document.getElementById('a3ph'); if(s) s.style.setProperty('--ph','{A.PH_SIZES.get(key, 55)}mm'); return 1}})()",
                0, lambda _r: self.check_over())

    # ---- 한 장 넘는지 ----
    def check_over(self) -> None:
        if not self.ready:
            return
        self.wpage.runJavaScript(_JS_OVER, 0, self._show_over)

    def _show_over(self, over) -> None:
        self.over = bool(over)
        self.warn.setText("한 장을 넘습니다 — 사진을 줄이거나 크기를 작게 하세요")
        self.warn.setVisible(self.over)

    # ---- 단추 ----
    def reset(self) -> None:
        if QMessageBox.question(self, "처음 내용으로", "고친 글과 고른 사진을 모두 처음대로 돌릴까요?") != QMessageBox.Yes:
            return
        self.pick = A.a3_default_pick(self.items)
        self.size_key = "mid"
        self.ph.blockSignals(True)
        self.set_picked(self.pick)
        self.ph.blockSignals(False)
        self.size.blockSignals(True)
        self.size.setCurrentIndex(1)
        self.size.blockSignals(False)
        self._load()

    def current_html(self) -> str:
        if not self.wait_ready():
            return ""
        v = self.js(_JS_HTML)
        return v if isinstance(v, str) else ""

    def save(self) -> str:
        """지금 보이는 내용을 PDF 로. 돌려줌: 저장한 경로 ('' = 취소 · 실패)."""
        html = self.current_html()
        if not html:
            QMessageBox.critical(self, "PDF 를 저장하지 못했습니다", "미리보기를 아직 그리지 못했습니다. 잠시 뒤 다시 누르세요.")
            return ""
        if self.js(_JS_OVER) and QMessageBox.question(
                self, "PDF 저장", "내용이 A3 한 장을 넘어 2쪽 이상이 됩니다.\n그래도 저장할까요?") != QMessageBox.Yes:
            return ""
        path = self.save_fn(self, {**self.r, "html": html})
        if path:
            self.saved = path
        return path

    def _drop_tmp(self) -> None:
        if self._tmp:
            try:
                os.unlink(self._tmp)
            except OSError:
                pass
            self._tmp = ""

    def _cleanup(self) -> None:
        self._tick.stop()
        self._drop_tmp()
        self.ready = False
        import shiboken6
        if shiboken6.isValid(self.view):
            shiboken6.delete(self.view)               # 보기 → 페이지 → 프로필 순서로 바로 지움
        _free(self.wpage, self.profile)
        self.deleteLater()


def _free(page, profile) -> None:
    """창이 지워진 뒤: 페이지를 먼저 지우고 프로필을 지움 (거꾸로면 Qt 경고)."""
    import shiboken6
    for o in (page, profile):
        if shiboken6.isValid(o):
            shiboken6.delete(o)
