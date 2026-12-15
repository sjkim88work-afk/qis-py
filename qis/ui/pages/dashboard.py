"""대시보드 (첫 화면) — v6.1 renderDash: 윗줄 (영역 카드 셋 + 이번 달 발생), '할 일' 표, 월간 특이사항 · 검토 의견 (접힘),
그림표 (월별 막대 · 파레토 · 완성품), 주간 · 월간 보고 (PDF 로 저장).

숫자 · 줄 · 글은 qis/domain/dash.py · dash_report.py 가 만든다 (v6.1 과 같은 결과 — tests/test_dash_golden.py · test_dashrep_golden.py).
이 화면은 그리고, 누르면 하는 일 (Act = v6 onclick 의 함수 이름 · 인자) 을 이 프로그램의 창 · 화면으로 잇는다 (run).
아직 없는 화면 (RCA · 정기검사 · 진행 현황 · COPQ · 협력사 품질 등) 은 안내만 한다.
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QByteArray, QDate, QRectF, Qt, QTime, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QCompleter, QDateEdit, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QToolButton,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import dash as D
from ...domain import dash_report as DR
from ..rich import HTML_ROLE, HtmlDelegate, badge
from ..theme import T
from ..widgets import page, panel
from .issues import KPI_COL, Kpi

REV_PH_ISSUES = ("예) 대성정밀 브라켓 치수불량 124개 — 금형 마모, 10/25 수정 완료 예정\n"
                 "‘자동 요약 초안’을 누르면 데이터 기반 요약이 들어갑니다.")
REV_PH_OPINION = "예) 반복 불량 협력사 3사 11월 공정 감사 실시, 회신 지연 NCR 독촉 공문 발송"
REV_SAVE_MS = 500          # v6 onReview: 마지막 입력 0.5초 뒤 저장

def _rev_ask(parent, m: str) -> bool:
    """기준월을 바꿀 때 저장하지 못한 검토 의견 — True: 버리고 옮김, False: 계속 고치기."""
    b = QMessageBox(QMessageBox.Warning, "검토 의견을 저장하지 못했습니다",
                    f"{m} 의 검토 의견을 저장하지 못했습니다. 다른 달로 옮기면 쓰던 글을 버립니다.", parent=parent)
    keep = b.addButton("계속 고치기", QMessageBox.RejectRole)
    b.addButton("버리고 옮기기", QMessageBox.DestructiveRole)
    b.exec()
    return b.clickedButton() is not keep


class WeekMemo(QDialog):
    """주간 보고의 점선 칸 (v6: 인쇄 직전에 바로 쓰는 칸 — 저장되지 않음)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("주간 보고 — 이번 주 특이사항 · 다음 주 계획")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("보고서에만 들어가고 저장되지 않습니다 (v6 의 점선 칸). 비우면 빈 칸으로 나옵니다.", objectName="muted", wordWrap=True))
        v.addWidget(QLabel("이번 주 특이사항"))
        self.memo = QPlainTextEdit()
        v.addWidget(self.memo)
        v.addWidget(QLabel("다음 주 계획"))
        self.plan = QPlainTextEdit()
        v.addWidget(self.plan)
        bb = QDialogButtonBox()
        bb.addButton("PDF 로 저장", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.resize(560, 420)


def _week_memo(parent) -> dict | None:
    d = WeekMemo(parent)
    if not d.exec():
        return None
    return {"memo": d.memo.toPlainText(), "plan": d.plan.toPlainText()}


REV_ASK = _rev_ask              # 시험에서 바꿔 끼움
WEEK_MEMO = _week_memo

NOT_YET = {"case": "RCA", "insp": "정기검사", "prog": "진행 현황", "copq": "COPQ", "sup": "협력사 품질", "kpi": "KPI", "master": "기준정보",
           "data": "설정 · 백업"}


class Tile(Kpi):
    """윗줄 한 칸 — 0 이면 약하게 (v6 .kpi.z)."""

    def set(self, k: dict) -> None:
        self.l.setText(k["l"])
        col = T["sub"] if k["cls"] == "z" else KPI_COL.get(k["cls"], T["ink"])
        self.v.setText(f"<b style='font-size:20px;color:{col}'>{escape(k['v'])}</b>")
        self.s.setText(k["s"])
        self.setToolTip("누르면 해당 목록으로")


class Chart(QWidget):
    """그림표 한 칸 — v6.1 과 같은 SVG (qis/domain/dash_report.py) 를 칸 너비로 다시 그림 (v6 fitCharts 처럼 글자 · 막대가 늘어나지 않게)."""

    def __init__(self, card: dict):
        super().__init__()
        self.card = card
        self.h = 230 if card["kind"] == "bar" else 250
        self.setFixedHeight(self.h)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._w = None
        self._r = None

    def svg(self) -> str:
        """화면용: Qt 의 SVG 그리기는 paint-order 를 몰라 누적% 글자의 흰 테두리가 글자를 덮으므로 그 테두리만 뺌 (PDF 는 v6 그대로)."""
        return DR.card_svg(self.card, max(200, self.width())).replace(' stroke="#fff" stroke-width="3" paint-order="stroke"', "")

    def empty(self) -> bool:
        return self.card["kind"] == "pareto" and not DR.has_data(self.card["map"])

    def paintEvent(self, e):
        p = QPainter(self)
        if self.empty():
            p.setPen(Qt.gray)
            p.drawText(self.rect(), Qt.AlignCenter, "해당 기간 데이터 없음")
            return
        w = max(200, self.width())
        if self._w != w:
            self._w, self._r = w, QSvgRenderer(QByteArray(self.svg().encode("utf-8")))
        self._r.render(p, QRectF(0, 0, w, self.h))


def _link(t: str, i: int) -> str:
    return f"<a href='{i}' style='color:{T['ink']};text-decoration:underline'>{escape(t)}</a>"


class DashboardPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav: Callable[[str, dict | None], object] | None = None):
        """nav(화면, 거르기) — 주 창의 메뉴 이동 (거르기를 건 채로)."""
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.nav = nav or (lambda key, filt=None: None)
        self.show_all = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)     # v6 처럼 화면 전체가 내려감 (그림표 · 검토 카드)
        sc.setWidget(w)
        outer.addWidget(sc)
        self.scroll = sc
        self.rev_open = False                         # v6 state.revOpen — 다시 그려도 펼친 채
        self._rev_pending: dict = {}                  # {달: {issues · opinion · author: 쓰던 글}} — 저장 전 · 거부된 글
        self._rev_shown = ""
        self._rev_timer = QTimer(self, singleShot=True, interval=REV_SAVE_MS)
        self._rev_timer.timeout.connect(self.rev_flush)
        top = QHBoxLayout()
        top.addWidget(QLabel("대시보드", objectName="title"))
        top.addSpacing(8)
        self.sub = QLabel(objectName="muted")
        top.addWidget(self.sub)
        top.addStretch(1)
        top.addWidget(QLabel("<b>기준월</b>"))
        self.month = QDateEdit(calendarPopup=True)
        self.month.setDisplayFormat("yyyy-MM")
        self.month.setDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.month.dateChanged.connect(lambda _: self._month_changed())
        top.addWidget(self.month)
        top.addStretch(1)
        self.status_msg = QLabel(objectName="muted", wordWrap=True)
        top.addWidget(self.status_msg, 2)
        self.add_btn = QPushButton("+ 불량 등록")
        self.add_btn.clicked.connect(lambda: self.run(("editDefect",)))
        self.add_btn.setVisible(not self.ro)
        top.addWidget(self.add_btn)
        self.week_btn = QPushButton("주간 보고 (최근 7일)")
        self.week_btn.setToolTip("오늘까지 최근 7일 — 신규 불량 · NCR · RCA · 지연 · 다음 주 기한. PDF 로 저장")
        self.week_btn.clicked.connect(self.week_report)
        top.addWidget(self.week_btn)
        self.month_btn = QPushButton("월간 보고 PDF", objectName="primary")
        self.month_btn.setToolTip("기준월의 월간 품질 현황 보고 — PDF 로 저장")
        self.month_btn.clicked.connect(self.month_report)
        top.addWidget(self.month_btn)
        v.addLayout(top)
        self.grid = QGridLayout()
        self.grid.setSpacing(10)
        v.addLayout(self.grid)
        box, pv = panel()
        head = QHBoxLayout()
        head.setContentsMargins(12, 10, 12, 6)
        self.todo_head = QLabel(textFormat=Qt.RichText)
        head.addWidget(self.todo_head)
        self.late_btn = QPushButton()
        self.late_btn.setFlat(True)
        self.late_btn.setStyleSheet(f"QPushButton{{color:{KPI_COL['bad']};font-weight:600;border:0}}")
        self.late_btn.setToolTip("누르면 지연 건만 보기")
        self.late_btn.clicked.connect(lambda: self.run(("dashGo", "late")))
        head.addWidget(self.late_btn)
        self.todo_badges = QLabel(textFormat=Qt.RichText)
        head.addWidget(self.todo_badges)
        head.addStretch(1)
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.toggle)
        self.prog_btn = QPushButton("진행 화면")
        self.prog_btn.clicked.connect(lambda: self.run(("go", "prog")))
        head.addWidget(self.prog_btn)
        pv.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["구분", "대상", "내용", ""])
        self.table.setItemDelegateForColumn(0, HtmlDelegate(self.table))
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # 표는 줄 수만큼 (화면이 내려감)
        pv.addWidget(self.table)
        self.more = QLabel(objectName="muted", textFormat=Qt.RichText)
        self.more.setContentsMargins(12, 4, 12, 8)
        self.more.linkActivated.connect(lambda _: self._toggle(True))
        pv.addWidget(self.more)
        v.addWidget(box)
        v.addWidget(self._review_box())
        self.charts = QGridLayout()
        self.charts.setSpacing(10)
        v.addLayout(self.charts)
        v.addStretch(1)
        self.refresh()

    def _review_box(self) -> QFrame:
        """월간 특이사항 · 검토 의견 (v6 reviewCard) — 평소에는 접힘. 입력하면 0.5초 뒤 저장, 월간 보고 첫 장에 들어감."""
        fr = QFrame(objectName="panel")
        fv = QVBoxLayout(fr)
        fv.setContentsMargins(12, 8, 12, 8)
        hd = QHBoxLayout()
        self.rev_tog = QToolButton(checkable=True, autoRaise=True)
        self.rev_tog.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.rev_tog.setArrowType(Qt.RightArrow)
        self.rev_tog.setStyleSheet("QToolButton{font-weight:600;font-size:14px;border:0}")
        self.rev_tog.toggled.connect(self._rev_toggled)
        hd.addWidget(self.rev_tog)
        self.rev_saved = QLabel(objectName="muted")
        hd.addWidget(self.rev_saved)
        hd.addWidget(QLabel("— 월간 보고 첫 장에 들어감", objectName="muted"))
        hd.addStretch(1)
        fv.addLayout(hd)
        self.rev_body = QWidget()
        bv = QVBoxLayout(self.rev_body)
        bv.setContentsMargins(0, 4, 0, 0)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.rev_sum_btn = QPushButton("자동 요약 초안")
        self.rev_sum_btn.clicked.connect(self.fill_summary)
        bb.addWidget(self.rev_sum_btn)
        rep = QPushButton("보고서로 출력")
        rep.clicked.connect(self.month_report)
        bb.addWidget(rep)
        bv.addLayout(bb)
        g = QGridLayout()
        g.addWidget(QLabel("특이사항 (이번 달 주요 이슈·현황)"), 0, 0)
        g.addWidget(QLabel("검토 의견 · 향후 조치 계획"), 0, 1)
        self.rev_issues = QPlainTextEdit(placeholderText=REV_PH_ISSUES)
        self.rev_opinion = QPlainTextEdit(placeholderText=REV_PH_OPINION)
        for col, (e, k) in enumerate(((self.rev_issues, "issues"), (self.rev_opinion, "opinion"))):
            e.setMinimumHeight(170)
            e.textChanged.connect(lambda e=e, k=k: self._rev_input(k, e.toPlainText()))
            g.addWidget(e, 1, col)
        bv.addLayout(g)
        al = QHBoxLayout()
        al.addWidget(QLabel("작성자"))
        self.rev_author = QLineEdit()
        self.rev_author.setFixedWidth(140)
        self.rev_author.setCompleter(QCompleter([str(x) for x in (self.db.settings.get("owners") or []) if x], self.rev_author))
        self.rev_author.textEdited.connect(lambda t: self._rev_input("author", t))
        al.addWidget(self.rev_author)
        al.addWidget(QLabel("여기 쓴 내용이 월간 보고 첫 장(1. 특이사항 및 검토 의견)에 그대로 들어갑니다. 월을 바꾸면 그 달의 기록이 따로 보관됩니다.",
                            objectName="muted", wordWrap=True), 1)
        bv.addLayout(al)
        fv.addWidget(self.rev_body)
        self.rev_body.setVisible(False)
        return fr

    def _rev_toggled(self, on: bool) -> None:
        self.rev_open = on
        self.rev_tog.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.rev_body.setVisible(on)

    def _rev_fill(self) -> None:
        """기준월의 검토 기록을 칸에. 그 달에 저장하지 못한 글이 남아 있으면 그 글을 보임 (다시 그려도 쓰던 글이 지워지지 않게)."""
        m = self.m()
        self._rev_shown = m
        r = DR.get_review(self.db, m)
        pend = self._rev_pending.get(m, {})
        self.rev_tog.setText(f"월간 특이사항 · 검토 의견 ({m})")
        self.rev_saved.setText("저장하지 못한 글이 있습니다 — 다시 저장합니다" if pend else DR.review_saved_text(r))
        for e, k in ((self.rev_issues, "issues"), (self.rev_opinion, "opinion")):
            e.blockSignals(True)
            e.setPlainText(pend[k] if k in pend else str((r or {}).get(k) or ""))
            e.blockSignals(False)
            e.setReadOnly(self.ro)
        self.rev_author.setText(pend["author"] if "author" in pend else DR.review_author(self.db, r))
        self.rev_author.setReadOnly(self.ro)
        self.rev_sum_btn.setEnabled(not self.ro)
        self.rev_tog.blockSignals(True)
        self.rev_tog.setChecked(self.rev_open)
        self.rev_tog.blockSignals(False)
        self._rev_toggled(self.rev_open)

    def _rev_input(self, k: str, v: str) -> None:
        if self.ro:
            return
        self._rev_pending.setdefault(self._rev_shown, {})[k] = v       # 달마다 따로 (보이는 달의 글)
        self._rev_timer.start()

    def rev_unsaved(self) -> bool:
        """저장하지 못한 (또는 아직 저장 전인) 검토 의견이 있는지."""
        return any(self._rev_pending.values())

    def rev_flush(self) -> bool:
        """쓰던 검토 내용을 저장 (v6 onReview 의 0.5초 뒤 save). 달마다 따로 저장. 돌려줌: 모두 저장했는지 (쓸 것이 없으면 True).
        거부되면 그 달의 글은 남겨 두고 (칸에도 그대로) 다음 입력 · 저장 때 다시 보낸다."""
        self._rev_timer.stop()
        if not self.rev_unsaved() or self.ro:
            return True
        from ...domain.defect_form import now_iso, uid
        from .defect_form import save_changes
        ok_all = True
        for m in list(self._rev_pending):
            vals = self._rev_pending.pop(m)
            if not vals:
                continue
            rid, data = DR.review_change(self.db, m, vals, uid(), now_iso())
            ok, err, warns = save_changes(self.db, self.writer, [("reviews", rid, data)], main=("reviews", rid))
            if not ok:
                self._rev_pending[m] = {**vals, **self._rev_pending.get(m, {})}
                self.status_msg.setText(f"검토 의견 ({m}) 을 저장하지 못했습니다: " + err)
                if m == self._rev_shown:
                    self.rev_saved.setText("저장하지 못한 글이 있습니다 — 다시 저장합니다")
                ok_all = False
                continue
            if m == self._rev_shown:
                t = QTime.currentTime()
                self.rev_saved.setText(f"저장됨 {t.hour():02d}:{t.minute():02d}")
            if warns:
                self.status_msg.setText(" / ".join(warns))
        return ok_all

    def _month_changed(self) -> None:
        """기준월을 바꿈 — 쓰던 검토 의견을 먼저 저장. 저장하지 못하면 물음: 계속 고치기 (달을 되돌림) · 버리기."""
        if not self.rev_flush():
            old = self._rev_shown
            if REV_ASK(self, old):
                self._rev_pending.pop(old, None)
            else:
                self.month.blockSignals(True)
                self.month.setDate(QDate.fromString(old + "-01", "yyyy-MM-dd"))
                self.month.blockSignals(False)
                return
        self.refresh()

    def fill_summary(self) -> None:
        """자동 요약 초안 (v6 fillSummary) — 쓴 특이사항이 있으면 물은 뒤 그 아래에 붙임."""
        cur = self.rev_issues.toPlainText()
        if cur.strip() and QMessageBox.question(
                self, "자동 요약을 넣을까요?", "이미 작성한 특이사항이 있습니다. 자동 요약은 기존 내용 아래에 추가됩니다.",
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.rev_issues.setPlainText(DR.summary_append(cur, DR.auto_summary(self.db, self.m())))
        self.rev_issues.setFocus()
        self.status_msg.setText("자동 요약 초안을 넣었습니다. 필요한 부분을 고쳐 쓰세요.")

    def _charts(self) -> None:
        while self.charts.count():
            it = self.charts.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.chart_cards = DR.chart_cards(self.db, self.m())
        self.chart_views = []
        for n, c in enumerate(self.chart_cards):
            fr = QFrame(objectName="panel")
            fv = QVBoxLayout(fr)
            fv.setContentsMargins(12, 8, 12, 8)
            hd = QHBoxLayout()
            hd.addWidget(QLabel(f"<b>{escape(c['h'])}</b>"))
            hd.addStretch(1)
            if c.get("btn"):
                b = QPushButton(c["btn"]["t"])
                b.setToolTip("협력사 품질을 이 달 기간으로 엶")
                b.clicked.connect(lambda _=False, a=c["btn"]["go"]: self.run(a))
                hd.addWidget(b)
            fv.addLayout(hd)
            cv = Chart(c)
            self.chart_views.append(cv)
            fv.addWidget(cv)
            self.charts.addWidget(fr, n // 2, n % 2)

    # ---- 보고 (PDF) ----
    def week_report(self) -> str:
        """주간 보고 — v6 의 점선 칸 (이번 주 특이사항 · 다음 주 계획) 을 먼저 묻고 PDF 에 넣음 (저장하지 않음, v6 과 같음)."""
        from .ncr_print import save_report
        memo = WEEK_MEMO(self)
        if memo is None:
            return ""
        return save_report(self, lambda: DR.week_report(self.db, memo), self.status_msg.setText)

    def month_report(self) -> str:
        from .ncr_print import save_report
        if not self.rev_flush():            # 쓰던 검토 의견까지 넣어서 — 저장하지 못하면 분명히 알림
            QMessageBox.warning(self, "검토 의견을 저장하지 못했습니다",
                                "쓰던 검토 의견을 저장하지 못했습니다. 월간 보고에는 마지막으로 저장된 내용이 들어갑니다.\n"
                                "쓰던 글은 대시보드에 남아 있고 다음에 다시 저장합니다.")
        return save_report(self, lambda: DR.month_report(self.db, self.m()), self.status_msg.setText)

    # ---- 그리기 ----
    def m(self) -> str:
        return self.month.date().toString("yyyy-MM")

    def refresh(self) -> None:
        db = self.db
        self.sub.setText(f"{db.settings.get('company') or '품질정보시스템'} · {db.today}")
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.groups = D.top(db, self.m(), self.ro)
        self.tiles: list[Tile] = []
        for col, g in enumerate(self.groups):
            fr = QFrame(objectName="panel")
            fv = QVBoxLayout(fr)
            fv.setContentsMargins(10, 8, 10, 8)
            title, note = self._split(g["h"])
            fv.addWidget(QLabel(f"<b>{escape(title)}</b> <span style='color:{T['sub']};font-size:12px'>{escape(note)}</span>"))
            tg = QGridLayout()
            tg.setSpacing(6)
            for n, k in enumerate(g["kpis"]):
                t = Tile(lambda a=k["go"]: self.run(a))
                t.set(k)
                self.tiles.append(t)
                tg.addWidget(t, n // 2, n % 2)
            fv.addLayout(tg)
            if g["btns"]:
                bl = QHBoxLayout()
                for b in g["btns"]:
                    pb = QPushButton(b["t"])
                    pb.clicked.connect(lambda _=False, a=b["go"]: self.run(a))
                    bl.addWidget(pb)
                bl.addStretch(1)
                fv.addLayout(bl)
            fv.addStretch(1)
            self.grid.addWidget(fr, 0, col)
        self._todo()
        if self._rev_timer.isActive():         # 쓰는 중에 다시 그리면 먼저 저장 (칸이 지워지지 않게)
            self.rev_flush()
        self._rev_fill()
        self._charts()

    @staticmethod
    def _split(h: str) -> tuple[str, str]:
        """'이슈 관리 접수 · 분류 · 신속대응' → ('이슈 관리', '접수 · 분류 · 신속대응')."""
        for t in ("이슈 관리", "부적합 관리", "정기검사 관리"):
            if h.startswith(t + " "):
                return t, h[len(t) + 1:]
        p = h.split(" ")
        return " ".join(p[:2]), " ".join(p[2:])           # '2026-12 발생 이번 달' → ('2026-12 발생', '이번 달')

    def _todo(self) -> None:
        td = D.todo(self.db, self.ro)
        self.td = td
        rows = td.shown(self.show_all)
        cnt = td.cnt()
        self.todo_head.setText(f"<b style='font-size:15px'>할 일</b> " + (f"<span style='color:{T['sub']}'>{escape(cnt[0])}</span>" if td.rows else ""))
        self.late_btn.setVisible(bool(td.late_n))
        self.late_btn.setText(f"■ 지연 {td.late_n}")
        hb = [badge(x["t"], x["cls"]) for x in td.head() if not x["t"].startswith("지연 ")]
        if td.rows and len(cnt) > 1:
            hb.append(f"<span style='color:{T['sub']}'>{escape(cnt[1])}</span>")
        elif not td.rows and cnt:
            hb.append(f"<span style='color:{T['sub']}'>{escape(cnt[0])}</span>")
        self.todo_badges.setText(" &nbsp; ".join(hb))
        tg = td.toggle(self.show_all)
        self.toggle.setVisible(bool(tg))
        self.toggle.setText(tg)
        mo = td.more(self.show_all)
        self.more.setText(escape(mo) if not rows else (escape(mo).replace("모두 펼치기", "<a href='all'>모두 펼치기</a>") if mo else ""))
        self.more.setVisible(bool(mo))
        self.table.setVisible(bool(rows))
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        self.rows = rows
        for i, r in enumerate(rows):
            it = QTableWidgetItem()
            it.setData(HTML_ROLE, badge(r.kind["t"], r.kind["cls"]) if r.kind else "")
            if r.kind and r.kind.get("title"):
                it.setToolTip(r.kind["title"])
            self.table.setItem(i, 0, it)
            if r.who:
                lab = QLabel(_link(r.who["t"], 0) if r.who["go"] else f"<b>{escape(r.who['t'])}</b>", textFormat=Qt.RichText)
                lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                lab.setContentsMargins(4, 0, 4, 0)
                lab.linkActivated.connect(lambda _, a=r.who["go"]: self.run(a))
                self.table.setCellWidget(i, 1, lab)
            txt = escape(r.text)
            for n, lk in enumerate(r.links):
                txt = txt.replace(escape(lk["t"]), _link(lk["t"], n), 1)
            tl = QLabel(txt, textFormat=Qt.RichText)
            tl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            tl.setContentsMargins(4, 0, 4, 0)
            tl.setToolTip(r.text)
            tl.linkActivated.connect(lambda h, rr=r: self.run(rr.links[int(h)]["go"]))
            self.table.setCellWidget(i, 2, tl)
            if r.btns:
                bw = QWidget()
                bl = QHBoxLayout(bw)
                bl.setContentsMargins(2, 0, 2, 0)
                for b in r.btns:
                    pb = QPushButton(b["t"])
                    pb.clicked.connect(lambda _=False, a=b["go"]: self.run(a))
                    pb.setEnabled(not self.ro)
                    bl.addWidget(pb)
                self.table.setCellWidget(i, 3, bw)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, min(max(self.table.columnWidth(1), 160), 320))
        self.table.resizeRowsToContents()
        hh = self.table.horizontalHeader().height() + 2
        self.table.setFixedHeight(hh + sum(self.table.rowHeight(i) for i in range(self.table.rowCount())))

    def _toggle(self, on: bool | None = None) -> None:
        self.show_all = (not self.show_all) if on is None or on is False else True
        self._todo()

    # ---- 누르면 하는 일 (v6 onclick) ----
    def _done(self, changed: bool) -> None:
        if changed:
            self.refresh()

    def _not_yet(self, what: str) -> None:
        QMessageBox.information(self, what, f"{what} 화면은 파이썬판에 아직 없습니다 — v6.1 에서 여세요.")

    def run(self, a) -> object:
        """Act (함수 이름, 인자…) 를 이 프로그램의 창 · 화면으로."""
        if not a:
            return None
        fn, args = a[0], list(a[1:])
        db, w, rr, note = self.db, self.writer, self.readonly_reason, self.status_msg.setText
        if fn == "go":
            key = args[0]
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            return self.nav(key, {"ipf": args[1]} if len(args) > 1 else None)
        if fn == "dashGo":
            key, filt = D.dash_go(args[0], self.m())
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            return self.nav(key, filt)
        if fn in ("editDefect", "openLog", "openCost", "editInv", "editIca", "ncrFromDefect") and args and not db.by_id("defects", args[0]):
            return None
        if fn == "editDefect":
            from .defect_form import DefectForm
            dlg = DefectForm(db, w, args[0] if args else None, parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.saved_any or dlg.saved_id is not None)
            return dlg
        if fn == "openLog":
            from .logbook import LogDialog
            dlg = LogDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "openCost":
            from .cost import CostDialog
            dlg = CostDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editInv":
            from .inv import InvDialog
            dlg = InvDialog(db, w, args[0], stage=args[2] if len(args) > 2 else "", parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editIca":
            from .ica import IcaDialog
            while True:                   # 재대책 뒤에는 v6 처럼 창을 다시 엶
                dlg = IcaDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
                ok = dlg.exec()
                self._done(bool(ok))
                if not (ok and dlg.reopen):
                    return dlg
        if fn == "ncrFromDefect":
            from .ncr_form import issue_from_defect
            dlg = issue_from_defect(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editNcr":
            from .ncr_form import open_ncr_window
            if not db.by_id("ncrs", args[0]):
                return None
            mode = args[2] if len(args) > 2 and args[2] else None        # v6 editNcr(id, preset, mode) — 'issue' (발행 · 통보) · 'verify' (검증)
            dlg = open_ncr_window(self, db, w, args[0], mode=mode, notify=note, readonly_reason=rr)
            self._done(dlg.changed)
            return dlg
        if fn in ("ncrQuickNotify", "ncrNudge", "ncrQuickReply"):
            from .ncr_actions import Actions
            ac = Actions(self, db, w, note, self.refresh, open_form=lambda nid, mode: self.run(("editNcr", nid, None, mode)))
            return {"ncrQuickNotify": ac.notify_done, "ncrNudge": ac.nudge, "ncrQuickReply": ac.reply}[fn](args[0])
        if fn == "ppmScarIssue":
            from ...domain.ppm import ppm_scar_preset
            from .ncr_form import NcrDialog
            p = ppm_scar_preset(db, args[0])
            if not p:
                return None
            dlg = NcrDialog(db, w, None, parent=self, notify=note, readonly_reason=rr, preset=p)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "issOpen":
            from .issue_form import open_issue
            dlg = open_issue(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editIssue":
            from .issue_form import IssueFormDialog, open_issue
            dlg = IssueFormDialog(db, w, None, parent=self, notify=note)
            dlg.exec()
            if dlg.saved_id:
                self.refresh()
                if dlg.open_after:
                    open_issue(self, db, w, dlg.saved_id, notify=note, readonly_reason=rr)
                    self.refresh()
            return dlg
        if fn == "qqOpen":
            from .qrqc_form import open_qrqc
            dlg = open_qrqc(self, db, w, args[0], notify=note, readonly_reason=rr, crit=args[1] if len(args) > 1 else "")
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editQrqc":
            from .qrqc_form import QrqcFormDialog, open_qrqc
            dlg = QrqcFormDialog(db, w, None, parent=self, notify=note)
            dlg.exec()
            self._done(dlg.saved_any)
            if dlg.saved_id:
                open_qrqc(self, db, w, dlg.saved_id, notify=note, readonly_reason=rr)
                self.refresh()
            return dlg
        if fn == "openCase":
            kind, rid = args
            if kind == "ncr":
                return self.run(("editNcr", rid))
            if kind == "defect":
                return self.run(("openLog", rid))
            return self._not_yet("RCA" if kind == "rca" else "정기검사")
        if fn in ("czOpenCase", "czFromDefect"):
            return self._not_yet("RCA")
        if fn in ("inspHistory", "editInsp", "inspModelCycles"):
            return self._not_yet("정기검사")
        return None
