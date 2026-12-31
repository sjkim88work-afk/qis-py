"""첨부 상자 (7단계-가) — 모든 화면이 같이 쓰는 첨부 부품. v6.1 의 사진 칸 (initPhotoBox · renderPhotoBox) · 문서 칸 (dkRender · renderConc) ·
작은 첨부 줄 (lgThumbs · qqFilesFill) · 사진 크게 보기 (lbOpen) · 사진 고르기 (renderNcrPhotos · renderInvPhotos) 를 하나로.

AttachBox(mode):
  - 'photo' (불량 · 이슈 사진): 사진 카드 (작은 그림 · 설명 칸 · 삭제) + '＋ 사진 추가'. 그림만 받음. 삭제는 물어 봄.
  - 'doc' (NCR 통보서 · 대책서 · 특채 문서): 문서 줄 (종류 · 이름 · 크기 · 날짜 · 저장 전) + 열기 · 빼기 + 추가 줄. 모든 파일을 문서로 (v6 attDocRec).
  - 'chip' (진행 기록 증빙 · 신속대응 항목 · 정기검사 성적서): 작은 그림 · 문서 이름 + ✕. 그림은 사진, 그 밖은 문서 (v6 attImgRec / attDocRec).
붙이는 방법: 파일 선택 · 끌어다 놓기 · 붙여넣기 (Ctrl+V — 클립보드의 그림 · 파일. 'photo' 는 창 어디서나, 'chip' 은 상자 안에 초점이 있을 때 —
v6 과 같음. 'doc' 은 붙여넣기 없음). 그림 파일은 줄여서 (설정 사진 최대 크기 · 품질), 문서는 그대로.
첨부는 화면의 '저장' 때 기록과 함께 저장한다 (qis.write.attach — 파일 먼저, 기록이 거부되면 처음 그대로). 보기 전용이면 붙이기 · 빼기 · 설명 칸이 꺼짐.
"""
from __future__ import annotations

import base64
import tempfile
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import attach as A
from ..domain.defect_form import now_iso
from ..files import Files, NoFiles
from ..remote import RemoteError, RemoteFiles, Unreadable
from .fit import fit_dialog
from .flow import FlowRow
from .gone import gone

# 시험에서 바꿔 끼우는 자리 (창을 띄우지 않게)
UI = {
    "pick": lambda parent, title, flt: QFileDialog.getOpenFileNames(parent, title, "", flt)[0],
    "confirm": lambda parent, title, body: QMessageBox.question(parent, title, body) == QMessageBox.Yes,
    "save_as": lambda parent, name: QFileDialog.getSaveFileName(parent, "저장", str(_downloads() / name))[0],
    "open_url": lambda path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))),
    "lightbox": lambda parent, recs, i: Lightbox(recs, i, parent).exec(),
}


def _downloads() -> Path:
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


def store_of(db) -> Files | NoFiles | RemoteFiles | None:
    return getattr(db, "files", None)


def _none_text(r: dict) -> str:
    """내용이 없는 첨부의 자리에 보일 글."""
    return "불러오지 못한 첨부" if r.get("_unread") else "없는 첨부" if r.get("_missing") else ""


def pixmap(rec: dict | None, w: int, h: int, cover: bool = True) -> QPixmap | None:
    """작은 그림 (thumb, 없으면 data) → w×h (cover: 잘라서 채움 — CSS object-fit:cover)."""
    if not rec:
        return None
    u = rec.get("thumb") or rec.get("data")
    if not A.is_file_url(u) or not str(u).startswith("data:image/"):
        return None
    img = QImage()
    if not img.loadFromData(base64.b64decode(u.split(",", 1)[1])):
        return None
    pm = QPixmap.fromImage(img)
    if cover:
        pm = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        return pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
    return pm.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def sources_from_mime(md, images_only: bool = False) -> list[A.Source]:
    """끌어다 놓기 · 붙여넣기의 내용 → 파일 목록. 파일이 있으면 파일, 없고 그림이면 'image.png' (크롬이 붙여넣은 그림)."""
    out = [A.Source.from_path(u.toLocalFile()) for u in (md.urls() if md.hasUrls() else []) if u.isLocalFile() and Path(u.toLocalFile()).is_file()]
    if not out and md.hasImage():
        img = QImage(md.imageData())
        if not img.isNull():
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            buf.close()
            out = [A.Source.from_bytes(A.PASTE_NAME, bytes(ba), "image/png")]
    if images_only:
        out = [s for s in out if s.is_image]
    return out


