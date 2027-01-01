"""관리자 화면 (함께 쓰기에서만 — 2026-12-26 사용자) — 관리자 계정과 비밀번호로 로그인해야 열림. 사용자 승인 · 권한, 변경 이력, 비밀번호.

- 조회 · 작성자의 PC 에서도 관리자가 자기 계정으로 로그인할 수 있음. 여기서 한 일은 로그인한 관리자의 이름으로 이력에 남음.
- 비밀번호가 없는 관리자는 자기 계정의 PC 에서만 처음 비밀번호를 정함 (다른 PC 에서 먼저 정해 가로채지 못하게).
- 10분 동안 아무 일도 하지 않으면 저절로 로그아웃.
일은 qis/shared.py 가 함. 서버 방식의 화면은 아래 ServerAdminPage — 일은 서버가 함.
"""
from __future__ import annotations

import sqlite3
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from shiboken6 import isValid

from ... import shared as S
from ...domain.audit import fmt
from ...remote import RemoteError
from ...remote.client import encode
from .. import waiting
from ..gone import gone
from ..login_dlg import pw_edit
from ..widgets import Combo

BACKUP_MS = 1000              # 백업이 끝났는지 다시 물을 때까지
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


# ---------------------------------------------------------------- 서버 방식
T_OPEN = "사용자를 관리하려면 내 비밀번호를 다시 넣으세요. 10분 뒤에는 다시 묻습니다."
T_FIRST_PW = "정해 준 비밀번호는 본인에게 직접 알려 주세요. 처음 로그인할 때 새 비밀번호를 정하게 됩니다."


class PasswordDialog(QDialog):
    """비밀번호 하나를 넣어 do(비밀번호) 를 함. 서버가 거부하면 그 글을 보이고 창은 그대로."""

    def __init__(self, parent, title: str, text: str, label: str, do):
        super().__init__(parent)
        self.do = do
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(8)
        v.addWidget(QLabel(text, wordWrap=True, textFormat=Qt.PlainText))
        self.pw = pw_edit("비밀번호")
        v.addWidget(self.pw)
        self.msg = QLabel(objectName="attachWarn", wordWrap=True, textFormat=Qt.PlainText)
        self.msg.hide()
        v.addWidget(self.msg)
        h = QHBoxLayout()
        h.addStretch(1)
        no = QPushButton("취소", autoDefault=False)
        no.clicked.connect(self.reject)
        self.ok = QPushButton(label, objectName="primary", default=True)
        self.ok.clicked.connect(self._ok)
        h.addWidget(no)
        h.addWidget(self.ok)
        v.addLayout(h)

    def _ok(self) -> None:
        pw = self.pw.text()
        self.pw.clear()
        try:
            self.do(pw)
        except RemoteError as e:
            self.msg.setText(str(e))
            self.msg.show()
            self.pw.setFocus()
            return
        self.accept()


