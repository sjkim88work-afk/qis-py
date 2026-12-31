"""로그인 창 (서버 방식) — 켤 때와, 쓰는 사이 로그인이 끝났을 때. 비밀번호는 창 밖에 남기지 않음.

관리자가 정해 준 비밀번호로 들어온 사람은 (must_change) 같은 창에서 새 비밀번호를 정해야 이어짐. 비밀번호의 규칙은 서버가 봄.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from ..remote import Client, RemoteError

T_AGAIN = "로그인이 끝났습니다. 비밀번호를 넣으면 하던 일이 이어집니다. 취소해도 입력한 내용은 그대로 있습니다."
T_NEW = "관리자가 정해 준 비밀번호입니다. 앞으로 쓸 비밀번호를 새로 정하세요."
T_EMPTY = "아이디와 비밀번호를 넣으세요."
T_TWO = "두 비밀번호가 다릅니다."
T_MAYBE = "서버의 답을 받지 못했습니다. 비밀번호가 이미 바뀌었을 수 있습니다 — 새 비밀번호로 해 보고, 안 되면 바꾸기 전의 비밀번호로 하세요."


def pw_edit(hint: str) -> QLineEdit:
    return QLineEdit(echoMode=QLineEdit.Password, placeholderText=hint)


class LoginDialog(QDialog):
    """exec() 이 Accepted 면 client 가 로그인됨. locked_name: 다시 로그인 — 아이디를 바꿀 수 없음."""

    def __init__(self, client: Client, username: str = "", locked_name: bool = False, parent=None):
        super().__init__(parent)
        self.client, self._old = client, ""
        self.setWindowTitle("QIS 로그인")
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(8)
        v.addWidget(QLabel("QIS 품질정보시스템", objectName="title"))
        v.addWidget(QLabel(f"서버: {client.url}", objectName="muted", wordWrap=True, textFormat=Qt.PlainText))
        self.help = QLabel(T_AGAIN, wordWrap=True)
        self.locked = locked_name
        self.help.setVisible(locked_name)
        v.addWidget(self.help)
        self.name = QLineEdit(username, placeholderText="아이디")
        self.name.setEnabled(not locked_name)
        self.pw, self.new, self.new2 = pw_edit("비밀번호"), pw_edit("새 비밀번호"), pw_edit("새 비밀번호 한 번 더")
        for e in (self.name, self.pw, self.new, self.new2):
            v.addWidget(e)
        self.msg = QLabel(objectName="attachWarn", wordWrap=True, textFormat=Qt.PlainText)
        v.addWidget(self.msg)
        h = QHBoxLayout()
        h.addStretch(1)
        no = QPushButton("취소" if locked_name else "끝내기", autoDefault=False)
        no.clicked.connect(self.reject)
        self.ok = QPushButton("로그인", objectName="primary", default=True)
        self.ok.clicked.connect(self._ok)
        h.addWidget(no)
        h.addWidget(self.ok)
        v.addLayout(h)
        self._step(False)
        (self.pw if username else self.name).setFocus()

    def _step(self, new: bool) -> None:
        """로그인 칸 ↔ 새 비밀번호 칸."""
        self.must = new
        for e in (self.name, self.pw):
            e.setVisible(not new)
        for e in (self.new, self.new2):
            e.setVisible(new)
        if new:
            self.help.setText(T_NEW)
            self.help.show()
            self.ok.setText("비밀번호 바꾸기")
            self.new.setFocus()
        else:
            self.help.setText(T_AGAIN)
            self.help.setVisible(self.locked)
            self.ok.setText("로그인")
        self._say("")

    def _say(self, text: str) -> None:
        self.msg.setText(text)
        self.msg.setVisible(bool(text))
        self.layout().activate()                # 여러 줄이 된 글까지 들어가는 높이로
        w = max(self.width() if self.isVisible() else 0, self.minimumWidth())
        self.resize(w, self.layout().totalHeightForWidth(w))

    def _ok(self) -> None:
        self._change() if self.must else self._login()

    def _login(self) -> None:
        name, pw = self.name.text().strip(), self.pw.text()
        if not name or not pw:
            self._say(T_EMPTY)
            return
        self.pw.clear()
        try:
            user = self.client.login(name, pw)
        except RemoteError as e:
            self._say(str(e))
            self.pw.setFocus()
            return
        if user.get("must_change"):
            self._old = pw                      # 새 비밀번호를 정할 때 서버가 물음 — 창을 닫으면 지움
            self._step(True)
            return
        self.accept()

    def _change(self) -> None:
        new, two = self.new.text(), self.new2.text()
        if new != two or not new:
            self._say(T_TWO if new or two else "새 비밀번호를 넣으세요.")
            return
        self.new.clear()
        self.new2.clear()
        try:
            self.client.change_password(self._old, new)
        except RemoteError as e:
            if e.unsure:                        # 바뀌었는지 모름 — 옛 비밀번호로 되풀이하면 틀린 로그인으로 셈
                self._old = ""
                self._step(False)
                self._say(T_MAYBE)
                self.pw.setFocus()
                return
            self._say(str(e))
            self.new.setFocus()
            return
        self.accept()

    def done(self, r: int) -> None:
        self._old = ""
        for e in (self.pw, self.new, self.new2):
            e.clear()
        super().done(r)


def _again(client: Client) -> bool:
    """쓰는 사이 로그인이 끝남 — 같은 아이디로만."""
    return LoginDialog(client, (client.user or {}).get("username", ""), True,
                       QApplication.activeModalWidget() or QApplication.activeWindow()).exec() == QDialog.Accepted


AGAIN = [_again]              # 시험에서 바꿔 끼움
