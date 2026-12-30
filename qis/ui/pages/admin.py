"""관리자 화면 (함께 쓰기에서만 — 2026-12-26 사용자) — 관리자 계정과 비밀번호로 로그인해야 열림. 사용자 승인 · 권한, 변경 이력, 비밀번호.

- 조회 · 작성자의 PC 에서도 관리자가 자기 계정으로 로그인할 수 있음. 여기서 한 일은 로그인한 관리자의 이름으로 이력에 남음.
- 비밀번호가 없는 관리자는 자기 계정의 PC 에서만 처음 비밀번호를 정함 (다른 PC 에서 먼저 정해 가로채지 못하게).
- 10분 동안 아무 일도 하지 않으면 저절로 로그아웃.
일은 qis/shared.py 가 함.
"""
from __future__ import annotations

import sqlite3
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ... import shared as S
from ..gone import gone
from ..widgets import Combo

IDLE_MS = 600_000             # 이만큼 쓰지 않으면 로그아웃
TRIES, WAIT_S = 5, 60         # 잇달아 틀리면 잠시 기다림
T_FIRST = f"아직 비밀번호가 없습니다. 쓸 비밀번호를 정하세요 ({S.PW_MIN}자 이상)."
T_OTHER = "이 관리자는 아직 비밀번호를 정하지 않았습니다. 그 관리자의 PC 에서 먼저 정해야 합니다."
T_AUDIT = "모든 등록 · 수정 · 삭제와 관리자 로그인 기록을 봅니다."
T_FORGOT = "비밀번호를 잊으면 다른 관리자가 초기화해야 합니다. 관리자를 두 명 이상 두세요."