def open_rec(parent, rec: dict, store: Files | None, images: list | None = None, notify: Callable[[str], None] | None = None) -> None:
    """첨부 열기 — 그림은 크게 보기 (images 목록 안에서 앞뒤로), 문서는 v6.1 desktop/attach.py open_file 과 같이:
    보기 전용 형식 (PDF · 그림 · 글자) 은 임시 폴더 QIS_열어보기 에 두고 기본 프로그램으로, 그 밖 (실행 파일 · 매크로 문서 등) 은 저장 창으로."""
    notify = notify or (lambda m: QMessageBox.information(parent, "첨부", m))
    if not rec:
        return
    data = rec.get("data")
    if not A.is_file_url(data) and store:
        try:
            g = store.get(rec.get("id"))
        except RemoteError as e:
            notify(f"첨부를 불러오지 못했습니다 — {e}")
            return
        data = g and g.get("data")
    if not A.is_doc(rec) and A.is_file_url(data) and str(data).startswith("data:image/"):
        imgs = [r for r in (images or [rec]) if not A.is_doc(r)]
        i = next((k for k, r in enumerate(imgs) if r.get("id") == rec.get("id")), 0)
        UI["lightbox"](parent, [{**r, "data": data} if r.get("id") == rec.get("id") else r for r in imgs], i)
        return
    if not A.is_file_url(data):
        notify("문서를 불러오지 못했습니다")
        return
    try:
        raw = A.decode_url(data)
        fn = A.open_name(rec.get("name") or "", data)
        if not fn:
            p = UI["save_as"](parent, A.save_name(rec.get("name") or "", data))
            if p:
                Path(p).write_bytes(raw)
                notify(f"저장했습니다: {Path(p).name}")
            return
        d = Path(tempfile.gettempdir()) / A.OPEN_DIR
        d.mkdir(exist_ok=True)
        p = d / fn
        p.write_bytes(raw)
        UI["open_url"](p)
    except (OSError, ValueError) as e:
        notify(f"열지 못했습니다: {e}")


