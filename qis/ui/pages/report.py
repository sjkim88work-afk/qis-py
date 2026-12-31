"""보고서 — 월간 특이사항 · 검토 의견을 쓰고 주간 · 월간 보고를 PDF 로 저장 (v6.1 대시보드의 검토 카드 · 보고 단추를 옮김).

글 · 숫자는 qis/domain/dash_report.py 가 만든다 (v6.1 과 같은 결과 — tests/test_dashrep_golden.py).
"""
from __future__ import annotations

from PySide6.QtCore import QDate, QTime, QTimer
from PySide6.QtWidgets import (QCompleter, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)
from shiboken6 import isValid

from ...i18n import tr
from ...domain import Db
from ...domain import dash_report as DR
from ..fit import fit_dialog
from ..flow import FlowRow
from ..month import MonthEdit
from .. import waiting
from ..widgets import add_title, grow_text, page, NoteLabel

REV_PH_ISSUES = ("예) 대성정밀 브라켓 치수불량 124개 — 금형 마모, 10/25 수정 완료 예정\n"
                 "‘자동 요약 초안’을 누르면 데이터 기반 요약이 들어갑니다.")
REV_PH_OPINION = "예) 반복 불량 협력사 3사 11월 공정 감사 실시, 회신 지연 NCR 독촉 공문 발송"
T_SENDING = "서버에 저장하는 중…"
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
        self.memo = grow_text(QPlainTextEdit(), 90)          # 글에 맞춰 자람
        v.addWidget(self.memo)
        v.addWidget(QLabel("다음 주 계획"))
        self.plan = grow_text(QPlainTextEdit(), 90)
        v.addWidget(self.plan)
        bb = QDialogButtonBox()
        bb.addButton("PDF 로 저장", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        fit_dialog(self, 560, 420, "week_memo")


def _week_memo(parent) -> dict | None:
    d = WeekMemo(parent)
    if not d.exec():
        return None
    return {"memo": d.memo.toPlainText(), "plan": d.plan.toPlainText()}


REV_ASK = _rev_ask              # 시험에서 바꿔 끼움
WEEK_MEMO = _week_memo


class ReportPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self._rev_pending: dict = {}                  # {달: {issues · opinion · author: 쓰던 글}} — 저장 전 · 거부된 글
        self._rev_ids: dict[str, str] = {}            # {달: 새 기록의 id} — 저장되지 못한 뒤 다시 저장할 때 같은 id 로
        self._rev_shown = ""
        self._rev_timer = QTimer(self, singleShot=True, interval=REV_SAVE_MS)
        self._rev_timer.timeout.connect(self._rev_auto)
        self._rev_sent: tuple | None = None           # (달, 글, waiting.Sending) — 뒤에서 저장하는 중 (서버 방식)
        self._rev_round: list[str] = []               # 이어서 보낼 달
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        sc.setWidget(w)
        outer.addWidget(sc)
        top = FlowRow()
        add_title(top, "보고서")
        top.addWidget(QLabel("<b>기준월</b>"))
        self.month = MonthEdit(db.today)
        self.month.picked.connect(self._month_changed)
        top.addWidget(self.month)
        self.month_btn = QPushButton("월간 보고 PDF", objectName="primary")
        self.month_btn.setToolTip("기준월의 월간 품질 현황 보고 — PDF 로 저장")
        self.month_btn.clicked.connect(self.month_report)
        top.addWidget(self.month_btn)
        self.week_btn = QPushButton("주간 보고 (최근 7일)")
        self.week_btn.setToolTip("오늘까지 최근 7일 — 신규 불량 · NCR · RCA · 지연 · 다음 주 기한. PDF 로 저장")
        self.week_btn.clicked.connect(self.week_report)
        top.addWidget(self.week_btn)
        top.addStretch(1)
        self.status_msg = NoteLabel(spacer=True)
        top.addWidget(self.status_msg, 1)
        v.addLayout(top)
        v.addWidget(self._review_box())
        v.addStretch(1)
        self.refresh()

    def _review_box(self) -> QFrame:
        """월간 특이사항 · 검토 의견 (v6 reviewCard). 입력하면 0.5초 뒤 저장, 월간 보고 첫 장에 들어감."""
        fr = QFrame(objectName="panel")
        fv = QVBoxLayout(fr)
        fv.setContentsMargins(12, 8, 12, 8)
        hd = QHBoxLayout()
        self.rev_title = QLabel()
        self.rev_title.setStyleSheet("font-weight:600;font-size:15px")
        hd.addWidget(self.rev_title)
        self.rev_saved = QLabel(objectName="muted")
        hd.addWidget(self.rev_saved)
        hd.addWidget(QLabel("— 월간 보고 첫 장에 들어감", objectName="muted"))
        hd.addStretch(1)
        self.rev_sum_btn = QPushButton("자동 요약 초안")
        self.rev_sum_btn.clicked.connect(self.fill_summary)
        hd.addWidget(self.rev_sum_btn)
        fv.addLayout(hd)
        g = QGridLayout()
        g.addWidget(QLabel("특이사항 (이번 달 주요 이슈·현황)"), 0, 0)
        g.addWidget(QLabel("검토 의견 · 향후 조치 계획"), 0, 1)
        self.rev_issues = QPlainTextEdit(placeholderText=REV_PH_ISSUES)
        self.rev_opinion = QPlainTextEdit(placeholderText=REV_PH_OPINION)
        for col, (e, k) in enumerate(((self.rev_issues, "issues"), (self.rev_opinion, "opinion"))):
            grow_text(e, 170, 480)          # 글에 맞춰 자람 (전에는 170 고정 — 긴 의견은 칸 안에서만 보였음)
            e.textChanged.connect(lambda e=e, k=k: self._rev_input(k, e.toPlainText()))
            g.addWidget(e, 1, col)
        fv.addLayout(g)
        al = QHBoxLayout()
        al.addWidget(QLabel("작성자"))
        self.rev_author = QLineEdit()
        self.rev_author.setFixedWidth(140)
        self.rev_author.setCompleter(QCompleter([str(x) for x in (self.db.settings.get("owners") or []) if x], self.rev_author))
        self.rev_author.textEdited.connect(lambda t: self._rev_input("author", t))
        al.addWidget(self.rev_author)
        al.addWidget(QLabel("여기 쓴 내용이 월간 보고 첫 장(1. 특이사항 및 검토 의견)에 그대로 들어갑니다. 월을 바꾸면 그 달의 기록이 따로 보관됩니다.",
                            objectName="muted", wordWrap=True), 1)
        fv.addLayout(al)
        return fr

    def _rev_fill(self) -> None:
        """기준월의 검토 기록을 칸에. 그 달에 저장하지 못한 글이 남아 있으면 그 글을 보임 (다시 그려도 쓰던 글이 지워지지 않게)."""
        m = self.m()
        self._rev_shown = m
        r = DR.get_review(self.db, m)
        pend = self._rev_pending.get(m, {})
        sent = self._rev_sent[1] if self._rev_sent and self._rev_sent[0] == m else {}      # 보내는 중인 글도 화면의 글
        self.rev_title.setText(f"월간 특이사항 · 검토 의견 ({m})")
        self.rev_saved.setText(T_SENDING if sent else DR.review_saved_text(r) if not pend else "저장하지 못한 글입니다 — 필요하면 복사해 두세요" if self.ro else
                               "저장하지 못한 글이 있습니다 — 다시 저장합니다")
        pend = {**sent, **pend}
        for e, k in ((self.rev_issues, "issues"), (self.rev_opinion, "opinion")):
            e.blockSignals(True)
            e.setPlainText(pend[k] if k in pend else str((r or {}).get(k) or ""))
            e.blockSignals(False)
            e.setReadOnly(self.ro)
        self.rev_author.setText(pend["author"] if "author" in pend else DR.review_author(self.db, r))
        self.rev_author.setReadOnly(self.ro)
        self.rev_sum_btn.setEnabled(not self.ro)

    def _rev_input(self, k: str, v: str) -> None:
        if self.ro:
            return
        self._rev_pending.setdefault(self._rev_shown, {})[k] = v       # 달마다 따로 (보이는 달의 글)
        self._rev_timer.start()

    def rev_unsaved(self) -> bool:
        """저장하지 못한 (또는 아직 저장 전인) 검토 의견이 있는지."""
        return self._rev_sent is not None or any(self._rev_pending.values())

    def rev_merge(self) -> None:
        """함께 쓰기: 다른 사람이 먼저 쓴 달이라 저장하지 못한 글 — 새로 읽은 글 아래에 붙여 둘 다 남김."""
        for m, vals in self._rev_pending.items():
            r = DR.get_review(self.db, m) or {}
            for k in ("issues", "opinion"):
                theirs = r.get(k) or ""
                if k in vals and theirs.strip() and theirs.strip() not in vals[k]:
                    vals[k] = DR.summary_append(theirs, vals[k])

    def rev_flush(self) -> bool:
        """쓰던 검토 내용을 저장 (v6 onReview 의 0.5초 뒤 save). 달마다 따로 저장. 돌려줌: 모두 저장했는지 (쓸 것이 없으면 True).
        거부되면 그 달의 글은 남겨 두고 (칸에도 그대로) 다음 입력 · 저장 때 다시 보낸다."""
        self._rev_timer.stop()
        if not self.rev_unsaved() or self.ro:
            return True
        if waiting.busy():                     # 서버의 답을 기다리는 중 — 끝난 뒤에 저장
            self._rev_timer.start()
            return False
        if self._rev_sent is not None:         # 뒤에서 하던 저장부터 끝냄 — 나머지는 아래에서
            self._rev_round = []
            self._rev_sent[2].wait()
            self._rev_timer.stop()
        from .defect_form import save_changes
        ok_all = True
        for m in list(self._rev_pending):
            change, vals = self._rev_take(m)
            if change is None:
                continue
            ok_all = self._rev_after(m, vals, *save_changes(self.db, self.writer, [change], main=change[:2])) and ok_all
        return ok_all

    def _rev_take(self, m: str) -> tuple:
        """그 달의 쓰던 글을 저장할 것으로 꺼냄 → ((종류, id, 내용), 글). 쓴 것이 없으면 (None, {})."""
        from ...domain.defect_form import now_iso, uid
        vals = self._rev_pending.get(m)
        change = ("reviews", *DR.review_change(self.db, m, vals, self._rev_ids.setdefault(m, uid()), now_iso())) if vals else None
        self._rev_pending.pop(m, None)
        return change, vals or {}

    def _rev_after(self, m: str, vals: dict, ok: bool, err: str, warns: list) -> bool:
        """저장의 결과. 거부되면 그 글을 다시 남김 (그사이 더 쓴 것이 있으면 그것이 나중 글)."""
        if not ok:
            self._rev_pending[m] = {**vals, **self._rev_pending.get(m, {})}
            self.status_msg.setText(f"검토 의견 ({m}) 을 저장하지 못했습니다: " + err)
            if m == self._rev_shown:
                self.rev_saved.setText("저장하지 못한 글이 있습니다 — 다시 저장합니다")
            return False
        if m == self._rev_shown:
            t = QTime.currentTime()
            self.rev_saved.setText(f"저장됨 {t.hour():02d}:{t.minute():02d}")
        if warns:
            self.status_msg.setText(" / ".join(warns))
        return True

    def _rev_auto(self) -> None:
        """마지막 입력 0.5초 뒤. 서버에 저장할 때는 뒤에서 — 답이 늦어도 이어서 쓸 수 있게."""
        if getattr(self.writer, "client", None) is None:
            self.rev_flush()
        elif self._rev_sent is not None or waiting.busy():
            self._rev_timer.start()            # 앞의 저장이 끝난 뒤 그사이 쓴 글을
        else:
            self.rev_send()

    def rev_send(self, person: bool = True, then=None) -> None:
        """쓰던 글을 뒤에서 저장 — 한 달씩, 한 번에 하나. 로그인을 묻지 않음. 다 되면 (거부된 것이 있어도) then().
        person: 방금 쓴 글 (저절로 다시 보내는 것은 False — 로그인을 늘리지 않음)."""
        self._rev_timer.stop()
        self._rev_round = [] if self.ro else [m for m, vals in self._rev_pending.items() if vals]
        self._rev_next(person, then)

    def _rev_next(self, person: bool, then) -> None:
        from .defect_form import send_changes
        change = None
        while change is None and self._rev_round:
            m = self._rev_round.pop(0)
            change, vals = self._rev_take(m)
        if change is None:
            if then is not None:
                then()
            return

        def done(*out):
            if not isValid(self):
                return
            self._rev_sent = None
            self._rev_after(m, vals, *out)
            try:
                self._rev_next(person, then)
            except Exception as e:  # noqa: BLE001 — 기다리는 쪽 (주 창의 확인) 이 끝없이 기다리지 않게. 글은 남아 있음
                waiting.log.error("검토 의견을 보내지 못함: %s", waiting.place(e))
                self._rev_round = []
                if then is not None:
                    then()
        if m == self._rev_shown:
            self.rev_saved.setText(T_SENDING)
        self._rev_sent = m, vals, send_changes(self.db, self.writer, change, done, person)

    def _month_changed(self) -> None:
        """기준월을 바꿈 — 쓰던 검토 의견을 먼저 저장. 저장하지 못하면 물음: 계속 고치기 (달을 되돌림) · 버리기.
        보이는 달 그대로면 (칸을 눌렀다 떠나기만 함 · 친 뒤 같은 달) 아무것도 하지 않음."""
        if self.m() == self._rev_shown:
            return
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

    def lock_writing(self, why: str) -> None:
        """쓰는 사이 조회 권한으로 바뀜 — 저장하지 못한 글은 복사할 수 있게 그대로 둠."""
        self._rev_timer.stop()
        self.writer, self.ro, self.readonly_reason = None, True, why
        self._rev_fill()

    def fill_summary(self) -> None:
        """자동 요약 초안 (v6 fillSummary) — 쓴 특이사항이 있으면 물은 뒤 그 아래에 붙임."""
        cur = self.rev_issues.toPlainText()
        if cur.strip() and QMessageBox.question(
                self, "자동 요약을 넣을까요?", "이미 작성한 특이사항이 있습니다. 자동 요약은 기존 내용 아래에 추가됩니다.",
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.rev_issues.setPlainText(DR.summary_append(cur, tr(DR.auto_summary(self.db, self.m()))))
        self.rev_issues.setFocus()
        self.status_msg.setText("자동 요약 초안을 넣었습니다. 필요한 부분을 고쳐 쓰세요.")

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
                                "쓰던 글은 이 화면에 남아 있고 다음에 다시 저장합니다.")
        return save_report(self, lambda: DR.month_report(self.db, self.m()), self.status_msg.setText)

    # ---- 그리기 ----
    def m(self) -> str:
        return self.month.m()

    def refresh(self) -> None:
        if self._rev_timer.isActive():         # 쓰는 중에 다시 그리면 먼저 저장 (칸이 지워지지 않게)
            self.rev_flush()
        self._rev_fill()
