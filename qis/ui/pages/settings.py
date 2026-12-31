"""설정 (6단계-사1) — v6.1 renderData 의 옵션 탭 여덟: 일반 · 로고 · 서명 · 불량 관리 · 심각도 평가 · NCR · 통보서 · 문서번호 · 대책서 평가 · 협력사 등급.

- 왼쪽 목록 (옵션 · 데이터) 에서 탭을 고르면 오른쪽에 칸 묶음. 글 · 칸 · 값은 qis/domain/settings.py 가 만든 나무 (v6 과 같음 — tests/test_settings_golden.py).
- 칸을 바꾸면 바로 저장 (v6 과 같음): 글 칸은 다 고친 뒤 (Enter · 다른 칸으로), 여러 줄 칸은 다른 칸으로 옮길 때, 고르는 칸은 고를 때.
  qis.db 에 쓰는 것은 설정 문서 (와 읽을 때 정리돼 아직 저장하지 않은 기록 — v6 save() 와 같음). 거부되면 qis.db · 메모리 모두 그대로, 칸도 예전 값으로.
- 안내 (숫자가 아님 · 최소값 / 최대값으로 맞춤 · 확인 필요) 는 v6 toast 와 같은 글로 아래 줄에.
- 보기 전용이면 모든 칸을 끄고 쓰지 않음.
- '데이터 · 백업' 탭은 data_tab.py (6단계-사2a — 지금 백업 · 복원 · 서버판 가져오기).
- 로고 · 서명 올리기 · 삭제 (6단계-사2b): 그림은 qis/ui/images.py 가 v6 과 같은 규칙으로 만들고 설정 저장과 같은 길로 씀.
"""
from __future__ import annotations

import base64
import re
from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import settings as ST
from ...domain.defect_form import _html_date, _html_num
from ..flow import FlowRow
from ..rich import badge
from ..theme import T
from .defect_form import save_changes
from ..gone import gone
from ..widgets import Combo, NoteLabel, grow_text

LATER = "이 버전에서는 쓸 수 없습니다"


def _pick_image(parent, title: str) -> str:
    from PySide6.QtWidgets import QFileDialog
    return QFileDialog.getOpenFileName(parent, title, "", "그림 (*.png *.jpg *.jpeg *.gif *.webp *.bmp);;모든 파일 (*)")[0]