def _ask(parent, text: str) -> bool:
    return QMessageBox.question(parent, "QIS", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


ASK = [_ask]                  # 시험에서 바꿔 끼움


def _pw(hint: str) -> QLineEdit:
    return QLineEdit(echoMode=QLineEdit.Password, placeholderText=hint, maximumWidth=320)


class AdminPage(QWidget):
    def __init__(self, host):
        super().__init__(objectName="page")
        self.host = host
        self.session: S.Session | None = None
        self.fails, self.wait_till = 0, 0.0
        self.dlg = None
        self.idle = QTimer(self, singleShot=True, interval=IDLE_MS)
        self.idle.timeout.connect(lambda: self.lock("오래 쓰지 않아 로그아웃했습니다."))
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        v.addWidget(self.sc)
        self.refresh()

    # ---- 그리기 ----
    def refresh(self) -> None:
        self.btn: dict[str, QPushButton] = {}
        self.rows: dict[int, tuple[QLineEdit, QComboBox]] = {}
        body = QWidget()
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(28, 16, 28, 16)
        self.msg = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        try:
            self._main() if self.session else self._login()
        except sqlite3.Error as e:
            self.msg.setText(f"공유 폴더의 데이터를 읽지 못했습니다: {e}")
        self.v.addWidget(self.msg)
        self.v.addStretch(1)
        old = self.sc.takeWidget()
        if old is not None:
            gone(old)
        self.sc.setWidget(body)

    def _btn(self, key: str, label: str, fn) -> QPushButton:
        b = self.btn[key] = QPushButton(label)
        b.clicked.connect(lambda _=False: fn())
        return b

    def _login(self) -> None:
        box = QFrame(objectName="panel", maximumWidth=460)
        g = QVBoxLayout(box)
        g.addWidget(QLabel("<b>관리자 로그인</b>"))
        self.who = Combo()
        me = self.host.user["username"].casefold()
        for u in S.members(self.host.store.con):
            if u["role"] == "admin" and u["state"] == "on":
                self.who.addItem(f"{u['name']} ({u['username']})", u)
                if u["username"].casefold() == me:
                    self.who.setCurrentIndex(self.who.count() - 1)
        g.addWidget(self.who)
        self.hint = QLabel(wordWrap=True, objectName="muted")
        g.addWidget(self.hint)
        self.pw, self.pw2 = _pw("비밀번호"), _pw("비밀번호 한 번 더")
        g.addWidget(self.pw)
        g.addWidget(self.pw2)
        b = self._btn("login", "로그인", self.login)
        b.setObjectName("primary")
        self.pw.returnPressed.connect(lambda: self.pw2.setFocus() if self.first else self.login())
        self.pw2.returnPressed.connect(self.login)
        g.addWidget(b, 0, Qt.AlignLeft)
        self.v.addWidget(box)
        self.who.currentIndexChanged.connect(lambda _: self._who())
        self._who()

    def _who(self) -> None:
        u = self.who.currentData()
        mine = u["username"].casefold() == self.host.user["username"].casefold()
        self.first = not u["has_pw"] and mine
        self.hint.setText("" if u["has_pw"] else T_FIRST if mine else T_OTHER)
        self.hint.setVisible(not u["has_pw"])
        self.pw.setEnabled(u["has_pw"] or mine)
        self.btn["login"].setEnabled(u["has_pw"] or mine)
        self.btn["login"].setText("비밀번호 정하고 로그인" if self.first else "로그인")
        self.pw2.setVisible(self.first)
        self.pw.clear()
        self.pw2.clear()

    def _main(self) -> None:
        me = self.session.user
        top = QHBoxLayout()
        top.addWidget(QLabel(f"{me['name']} ({me['username']}) 관리자로 로그인했습니다.", textFormat=Qt.PlainText), 1)
        top.addWidget(self._btn("logout", "로그아웃", self.lock))
        self.v.addLayout(top)

        self.v.addWidget(QLabel("<b>사용자</b>"))
        box = QFrame(objectName="panel")
        grid = QGridLayout(box)
        self.v.addWidget(box)
        for c, t in enumerate(("PC 계정", "이름", "권한", "상태", "")):
            grid.addWidget(QLabel(t, objectName="muted"), 0, c)
        for i, u in enumerate(S.members(self.session.db.conn), 1):
            name, role = QLineEdit(u["name"]), Combo()
            for k, lb in S.ROLES.items():
                role.addItem(lb, k)
            role.setCurrentIndex(role.findData(u["role"]))
            self.rows[u["id"]] = (name, role)
            acts = QWidget()
            h = QHBoxLayout(acts)
            h.setContentsMargins(0, 0, 0, 0)
            for key, label, state in {"pending": [("on", "승인", "on"), ("off", "거절", "off")], "on": [("save", "저장", "on"), ("off", "중지", "off")],
                                      "off": [("on", "다시 사용", "on")]}[u["state"]]:
                h.addWidget(self._btn(f"{key}:{u['username']}", label, lambda m=u["id"], s=state: self.set_(m, s)))
            if u["has_pw"] and u["id"] != me["id"]:
                h.addWidget(self._btn(f"reset:{u['username']}", "비밀번호 초기화", lambda u=u: self.reset(u)))
            h.addStretch(1)
            for c, w in enumerate((QLabel(u["username"], textFormat=Qt.PlainText), name, role, QLabel(S.STATES[u["state"]]), acts)):
                grid.addWidget(w, i, c)

        self.v.addWidget(QLabel("<b>변경 이력</b>"))
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.addWidget(QLabel(T_AUDIT, wordWrap=True, objectName="muted"), 1)
        h.addWidget(self._btn("audit", "변경 이력 보기", self.open_audit))
        self.v.addWidget(box)

        self.v.addWidget(QLabel("<b>내 비밀번호 바꾸기</b>"))
        box = QFrame(objectName="panel")
        g = QVBoxLayout(box)
        g.addWidget(QLabel(T_FORGOT, wordWrap=True, objectName="muted"))
        self.old, self.new, self.new2 = _pw("지금 비밀번호"), _pw(f"새 비밀번호 ({S.PW_MIN}자 이상)"), _pw("새 비밀번호 한 번 더")
        for e in (self.old, self.new, self.new2):
            g.addWidget(e)
        g.addWidget(self._btn("pw", "바꾸기", self.change_pw), 0, Qt.AlignLeft)
        self.v.addWidget(box)

    # ---- 로그인 ----
    def login(self) -> None:
        left = self.wait_till - time.monotonic()
        if left > 0:
            self.msg.setText(f"여러 번 틀렸습니다. {int(left) + 1}초 뒤에 다시 하세요.")
            return
        acc, pw = self.who.currentData()["username"], self.pw.text()
        try:
            if self.first:
                if pw != self.pw2.text():
                    self.msg.setText("두 비밀번호가 다릅니다.")
                    return
                S.first_password(self.host.store.path, self.host.user["username"], pw)
            self.session = S.login(self.host.store.path, acc, pw)
        except S.WrongPassword as e:
            self.fails += 1
            if self.fails >= TRIES:
                self.fails, self.wait_till = 0, time.monotonic() + WAIT_S
            self.pw.clear()
            self.msg.setText(str(e))
            return
        except (S.SharedError, sqlite3.Error, OSError) as e:
            self.msg.setText(str(e))
            return
        self.fails = 0
        self.idle.start()
        self.refresh()

    def lock(self, why: str = "") -> None:
        self.idle.stop()
        if self.session is None:
            return
        s, self.session = self.session, None
        if self.dlg is not None:
            self.dlg.reject()                      # 자리를 비운 사이 열려 있던 변경 이력도 닫음
        s.close()
        self.refresh()
        self.msg.setText(why)

    # ---- 일 ----
    def _do(self, fn, done: str) -> None:
        self.idle.start()
        try:
            fn()
        except (S.SharedError, sqlite3.Error) as e:
            self.msg.setText(str(e))
            return
        self.refresh()
        self.msg.setText(done)

    def set_(self, mid: int, state: str) -> None:
        name, role = self.rows[mid]
        self._do(lambda: S.set_member(self.session, mid, name=name.text(), role=role.currentData(), state=state), "저장했습니다.")

    def reset(self, u: dict) -> None:
        if ASK[0](self.window(), f"{u['name']} 관리자의 비밀번호를 지울까요?\n\n그 관리자가 자기 PC 에서 새로 정해야 합니다."):
            self._do(lambda: S.reset_password(self.session, u["id"]), "비밀번호를 초기화했습니다.")

    def change_pw(self) -> None:
        if self.new.text() != self.new2.text():
            self.msg.setText("새 비밀번호 두 개가 다릅니다.")
            return
        self._do(lambda: S.change_password(self.session, self.old.text(), self.new.text()), "비밀번호를 바꿨습니다.")

    def open_audit(self) -> None:
        from .audit_dlg import AuditDialog
        self.idle.start()
        self.dlg = AuditDialog(self.host.store.path, self.window())
        try:
            self.dlg.exec()
        finally:
            self.dlg = None
