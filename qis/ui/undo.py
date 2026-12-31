"""삭제 뒤 10초 '되돌리기' (v6 offerUndo · doUndo).

v6 은 지우기 전 화면 데이터 전체를 사본으로 두고, '되돌리기' 를 누르면 그 사본으로 바꿔 저장한다.
이 프로그램은 삭제가 실제로 저장한 기록만 되돌린다: 지우기 전 저장돼 있던 내용 (db.stored) 을 다시 저장 —
지운 기록은 다시 살리고 함께 바뀐 기록 (연결 해제 등) 은 원래대로. 그 사이에 그 기록이 다시 바뀌었으면 (다른 창 · 저장)
덮어쓰지 않고 거부한다. 첨부 파일은 지울 때 남겨 두므로 되돌릴 것이 없다.

화면은 save_changes 대신 Track.save 로 저장하고, 다 되면 Track.offer(안내) 를 부른다.
주 창 (MainWindow) 이 BARS 에 되돌리기 줄을 올려 둔다 — 없으면 (창만 띄운 시험) LAST 에만 남는다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton

from ..domain import Db

TOAST_MS, TOAST_MAX_MS = 3500, 8000     # 알림 줄: 3.5초 + 글자마다 0.04초, 길어도 8초
UNDO_MS = 10000                 # v6 offerUndo 의 10초
BARS: list = []                 # 주 창의 되돌리기 줄 (UndoBar)
LAST: list = []                 # 마지막으로 내놓은 되돌리기 (시험 · 주 창이 없을 때)
STALE = "그 뒤에 다시 바뀐 기록이 있어 되돌리지 않았습니다"


def _state(db: Db, coll: str, rid):
    if coll == "doc":
        return copy.deepcopy(db.settings if rid == "settings" else db.bom)
    return copy.deepcopy(db.stored.get(coll, {}).get(rid))


def _mem(db: Db, coll: str, rid):
    """메모리 (db.c) 의 그 기록과 자리 — 읽을 때 정리된 값 (저장된 값과 다를 수 있음)."""
    if coll == "doc":
        return None
    for n, x in enumerate(db.c.get(coll, [])):
        if x.get("id") == rid:
            return n, copy.deepcopy(x)
    return None, None


def _restore_mem(db: Db, coll: str, rid, mem) -> None:
    """되돌린 뒤 메모리를 지우기 전 메모리로 — 저장된 값 (정리 전) 이 메모리에 들어가 읽을 때의 정리가 풀리지 않게.
    저장된 값과 다르면 v6 처럼 다음 저장 때 다시 보냄."""
    if coll == "doc" or mem is None:
        return
    pos, rec = mem
    lst = db.c.setdefault(coll, [])
    lst[:] = [x for x in lst if x.get("id") != rid]
    if rec is not None:
        lst.insert(min(pos, len(lst)), copy.deepcopy(rec))


@dataclass
class Undo:
    db: Db
    writer: object
    msg: str
    items: list = field(default_factory=list)       # [(coll, id, 지우기 전, 지운 뒤)] — 실제로 바뀐 것만
    mem: dict = field(default_factory=dict)         # {(coll, id): (자리, 지우기 전 메모리 기록)}

    def run(self) -> tuple[bool, str]:
        """되돌림. 돌려줌: (성공, 실패 이유)."""
        from .pages.defect_form import COLL_KO, save_changes
        if self.writer is None:
            return False, "이 DB 에는 저장할 수 없습니다"
        for k, i, _b, a in self.items:
            if _state(self.db, k, i) != a:
                return False, f"{STALE} ({COLL_KO.get(k, k)} {i})"
        ok, err, _w = save_changes(self.db, self.writer, [(k, i, b) for k, i, b, _a in self.items])
        for k, i, b, _a in self.items:
            if _state(self.db, k, i) == b:              # 되돌려 저장된 것만
                _restore_mem(self.db, k, i, self.mem.get((k, i)))
        self.db.changed()
        return ok, err


class Track:
    """삭제가 저장하는 기록의 '지우기 전' 을 모아 둠 — 여러 번 나눠 저장해도 (협력사 삭제) 처음 것을 씀."""

    def __init__(self, db: Db, writer):
        self.db, self.writer = db, writer
        self.before: dict = {}
        self.mem: dict = {}

    def save(self, changes: list, main=None) -> tuple[bool, str, list[str]]:
        from .pages.defect_form import save_changes
        for k, i, _d in changes:
            self.before.setdefault((k, i), _state(self.db, k, i))
            self.mem.setdefault((k, i), _mem(self.db, k, i))
        return save_changes(self.db, self.writer, changes, main=main)

    def offer(self, msg: str) -> Undo | None:
        u = self.build(msg)
        if u is not None:
            LAST[:] = [u]
            for bar in BARS:
                bar.show_undo(u)
        return u

    def build(self, msg: str) -> Undo | None:
        """되돌리기만 만듦 (줄은 띄우지 않음)."""
        items = []
        for (k, i), b in self.before.items():
            a = _state(self.db, k, i)
            if a != b:
                items.append((k, i, b, a))
        if not items or self.writer is None:
            return None
        return Undo(self.db, self.writer, msg, items, {(k, i): self.mem.get((k, i)) for k, i, _b, _a in items})


class UndoBar(QFrame):
    """창 아래 가운데 어두운 줄: 안내 + '되돌리기' (v6 #undo). 10초 뒤 사라짐, 다시 지우면 처음부터 다시 셈."""

    def __init__(self, parent=None, done=None):
        super().__init__(parent, objectName="undoBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 9, 10, 9)
        h.setSpacing(12)
        self.label = QLabel()
        self.btn = QPushButton("되돌리기")
        self.btn.clicked.connect(lambda _=False: self.undo())
        h.addWidget(self.label)
        h.addWidget(self.btn)
        self.done = done                                 # 되돌린 뒤 (화면 다시 그리기)
        self.u: Undo | None = None
        self.timer = QTimer(self, singleShot=True, interval=UNDO_MS)
        self.timer.timeout.connect(self.clear)
        self.hide()

    def show_undo(self, u: Undo) -> None:
        self.u = u
        self.label.setText(u.msg)
        self.btn.show()
        self.show()
        self.place()
        self.raise_()
        self.timer.start()

    def toast(self, text: str) -> None:
        """저장 결과 같은 알림을 잠깐 보임 (글이 길면 조금 더 오래). 되돌리기를 내놓은 동안에는 그 줄을 덮지 않음."""
        if self.u is not None:
            return
        self.label.setText(text)
        self.btn.hide()
        self.show()
        self.place()
        self.raise_()
        self.timer.start(min(TOAST_MAX_MS, TOAST_MS + 40 * len(text)))

    def clear(self) -> None:
        self.timer.stop()
        if self.u is not None and LAST and LAST[0] is self.u:
            LAST.clear()
        self.u = None
        self.hide()

    def place(self) -> None:
        """부모 창 아래 가운데 (v6 left:50% · bottom:18px)."""
        p = self.parentWidget()
        if p is None:
            return
        self.adjustSize()
        self.move(max(0, (p.width() - self.width()) // 2), max(0, p.height() - self.height() - 18))

    def undo(self) -> bool:
        u = self.u
        self.clear()
        if u is None:
            return False
        ok, err = u.run()
        if not ok:
            QMessageBox.warning(self.window(), "되돌리지 못했습니다", err)
        if self.done:
            self.done()
        if ok:                                           # v6 toast('되돌렸습니다') — 잠깐 보였다 사라짐
            self.label.setText("되돌렸습니다")
            self.btn.hide()
            self.show()
            self.place()
            self.raise_()
            self.timer.start(2500)
        return ok
