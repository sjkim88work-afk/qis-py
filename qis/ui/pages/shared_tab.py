"""설정 › 함께 쓰기 — 공유 폴더로 옮기기 · 연결 · 끊기, 사용자 승인과 권한 (일은 qis/shared.py)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from ... import shared as S

T_OFF = "지금은 이 PC 에서 혼자 씁니다. 회사 네트워크의 공유 폴더로 옮기면 여러 PC 에서 함께 쓸 수 있습니다."
T_MOVE = "이 PC 의 데이터와 첨부를 공유 폴더로 복사하고, 이 PC 의 계정을 관리자로 등록합니다. 처음 한 번, 한 PC 에서만 합니다."
T_JOIN = "다른 PC 에서 이미 옮긴 공유 폴더를 씁니다. 이 PC 에 있던 데이터는 지우지 않고 그대로 둡니다."
T_LEAVE = "이 PC 에서만 공유 폴더를 쓰지 않습니다. 공유 폴더의 데이터는 그대로 있고, 이 PC 는 예전에 쓰던 데이터를 엽니다."
T_SAFE = ("권한은 QIS 안에서만 지켜집니다. 공유 폴더에 들어올 수 있는 사람은 데이터 파일을 직접 열 수 있으므로, "
          "폴더 접근 권한을 QIS 를 쓰는 사람에게만 주세요.")


# 시험에서 바꿔 끼움
def _pick(parent, title: str) -> str:
    return QFileDialog.getExistingDirectory(parent, title)


def _ask(parent, text: str) -> bool:
    return QMessageBox.question(parent, "QIS", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def _tell(parent, text: str, bad: bool = False) -> None:
    (QMessageBox.warning if bad else QMessageBox.information)(parent, "QIS", text)


PICK, ASK, TELL = [_pick], [_ask], [_tell]


class SharedPane(QWidget):
    """host: 주 창 (user · local_dir · writer · store). 없으면 (시험) 안내만."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.user = getattr(host, "user", None)
        self.local = getattr(host, "local_dir", None)
        self.btn: dict[str, QPushButton] = {}
        self.rows: dict[int, tuple[QLineEdit, QComboBox]] = {}
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        if self.user is None:
            self.v.addWidget(QLabel(T_OFF, wordWrap=True))
            self._line("move", "공유 폴더로 옮기기…", T_MOVE, self.move_)
            self._line("join", "공유 폴더에 연결…", T_JOIN, self.join)
            return
        self.v.addWidget(QLabel(f"공유 폴더: {host.db.data_dir}\n이 PC 의 계정: {self.user['username']} · {self.user['name']} · "
                                f"{S.ROLES[self.user['role']]}", wordWrap=True, textFormat=Qt.PlainText))
        if self.user["role"] == "admin" and host.writer is not None:
            self.v.addWidget(QLabel("<b>사용자</b>"))
            self.box = QFrame(objectName="panel")
            self.grid = QGridLayout(self.box)
            self.v.addWidget(self.box)
            self.draw()
        self.v.addWidget(QLabel(T_SAFE, wordWrap=True, objectName="muted"))
        self._line("leave", "이 PC 연결 끊기", T_LEAVE, self.leave)

    def _line(self, key: str, label: str, text: str, fn) -> None:
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.addWidget(QLabel(text, wordWrap=True, objectName="muted"), 1)
        b = QPushButton(label)
        b.setEnabled(self.local is not None)
        b.clicked.connect(fn)
        h.addWidget(b)
        self.btn[key] = b
        self.v.addWidget(box)

    def _quit(self, text: str) -> None:
        """데이터 폴더가 바뀌었으니 끝냄 — 그대로 두면 옛 데이터에 계속 입력하게 됨."""
        TELL[0](self.window(), text + "\n\nQIS 를 끝냅니다. 다시 켜면 적용됩니다.")
        QTimer.singleShot(0, self.host.close)

    def _busy(self, fn):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return fn()
        finally:
            QApplication.restoreOverrideCursor()

    # ---- 옮기기 · 연결 · 끊기 ----
    def move_(self) -> None:
        d = PICK[0](self.window(), "데이터를 둘 공유 폴더 고르기")
        if not d or not ASK[0](self.window(), f"{d}\n\n이 PC 의 데이터를 이 폴더로 복사하고 함께 쓸까요?\n이 PC 의 원본은 지우지 않습니다."):
            return
        dash = self.host.built("dash")
        if hasattr(dash, "rev_flush"):
            dash.rev_flush()                                # 쓰던 검토 의견까지 옮김
        try:
            r = self._busy(lambda: S.create(self.local, Path(d), S.account(), S.display_name()))
            S.connect(self.local, Path(d))
        except (S.SharedError, OSError) as e:
            TELL[0](self.window(), str(e), True)
            return
        self._quit(f"옮겼습니다. 사진 · 첨부 {r['files_filled']}개를 복사했습니다.\n\n다른 PC 에서는 설정 › 함께 쓰기 › '공유 폴더에 연결' 에서 이 폴더를 고르세요.")

    def join(self) -> None:
        d = PICK[0](self.window(), "QIS 공유 폴더 고르기")
        if not d:
            return
        try:
            S.connect(self.local, Path(d))
        except (S.SharedError, OSError) as e:
            TELL[0](self.window(), str(e), True)
            return
        self._quit("공유 폴더에 연결했습니다.")

    def leave(self) -> None:
        if ASK[0](self.window(), "이 PC 에서 공유 폴더 연결을 끊을까요?\n\n" + T_LEAVE):
            S.disconnect(self.local)
            self._quit("연결을 끊었습니다.")

    # ---- 사용자 ----
    def draw(self) -> None:
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.rows = {}
        try:
            us = S.members(self.host.store.con)
        except sqlite3.Error as e:
            self.grid.addWidget(QLabel(f"사용자를 읽지 못했습니다: {e}"), 0, 0)
            return
        for c, t in enumerate(("PC 계정", "이름", "권한", "상태", "")):
            self.grid.addWidget(QLabel(t, objectName="muted"), 0, c)
        for i, u in enumerate(us, 1):
            name, role = QLineEdit(u["name"]), QComboBox()
            for k, lb in S.ROLES.items():
                role.addItem(lb, k)
            role.setCurrentIndex(role.findData(u["role"]))
            self.rows[u["id"]] = (name, role)
            acts = QWidget()
            h = QHBoxLayout(acts)
            h.setContentsMargins(0, 0, 0, 0)
            for key, label, state in {"pending": [("on", "승인", "on"), ("off", "거절", "off")], "on": [("save", "저장", "on"), ("off", "중지", "off")],
                                      "off": [("on", "다시 사용", "on")]}[u["state"]]:
                b = QPushButton(label)
                b.clicked.connect(lambda _=False, m=u["id"], s=state: self.set_(m, s))
                self.btn[f"{key}:{u['username']}"] = b
                h.addWidget(b)
            for c, w in enumerate((QLabel(u["username"], textFormat=Qt.PlainText), name, role, QLabel(S.STATES[u["state"]]), acts)):
                self.grid.addWidget(w, i, c)

    def set_(self, mid: int, state: str) -> None:
        name, role = self.rows[mid]
        try:
            S.set_member(self.host.writer, mid, name=name.text(), role=role.currentData(), state=state)
        except (S.SharedError, sqlite3.Error) as e:
            TELL[0](self.window(), str(e), True)
        self.draw()
