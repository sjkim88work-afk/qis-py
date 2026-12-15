"""주 창 — 좌측 메뉴 (v6.1 과 같은 묶음 · 순서) + 본문.

메뉴 순서 = 업무 흐름: 현황 → 이슈 → 불량 → NCR → RCA → 진행 현황 → 정기검사 → 분석 → 관리.
아직 만들지 않은 화면은 '준비 중' 안내를 보인다 (단계별로 채움 — docs/재작성_계획.md).
"""
from __future__ import annotations

from pathlib import Path

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import __version__
from ..db import Store
from ..domain import Db
from .pages.dashboard import DashboardPage
from .pages.defects import DefectsPage
from .pages.issues import IssuePage
from .pages.qrqcs import QrqcPage
from .pages.ncrs import NcrPage

MENU: list[tuple[str, list[tuple[str, str]]]] = [
    ("현황", [("dash", "대시보드")]),
    ("이슈 관리", [("issue", "이슈"), ("qrqc", "신속대응")]),
    ("부적합 관리", [("defect", "불량 관리"), ("ncr", "NCR / 8D"), ("case", "RCA"), ("prog", "진행 현황")]),
    ("정기검사 관리", [("insp", "정기검사")]),
    ("분석", [("sup", "협력사 품질"), ("copq", "COPQ"), ("kpi", "KPI")]),
    ("관리", [("master", "기준정보"), ("data", "설정 · 백업")]),
]
# 만든 화면 (단계가 진행되면 늘어남)
PAGES: dict[str, Callable[[Store, "MainWindow"], QWidget]] = {
    "dash": lambda s, w: DashboardPage(s, w.go),
    "issue": lambda s, w: IssuePage(w.db, w.writer, w.readonly_reason),
    "qrqc": lambda s, w: QrqcPage(w.db, w.writer, w.readonly_reason),
    "defect": lambda s, w: DefectsPage(w.db, w.writer, w.readonly_reason),
    "ncr": lambda s, w: NcrPage(w.db, w.writer, w.readonly_reason),
}


class Placeholder(QWidget):
    def __init__(self, label: str):
        super().__init__(objectName="page")
        v = QVBoxLayout(self)
        msg = QLabel(f"{label} — 파이썬판에서 아직 만들지 않은 화면입니다. 지금은 v6.1 에서 쓰세요.", objectName="muted")
        v.addWidget(msg, 0, Qt.AlignCenter)


class MainWindow(QMainWindow):
    def __init__(self, store: Store, writer=None, readonly_reason: str = "", data_dir=None):
        """writer: 저장 (qis.write.Writer) — 없으면 보기 전용. 잠금(qis.lock)을 잡은 상태에서만 만든다 (__main__).
        data_dir: 데이터 폴더 (첨부 저장소 files/ 가 있는 곳) — 없으면 Writer 의 폴더, 그것도 없으면 DB 파일의 폴더."""
        super().__init__()
        self.store = store
        self.writer = writer
        self.readonly_reason = readonly_reason
        # 규칙이 읽는 기록 묶음 (v6 과 같은 정리 · 동기화를 한 뒤). 보기 전용이면 v6 읽기 전용처럼 등급 고정은 하지 않음
        self.db = Db.from_store(store, lock=writer is not None)
        self.db.data_dir = Path(data_dir) if data_dir else (getattr(writer, "data_dir", None) or Path(store.path).parent)
        self.setWindowTitle(f"QIS 품질정보시스템 {__version__}")
        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        nav = QFrame(objectName="nav")
        nav.setFixedWidth(200)
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(10, 14, 10, 6)
        nv.setSpacing(2)
        nv.addWidget(QLabel("QIS 품질정보시스템", objectName="brand"))
        self.stack = QStackedWidget()
        self.index: dict[str, int] = {}
        self.buttons: dict[str, QPushButton] = {}
        for group, items in MENU:
            nv.addWidget(QLabel(group, objectName="navGroup"))
            for key, label in items:
                b = QPushButton(label, objectName="navItem", checkable=True, autoExclusive=True)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, k=key: self.go(k))
                nv.addWidget(b)
                self.buttons[key] = b
                page = PAGES[key](store, self) if key in PAGES else Placeholder(label)
                self.index[key] = self.stack.addWidget(page)
        nv.addStretch(1)
        nv.addWidget(QLabel(f"© 2026 kimseonjung\nver {__version__}", objectName="navFoot"))
        scroll = QScrollArea()
        scroll.setWidget(nav)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(200)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:#0B4F4D;border:0}")
        h.addWidget(scroll)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.go("dash")

    def go(self, key: str) -> None:
        if key not in self.index:
            key = "dash"
        self.buttons[key].setChecked(True)
        self.stack.setCurrentIndex(self.index[key])

    @property
    def current(self) -> str:
        i = self.stack.currentIndex()
        return next(k for k, v in self.index.items() if v == i)
