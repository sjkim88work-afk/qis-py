"""첫 실행 창 — 이 컴퓨터에 QIS 데이터가 없을 때 '기존 데이터 가져오기' · '새로 시작' 을 고름 (일은 qis/firstrun.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from .. import firstrun as F
from .. import shared as S

T_HEAD = "이 컴퓨터에는 QIS 데이터가 없습니다"
T_BODY = "다른 컴퓨터에서 쓰던 데이터가 있으면 가져오고, 처음 쓰는 것이면 새로 시작하세요."
T_IMPORT = ("쓰던 컴퓨터에서 QIS 를 끄고 데이터 폴더(QIS)를 통째로 복사해 온 뒤, 그 안의 qis.db 를 고릅니다. "
            "사진 · 첨부(files 폴더)도 함께 가져옵니다. 백업 DB(backup/db/*.sqlite)도 고를 수 있습니다.\n"
            "쓰던 컴퓨터의 데이터 폴더 — 윈도우: %LOCALAPPDATA%\\QIS · 맥: ~/Library/Application Support/QIS")
T_NEW = "협력사 · 부품 · 불량이 하나도 없는 빈 데이터로 시작합니다."
T_JOIN = "회사 네트워크의 공유 폴더에서 다른 사람과 같은 데이터를 함께 씁니다."
T_SERVER = "회사의 QIS 서버에 로그인해서 다른 사람과 같은 데이터를 함께 씁니다."
T_COLL = {"suppliers": "협력사", "parts": "부품", "defects": "불량", "ncrs": "NCR", "receipts": "입고", "cases": "RCA",
          "issues": "이슈", "qrqcs": "신속대응", "inspections": "정기검사", "saudits": "협력사 심사", "sapicks": "점검 대상 선정"}


# 시험에서 바꿔 끼움
def _pick(parent, folder: str) -> str:
    return QFileDialog.getOpenFileName(parent, "기존 QIS 데이터 고르기", folder, "QIS 데이터 (*.db *.sqlite)")[0]


def _ask(parent, text: str) -> bool:
    return QMessageBox.question(parent, "QIS", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def _tell(parent, text: str, bad: bool = False) -> None:
    (QMessageBox.warning if bad else QMessageBox.information)(parent, "QIS", text)


def _pick_dir(parent) -> str:
    return QFileDialog.getExistingDirectory(parent, "QIS 공유 폴더 고르기")


PICK, ASK, TELL, PICK_DIR = [_pick], [_ask], [_tell], [_pick_dir]


def summary(info: dict) -> str:
    recs = " · ".join(f"{n} {info['records'][k]}" for k, n in T_COLL.items() if info["records"].get(k))
    files = (f"사진 · 첨부: {info['files']}개" if info["files_dir"] is not None else
             "사진 · 첨부: files 폴더를 찾지 못했습니다. 가져오면 사진과 첨부가 보이지 않습니다. "
             "사진이 있으면 '아니요' 를 누르고, qis.db 와 files 폴더를 같은 폴더에 둔 뒤 다시 고르세요.")
    return f"기록: {recs or '없음'}\n{files}"


class FirstRunDialog(QDialog):
    """exec() 이 Accepted 면 qis.db 가 생겼거나 공유 폴더 · 서버에 연결한 것. 닫거나 '끝내기' 면 아무것도 만들지 않음."""

    def __init__(self, data_dir: Path, parent=None):
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.setWindowTitle("QIS 시작하기")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(8)
        head = QLabel(T_HEAD)
        f = head.font()
        f.setPointSizeF(f.pointSizeF() * 1.35 if f.pointSizeF() > 0 else 16)
        f.setBold(True)
        head.setFont(f)
        v.addWidget(head)
        v.addWidget(QLabel(T_BODY, wordWrap=True))
        self.import_btn = QPushButton("기존 데이터 가져오기…", objectName="primary")
        self.new_btn = QPushButton("새로 시작")
        self.join_btn = QPushButton("공유 폴더에 연결…")
        self.server_btn = QPushButton("서버에 연결…")
        self.dlg = None
        self.quit_btn = QPushButton("끝내기")
        for b, t in ((self.import_btn, T_IMPORT), (self.server_btn, T_SERVER), (self.join_btn, T_JOIN), (self.new_btn, T_NEW)):
            v.addSpacing(10)
            v.addWidget(b, 0, Qt.AlignLeft)
            v.addWidget(QLabel(t, wordWrap=True, objectName="muted", textFormat=Qt.PlainText))
        v.addSpacing(10)
        h = QHBoxLayout()
        h.addWidget(QLabel(f"데이터를 저장할 곳: {self.data_dir}", wordWrap=True, objectName="muted", textFormat=Qt.PlainText), 1)
        h.addWidget(self.quit_btn)
        v.addLayout(h)
        self.new_btn.setAutoDefault(False)
        self.join_btn.setAutoDefault(False)
        self.server_btn.setAutoDefault(False)
        self.server_btn.clicked.connect(self.do_server)
        self.join_btn.clicked.connect(self.do_join)
        self.quit_btn.setAutoDefault(False)
        self.import_btn.setDefault(True)
        self.import_btn.clicked.connect(self.do_import)
        self.new_btn.clicked.connect(self.do_new)
        self.quit_btn.clicked.connect(self.reject)

    def do_import(self) -> None:
        bs = F.local_backups(self.data_dir)
        p = PICK[0](self, str(bs[-1].parent if bs else Path.home()))
        if not p:
            return
        try:
            info = F.inspect(Path(p))
            if not ASK[0](self, f"{p}\n\n{summary(info)}\n\n이 데이터를 가져올까요? 원본은 바뀌지 않습니다."):
                return
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                r = F.import_from(self.data_dir, Path(p))
            finally:
                QApplication.restoreOverrideCursor()
        except F.FirstRunError as e:
            TELL[0](self, str(e), True)
            return
        TELL[0](self, f"가져왔습니다. 사진 · 첨부 {r['files_filled']}개를 복사했습니다.\n\n"
                      "두 컴퓨터의 데이터는 서로 맞춰지지 않습니다. 앞으로는 한 컴퓨터에서만 입력하세요.")
        self.accept()

    def do_join(self) -> None:
        d = PICK_DIR[0](self)
        if not d:
            return
        try:
            S.connect(self.data_dir, Path(d))
        except (S.SharedError, OSError) as e:
            TELL[0](self, str(e), True)
            return
        self.accept()

    def do_server(self) -> None:
        from .pages.server_tab import ConnectDialog
        self.dlg = ConnectDialog(self.data_dir, self)
        if self.dlg.exec() == QDialog.Accepted:
            self.accept()

    def do_new(self) -> None:
        bs = F.local_backups(self.data_dir)
        if bs and not ASK[0](self, f"이 컴퓨터에 QIS 백업이 있습니다: {bs[-1]}\n\n"
                                   "그 데이터를 쓰려면 '아니요' 를 누르고 '기존 데이터 가져오기' 에서 고르세요.\n빈 데이터로 새로 시작할까요?"):
            return
        try:
            F.create_empty(self.data_dir)
        except F.FirstRunError as e:
            TELL[0](self, str(e), True)
            return
        self.accept()
