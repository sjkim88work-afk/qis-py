"""설정 › 서버 — 서버에 연결 · 끊기 (qis/remote/config.py), 내 비밀번호. 사용자 관리는 admin.py.

연결을 바꾸면 QIS 를 끝내고 다시 켤 때 적용 (공유 폴더와 같음). 이 PC 의 데이터는 옮기지도 지우지도 않음.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ...remote import Client, RemoteError, config
from ...shared import ROLES
from .. import waiting
from ..login_dlg import T_TWO, pw_edit, T_MAYBE
from .shared_tab import _ask, _tell

T_OFF = "지금은 이 PC 에서 혼자 씁니다. 회사에 QIS 서버가 있으면 연결해서 여러 PC 에서 함께 쓸 수 있습니다."
T_CONNECT = "서버의 데이터를 씁니다. 이 PC 에 있던 데이터는 서버로 옮기지 않고, 지우지도 않고 그대로 둡니다."
T_LEAVE = "이 PC 에서만 서버를 쓰지 않습니다. 서버의 데이터는 그대로 있고, 이 PC 는 예전에 쓰던 데이터를 엽니다."
T_ADDRESS = "서버를 관리하는 사람에게 받은 주소를 넣으세요."
T_CA = "회사가 만든 인증서를 쓰는 서버면 인증서 파일도 고릅니다. 받은 파일이 없으면 비워 두세요."
T_NO_URL = "서버 주소를 넣으세요."


# 시험에서 바꿔 끼움
def _pick_ca(parent) -> str:
    return QFileDialog.getOpenFileName(parent, "인증서 파일 고르기", "", "인증서 (*.pem *.crt *.cer);;모든 파일 (*)")[0]


PICK_CA, ASK, TELL = [_pick_ca], [_ask], [_tell]


class ConnectDialog(QDialog):
    """주소를 확인하고 (서버에 닿는지 · QIS 서버인지 · 판이 맞는지) server.json 을 씀. exec() 이 Accepted 면 연결 설정이 끝난 것."""

    def __init__(self, local: Path, parent=None):
        super().__init__(parent)
        self.local = Path(local)
        self.setWindowTitle("서버에 연결")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(8)
        v.addWidget(QLabel("서버 주소"))
        self.url = QLineEdit(placeholderText="https://")
        v.addWidget(self.url)
        v.addWidget(QLabel(T_ADDRESS, wordWrap=True, objectName="muted"))
        v.addSpacing(6)
        v.addWidget(QLabel("인증서 파일 (없으면 비워 둠)"))
        h = QHBoxLayout()
        self.ca = QLineEdit()
        pick = QPushButton("고르기…", autoDefault=False)
        pick.clicked.connect(self._pick)
        h.addWidget(self.ca, 1)
        h.addWidget(pick)
        v.addLayout(h)
        v.addWidget(QLabel(T_CA, wordWrap=True, objectName="muted"))
        self.msg = QLabel(objectName="attachWarn", wordWrap=True, textFormat=Qt.PlainText)
        self.msg.hide()
        v.addWidget(self.msg)
        h = QHBoxLayout()
        h.addStretch(1)
        no = QPushButton("취소", autoDefault=False)
        no.clicked.connect(self.reject)
        self.ok = QPushButton("연결", objectName="primary", default=True)
        self.ok.clicked.connect(self._ok)
        h.addWidget(no)
        h.addWidget(self.ok)
        v.addLayout(h)

    def _pick(self) -> None:
        p = PICK_CA[0](self)
        if p:
            self.ca.setText(p)

    def _ok(self) -> None:
        url, ca = self.url.text().strip().rstrip("/"), self.ca.text().strip()
        try:
            if not url:
                raise ValueError(T_NO_URL)
            client = Client(url, ca or None)
            waiting.install(client)
            client.check()
            config.save(self.local, url, ca)
        except (ValueError, OSError) as e:                  # RemoteError 도 OSError
            self.msg.setText(str(e) if isinstance(e, (ValueError, RemoteError)) else f"연결 설정을 저장하지 못했습니다: {e}")
            self.msg.show()
            return
        self.accept()


class ServerPane(QWidget):
    """host: 주 창 (client · user · local_dir)."""

    def __init__(self, host):
        super().__init__()
        self.host, self.local = host, getattr(host, "local_dir", None)
        self.client = getattr(host, "client", None)
        self.btn: dict[str, QPushButton] = {}
        self.dlg = None
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        if self.client is None:
            self.v.addWidget(QLabel(T_OFF, wordWrap=True))
            self._line("connect", "서버에 연결…", T_CONNECT, self.connect_)
            return
        u = host.user
        self.v.addWidget(QLabel(f"서버: {self.client.url}\n사용자: {u['username']} · {u['name']} · {ROLES[u['role']]}", wordWrap=True, textFormat=Qt.PlainText))
        self.v.addWidget(QLabel("<b>내 비밀번호 바꾸기</b>"))
        box = QFrame(objectName="panel")
        g = QVBoxLayout(box)
        g.addWidget(QLabel("바꾸면 다른 PC 에서 이 아이디로 한 로그인은 끝납니다. 비밀번호를 잊으면 관리자가 새로 정해 줍니다.", wordWrap=True, objectName="muted"))
        self.old, self.new, self.new2 = pw_edit("지금 비밀번호"), pw_edit("새 비밀번호"), pw_edit("새 비밀번호 한 번 더")
        for e in (self.old, self.new, self.new2):
            e.setMaximumWidth(320)
            e.returnPressed.connect(self.change_pw)
            g.addWidget(e)
        b = self.btn["pw"] = QPushButton("바꾸기")
        b.clicked.connect(self.change_pw)
        g.addWidget(b, 0, Qt.AlignLeft)
        self.msg = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.msg.hide()
        g.addWidget(self.msg)
        self.v.addWidget(box)
        self._line("leave", "이 PC 연결 끊기", T_LEAVE, self.leave)

    def _line(self, key: str, label: str, text: str, fn) -> None:
        box = QFrame(objectName="panel")
        h = QHBoxLayout(box)
        h.addWidget(QLabel(text, wordWrap=True, objectName="muted"), 1)
        b = self.btn[key] = QPushButton(label)
        b.setEnabled(self.local is not None)
        b.clicked.connect(fn)
        h.addWidget(b)
        self.v.addWidget(box)

    def _quit(self, text: str) -> None:
        """데이터가 바뀌었으니 끝냄 — 그대로 두면 옛 데이터에 계속 입력하게 됨."""
        TELL[0](self.window(), text + "\n\nQIS 를 끝냅니다. 다시 켜면 적용됩니다.")
        QTimer.singleShot(0, self.host.close)

    def connect_(self) -> None:
        self.dlg = ConnectDialog(self.local, self.window())
        try:
            ok = self.dlg.exec() == QDialog.Accepted
        finally:
            self.dlg = None
        if ok:
            self._quit("서버에 연결했습니다.")

    def leave(self) -> None:
        if not ASK[0](self.window(), "이 PC 에서 서버 연결을 끊을까요?\n\n" + T_LEAVE):
            return
        try:
            config.remove(self.local)
        except OSError as e:
            TELL[0](self.window(), f"연결을 끊지 못했습니다: {e}", True)
            return
        self._quit("연결을 끊었습니다.")

    def change_pw(self) -> None:
        old, new, two = self.old.text(), self.new.text(), self.new2.text()
        self._forget()
        if new != two:
            self._say(T_TWO)
            return
        try:
            self.client.change_password(old, new)
        except RemoteError as e:
            self._say(T_MAYBE if e.unsure else str(e))
            return
        self._say("비밀번호를 바꿨습니다.")

    def _forget(self) -> None:
        for e in (self.old, self.new, self.new2):
            e.clear()

    def hideEvent(self, e) -> None:  # noqa: N802
        """다른 화면으로 가면 넣던 비밀번호를 남기지 않음 (창을 내린 것은 그대로)."""
        super().hideEvent(e)
        if self.client is not None and not e.spontaneous():
            self._forget()

    def _say(self, text: str) -> None:
        self.msg.setText(text)
        self.msg.show()