def _ask_delete(parent, title: str, msg: str) -> bool:
    from PySide6.QtWidgets import QMessageBox
    return QMessageBox.question(parent, title, msg or title, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


PICK_IMAGE, ASK_DELETE = [_pick_image], [_ask_delete]          # 시험에서 바꿔 끼움
_BG = re.compile(r'<span class="bg (\w+)">(.*?)</span>')


def rich(html: str | None) -> str:
    """v6 의 배지 (class="bg …") 를 Qt 글 모양으로."""
    return _BG.sub(lambda m: badge(_unesc(m.group(2)), m.group(1)), html or "")


def _unesc(t: str) -> str:
    return t.replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", "\xa0").replace("&amp;", "&")


class ListEdit(QPlainTextEdit):
    """여러 줄 칸 — 다른 칸으로 옮길 때 바뀌었으면 알림 (v6 textarea 의 change)."""

    def __init__(self, text: str, done: Callable[[str], None]):
        super().__init__(text)
        self._orig, self._done = text, done
        self.setTabChangesFocus(True)
        grow_text(self, 90)          # 글에 맞춰 자람 (전에는 150 까지만)

    def commit(self) -> None:
        t = self.toPlainText()
        if t != self._orig:
            self._orig = t
            self._done(t)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.commit()


class SettingsPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None, host=None):
        """host: 주 창 (복원 · 가져오기 — swap_db). 없으면 그 단추를 끔."""
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason, self.host = db, writer, readonly_reason, host
        self.ro = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.tab = "general"
        self.case_seq = 0
        self.ctl: dict[str, QWidget] = {}        # onchange 글 → 칸 (시험 · 다시 그린 뒤 찾기)
        self._busy = False
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        side = QFrame(objectName="panel")
        side.setFixedWidth(190)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(8, 10, 8, 10)
        self.nav_btns: dict[str, QPushButton] = {}
        for g, items in ST.NAV:
            sv.addWidget(QLabel(f"<b style='color:{T['sub']}'>{escape(g)}</b>"))
            for k, lb in items:
                b = QPushButton(lb, checkable=True)
                b.setStyleSheet(f"QPushButton{{text-align:left;padding:6px 10px}} QPushButton:checked{{border-color:{T['pri']};color:{T['pri']};font-weight:600}}")
                b.clicked.connect(lambda _=False, key=k: self.go_tab(key))
                sv.addWidget(b)
                self.nav_btns[k] = b
        server, user = getattr(host, "client", None) is not None, getattr(host, "user", None)
        for k, lb, on in (("shared", "함께 쓰기", not server), ("server", "서버", server or user is None)):      # v6 에 없는 탭 — ST.NAV 는 v6 과 같게 둠
            b = QPushButton(lb, checkable=True)
            b.setStyleSheet(self.nav_btns["backup"].styleSheet())
            b.clicked.connect(lambda _=False, key=k: self.go_tab(key))
            sv.addWidget(b)
            b.setVisible(on)
            self.nav_btns[k] = b
        sv.addStretch(1)
        h.addWidget(side)
        right = QVBoxLayout()
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 16, 0)
        self.title = QLabel()
        head.addWidget(self.title)
        head.addStretch(1)
        self.saved_lb = QLabel(objectName="muted")
        head.addWidget(self.saved_lb)
        right.addLayout(head)
        self.banner = QLabel(objectName="muted", wordWrap=True)
        self.banner.setContentsMargins(16, 4, 16, 0)
        right.addWidget(self.banner)
        self.sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        right.addWidget(self.sc, 1)
        self.status_msg = NoteLabel()
        self.status_msg.setContentsMargins(16, 4, 16, 8)
        right.addWidget(self.status_msg)
        h.addLayout(right, 1)
        self._flash = QTimer(self, singleShot=True, interval=1600)
        self._flash.timeout.connect(lambda: self.saved_lb.setText(""))
        self.refresh()

    # ---- 그리기 ----
    def note(self, m: str) -> None:
        self.status_msg.setText(m)

    def go_tab(self, k: str) -> None:
        self.tab = k
        self.refresh(keep_scroll=False)

    def apply_filter(self, f: dict) -> None:
        """다른 화면에서: {"tab": 탭 이름}."""
        self.go_tab(f.get("tab", self.tab))

    def refresh(self, keep_scroll: bool = True) -> None:
        y = self.sc.verticalScrollBar().value() if keep_scroll else 0
        for k, b in self.nav_btns.items():
            b.setChecked(k == self.tab)
        self.banner.setText(escape(self.ro) if self.ro else "")
        self.banner.setVisible(bool(self.ro))
        self.ctl = {}
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(16, 6, 16, 16)
        if self.tab == "shared":
            self.view = {"title": "함께 쓰기", "groups": [], "help": ""}
            self.title.setText("<h2>함께 쓰기</h2>")
            from .shared_tab import SharedPane
            self.pane = SharedPane(self.host)
            v.addWidget(self.pane)
        elif self.tab == "server":
            self.view = {"title": "서버", "groups": [], "help": ""}
            self.title.setText("<h2>서버</h2>")
            from .server_tab import ServerPane
            self.pane = ServerPane(self.host)
            v.addWidget(self.pane)
        elif self.tab == "backup":
            self.view = {"title": ST.TITLE["backup"], "groups": [], "help": ""}
            self.title.setText(f"<h2>{escape(self.view['title'])}</h2>")
            from .data_tab import DataPane
            self.pane = DataPane(self)
            v.addWidget(self.pane)
        else:
            V = self.view = ST.view(self.db, self.tab, self.case_seq)
            self.title.setText(f"<h2>{escape(V['title'])}</h2>")
            for g in V["groups"]:
                if g["h"]:
                    v.addWidget(QLabel(f"<b>{g['h']}</b>"))
                box = QFrame(objectName="panel")
                bv = QVBoxLayout(box)
                bv.setContentsMargins(12, 6, 12, 6)
                for i, r in enumerate(g["rows"]):
                    if i:
                        line = QFrame(frameShape=QFrame.HLine)
                        line.setStyleSheet(f"color:{T['line']}")
                        bv.addWidget(line)
                    bv.addWidget(self._row(r))
                v.addWidget(box)
            help_ = QLabel(escape(V["help"]), objectName="muted")
            v.addWidget(help_)
            if self.tab == "general":
                v.addWidget(self._look_box())
        v.addStretch(1)
        old = self.sc.takeWidget()
        if old is not None:
            gone(old)
        self.sc.setWidget(body)
        QTimer.singleShot(0, lambda: self.sc.verticalScrollBar().setValue(y))

    def _look_box(self) -> QWidget:
        """화면 스타일 (디자인-1) — 이 PC 에만 기억 (qis.db 에 쓰지 않음 · 보기 전용이어도 고를 수 있음). 다시 켤 때 바뀜."""
        from .. import theme
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 10, 0, 0)
        v.addWidget(QLabel("<b>화면 (이 PC)</b>"))
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 10, 12, 10)
        info = QVBoxLayout()
        info.addWidget(QLabel("화면 스타일"))
        info.addWidget(QLabel("이 PC 에만 적용됩니다. 프로그램을 다시 켜면 바뀝니다. 출력물 (PDF) 모양은 그대로입니다.",
                              objectName="muted", wordWrap=True))
        h.addLayout(info, 1)
        cb = Combo(objectName="themePick")
        for k in ("new", "v61"):
            cb.addItem(theme.NAMES[k], k)
        cb.setCurrentIndex(cb.findData(theme.saved()))
        cb.activated.connect(lambda i: self._pick_theme(cb.itemData(i)))
        h.addWidget(cb)
        v.addWidget(box)
        v.addWidget(self._lang_box())
        return w

    def _lang_box(self) -> QWidget:
        """표시 언어 (qis/ui/lang.py) — 화면 스타일처럼 이 PC 에만 기억, 다시 켤 때 바뀜."""
        from ... import i18n
        from .. import lang
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 10, 12, 10)
        info = QVBoxLayout()
        info.addWidget(QLabel("언어 (Language)"))
        info.addWidget(QLabel("메뉴와 화면 글의 언어입니다. 입력한 내용과 출력물 (PDF · 엑셀) 은 바뀌지 않습니다. 프로그램을 다시 켜면 바뀝니다.",
                              objectName="muted", wordWrap=True))
        h.addLayout(info, 1)
        cb = Combo(objectName="langPick")
        for k, name in i18n.LANGS.items():
            cb.addItem(name, k)
        cb.setCurrentIndex(cb.findData(lang.saved()))
        cb.activated.connect(lambda i: self._pick_lang(cb.itemData(i)))
        h.addWidget(cb)
        return box

    def _pick_lang(self, name: str) -> None:
        from .. import lang
        if name == lang.saved():
            return
        lang.save(name)
        self.note("언어를 바꿨습니다 — 프로그램을 다시 켜면 바뀝니다." if name == "ko" else
                  "The language changes to English when you start QIS again.")

    def _pick_theme(self, name: str) -> None:
        from .. import theme
        if name == theme.saved():
            return
        theme.save(name)
        self.note(f"화면 스타일을 '{theme.NAMES[name]}'(으)로 바꿨습니다 — 프로그램을 다시 켜면 바뀝니다.")

    def _row(self, r: dict) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w) if r["blk"] else QHBoxLayout(w)
        lay.setContentsMargins(0, 6, 0, 6)
        info = QVBoxLayout()
        t = QLabel(rich(r["t"]))
        t.setTextFormat(Qt.RichText)
        info.addWidget(t)
        if r["d"]:
            d = QLabel(rich(r["d"]), wordWrap=True, objectName="muted")
            d.setTextFormat(Qt.RichText)
            info.addWidget(d)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.addLayout(info)
        holder.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lay.addWidget(holder, 1)
        if r["c"]:
            c = FlowRow()
            for n in r["c"]:
                for x in self._node(n):
                    c.addWidget(x)
            cw = QWidget()
            cw.setLayout(c)
            if not r["blk"]:
                cw.setMaximumWidth(520)
            lay.addWidget(cw, 0 if not r["blk"] else 1)
        return w

    def _node(self, n) -> list[QWidget]:
        """나무 요소 하나 → Qt 칸 (들)."""
        if isinstance(n, str):
            return [QLabel(escape(n))]
        tag, a = n["tag"], n["a"]
        on = a.get("onchange")
        if tag == "input" and a.get("type") == "file":
            return []
        if tag == "input":
            e = QLineEdit(n["v"])
            e.setPlaceholderText(a.get("placeholder") or ("YYYY-MM-DD" if a.get("type") == "date" else ""))
            e.setMaximumWidth(140 if a.get("type") in ("number", "date") else 320)
            e.setMinimumWidth(90 if a.get("type") in ("number", "date") else 220)
            orig = n["v"]

            def done(e=e, n=n, orig=orig):
                if self._busy or e.text() == orig:
                    return
                self.commit(n, e.text())
            e.editingFinished.connect(done)
            return self._ctl(on, e)
        if tag == "textarea":
            e = ListEdit(n["v"], lambda t, n=n: self.commit(n, t))
            e.setPlaceholderText(a.get("placeholder") or "")
            return self._ctl(on, e)
        if tag == "select":
            c = Combo()
            for val, text, _ in n["o"]:
                c.addItem(text, val)
            c.setCurrentIndex(next((i for i, (_, _, s) in enumerate(n["o"]) if s), 0))
            c.activated.connect(lambda i, c=c, n=n: self.commit(n, c.itemData(i)))
            if a.get("title"):
                c.setToolTip(a["title"])
            return self._ctl(on, c)
        if tag == "img":
            lb = QLabel()
            pm = _pixmap(a.get("src") or "")
            if pm is not None and not pm.isNull():
                lb.setPixmap(pm.scaled(180, 60, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            return [lb]
        if tag in ("label", "button"):
            text = " ".join(x for x in n.get("k", []) if isinstance(x, str))
            b = QPushButton(text, objectName="danger" if "d" in (a.get("class") or "").split() else "")
            on = a.get("onclick") or next((x["a"].get("onchange") for x in n.get("k", []) if isinstance(x, dict)
                                           and x["a"].get("type") == "file"), "")
            act = ST.file_action(on)
            if act is None:
                b.setEnabled(False)
                b.setToolTip(LATER)
                return [b]
            b.clicked.connect(lambda _=False, act=act: self.image_action(*act))
            return self._ctl(on, b)
        if tag in ("div", "span") and n.get("k") and any(isinstance(x, dict) for x in n["k"]):
            out = []
            for x in n["k"]:
                out += self._node(x)
            return out
        text = "".join(x if isinstance(x, str) else "" for x in n.get("k", []))
        cls = (a.get("class") or "").split()
        if tag == "b":
            return [QLabel(f"<b>{escape(text)}</b>")]
        if "bg" in cls:
            return [QLabel(badge(text, cls[-1]))]
        lb = QLabel(escape(text), objectName="muted" if "muted" in cls else "")
        return [lb]

    def _ctl(self, on: str | None, w: QWidget) -> list[QWidget]:
        if on:
            self.ctl[on] = w
        w.setEnabled(not self.ro)
        return [w]

    def find(self, needle: str) -> QWidget | None:
        """onchange 글에 needle 이 든 칸 (시험)."""
        return next((w for on, w in self.ctl.items() if needle in on), None)

    # ---- 로고 · 서명 (6단계-사2b) ----
    def image_action(self, kind: str, nm=None) -> bool:
        """파일 고르기 → 그림 만들기 → 저장 (v6 setLogo · setSign), 또는 확인 → 지우기 (clearLogo · clearSign). 돌려줌: 저장했는지."""
        if self.ro or self._busy:
            return False
        from ..images import ImageError, logo_url, sign_url
        if kind in ("logo", "sign"):
            path = PICK_IMAGE[0](self, "로고 선택" if kind == "logo" else f"{nm} 서명 선택")
            if not path:
                return False
            try:
                url = logo_url(path) if kind == "logo" else sign_url(path)
            except ImageError as e:
                self.note(("로고 적용 실패: " if kind == "logo" else "서명 등록 실패: ") + str(e))
                return False
            r = again.build(self.db, self, (kind, nm), lambda: ST.set_logo(self.db, url) if kind == "logo" else ST.set_sign(self.db, nm, url))
        else:
            title, msg = ST.ask_text(kind, nm)
            if not ASK_DELETE[0](self, title, msg):
                return False
            r = again.build(self.db, self, (kind, nm), lambda: ST.clear_logo(self.db) if kind == "clear_logo" else ST.clear_sign(self.db, nm))
            return self._save(r, undo="로고를 삭제했습니다" if kind == "clear_logo" else "")     # v6: 로고만 되돌리기 (서명은 없음)
        return self._save(r)

    def _save(self, r, undo: str = "") -> bool:
        from ..undo import Track
        self._busy = True
        try:
            t = Track(self.db, self.writer)
            ok, err, warns = t.save(r.changes, main=("doc", "settings"))
            if ok and undo:
                t.offer(undo)
            if not ok:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.note(" · ".join([*(r.toasts if ok else []), *warns]))
            if ok:
                self.saved_lb.setText("✓ 저장됨")
                self._flash.start()
            self.refresh()
            return ok
        finally:
            self._busy = False

    # ---- 바꾸기 ----
    def commit(self, node: dict, text: str) -> bool:
        """칸 하나를 바꿈 — 바로 저장. 돌려줌: 저장했는지."""
        if self.ro or self._busy:
            return False
        t = node["a"].get("type")
        value = _html_num(text.strip()) if t == "number" else _html_date(text.strip()) if t == "date" else text
        r = again.build(self.db, self, ("set", again.mark(node["a"])), lambda: ST.apply(self.db, node, value))
        if r is None:
            return False
        self._busy = True
        try:
            ok, warns = True, []
            if r.changes:
                ok, err, warns = save_changes(self.db, self.writer, r.changes, main=("doc", "settings"))
                if not ok:
                    from PySide6.QtWidgets import QMessageBox
                    QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.note(" · ".join([*r.toasts, *warns]))
            if ok and r.settings is not None:            # v6 setFlash: 받아들인 값이면 바뀐 것이 없어도 깜빡임
                self.saved_lb.setText("✓ 저장됨")
                self._flash.start()
            self.refresh()                                # 다시 그림 (거부 · 맞춤이면 예전 · 맞춘 값으로) — 옛 칸은 deleteLater
            return ok and bool(r.changes)
        finally:
            self._busy = False


def _pixmap(src: str) -> QPixmap | None:
    m = re.match(r"data:image/[\w.+-]+;base64,(.*)$", src, re.S)
    if not m:
        return None
    try:
        data = base64.b64decode(m.group(1), validate=False)
    except ValueError:
        return None
    pm = QPixmap()
    pm.loadFromData(data)
    return pm