class Lightbox(QDialog):
    """사진 크게 보기 (v6 lbOpen) — 'i / n 설명', ◀ ▶ (← → 키), 저장."""

    def __init__(self, recs: list, i: int = 0, parent=None):
        super().__init__(parent)
        self.recs, self.i = [r for r in recs if r], i
        self.setWindowTitle("사진")
        fit_dialog(self, 1000, 760)
        v = QVBoxLayout(self)
        self.img = QLabel(alignment=Qt.AlignCenter)
        self.img.setMinimumSize(200, 150)
        self.img.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        v.addWidget(self.img, 1)
        h = QHBoxLayout()
        self.prev = QPushButton("◀")
        self.prev.clicked.connect(lambda: self.move(-1))
        self.cap = QLabel()
        self.next = QPushButton("▶")
        self.next.clicked.connect(lambda: self.move(1))
        save = QPushButton("저장")
        save.clicked.connect(self.save)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        for w in (self.prev, self.cap, self.next):
            h.addWidget(w)
        h.addStretch(1)
        h.addWidget(save)
        h.addWidget(close)
        v.addLayout(h)
        self.show_cur()

    def cur(self) -> dict:
        return self.recs[self.i] if self.recs else {}

    def move(self, k: int) -> None:
        if self.recs:
            self.i = (self.i + k) % len(self.recs)
            self.show_cur()

    def show_cur(self) -> None:
        p = self.cur()
        self.cap.setText(f"{self.i + 1} / {len(self.recs)}  {p.get('caption') or ''}")
        u = p.get("data") if A.is_file_url(p.get("data")) else p.get("thumb")
        img = QImage()
        self._pm = QPixmap.fromImage(img) if A.is_file_url(u) and img.loadFromData(base64.b64decode(str(u).split(",", 1)[1])) else None
        self._fit()

    def _fit(self) -> None:
        if getattr(self, "_pm", None):
            self.img.setPixmap(self._pm.scaled(self.img.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._fit()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            self.move(-1 if e.key() == Qt.Key_Left else 1)
            return
        super().keyPressEvent(e)

    def save(self) -> None:
        """v6 lbdl — 이름의 확장자를 내용의 형식에 맞춤 (줄인 사진은 JPG)."""
        p = self.cur()
        d = p.get("data") or p.get("thumb")
        if not A.is_file_url(d):
            return
        m = A.mime_of_url(d).split("/", 1)[-1]
        ext = {"jpeg": "jpg", "svg+xml": "svg"}.get(m, m or "jpg")
        name = Path(str(p.get("name") or "photo")).stem + "." + ext
        path = UI["save_as"](self, A.safe_name(name))
        if path:
            Path(path).write_bytes(A.decode_url(d))


class _Paste(QObject):
    """붙여넣기 (Ctrl+V) — 클립보드에 그림 · 파일이 있을 때만 가로챔 (글자는 칸에 그대로 붙음).
    앱 전체에 하나만 두고, 붙여넣기를 받는 상자가 화면에 보일 때만 앱에 건다 (상자마다 걸면 모든 이벤트가 느려짐)."""

    def __init__(self):
        super().__init__()
        self.boxes: list[AttachBox] = []
        self.on = False

    def add(self, box: "AttachBox") -> None:
        if box not in self.boxes:
            self.boxes.append(box)
        self._sync()

    def discard(self, box) -> None:
        self.boxes = [b for b in self.boxes if b is not box]
        self._sync()

    def _sync(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        if self.boxes and not self.on:
            app.installEventFilter(self)
        elif not self.boxes and self.on:
            app.removeEventFilter(self)
        self.on = bool(self.boxes)

    def _box_for(self, obj: QWidget) -> "AttachBox | None":
        win = obj.window()
        for b in list(self.boxes):
            try:
                if not b.isVisible() or not b.editable or b.window() is not win:
                    continue
            except RuntimeError:                 # 지워진 상자
                self.discard(b)
                continue
            scope = b.paste_scope or b
            if b.paste == "focus" and not (obj is scope or scope.isAncestorOf(obj)):
                continue
            return b
        return None

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if ev.type() not in (QEvent.ShortcutOverride, QEvent.KeyPress) or not isinstance(obj, QWidget):
            return False
        try:
            if not ev.matches(QKeySequence.Paste):
                return False
        except (AttributeError, TypeError):
            return False
        b = self._box_for(obj)
        if b is None:
            return False
        srcs = sources_from_mime(QGuiApplication.clipboard().mimeData(), images_only=b.mode == "photo")
        if not srcs:
            return False
        if ev.type() == QEvent.KeyPress:
            n = b.add_sources(srcs)
            if n and b.mode == "photo":
                b.notify(f"사진 {n}장 붙여넣음")
            elif n:
                b.notify(f"증빙 {n}개 첨부")
        ev.accept()
        return True


_PASTE: _Paste | None = None


def _paste() -> _Paste:
    global _PASTE
    if _PASTE is None:
        _PASTE = _Paste()
    return _PASTE


class AttachBox(QFrame):
    """첨부 상자. items: 지금 보이는 첨부 (불러온 기록 · 새 기록 — 새 것은 isNew). removed: 뺀 기존 첨부 id (저장할 때 v6 처럼 휴지통으로)."""
    changed = Signal()

    def __init__(self, db, ids=(), *, editable: bool = True, mode: str = "photo", add_label: str = "", max_mb: float = A.DOC_MB,
                 accept: str = "", paste: str | None = None, notify: Callable[[str], None] | None = None, empty: str = "",
                 confirm_remove: str = "", parent=None):
        """mode: photo · doc · chip. accept: 파일 고르기 창의 확장자 (v6 accept). paste: None · 'window' · 'focus'.
        confirm_remove: photo 의 삭제 물음 아래 글 (저장 전 사진은 묻지 않음 — v6 removePhoto). empty: 첨부가 없을 때 글 (chip)."""
        super().__init__(parent)
        self.setObjectName("attachBox")              # 모양은 theme.py QSS (objectName · drag 속성) — 여기서 색을 쓰지 않음
        self.setProperty("mode", mode)
        self.setProperty("drag", False)
        self.db, self.mode, self.editable, self.max_mb, self.accept_ext = db, mode, editable, max_mb, accept
        self.paste, self.empty_text, self.confirm_note = paste, empty, confirm_remove
        self.paste_scope: QWidget | None = None       # paste='focus' 일 때 초점이 이 안에 있어야 붙여넣음 (없으면 상자 자신)
        self.add_label = add_label or {"photo": "＋ 사진 추가", "doc": "+ 문서 첨부", "chip": "파일 선택"}[mode]
        self.notify = notify or (lambda m: QMessageBox.information(self, "첨부", m))
        self.store = store_of(db)
        self.items: list[dict] = []
        self.removed: list[str] = []
        self.dirty: set[str] = set()            # 설명을 고친 기존 사진
        self.setAcceptDrops(True)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(4, 4, 4, 4)
        self.body = QWidget()
        self.lay.addWidget(self.body)
        self.extra = QLabel(objectName="attachWarn", wordWrap=True)      # 아래 안내 (특채 문서 경고 등 — v6 docwarn)
        self.extra.hide()
        self.lay.addWidget(self.extra)
        self.lost = QLabel(objectName="attachWarn", wordWrap=True)       # 서버에서 받지 못했다는 안내
        self.lost.hide()
        self.lay.addWidget(self.lost)
        self.load(ids)

    # ---- 붙여넣기 (보일 때만 받음) ----
    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        if self.paste:
            _paste().add(self)

    def hideEvent(self, e) -> None:  # noqa: N802
        super().hideEvent(e)
        if self.paste:
            _paste().discard(self)

    # ---- 내용 ----
    def load(self, ids) -> None:
        """id → 기록 (저장소에서). 없는 첨부는 자리만 둠 — 기록의 id 는 그대로 남음 (v6 은 저장할 때 뺌 — 여기서는 지우지 않음).
        서버에서 받지 못한 첨부 (_unread) 도 자리만 둠. 연결이 끊긴 것이면 뺄 수 없게 함 (_offline) — 없는 첨부로 알고 지우지 않게."""
        gone_, why, bad, tail = {"_missing": True}, "", (), "첨부는 그대로 있습니다. 창을 닫았다가 다시 여세요."
        try:
            got = {r.get("id"): r for r in (self.store.get_many(list(ids or [])) if self.store else [])}
        except Unreadable as e:                  # 읽은 것은 보임
            got, bad, why, tail = {r.get("id"): r for r in e.got}, e.ids, str(e), ""
        except RemoteError as e:
            got, gone_, why = {}, {"_missing": True, "_unread": True, "_offline": True}, str(e)
        self.lost.setText(f"첨부를 불러오지 못했습니다 — {why}\n{tail}".strip() if why else "")
        self.lost.setVisible(bool(why))
        # 저장소에서 읽은 것은 새 첨부가 아님 — 신속대응 · 정기검사 파일은 v6 처럼 isNew:true 를 품고 저장되므로 뺌
        self.items = [{k: v for k, v in got[i].items() if k != "isNew"} if i in got else {"id": i, **gone_, **({"_unread": True} if i in bad else {})} for i in (ids or [])]
        self.removed, self.dirty = [], set()
        self.render()

    def ids(self) -> list[str]:
        return [r["id"] for r in self.items]

    def new_recs(self) -> list[dict]:
        return [r for r in self.items if r.get("isNew")]

    def dirty_recs(self) -> list[dict]:
        return [r for r in self.items if r["id"] in self.dirty and not r.get("isNew")]

    def has_changes(self) -> bool:
        return bool(self.new_recs() or self.removed or self.dirty_recs())

    def committed(self) -> None:
        """저장한 뒤 — 새 첨부는 저장된 것으로."""
        for r in self.items:
            r.pop("isNew", None)
        self.removed, self.dirty = [], set()
        self.render()

    def set_editable(self, on: bool) -> None:
        self.editable = on
        self.render()

    def rec(self, fid: str) -> dict | None:
        return next((r for r in self.items if r["id"] == fid), None)

    # ---- 붙이기 · 빼기 ----
    def add_sources(self, srcs: list[A.Source]) -> int:
        if not self.editable:
            return 0
        if self.mode == "photo":
            imgs = [s for s in srcs if s.is_image]
            if not imgs:
                if srcs:
                    self.notify("이미지 파일만 첨부할 수 있습니다")
                return 0
            srcs = imgs
        n, S = 0, getattr(self.db, "settings", {}) or {}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for s in srcs:
                try:
                    if self.mode == "photo":
                        r, notes = A.img_rec(s, S)
                    elif self.mode == "doc":
                        r, notes = A.doc_rec(s, self.max_mb), []
                    else:
                        r, notes = A.file_rec(s, S, self.max_mb)
                except A.AttachError as e:
                    self.notify(str(e))
                    continue
                for m in notes:
                    self.notify(m)
                self.items.append(r)
                n += 1
        finally:
            QApplication.restoreOverrideCursor()
        if n:
            self.render()
            self.changed.emit()
        return n

    def pick(self) -> int:
        img = A.IMG_ACCEPT
        flt = (f"그림 ({img})" if self.mode == "photo" else
               f"첨부 ({' '.join('*' + e for e in self.accept_ext.split())} {img});;모든 파일 (*)" if self.accept_ext else "모든 파일 (*)")
        paths = UI["pick"](self, "파일 선택", flt)
        return self.add_sources([A.Source.from_path(p) for p in paths or []]) if paths else 0

    def remove(self, i: int) -> bool:
        if not self.editable or not (0 <= i < len(self.items)):
            return False
        r = self.items[i]
        if r.get("_offline"):
            self.notify("불러오지 못한 첨부는 뺄 수 없습니다 — 창을 닫았다가 다시 여세요")
            return False
        if self.mode == "photo":
            note = "" if r.get("isNew") else self.confirm_note
            if not UI["confirm"](self, "사진을 삭제할까요?", "\n\n".join(x for x in [r.get("caption") or r.get("name") or "", note] if x)):
                return False
        if not r.get("isNew") and not r.get("_missing"):
            self.removed.append(r["id"])
        self.dirty.discard(r["id"])
        self.items.pop(i)
        self.render()
        self.changed.emit()
        return True

    def set_caption(self, i: int, text: str) -> None:
        r = self.items[i]
        r["caption"] = text
        if not r.get("isNew"):
            self.dirty.add(r["id"])
        self.changed.emit()

    def open(self, i: int) -> None:
        if 0 <= i < len(self.items):
            open_rec(self, self.items[i], self.store, [r for r in self.items if not r.get("_missing")], self.notify)

    # ---- 끌어다 놓기 ----
    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if self.editable and (e.mimeData().hasUrls() or e.mimeData().hasImage()):
            e.acceptProposedAction()
            self._drag(True)

    def dragLeaveEvent(self, e) -> None:  # noqa: N802
        self._drag(False)

    def _drag(self, on: bool) -> None:
        """끌어다 놓는 동안 상자를 강조 (v6 .docbox.drag) — QSS 의 [drag="true"]."""
        self.setProperty("drag", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def dropEvent(self, e) -> None:  # noqa: N802
        self._drag(False)
        srcs = sources_from_mime(e.mimeData())
        if srcs or self.mode == "photo":
            e.acceptProposedAction()
            self.add_sources(srcs) if srcs else self.notify("이미지 파일만 첨부할 수 있습니다")

    # ---- 그리기 ----
    def render(self) -> None:
        old = self.body
        self.body = QWidget()
        if self.mode == "doc":
            v = QVBoxLayout(self.body)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            for i, r in enumerate(self.items):
                v.addWidget(self._doc_row(i, r))
            if self.editable:
                b = QPushButton(self.add_label, objectName="attachAdd")
                b.clicked.connect(self.pick)
                v.addWidget(b, 0, Qt.AlignLeft)
        else:
            f = FlowRow(self.body, spacing=8 if self.mode == "photo" else 6)
            f.setContentsMargins(0, 0, 0, 0)
            for i, r in enumerate(self.items):
                f.addWidget(self._card(i, r) if self.mode == "photo" else self._chip(i, r))
            if self.editable and self.mode == "photo":
                b = QPushButton(f"{self.add_label}\n클릭 · 끌어놓기\nCtrl+V 붙여넣기", objectName="attachAdd")
                b.setFixedSize(170, 178)
                b.clicked.connect(self.pick)
                f.addWidget(b)
            elif self.mode == "chip":
                if not self.items and self.empty_text:
                    f.addWidget(QLabel(self.empty_text, objectName="muted"))
                if self.editable:
                    b = QPushButton(self.add_label, objectName="attachAddChip")
                    b.clicked.connect(self.pick)
                    f.addWidget(b)
        self.lay.replaceWidget(old, self.body)
        gone(old)

    def _thumb(self, i: int, r: dict, w: int, h: int) -> QToolButton:
        b = QToolButton(objectName="attachThumb")
        pm = pixmap(r, w, h)
        if pm:
            b.setIcon(pm)
            b.setIconSize(QSize(w, h))
        else:
            b.setText(_none_text(r) or "📎")
        b.setFixedSize(w + 4, h + 4)
        b.setToolTip(str(r.get("caption") or r.get("name") or ("없는 첨부 (파일을 찾지 못함)" if r.get("_missing") and not r.get("_unread") else _none_text(r))))
        b.clicked.connect(lambda _=False, k=i: self.open(k))
        return b

    def _card(self, i: int, r: dict) -> QWidget:
        c = QFrame(objectName="attachCard")
        c.setFixedWidth(170)
        v = QVBoxLayout(c)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(4)
        v.addWidget(self._thumb(i, r, 154, 120))
        cap = QLineEdit(str(r.get("caption") or ""), placeholderText="설명 (예: 불량부위, 라벨)")
        cap.setEnabled(self.editable and not r.get("_missing"))
        cap.setReadOnly(bool(r.get("_unread")))
        cap.textEdited.connect(lambda t, k=i: self.set_caption(k, t))
        v.addWidget(cap)
        if self.editable:
            d = QPushButton("삭제", objectName="danger")
            d.clicked.connect(lambda _=False, k=i: self.remove(k))
            v.addWidget(d)
        return c

    def _chip(self, i: int, r: dict) -> QWidget:
        w = QFrame(objectName="attachChip")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        if A.is_doc(r):
            b = QPushButton(f"{A.doc_icon(r)}  {r.get('name') or ''}" + (f"  {A.fmt_bytes(r['size'])}" if r.get("size") else ""),
                            objectName="attachChipDoc")
            b.setToolTip(f"{r.get('name') or ''} — 열기")
            b.clicked.connect(lambda _=False, k=i: self.open(k))
            h.addWidget(b)
        else:
            h.addWidget(self._thumb(i, r, 64, 48))
        if self.editable:
            x = QToolButton(text="✕", objectName="attachRemove")
            x.setToolTip("빼기")
            x.setAccessibleName("첨부 빼기")
            x.clicked.connect(lambda _=False, k=i: self.remove(k))
            h.addWidget(x)
        return w

    def _doc_row(self, i: int, r: dict) -> QWidget:
        w = QFrame(objectName="attachDoc")
        h = QHBoxLayout(w)
        h.setContentsMargins(6, 4, 6, 4)
        h.addWidget(QLabel(A.doc_icon(r) if not r.get("_missing") else "?", objectName="attachKind"))
        name = r.get("name") or _none_text(r)
        sub = (A.fmt_bytes(r["size"]) + " · " if r.get("size") else "") + str(r.get("createdAt") or "")[:10] + (" · 저장 전" if r.get("isNew") else "")
        nv = QVBoxLayout()
        nv.setContentsMargins(0, 0, 0, 0)
        nv.setSpacing(1)
        lb = QLabel(str(name), objectName="attachName")
        lb.setToolTip(str(name))
        nv.addWidget(lb)
        nv.addWidget(QLabel(sub, objectName="muted"))
        h.addLayout(nv, 1)
        o = QPushButton("열기")
        o.setEnabled(not r.get("_missing") or bool(r.get("_unread")))
        o.clicked.connect(lambda _=False, k=i: self.open(k))
        h.addWidget(o)
        if self.editable:
            d = QPushButton("빼기", objectName="danger")
            d.clicked.connect(lambda _=False, k=i: self.remove(k))
            h.addWidget(d)
        return w

    def set_extra(self, text: str) -> None:
        self.extra.setText(text)
        self.extra.setVisible(bool(text))


def head(title: str, hint: str = "") -> QWidget:
    """첨부 칸 제목 (굵은 제목 + 옅은 안내) — 화면마다 같은 모양 (색은 theme.py QSS)."""
    w = QWidget(objectName="attachHead")
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    if title:
        h.addWidget(QLabel(title, objectName="attachTitle"))
    if hint:
        lb = QLabel(hint, objectName="muted", wordWrap=True)
        h.addWidget(lb, 1)
    else:
        h.addStretch(1)
    return w


class PhotoPicker(QWidget):
    """출력에 넣을 사진 고르기 (v6 renderNcrPhotos · renderInvPhotos) — 작은 그림 + 체크 (뺀 사진은 흐리게). excl: 뺀 사진 id."""
    changed = Signal()

    def __init__(self, db, ids, excl=(), *, empty: str = "", missing: str = "", limit: int = 0, editable: bool = True, parent=None):
        super().__init__(parent)
        self.excl = list(excl or [])
        self.limit, self.editable = limit, editable
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        st = store_of(db)
        ids = list(dict.fromkeys(ids or []))
        lost = ""
        try:
            self.recs = st.get_many(ids) if st and ids else []
        except RemoteError as e:
            self.recs, lost = getattr(e, "got", []), f"사진을 불러오지 못했습니다 — {e}"
            missing = lost
        self.boxes: dict[str, QCheckBox] = {}
        if not ids or not self.recs:
            v.addWidget(QLabel(empty if not ids else missing, objectName="muted", wordWrap=True))
            self.note = QLabel()
            return
        row = QWidget()
        f = FlowRow(row, spacing=8)
        f.setContentsMargins(0, 0, 0, 0)
        for r in self.recs:
            c = QWidget()
            cv = QVBoxLayout(c)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(2)
            t = QLabel()
            pm = pixmap(r, 110, 80)
            if pm:
                t.setPixmap(pm)
            t.setFixedSize(110, 80)
            cv.addWidget(t)
            cb = QCheckBox(str(r.get("caption") or "")[:12], checked=r.get("id") not in self.excl)
            cb.setEnabled(editable)
            cb.toggled.connect(lambda on, fid=r.get("id"): self._toggle(fid, on))
            self.boxes[r.get("id")] = cb
            cv.addWidget(cb)
            f.addWidget(c)
        self.note = QLabel(objectName="muted")
        f.addWidget(self.note)
        v.addWidget(row)
        if lost:
            v.addWidget(QLabel(lost, objectName="attachWarn", wordWrap=True))
        self._count()

    def _toggle(self, fid: str, on: bool) -> None:
        if on and fid in self.excl:
            self.excl.remove(fid)
        elif not on and fid not in self.excl:
            self.excl.append(fid)
        self._count()
        self.changed.emit()

    def _count(self) -> None:
        if not self.limit:
            return
        on = sum(1 for r in self.recs if r.get("id") not in self.excl)
        self.note.setText(f"선택 {on}장" + (f" — 앞의 {self.limit}장만 출력됩니다" if on > self.limit else ""))


# ---- 화면이 같이 쓰는 저장 모양 (v6 이 photoPut 에 보내는 기록) ----
def photo_puts(box: AttachBox, owner_id: str) -> list[dict]:
    """불량 · 이슈 사진 (v6 saveDefect · saveIssue): 새 것 · 설명을 고친 것 →
    {id, defectId, name, caption, data, thumb, createdAt, updatedAt} (원래 기록에 없던 값은 v6 JSON 처럼 뺌)."""
    t = now_iso()
    out = []
    for p in [r for r in box.items if r.get("isNew") or r["id"] in box.dirty]:
        if p.get("_missing"):
            continue
        o = {"id": p["id"], "defectId": owner_id, "name": p.get("name"), "caption": p.get("caption") or "", "data": p.get("data"),
             "thumb": p.get("thumb"), "createdAt": p.get("createdAt"), "updatedAt": t}
        out.append({k: v for k, v in o.items() if k in ("id", "defectId", "caption", "updatedAt") or k in p})
    return out