class ServerAdminPage(QWidget):
    """서버의 사용자 관리 — 관리자가 비밀번호를 다시 넣어야 열림 (서버가 10분 동안 열어 둠). 도중에 닫히면 다시 묻고, 쓰던 것은 그대로."""

    def __init__(self, host):
        super().__init__(objectName="page")
        self.host, self.client = host, host.client
        self.users: list[dict] | None = None              # None: 아직 열지 않음
        self.db_id = ""                                   # users 를 읽은 DB
        self.changed = False                              # 서버의 DB 가 그사이 바뀜 (되살림)
        self.backup: dict | str = ""                      # 서버의 백업 상태 · 글이면 백업하지 않는 까닭
        self.polling = False                              # 백업이 끝나기를 기다리는 중
        self.rows: dict[int, tuple[QLineEdit, QComboBox]] = {}
        self.dlg = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        v.addWidget(self.sc)
        self._draw()

    # ---- 그리기 ----
    def refresh(self) -> None:
        """화면을 다시 열 때 — 열려 있으면 목록을 새로 읽음."""
        if self.users is not None:
            self._load()

    def _typed(self) -> dict:
        """저장하지 않은 칸 {사용자: (이름, 권한)}."""
        was = {u["id"]: u for u in self.users or []}
        now = {i: (n.text(), r.currentData()) for i, (n, r) in self.rows.items()}
        return {i: x for i, x in now.items() if x != (was[i]["name"], was[i]["role"])}

    def _draw(self, typed: dict | None = None, note: str = "") -> None:
        add = [e.text() for e in (self.add_id, self.add_name, self.add_pw)] + [self.add_role.currentData()] if self.rows else None
        self.btn: dict[str, QPushButton] = {}
        self.rows = {}
        body = QWidget()
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(28, 16, 28, 16)
        self.msg = QLabel(note, wordWrap=True, textFormat=Qt.PlainText)
        self._closed() if self.users is None else self._opened(typed or {}, add)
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

    def _closed(self) -> None:
        box = QFrame(objectName="panel", maximumWidth=460)
        g = QVBoxLayout(box)
        g.addWidget(QLabel("<b>관리자 화면 열기</b>"))
        g.addWidget(QLabel(T_OPEN, wordWrap=True, objectName="muted"))
        self.pw = pw_edit("비밀번호")
        self.pw.returnPressed.connect(self.open_)
        g.addWidget(self.pw)
        b = self._btn("open", "열기", self.open_)
        b.setObjectName("primary")
        g.addWidget(b, 0, Qt.AlignLeft)
        self.v.addWidget(box)

    # ---- 백업 ----
    def _backup_box(self) -> None:
        self.v.addWidget(QLabel("<b>백업</b>"))
        box = QFrame(objectName="panel")
        g = QVBoxLayout(box)
        self.v.addWidget(box)
        self.backup_warn = QLabel(wordWrap=True, objectName="attachWarn", textFormat=Qt.PlainText)
        if isinstance(self.backup, str):
            self.backup_warn.setText(self.backup)
            g.addWidget(self.backup_warn)
            return
        h = QHBoxLayout()
        self.backup_last = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        h.addWidget(self.backup_last, 1)
        h.addWidget(self._btn("backup", "지금 백업", self.backup_now))
        g.addLayout(h)
        g.addWidget(self.backup_warn)
        g.addWidget(QLabel(f"매일 새벽 {self.backup['hour']}시에 저절로 백업하고 최근 {self.backup['keep']}개와 최근 {self.backup['keep']}일의 하루 하나씩을 남깁니다. "
                           "서버가 고장 나도 남아 있도록 백업 폴더를 다른 장치에도 복사하세요.", wordWrap=True, objectName="muted"))
        self._backup_show()

    def _backup_show(self) -> None:
        b, x = self.backup, self.backup["last"]
        self.backup_last.setText("백업하는 중…" if b["running"] else "마지막 백업: 없음" if x is None else
                                 f"마지막 백업: {fmt(x['at'])} · 기록 {x['records']:,} · 첨부 파일 {x['files']:,} · {x['bytes'] / 2 ** 20:,.1f}MB")
        warn = []
        if b["error"] and not b["running"]:
            warn.append(f"백업하지 못했습니다 ({fmt(b['error']['at'])}): {b['error']['why']}")
        if x is None:
            if b["stale"] and not b["running"]:
                warn.append("아직 백업한 적이 없습니다 — '지금 백업' 을 누르고, 되지 않으면 서버와 백업 폴더를 확인하세요.")
        else:
            if b["stale"]:                                # 하는 중이어도 — 백업이 멈춰 있을 수 있음
                warn.append("마지막으로 백업한 지 이틀이 넘었습니다 — 서버와 백업 폴더를 확인하세요.")
            if x["missing"] and not b["running"]:
                warn.append(f"파일이 없는 첨부가 {x['missing']}개 있습니다 — 서버의 첨부 폴더를 확인하세요.")
            if x["damaged"] and not b["running"]:
                warn.append(f"손상된 첨부가 {x['damaged']}개 있습니다 — 서버에서 백업 명령을 하면 어느 첨부인지 나옵니다 (설치 안내 6장).")
            if x["repaired"] and not b["running"]:
                warn.append(f"백업에서 손상된 첨부 {x['repaired']}개를 다시 복사했습니다 — 백업 디스크를 확인하세요.")
            if x["replaced"] and not b["running"]:
                warn.append(f"내용이 이상하게 바뀐 첨부가 {x['replaced']}개 있습니다 — 서버에서 백업 명령을 하면 어느 첨부인지 나옵니다 (설치 안내 6장).")
        self.backup_warn.setText("\n".join(warn))
        self.backup_warn.setVisible(bool(warn))
        self.btn["backup"].setEnabled(not b["running"])
        if b["running"] and not self.polling:
            self.polling = True
            QTimer.singleShot(BACKUP_MS, self, self._backup_poll)

    def backup_now(self) -> None:
        try:
            self.backup = self._ask("POST", "backup")
        except RemoteError as e:
            self.msg.setText(str(e))
            return
        self.msg.setText("")
        self._backup_show()

    def _backup_poll(self) -> None:
        """끝났는지 뒤에서 물음 — 비밀번호나 로그인은 묻지 않음."""
        def done(got, err):
            if not isValid(self):
                return
            self.polling = False
            if isinstance(self.backup, str):
                return
            if err is not None:                           # 백업은 서버에서 이어짐 — 화면을 다시 열면 보임
                self.msg.setText(str(err) if isinstance(err, RemoteError) else "백업이 끝났는지 확인하지 못했습니다.")
            self.backup = got or {**self.backup, "running": False}
            self._backup_show()
        waiting.background(self.client, lambda: self.client.ask("GET", "/api/admin/backup"), done)

    def _opened(self, typed: dict, add: list | None) -> None:
        self._backup_box()
        self.v.addWidget(QLabel("<b>사용자</b>"))
        box = QFrame(objectName="panel")
        grid = QGridLayout(box)
        self.v.addWidget(box)
        for c, t in enumerate(("아이디", "이름", "권한", "상태", "")):
            grid.addWidget(QLabel(t, objectName="muted"), 0, c)
        for i, u in enumerate(self.users, 1):
            uid, on = u["id"], u["state"] == "on"
            n, r = typed.get(uid, (u["name"], u["role"]))
            name, role = QLineEdit(n), self._roles(r)
            self.rows[uid] = (name, role)
            acts = QWidget()
            h = QHBoxLayout(acts)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(self._btn(f"save:{u['username']}", "저장", lambda u=u: self.save(u)))
            if on:
                h.addWidget(self._btn(f"off:{u['username']}", "중지", lambda u=u: self.stop(u)))
            else:
                h.addWidget(self._btn(f"on:{u['username']}", "다시 사용", lambda u=u: self._patch(u, "다시 쓸 수 있게 했습니다.", active=True)))
            h.addWidget(self._btn(f"reset:{u['username']}", "비밀번호 초기화", lambda u=u: self.reset(u)))
            h.addStretch(1)
            state = QLabel(("첫 로그인 전" if u["must_change"] else S.STATES["on"]) if on else S.STATES["off"])
            for c, w in enumerate((QLabel(u["username"], textFormat=Qt.PlainText), name, role, state, acts)):
                grid.addWidget(w, i, c)

        self.v.addWidget(QLabel("<b>사용자 추가</b>"))
        box = QFrame(objectName="panel")
        g = QVBoxLayout(box)
        g.addWidget(QLabel(T_FIRST_PW, wordWrap=True, objectName="muted"))
        h = QHBoxLayout()
        a = add or ["", "", "", "editor"]
        self.add_id, self.add_name, self.add_pw, self.add_role = QLineEdit(a[0], placeholderText="아이디"), QLineEdit(a[1], placeholderText="이름"), \
            pw_edit("첫 비밀번호"), self._roles(a[3])
        self.add_pw.setText(a[2])
        for w in (self.add_id, self.add_name, self.add_role, self.add_pw):
            h.addWidget(w, 1)
        h.addWidget(self._btn("add", "추가", self.add))
        g.addLayout(h)
        self.v.addWidget(box)

        self.v.addWidget(QLabel("<b>변경 이력</b>"))
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.addWidget(QLabel(T_AUDIT, wordWrap=True, objectName="muted"), 1)
        h.addWidget(self._btn("audit", "변경 이력 보기", self.open_audit))
        self.v.addWidget(box)
        self.v.addWidget(QLabel("내 비밀번호는 설정 › 서버에서 바꿉니다.", objectName="muted"))

    @staticmethod
    def _roles(now: str) -> QComboBox:
        c = Combo()
        for k, lb in S.ROLES.items():
            c.addItem(lb, k)
        c.setCurrentIndex(c.findData(now))
        return c

    # ---- 서버에 묻기 ----
    def _ask(self, method: str, path: str, body: dict | None = None) -> dict:
        """관리자 화면이 그사이 닫혔으면 비밀번호를 다시 묻고 한 번 더."""
        parts = None if body is None else [encode(body)]
        try:
            return self.client.ask(method, "/api/admin/" + path, parts)
        except RemoteError as e:
            if getattr(e, "code", "") != "locked" or not self._password("관리자 화면 열기", T_OPEN, "열기", self._unlock):
                raise
        return self.client.ask(method, "/api/admin/" + path, parts)

    def _ask_user(self, method: str, path: str, body: dict) -> dict:
        """번호로 가리킨 사용자를 고침 — 목록을 본 DB 가 아니면 서버가 거부함 (같은 번호가 다른 사람일 수 있음)."""
        try:
            return self._ask(method, path, {**body, "db": self.db_id})
        except RemoteError as e:
            self.changed = getattr(e, "code", "") == "other_db"
            raise

    def _password(self, title: str, text: str, label: str, do) -> bool:
        self.dlg = PasswordDialog(self.window(), title, text, label, do)
        try:
            return self.dlg.exec() == QDialog.Accepted
        finally:
            self.dlg = None

    def _unlock(self, pw: str) -> None:
        self.client.post("/api/admin/unlock", {"password": pw})

    def _load(self, note: str = "", skip: int | None = None) -> None:
        """목록을 새로 읽어 그림. 쓰던 칸은 그대로 (skip: 방금 저장한 사용자). 읽지 못하면 화면도 그대로."""
        try:
            users = self._ask("GET", "users")
            try:
                backup = self._ask("GET", "backup")
            except RemoteError as e:
                if getattr(e, "code", "") != "not_found":
                    raise
                backup = str(e)
        except RemoteError as e:
            self.msg.setText(str(e))
            return
        typed = {} if self.db_id not in ("", users["db"]) else self._typed()        # 다른 DB 의 사람에게 쓰던 것을 옮기지 않음
        typed.pop(skip, None)
        self.users, self.db_id, self.backup, self.changed = users["users"], users["db"], backup, False
        self._draw(typed, note)

    def _do(self, fn, note: str, skip: int | None = None) -> bool:
        try:
            fn()
        except RemoteError as e:
            self._load(str(e)) if self.changed else self.msg.setText(str(e))
            return False
        self._load(note, skip)
        return True

    # ---- 일 ----
    def open_(self) -> None:
        pw = self.pw.text()
        self.pw.clear()
        self._do(lambda: self._unlock(pw), "")

    def _patch(self, u: dict, note: str, **ch) -> None:
        self._do(lambda: self._ask_user("PATCH", f"users/{u['id']}", ch), note, u["id"] if "name" in ch else None)

    def save(self, u: dict) -> None:
        name, role = self.rows[u["id"]]
        self._patch(u, "저장했습니다.", name=name.text(), role=role.currentData())

    def stop(self, u: dict) -> None:
        if ASK[0](self.window(), f"{u['name']} ({u['username']}) 사용자를 중지할까요?\n\n쓰고 있으면 로그인이 바로 끝나고, 다시 사용으로 바꿀 때까지 로그인할 수 없습니다."):
            self._patch(u, "중지했습니다.", active=False)

    def reset(self, u: dict) -> None:
        if self._password("비밀번호 초기화", f"{u['name']} ({u['username']}) 사용자의 새 비밀번호를 넣으세요. 지금 로그인은 모두 끝납니다.\n\n{T_FIRST_PW}", "초기화",
                          lambda pw: self._ask_user("POST", f"users/{u['id']}/password", {"password": pw})):
            self._load("비밀번호를 초기화했습니다.")
        elif self.changed:
            self._load()

    def add(self) -> None:
        body = {"username": self.add_id.text(), "name": self.add_name.text(), "role": self.add_role.currentData(), "password": self.add_pw.text()}
        self.add_pw.clear()
        try:
            self._ask("POST", "users", body)
        except RemoteError as e:
            self.msg.setText(str(e))
            return
        for e in (self.add_id, self.add_name):
            e.clear()
        self._load("사용자를 추가했습니다.")

    def hideEvent(self, e) -> None:  # noqa: N802
        """다른 화면으로 가면 넣던 비밀번호를 남기지 않음 (다른 칸 · 창을 내린 것은 그대로)."""
        super().hideEvent(e)
        if not e.spontaneous():
            (self.pw if self.users is None else self.add_pw).clear()

    def open_audit(self) -> None:
        from .audit_dlg import AuditDialog
        AuditDialog(self.client, self.window(), self.host.db).exec()
