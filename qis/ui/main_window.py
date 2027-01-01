"""주 창 — 좌측 메뉴 (v6.1 과 같은 묶음 · 순서) + 본문.

메뉴 순서 = 업무 흐름: 현황 → 이슈 → 불량 → NCR → RCA → 진행 현황 → 정기검사 → 분석 → 관리.
아직 만들지 않은 화면은 '준비 중' 안내를 보인다 (단계별로 채움 — docs/재작성_계획.md).
메뉴 옆 빨간 숫자 (v6.1 과 같은 규칙 — qis/domain/dash.py nav_counts) 는 화면을 옮길 때마다 다시 센다.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import nullcontext
from pathlib import Path

from typing import Callable

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QTextEdit, QToolButton,
                               QVBoxLayout, QWidget)

from shiboken6 import isValid

from .. import __version__, timing
from .. import backup as B
from ..i18n import tr
from .fit import BODY_MAX, cap_width
from . import colwidth, lang, theme
from .flow import FlowRow
from ..db import Store
from ..domain import Db
from ..domain import dash as D
from ..domain import followup as FU
from ..domain import supaudit as SA
from ..domain import supcheck as SK
from ..domain.terms import PAGE_TERMS
from ..remote import NeedLogin, Outdated, RemoteError
from ..shared import RO_VIEWER, ROLES
from . import nav as prog_nav
from . import undo, waiting
from .undo import UndoBar
from .help import HelpWindow, TermHint
from .pages.admin import AdminPage, ServerAdminPage
from .pages.report import ReportPage
from .pages.defects import DefectsPage
from .pages.insp import InspPage
from .pages.issues import IssuePage
from .pages.qrqcs import QrqcPage
from .pages.ncrs import NcrPage
from .pages.prog import HistWindow, ProgPage
from .pages.rca import RcaPage
from .pages.sup import SupPage
from .pages.supaudit import SupAuditPage
from .pages.followup import FollowupPage
from .pages.auditview import AuditViewPage
from .pages.copq import CopqPage
from .pages.kpi import KpiPage
from .pages.settings import SettingsPage
from .pages.master import MasterPage
from .gone import gone

# 묶음: 우리가 직접 푸는 일 (내부 공정: 신속대응 → RCA) 과 협력사에 요구하는 일 (NCR → 대책서) 을 나눔 — v6.1 과 일부러 다름
MENU: list[tuple[str, list[tuple[str, str]]]] = [
    ("현황", [("fu", "협력사 F/U"), ("aview", "심사 현황")]),         # 첫 화면 (2026-12-30 사용자 요청) — v6.1 대시보드의 기능은 보고서 · KPI · 진행 현황으로 나눠 옮김
    ("이슈 관리", [("issue", "이슈")]),
    ("부적합 관리", [("defect", "불량 관리")]),
    ("내부 공정", [("qrqc", "신속대응"), ("case", "RCA")]),
    ("협력사", [("ncr", "NCR / 8D"), ("sup", "협력사 품질"), ("saudit", "협력사 심사 · 평가")]),
    ("정기검사 관리", [("insp", "정기검사")]),
    ("분석", [("report", "보고서"), ("copq", "COPQ"), ("kpi", "KPI")]),
    ("관리", [("master", "기준정보"), ("data", "설정 · 백업")]),
]
HIDDEN = {"prog": "진행 이력"}     # 메뉴에 없는 화면 — 전체 이력 창 · A3 의 주인 (2026-12-31: 진행 현황 메뉴는 협력사 F/U 의 탭으로 합침)
ADMIN = ("admin", "관리자")        # 함께 쓰기에서만 (qis/ui/pages/admin.py)
BADGE_TIP = {                     # 메뉴 옆 빨간 숫자가 세는 것 (2026-12-31 사용성 점검 — 화면에서 알 수 없었음)
    "fu": "지금 요청할 건과 기한이 지난 건 (협력사 + 내부)",
    "issue": "분류를 기다리는 이슈",
    "defect": "귀책 조사 기한이 지난 불량",
    "qrqc": "빨간 (지연) 항목이 있는 신속대응",
    "case": "내가 볼 것 · 독촉할 것 · 늦은 조치가 있는 RCA",
    "insp": "지연 또는 불합격인 정기검사",
    "saudit": "기한이 지난 협력사 심사 · 점검",
}
NO_BADGE_COLLS = {"reviews"}      # 저장해도 메뉴 숫자와 상관없는 묶음
AUTO_EVERY_MS = 600_000           # 자동 백업 확인 간격 (v6 Backup.start: 10분)
PULL_EVERY_MS = 20_000            # 함께 쓰기: 다른 사람이 저장했는지 확인하는 간격
HOME = "fu"                        # 켤 때 여는 화면
N_SHARE, N_DOWN = " · 공유 폴더에 연결할 수 없음", " · 서버에 연결할 수 없음"          # 창 제목 뒤
N_LOGIN, N_OLD, N_READ = " · 다시 로그인 필요", " · 업데이트 필요", " · 새 내용을 읽지 못함"
SIDE_MIN = 1400                   # 창이 이보다 좁으면 메뉴를 위쪽 가로 탭으로 (v6.1 25-renewal.css · 05-routing.js NAV_MQ)


def _close_ask(parent) -> bool:
    return QMessageBox.question(parent, "닫기", "저장하지 못한 검토 의견이 있습니다 — 닫을까요?\n\n닫으면 쓰던 내용은 사라집니다.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


CLOSE_ASK = _close_ask            # 시험에서 바꿔 끼움

# 만든 화면 (단계가 진행되면 늘어남)
PAGES: dict[str, Callable[[Store, "MainWindow"], QWidget]] = {
    "fu": lambda s, w: FollowupPage(w.db, w.writer, w.readonly_reason, nav=w.go, admin=w.user is None or w.user["role"] == "admin"),
    "aview": lambda s, w: AuditViewPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "report": lambda s, w: ReportPage(w.db, w.writer, w.readonly_reason),
    "issue": lambda s, w: IssuePage(w.db, w.writer, w.readonly_reason),
    "qrqc": lambda s, w: QrqcPage(w.db, w.writer, w.readonly_reason),
    "defect": lambda s, w: DefectsPage(w.db, w.writer, w.readonly_reason),
    "ncr": lambda s, w: NcrPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "case": lambda s, w: RcaPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "prog": lambda s, w: ProgPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "insp": lambda s, w: InspPage(w.db, w.writer, w.readonly_reason),
    "sup": lambda s, w: SupPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "saudit": lambda s, w: SupAuditPage(w.db, w.writer, w.readonly_reason),
    "copq": lambda s, w: CopqPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "kpi": lambda s, w: KpiPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "master": lambda s, w: MasterPage(w.db, w.writer, w.readonly_reason, nav=w.go),
    "data": lambda s, w: SettingsPage(w.db, w.writer, w.readonly_reason, nav=w.go, host=w),
    "admin": lambda s, w: AdminPage(w) if w.client is None else ServerAdminPage(w),
}


class Placeholder(QWidget):
    def __init__(self, label: str, text: str = ""):
        super().__init__(objectName="page")
        v = QVBoxLayout(self)
        msg = QLabel(f"{label} — {text or '이 버전에 없는 화면입니다.'}", objectName="muted",
                     wordWrap=True)
        v.addWidget(msg, 0, Qt.AlignCenter)


class MainWindow(QMainWindow):
    def __init__(self, store: Store, writer=None, readonly_reason: str = "", data_dir=None, auto_backup: bool = False,
                 user: dict | None = None, local_dir=None):
        """writer: 저장 (qis.write.Writer) — 없으면 보기 전용. 잠금(qis.lock)을 잡은 상태에서만 만든다 (__main__).
        data_dir: 데이터 폴더 (첨부 저장소 files/ 가 있는 곳) — 없으면 Writer 의 폴더, 그것도 없으면 DB 파일의 폴더.
        auto_backup: 매일 자동 백업 (v6 Backup.start — 켠 뒤 5초, 그 뒤 10분마다 확인). 프로그램 실행 때만 켬 (시험에서는 끔).
        user: 함께 쓰기 (qis/shared.py) 의 이 PC 사용자 · 서버에 로그인한 사용자 (이름 · 권한). None 이면 혼자 쓰기.
        store 가 RemoteStore 면 서버 방식 — 이 PC 의 데이터 폴더 · qis.db 는 쓰지 않음 (data_dir 도).
        local_dir: 이 PC 의 데이터 폴더 (설정 › 함께 쓰기). 없으면 옮기기 · 연결 단추를 끔."""
        super().__init__()
        self.store = store
        self.writer = writer
        self.readonly_reason = readonly_reason
        self.user, self.local_dir = user, Path(local_dir) if local_dir else None
        # 규칙이 읽는 기록 묶음 (v6 과 같은 정리 · 동기화를 한 뒤). 보기 전용이면 v6 읽기 전용처럼 등급 고정은 하지 않음
        self.client = getattr(store, "client", None)
        self._ro_due = self._closed = False
        if self.client is not None:
            waiting.install(self.client)
            waiting.WATCH[:] = [self._heard]
        with nullcontext() if self.client is None else store.last():        # 서버: 로그인하며 받은 것으로 — 한 번 더 묻지 않음
            self.db = Db.from_store(store, lock=writer is not None)
        timing.mark("기록 읽기 (qis.db)")
        if self.client is None:
            self.db.data_dir = Path(data_dir) if data_dir else (getattr(writer, "data_dir", None) or Path(store.path).parent)
        # '관리자' 메뉴는 함께 쓸 때만 — 혼자 쓰면 v6.1 과 같은 메뉴. 서버에서는 관리자에게만
        admin = user is not None and (self.client is None or user["role"] == "admin")
        self.menu = [*MENU[:-1], (MENU[-1][0], [*MENU[-1][1], ADMIN])] if admin else MENU
        lang.watch(self.db)
        self._pulling = self._pull_again = self._stale = False      # _stale: 새로 읽은 것을 다 넣지 못함 — 다음 확인에서 다시
        self._starting = self.client is not None
        self.db.on_conflict = self._pull_soon
        self._title()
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
        self.made: set[str] = set()                      # 이미 만든 화면 (나머지는 빈 자리 — 처음 열 때 만듦)
        self.buttons: dict[str, QPushButton] = {}
        self.badges: dict[str, QLabel] = {}
        for group, items in self.menu:
            nv.addWidget(QLabel(group, objectName="navGroup"))
            for key, label in items:
                b = QPushButton(label, objectName="navItem", checkable=True, autoExclusive=True)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, k=key: self.go(k))
                bl = QHBoxLayout(b)                    # 메뉴 옆 빨간 숫자 (v6 renderInner)
                bl.setContentsMargins(0, 0, 8, 0)
                bl.addStretch(1)
                n = QLabel(objectName="navBadge")
                n.hide()
                bl.addWidget(n)
                self.badges[key] = n
                nv.addWidget(b)
                self.buttons[key] = b
                # 화면은 처음 열 때 만듦 (page) — 켤 때 13개 화면을 모두 만들고 계산하지 않게 (큰 DB 에서 켜기가 느렸음)
                page = QWidget() if key in PAGES else Placeholder(label)
                self.index[key] = self.stack.addWidget(page)
        for key in HIDDEN:
            self.index[key] = self.stack.addWidget(QWidget())
        nv.addStretch(1)
        self.help_btn = QToolButton(objectName="navHelp", cursor=Qt.PointingHandCursor)
        self.help_btn.setText("용어 · 도움말")
        self.help_btn.clicked.connect(self.open_help)
        self.help_win: HelpWindow | None = None
        nv.addWidget(self.help_btn, 0, Qt.AlignLeft)
        nv.addWidget(QLabel(f"© 2026 kimseonjung\nver {__version__}", objectName="navFoot"))
        scroll = QScrollArea(objectName="navScroll")
        scroll.setWidget(nav)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(200)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        h.addWidget(scroll)
        # 좁은 창의 위쪽 가로 메뉴 (v6.1 1400px 미만). 같은 단추를 옮겨 씀 — 새로 만들지 않음 (누른 상태 · 숫자 그대로)
        self.side, self.nav_v = scroll, nv
        self.top_nav = QFrame(objectName="navTop")
        self.top_nav.setAttribute(Qt.WA_StyledBackground, True)
        self.top_row = FlowRow(self.top_nav, spacing=2)
        self.top_row.setContentsMargins(10, 6, 10, 6)
        self.top_seps: list[QFrame] = []               # 묶음 사이 가는 세로선 (v6.1 nav .gh, 맨 앞은 뺌)
        for _ in self.menu[1:]:
            f = QFrame(objectName="navSep")
            f.setFixedSize(1, 18)
            self.top_seps.append(f)
        self.top_nav.hide()
        self.nav_top = False
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(self.top_nav)
        self.head = None                                       # 화면 머리 (묶음 이름 + 큰 제목) — 새 스타일에만 (v6.1 에는 없음)
        if theme.CURRENT[0] == "new":
            self.head = QWidget(objectName="pageHead")
            self.head.setAttribute(Qt.WA_StyledBackground, True)
            hh = QHBoxLayout(self.head)                     # 큰 제목 + 묶음 이름을 한 줄에 (표가 보일 높이를 남김)
            hh.setContentsMargins(28, 12, 28, 0)            # 화면 여백 (widgets.page 새 스타일 28) 과 줄을 맞춤
            hh.setSpacing(10)
            self.head_group = QLabel(objectName="headGroup")
            self.head_title = QLabel(objectName="headTitle")
            self.head_hint = TermHint()
            hh.addWidget(self.head_title, 0, Qt.AlignBaseline)
            hh.addWidget(self.head_hint, 0, Qt.AlignVCenter)
            hh.addWidget(self.head_group, 0, Qt.AlignBaseline)
            hh.addStretch(1)
            rv.addWidget(self.head)
        rv.addWidget(self.stack, 1)
        self._cap = cap_width(right, BODY_MAX)                # v6 main{max-width:1440px} — 넓은 화면에서 본문은 가운데 1440
        h.addWidget(right, 1)
        self.setCentralWidget(root)
        prog_nav.PROG_OPEN[:] = [self._prog_open]               # 창의 '전체 이력 · A3 보고서' → 진행 현황 (v6 progOpen)
        self.db.listeners.append(self._saved)             # 어느 화면 · 창에서 저장하든 메뉴 옆 숫자를 바로 다시 셈
        self.undo_bar = UndoBar(self, done=lambda: self.go(self.current))     # 삭제 뒤 10초 '되돌리기' (v6 offerUndo)
        undo.BARS[:] = [self.undo_bar]
        self.go(HOME)
        self._starting = False
        if user is not None:
            self.pull_timer = QTimer(self, interval=PULL_EVERY_MS)
            self.pull_timer.timeout.connect(lambda: self._typing() or self._look())
            self.pull_timer.start()
        self.auto_timer = None
        if auto_backup and writer is not None:
            self.auto_timer = QTimer(self, interval=AUTO_EVERY_MS)
            self.auto_timer.timeout.connect(self.auto_backup)
            self.auto_timer.start()
            QTimer.singleShot(5000, self.auto_backup)

    # ---- 함께 쓰기 (qis/shared.py) · 서버 방식 (qis/remote) ----
    def _title(self, note: str = "") -> None:
        self.note = note
        who = f" — {self.user['name']} ({ROLES[self.user['role']]})" if self.user else ""
        self.setWindowTitle(f"QIS 품질정보시스템 {__version__}{who}{note}")

    def _heard(self, what: str, err: BaseException | None) -> None:
        """서버에 물은 것이 끝남 — 제목에 지금의 상태. 저장이 권한 때문에 거부됐거나 다시 로그인해 보니 조회 권한이면 보기 전용으로."""
        if what == "login" or err is not None and not isinstance(err, RemoteError):
            return
        if (what == "save" and getattr(err, "code", "") == "forbidden" or (self.client.user or {}).get("role") == "viewer") and self.user["role"] != "viewer":
            self.user = {**self.user, "role": "viewer"}
            self.client.role_now("viewer")
            self._ro_due = True
            QTimer.singleShot(0, self._to_readonly)
        self._title(self._note_of(err))

    @staticmethod
    def _note_of(err) -> str:
        if isinstance(err, NeedLogin):
            return N_LOGIN
        if isinstance(err, Outdated):
            return N_OLD
        return "" if err is None or getattr(err, "code", "") and not err.unsure else N_DOWN      # 거부도 서버의 답

    def _to_readonly(self) -> None:
        """조회 권한으로 바뀜 → 화면을 보기 전용으로 다시 만듦. 열린 창은 닫을 때까지 그대로 두고 (쓰던 내용), 그 뒤의 확인에서 함.
        반대로 권한이 올라간 것은 다시 켜야 적용됨."""
        if not self._ro_due or self._closed or not isValid(self) or waiting.busy() or self._form_open():
            return
        self._ro_due = False
        rep = self.built("report")
        self.writer.close()
        self.writer, self.readonly_reason = None, RO_VIEWER
        self.undo_bar.clear()
        undo.LAST.clear()
        cur = self.current
        for key in list(self.made):
            i = self.index[key]
            old = self.stack.widget(i)
            if old is rep and rep.rev_unsaved():                # 저장하지 못한 글은 지우지 않음
                rep.lock_writing(RO_VIEWER)
                continue
            self.made.discard(key)
            self.stack.insertWidget(i, QWidget())
            self.stack.removeWidget(old)
            gone(old)
        self.go(cur)

    def _typing(self) -> bool:
        """화면에 바로 쓰는 칸 (보고서 검토 의견 · 설정) 에 쓰는 중 — 저절로 새로 그리면 쓰던 글이 사라짐. 다른 화면의 칸은 검색뿐."""
        w = QApplication.focusWidget()
        return self.current in ("report", "data") and isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit, QComboBox)) or QApplication.activePopupWidget() is not None

    def _form_open(self) -> bool:
        """기록 창이 열려 있음 — 그 창은 읽은 때의 판을 기준으로 저장해야 하므로 새로 읽지 않음 (읽으면 남의 수정을 덮게 됨)."""
        return any(w.isVisible() and isinstance(w, QDialog) and not isinstance(w, (HistWindow, HelpWindow)) for w in QApplication.topLevelWidgets())

    def _mark(self) -> tuple:
        """저장된 기록의 지금 (DB 의 번호, 순번) — self.db 의 것과 다르면 새로 읽음."""
        return ("", self.store.seq()) if self.client is None else self.store.mark()

    def _pull_soon(self) -> None:
        """다른 사람이 먼저 고쳐 거부됨 → 새로 읽음. 새로 읽는 중에 난 것이면 그 읽기가 된 뒤에만 한 번 더 —
        읽지 못하면 다음 확인 (PULL_EVERY_MS) 까지 기다림 (저장과 읽기를 쉬지 않고 되풀이하지 않게)."""
        if self._pulling:
            self._pull_again = True
        else:
            QTimer.singleShot(0, self._look)

    def _look(self) -> None:
        """저절로 하는 확인 — 서버 방식은 뒤에서 (창이 멈추지 않게)."""
        self.pull() if self.client is None else self.check()

    def check(self) -> None:
        """다른 사람이 저장했는지 뒤에서 확인하고, 그때 창이 열려 있지 않고 쓰는 중도 아니면 화면에 넣음. 로그인 창은 띄우지 않음."""
        self._to_readonly()
        if self._closed or self._pulling or waiting.busy() or self._form_open():
            return
        rep = self.built("report")
        if getattr(rep, "_rev_sent", None):                 # 검토 의견을 보내는 중 — 그 답을 넣은 뒤에
            return
        self._pulling, self._pull_again = True, False
        if hasattr(rep, "rev_unsaved") and rep.rev_unsaved() and not rep.ro:       # 서버에 닿을 때만 쓰던 글을 먼저 저장
            waiting.background(self.client, self.store.seq, lambda seq, err: self._put(lambda: self._flush_then_read(err)))
        else:
            self._read_behind()

    def _put(self, fn: Callable) -> None:
        """뒤에서 온 답을 화면에 넣음. 넣다가 오류가 나도 그 뒤의 확인은 이어짐 (다음 확인에서 처음부터 다시 넣음)."""
        if not isValid(self) or self._closed:
            return
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 확인이 멈추지 않게
            waiting.log.error("새로 읽은 내용을 넣지 못함: %s", waiting.place(e))
            self._stale, self._pulling = True, False
            self._title(N_READ)

    def _flush_then_read(self, err) -> None:
        if err is not None or waiting.busy() or self._form_open() or self._typing():
            self._checked(err)
            return
        self.built("report").rev_send(person=False, then=lambda: self._put(self._read_behind))

    def _read_behind(self) -> None:
        store, mine, n = self.store, None if self._stale else (self.db.db_id, self.db.seq), waiting.count()

        def read():
            now = self._mark()
            if now != mine:
                with store.snapshot():
                    pass
            return now

        def done(now, err):
            if err is not None:
                self._checked(err)
            elif n != waiting.count():                          # 그사이 화면에서 저장 · 읽기를 함 — 앞선 내용일 수 있어 쓰지 않음
                self._checked(None, again=self._pull_again)
            elif self._form_open() or self._typing():
                self._checked(None)
            else:
                if now == mine:
                    self.db.read_no += 1
                    self._seen()
                else:
                    with store.last():
                        self._take(Db.from_store(store, lock=self.writer is not None))
                    self._show()
                    self._stale = False
                self._checked(None, again=self._pull_again)
        waiting.background(self.client, read, lambda now, err: self._put(lambda: done(now, err)))

    def _checked(self, err, again: bool = False) -> None:
        self._pulling = False
        self._title(self._note_of(err))
        if again:
            QTimer.singleShot(0, self.check)

    def pull(self, refresh: bool = True) -> bool:
        """다른 사람이 저장했으면 새로 읽음. 돌려줌: 새로 읽었는지."""
        if self.db.revs is None or self._pulling or waiting.busy() or self._form_open():
            return False
        self._pulling, self._pull_again = True, False
        try:
            done = self._pull(refresh)
        finally:
            self._pulling = False
        if done and self._pull_again:
            QTimer.singleShot(0, self._look)
        return done

    def _pull(self, refresh: bool) -> bool:
        rep = self.built("report")
        if self.client is not None and hasattr(rep, "rev_unsaved") and rep.rev_unsaved():
            try:                                           # 서버에 닿을 때만 쓰던 글을 다시 보냄 — 꺼져 있는 동안 저장을 되풀이하지 않게
                self.store.seq()
            except OSError as e:
                self._title(self._note_of(e))
                return False
        if hasattr(rep, "rev_flush"):
            rep.rev_flush()                                # 쓰던 검토 의견은 읽은 때의 판으로 먼저 저장
        try:
            if self._mark() == (self.db.db_id, self.db.seq) and not self._stale:
                self._title()
                self.db.read_no += 1
                self._seen()
                return False
            new = Db.from_store(self.store, lock=self.writer is not None)
        except (sqlite3.Error, OSError) as e:               # 네트워크가 끊김 — 지금 화면은 그대로 두고 다음에 다시
            self._title(N_SHARE if self.client is None else self._note_of(e))
            return False
        self._stale = True
        self._take(new)
        self._stale = False
        self._title()
        if refresh:
            self._show()
        return True

    def _take(self, new: Db) -> None:
        """새로 읽은 기록을 넣음."""
        if new.db_id != self.db.db_id:                     # 서버를 되살림 — 옛 DB 의 되돌리기는 쓰지 않음
            self.undo_bar.clear()
            undo.LAST.clear()
        self.db.adopt(new)
        self._seen()
        lang.refresh(self.db)
        rep = self.built("report")
        if hasattr(rep, "rev_merge"):
            rep.rev_merge()

    def _show(self) -> None:
        """새로 읽은 뒤 지금 화면을 다시 그림."""
        page = self.built(self.current)
        if hasattr(page, "refresh") and self.current != ADMIN[0]:         # 관리자 화면은 기록을 보이지 않음 — 고치던 권한만 지워짐
            page.refresh()
        self.refresh_badges()
        self._hist_refresh()

    def _seen(self) -> None:
        """저장하는 쪽 (서버에 저장할 때만) 에 새로 읽은 판을 알림 — 저장됐는지 모르던 저장을 정리함."""
        if hasattr(self.writer, "seen"):
            self.writer.seen(self.db.revs, self.db.db_id)

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.isActiveWindow() and self.user is not None:
            QTimer.singleShot(0, lambda: self._typing() or self._look())      # 기록 창을 닫고 돌아왔을 때

    # ---- 백업 · 복원 (6단계-사2a) ----
    def auto_backup(self) -> dict | None:
        """정한 시각 이후 오늘 첫 확인이면 백업 (v6 Backup.start 의 loop). 실패는 meta 에 기록만."""
        w = self.writer
        if w is None:
            return None
        try:
            if not B.due(w):
                return None
            t0 = time.perf_counter()
            info = B.run(w, "auto")
            timing.menu("자동백업", {"백업": time.perf_counter() - t0})
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
            B.note_error(w, e)
            return None
        page = self.built("data")
        if page is not None and page is self.stack.currentWidget() and getattr(page, "tab", "") == "backup":
            page.refresh()
        return info

    def _close_db(self) -> None:
        self.writer.close()
        self.store.close()

    def _reopen_db(self) -> None:
        self.store.reopen()
        self.writer.reopen()

    def _load_db(self) -> Db:
        db = Db.from_store(self.store, lock=True)
        db.data_dir = self.db.data_dir
        return db

    def swap_db(self, src, files_from=()) -> dict:
        """지금 DB 를 src (백업 DB · 서버판 qis.db) 로 바꿈 (qis/backup.py restore). 성공하면 새 기록으로 화면을 모두 다시 만듦.
        실패하면 RestoreError — qis.db · 메모리의 기록 (self.db) · 화면 모두 그대로."""
        if self.writer is None:
            raise B.RestoreError("보기 전용입니다")
        if self.user is not None:                            # 다른 PC 가 열고 있는 파일을 바꿔치기하게 됨
            raise B.RestoreError("함께 쓰는 데이터는 여기서 복원할 수 없습니다")
        rep = self.built("report")
        if hasattr(rep, "rev_flush"):
            rep.rev_flush()                                # 쓰던 검토 의견은 바꾸기 전 DB 에 (v6 flush_screen)
        try:
            res, db = B.restore(self.writer.data_dir, Path(self.store.path), Path(src), close=self._close_db, reopen=self._reopen_db,
                                load=self._load_db, files_from=[Path(x) for x in files_from])
        except B.RestoreError as e:
            if e.broken:                     # DB 를 다시 열지 못함 — 메모리의 기록은 그대로 두고 보기 전용으로 (저장하지 않게)
                self.writer = None
                self.readonly_reason = f"보기 전용 — {e}"
                self._install_db(self.db)
            raise
        res["pages_failed"] = self._install_db(db)
        return res

    def _install_db(self, db: Db) -> list[str]:
        """새 기록으로 화면을 모두 다시 만듦. 만들지 못한 화면은 오류 안내로 바꿈 — 옛 기록을 쥔 화면은 하나도 남기지 않음
        (옛 설정 화면에서 저장하면 옛 설정이 새 qis.db 에 쓰이므로). 돌려줌: 만들지 못한 화면 이름."""
        cur = self.current
        self.undo_bar.clear()                              # 옛 DB 의 되돌리기는 새 DB 에 쓰지 않음
        undo.LAST.clear()
        if db is not self.db:
            lang.watch(db)
        self.db = db
        if self._saved not in db.listeners:
            db.listeners.append(self._saved)
        labels = {k: lb for _, items in self.menu for k, lb in items}
        failed = []
        for key, i in self.index.items():
            if key not in PAGES:
                continue
            old = self.stack.widget(i)
            try:
                new = PAGES[key](self.store, self)
            except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
                failed.append(labels.get(key, key))
                new = Placeholder(labels.get(key, key), f"이 화면을 그리지 못했습니다: {e} — 프로그램을 다시 켜세요.")
            self.stack.insertWidget(i, new)
            self.stack.removeWidget(old)
            gone(old)
            self.made.add(key)
        self.go(cur)
        page = self.page("data")
        if cur == "data" and hasattr(page, "go_tab"):
            page.go_tab("backup")
        return failed

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        bar = getattr(self, "undo_bar", None)
        if bar is not None and bar.isVisible():
            bar.place()
        self.set_nav_top(self.width() < SIDE_MIN)

    def open_help(self) -> HelpWindow:
        """'용어 · 도움말' 창 — 하나만 만들고, 열려 있으면 앞으로."""
        if self.help_win is None:
            self.help_win = HelpWindow(self)
        self.help_win.show()
        self.help_win.raise_()
        self.help_win.activateWindow()
        return self.help_win

    def set_nav_top(self, top: bool) -> None:
        """메뉴 자리: 왼쪽 (넓은 창) ↔ 위쪽 가로 탭 (1400 미만). 단추를 옮기기만 함 — 화면 · 입력은 그대로."""
        if top == self.nav_top:
            return
        self.nav_top = top
        order = [k for _, items in self.menu for k, _ in items]
        if top:
            self._side_at = {k: self.nav_v.indexOf(self.buttons[k]) for k in order}
            self._help_at = self.nav_v.indexOf(self.help_btn)
            gi = 0
            for gn, (_, items) in enumerate(self.menu):
                if gn:
                    self.top_row.addWidget(self.top_seps[gi])
                    gi += 1
                for k, _ in items:
                    self.nav_v.removeWidget(self.buttons[k])
                    self.top_row.addWidget(self.buttons[k])
            self.nav_v.removeWidget(self.help_btn)
            self.top_row.addWidget(self.help_btn)
        else:
            while self.top_row.count():
                self.top_row.takeAt(0)
            for k in sorted(order, key=lambda k: self._side_at[k]):     # 원래 자리 (묶음 머리글 사이) 로
                self.nav_v.insertWidget(self._side_at[k], self.buttons[k])
            self.nav_v.insertWidget(self._help_at, self.help_btn, 0, Qt.AlignLeft)
        for b in (*self.buttons.values(), self.help_btn):
            b.setProperty("top", top)
            b.style().unpolish(b)
            b.style().polish(b)
        self.help_btn.setText("도움말" if top else "용어 · 도움말")     # 가로 탭은 1280 너비에서 한 줄에 들어가게 짧게
        self.help_btn.setToolTip("용어 · 도움말" if top else "")
        self.side.setVisible(not top)
        self.top_nav.setVisible(top)
        self._top_widths()

    def _top_widths(self) -> None:
        """가로 탭에서는 단추가 글자 너비라 옆 숫자가 글자를 덮음 → 숫자만큼 넓힘. 왼쪽 메뉴에서는 그대로 (단추가 메뉴 너비)."""
        for k, b in self.buttons.items():
            n = self.badges[k]
            b.setMinimumWidth(b.sizeHint().width() + n.sizeHint().width() + 10 if self.nav_top and not n.isHidden() else 0)

    def built(self, key: str):
        """이미 만든 화면 — 아직 열지 않은 화면이면 None (만들지 않음)."""
        if key in PAGES and key not in self.made:
            return None
        return self.stack.widget(self.index[key])

    def page(self, key: str) -> QWidget:
        """그 메뉴의 화면. 아직 만들지 않았으면 지금 만듦 (만들 때 화면이 스스로 한 번 계산함).
        만들지 못하면 오류 안내로 — 다른 화면은 그대로 씀."""
        i = self.index[key]
        if key in PAGES and key not in self.made:
            self.made.add(key)
            label = HIDDEN.get(key) or next(lb for _, items in self.menu for k, lb in items if k == key)
            try:
                new = PAGES[key](self.store, self)
            except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리고 나머지 화면은 씀
                new = Placeholder(label, f"이 화면을 그리지 못했습니다: {e} — 프로그램을 다시 켜세요.")
            old = self.stack.widget(i)
            cur = self.stack.currentIndex() == i
            self.stack.insertWidget(i, new)
            self.stack.removeWidget(old)
            gone(old)
            if cur:
                self.stack.setCurrentIndex(i)
        return self.stack.widget(i)

    def go(self, key: str, filt: dict | None = None) -> None:
        """메뉴 이동 (v6 go). filt: 다른 화면에서 건 거르기 (v6 dashGo) — 화면의 apply_filter 로. 옮겨 갈 때마다 화면 · 메뉴 숫자를 다시 셈."""
        if key in HIDDEN:                   # 예전 '진행 현황' 으로 가는 길 → 첫 화면의 내부 탭 (지연만이면 그 거르기로)
            key, filt = HOME, {"late": True} if (filt or {}).get("late") else {"tab": "in"}
        if key not in self.index:           # 'home' (예전 '메인') 포함
            key = HOME
        # 다시 그리는 동안: 기다림 커서 (데이터를 읽는 중 표시) · 화면은 다 바뀐 뒤 한 번에 그림 (중간 모습이 깜박이지 않게)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        t0 = time.perf_counter()
        parts: dict[str, float] = {}
        try:
            if self._starting:                  # 방금 읽은 것으로 만드는 중
                pass
            elif self.note in (N_DOWN, N_OLD):  # 서버에 닿지 않음을 이미 앎 — 옮길 때마다 기다리지 않게 뒤에서 다시 봄
                self.check()
            else:
                self.pull(refresh=False)        # 함께 쓰기: 다른 사람이 저장한 내용부터
            fresh = self.built(key) is None
            page = self.page(key)               # 처음 여는 화면은 여기서 만듦 (만들 때 계산까지 함 — 아래에서 다시 계산하지 않음)
            if fresh:
                parts["만들기"] = time.perf_counter() - t0
            self.buttons[key].setChecked(True)
            self.stack.setCurrentIndex(self.index[key])
            if self.head is not None:
                group, label = next((g, lb) for g, items in self.menu for k, lb in items if k == key)
                self.head_group.setText(group)
                self.head_title.setText(label)
                self.head_hint.set_terms(PAGE_TERMS.get(key, []))
                self.head_hint.setVisible(key in PAGE_TERMS)
            page.setUpdatesEnabled(False)
            try:
                t1 = time.perf_counter()
                if filt and hasattr(page, "apply_filter"):
                    page.apply_filter(filt)
                elif hasattr(page, "refresh") and not fresh:
                    page.refresh()
                if not fresh:
                    parts["계산"] = time.perf_counter() - t1
                t1 = time.perf_counter()
                self.refresh_badges()
                parts["메뉴 숫자"] = time.perf_counter() - t1
            finally:
                page.setUpdatesEnabled(True)
        finally:
            QApplication.restoreOverrideCursor()
        colwidth.attach_all(page)            # 표 열 너비: 끌어서 바꾸고 기억 (새로 생긴 표에도)
        if self.isVisible():                 # 속도 기록 (qis/timing.py) — 그리기는 다음 차례에 끝나므로 그때 적음
            t1 = time.perf_counter()

            def _painted(k=key, p=parts, t=t1):
                p["그리기"] = time.perf_counter() - t
                timing.menu(k, p)
            QTimer.singleShot(0, _painted)

    def _prog_open(self, kind: str, rid) -> None:
        """그 건의 전체 이력 창 열기 (v6 progOpen). 창의 주인은 메뉴에 없는 진행 이력 화면 — 화면은 옮기지 않음."""
        page = self.page("prog")
        if hasattr(page, "open_case"):
            page.open_case(kind, rid)
            page._show_win()

    def _saved(self, colls: set) -> None:
        """저장 뒤: 메뉴 숫자를 다시 셈. 월간 검토 의견 (reviews) 만 저장했으면 숫자와 상관없으니 건너뜀 (입력 중 0.5초마다 저장 — 큰 DB 에서 멈칫하지 않게)."""
        if colls and colls <= NO_BADGE_COLLS:
            return
        self.refresh_badges()
        self._hist_refresh()

    def _hist_refresh(self) -> None:
        """열려 있는 전체 이력 창을 새 기록으로 (주인 화면이 메뉴에 없어 스스로 다시 그리지 않음)."""
        prog = self.built("prog")
        if prog is not None and hasattr(prog, "win") and prog.win.isVisible():
            prog.refresh()

    def closeEvent(self, e) -> None:
        """닫기 전에 보고서에서 쓰던 검토 의견을 저장. 저장하지 못한 것이 남으면 닫을지 물음 (v6 beforeunload 처럼)."""
        if waiting.busy():                                # 저장이 끝나기 전에는 닫지 않음
            waiting.no_close()
            e.ignore()
            return
        rep = self.built("report") if "report" in self.index else None
        if rep is not None and hasattr(rep, "rev_flush"):
            ok = rep.rev_flush()
            if (not ok or rep.rev_unsaved()) and not CLOSE_ASK(self):
                e.ignore()
                return
        admin = self.built(ADMIN[0]) if ADMIN[0] in self.index else None
        if hasattr(admin, "lock"):
            admin.lock()
        if self._prog_open in prog_nav.PROG_OPEN:         # 닫힌 창으로는 열지 않음
            prog_nav.PROG_OPEN.remove(self._prog_open)
        self._closed = True
        if self._heard in waiting.WATCH:
            waiting.WATCH.remove(self._heard)
        if self.undo_bar in undo.BARS:
            undo.BARS.remove(self.undo_bar)
        self.undo_bar.clear()
        super().closeEvent(e)

    def refresh_badges(self) -> None:
        for k, n in {**D.nav_counts(self.db), HOME: FU.badge_n(self.db), "saudit": SA.badge_n(self.db) + SK.late_n(self.db)}.items():
            lab = self.badges.get(k)
            if lab is not None:
                lab.setText(str(n))
                lab.setVisible(bool(n))
                tip = tr(BADGE_TIP[k]) + f" — {n}" if n and k in BADGE_TIP else ""     # 숫자가 무엇을 세는지 (풍선 도움말)
                lab.setToolTip(tip)
                self.buttons[k].setToolTip(tip)
        if self.nav_top:
            self._top_widths()

    @property
    def current(self) -> str:
        i = self.stack.currentIndex()
        return next(k for k, v in self.index.items() if v == i)
