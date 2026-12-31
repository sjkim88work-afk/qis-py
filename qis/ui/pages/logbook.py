"""진행 기록 창 — 불량(v6.1 openLog) · NCR(v6.1 NCR 창 안의 '조사 · 진행 기록').
실행 기록: 추가 · 수정(이력) · 취소 처리 · 삭제 · 같은 날 순서 바꿈, 자동 기록 · NCR · 이슈 기록 함께 보기.

기록은 v6 처럼 할 때마다 바로 저장한다. 순서 · 저장할 기록은 qis/domain/logs.py (v6.1 과 같음 — tests/test_costlog_golden.py).
증빙 첨부 (사진 · 문서 — 파일 선택 · 끌어다 놓기 · 쓰는 칸에서 Ctrl+V): 기록을 저장할 때 함께 저장 (qis/ui/attach_box.py).
고른 기록의 증빙은 표 아래에 (누르면 크게 보기 · 열기). 기록에서 빼도 파일은 지우지 않음 (v6 과 같음).
쓰는 칸은 팝업으로 띄움 (_FormPopup — 네 창 모두 같음).
아직 없는 것: 기록 출력.
"""
from __future__ import annotations

import copy
import re
from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ...domain import Db, again, rules as R
from ...domain import contain as K
from ...domain import defect_list as L
from ...domain import logs as G
from ...domain import settings as ST
from ...domain.js import locale_num, num
from ...domain.progress import def_label, sup_name
from ... import attach as A
from ...write.attach import FileOps
from ..attach_box import AttachBox
from ..rowfit import fit_rows
from ..rich import badge
from .defect_form import DateField, save_changes
from ..fit import fit_dialog
from ..flow import FlowRow
from ..grid import AutoGrid
from ..widgets import Combo, grow_text
from ..theme import T
from ..gone import gone

BANDS = [("", "시각 입력"), ("오전", "오전"), ("오후", "오후"), ("야간", "야간"), ("?", "시간 모름")]
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class _FormPopup(QDialog):
    """쓰는 칸을 담는 팝업 (2026-12-29 ~ 31 사용자 — 이슈 · 신속대응에 이어 불량 · NCR 도). Esc · ✕ 도 '취소' 와 같은 길로 닫음 (쓰던 것이 있으면 물음).
    한 줄 칸의 Enter 로 저장 · 닫기 단추가 눌리지 않음."""

    def __init__(self, parent: QWidget, on_cancel: Callable[[], None]):
        super().__init__(parent)
        self.on_cancel = on_cancel
        self.setModal(True)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            e.accept()
            return
        super().keyPressEvent(e)

    def reject(self) -> None:
        self.on_cancel()


def _beside(cb: QWidget, b: QPushButton) -> QWidget:
    """고르기 상자 + 옆의 작은 단추."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    h.addWidget(cb, 1)
    h.addWidget(b)
    return w


class ListDialog(QDialog):
    """기록의 구분 · 방법 목록에 항목 더하기 · 지우기 (2026-12-31 사용자, v6.1 에 없음). 할 때마다 바로 저장.
    처음부터 있는 항목은 지울 수 없음. 지워도 이미 쓴 기록의 값은 그대로. last = 마지막에 더한 (지우지 않은) 항목."""

    def __init__(self, parent: QWidget, db: Db, writer, which: str, kind: str):
        super().__init__(parent)
        self.db, self.writer, self.which, self.kind = db, writer, which, kind
        self.last = ""
        self.setWindowTitle("구분 목록" if which == "kind" else "방법 목록")
        v = QVBoxLayout(self)
        note = QLabel("처음부터 있는 항목: " + ", ".join(G.base_list(which, kind)), objectName="muted", wordWrap=True)
        v.addWidget(note)
        top = QHBoxLayout()
        self.e_new = QLineEdit(placeholderText="새 항목 이름")
        self.b_add = QPushButton("추가")
        self.b_add.clicked.connect(self.add)
        top.addWidget(self.e_new, 1)
        top.addWidget(self.b_add)
        v.addLayout(top)
        self.msg = QLabel(objectName="muted", wordWrap=True)
        v.addWidget(self.msg)
        v.addWidget(QLabel("추가한 항목"))
        self.lst = QListWidget()
        self.lst.itemSelectionChanged.connect(lambda: self.b_del.setEnabled(bool(self.lst.selectedItems())))
        v.addWidget(self.lst, 1)
        v.addWidget(QLabel("항목을 삭제해도 이미 남긴 기록은 바뀌지 않습니다.", objectName="muted", wordWrap=True))
        foot = QHBoxLayout()
        self.b_del = QPushButton("삭제")
        self.b_del.clicked.connect(self.remove)
        b = QPushButton("닫기")
        b.clicked.connect(self.accept)
        for x in (self.b_add, self.b_del, b):
            x.setAutoDefault(False)
        foot.addWidget(self.b_del)
        foot.addStretch(1)
        foot.addWidget(b)
        v.addLayout(foot)
        self.resize(380, 380)
        self._show()
        self.e_new.setFocus()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):       # 이름 칸의 Enter = 추가 (한글 조합이 끝난 뒤에만 옴)
            if self.e_new.hasFocus():
                self.add()
            e.accept()
            return
        super().keyPressEvent(e)

    def _show(self) -> None:
        self.lst.clear()
        self.lst.addItems(G.added(self.db, self.which, self.kind))
        self.b_del.setEnabled(False)

    def _save(self, r) -> bool:
        ok, warns = True, []
        if r.changes:
            ok, err, warns = save_changes(self.db, self.writer, r.changes, main=("doc", "settings"))
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err)
        self.msg.setText(" · ".join([*r.toasts, *warns]))
        self._show()
        return ok and r.settings is not None

    def add(self) -> bool:
        name = " ".join(self.e_new.text().split())
        if not self._save(again.build(self.db, self, ("add", self.which, self.kind, name), lambda: ST.add_log_item(self.db, self.which, self.kind, name))):
            return False
        self.last = name
        self.e_new.clear()
        return True

    def remove(self) -> bool:
        it = self.lst.selectedItems()
        if not it:
            return False
        name = it[0].text()
        if not self._save(again.build(self.db, self, ("del", self.which, self.kind, name), lambda: ST.del_log_item(self.db, self.which, self.kind, name))):
            return False
        if self.last == name:
            self.last = ""
        return True


class LogDialog(QDialog):
    def __init__(self, db: Db, writer, did: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = "",
                 kind: str = "defect", book: G.LogBook | None = None, on_deferred: Callable[[], None] | None = None, ro: bool = False,
                 scroll: bool = True, far: bool = False):
        """kind: 'defect'(불량) · 'ncr'(NCR) · 'issue'(이슈) · 'qrqc'(신속대응) — 둘은 상세 창 안에 넣어 씀. did = 그 기록의 번호(id).
        ro: 보기만 (종결한 이슈 — v6 tlInit opt.ro: 쓰는 칸 · 수정 단추를 내지 않음).
        book: 아직 저장하지 않은 새 건의 기록 (G.new_book) — 이때는 바로 저장하지 않고 창(새 NCR)을 저장할 때 함께 저장한다.
        on_deferred: 그런 기록을 바꿨을 때 부를 함수 (창에 '저장하지 않은 값' 표시).
        scroll: 내용을 굴림 영역에 넣음 — 긴 글로 쓰는 칸이 커져서 창보다 길어지면 칸이 잘리지 않고 굴려 봄.
          이미 굴림 영역 안에 넣는 곳 (NCR 창 · 신속대응 창) 은 False.
        far: FAR 창 안의 '메일 · 연락 기록' — 불량의 진행 기록 중 FAR 로 남긴 것만 보이고, 새 기록은 메일 · 협력사 연락이 처음 값."""
        super().__init__(parent)
        self.db, self.writer, self.notify, self.did, self.kind = db, writer, notify or (lambda m: None), did, kind
        self.coll = G.COLL[kind]
        self.far = far
        self.book = book if book is not None else G.open_book(db, kind, did, far=far)
        self.deferred = book is not None and book.obj is not None
        self.on_deferred = on_deferred or (lambda: None)
        self.ro = (writer is None and not self.deferred) or self.book is None or ro
        self.changed = False              # 하나라도 저장했는지 (닫을 때 목록을 다시 그리려고)
        self.mode: tuple | None = None    # ("add",) · ("edit", i) · ("void", i)
        d = (self.book.obj if self.deferred else db.by_id(self.coll, did)) or {}
        who = sup_name(db, d.get('supplierId')) or '-'
        self.setWindowTitle(f"불량 진행 — {def_label(d)} ({who})" if kind == "defect" else f"이슈 기록 — {d.get('no') or ''}" if kind == "issue"
                            else f"신속대응 기록 — {d.get('no') or ''}" if kind == "qrqc" else f"NCR 진행 기록 — {d.get('no') or ''} ({who})")
        fit_dialog(self, 980, 800, "logbook")
        outer = QVBoxLayout(self)
        if scroll:
            sc = self._sc = QScrollArea(widgetResizable=True)
            sc.setFrameShape(QFrame.NoFrame)
            body = QWidget()
            sc.setWidget(body)
            outer.addWidget(sc)
            outer.setContentsMargins(0, 0, 0, 0)
            v = QVBoxLayout(body)
        else:
            v, self._sc = outer, None
        if writer is None:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        self.head = QLabel()
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        bar = FlowRow()                                     # 좁은 창에서는 줄바꿈 (마감 2)
        self.count = QLabel()
        bar.addWidget(self.count)
        bar.addStretch(1)
        self.hide_auto = QCheckBox("자동 기록 숨기기")
        self.hide_auto.toggled.connect(self._hide)
        bar.addWidget(self.hide_auto)
        self.btn = {}
        for key, lab in (("add", "+ 메일 · 연락 기록 남기기" if far else G.cfg(kind)["add"]), ("edit", "수정"), ("void", "취소 처리"), ("del", "삭제"), ("up", "▲"), ("down", "▼")):
            b = QPushButton(lab)
            b.clicked.connect(lambda _=False, k=key: self._act(k))
            b.setVisible(not self.ro and not (far and key in ("up", "down")))      # 숨은 기록과 섞여 있어 순서는 불량 창에서
            self.btn[key] = b
            bar.addWidget(b)
        v.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["일시", "구분", "출처 · 상대방", "실행 내용 · 결과", "표시"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setWordWrap(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._sel)
        v.addWidget(self.table, 1)
        self.sel_ev = QVBoxLayout()           # 고른 기록의 증빙 (v6 lgThumbs — 누르면 크게 보기 · 열기)
        self.sel_ev.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.sel_ev)
        self._sel_box: AttachBox | None = None
        self.pending: dict[str, dict] = {}    # 붙였지만 아직 저장하지 않은 증빙 (새 건 — 창을 저장할 때 함께)
        # 쓰는 칸 (새 기록 · 수정 · 취소 사유) — 팝업으로 띄움 (보기 전용이면 없음)
        self.pop = _FormPopup(self, self._cancel) if not self.ro else None
        self._snap: tuple | None = None       # 팝업을 열 때의 값 (닫을 때 쓰던 것이 있는지)
        self._fsc = self._sc                  # 쓰는 칸을 품은 굴림 영역 (커서 따라가기)
        self.form = QGroupBox() if self.pop is None else QWidget()      # 팝업은 제목 줄이 있어 묶음 상자가 필요 없음
        g = QGridLayout(self.form)
        self.e_date = DateField("")
        self.e_band = Combo()
        for val, lab in BANDS:
            self.e_band.addItem(lab, val)
        self.e_band.activated.connect(lambda _: self.e_time.setVisible(self.e_band.currentData() == ""))
        self.e_time = QLineEdit(placeholderText="HH:MM")
        self.e_time.setFixedWidth(70)
        self.e_kind = Combo()
        self.e_party = QLineEdit(placeholderText="예: 대성정밀 박OO 과장 / 생산팀 · 생산기술팀")
        self.e_method = Combo()
        self.b_kind, self.b_method = QPushButton("추가"), QPushButton("추가")
        for b, which, tip in ((self.b_kind, "kind", "구분 목록에 추가 · 삭제"), (self.b_method, "method", "방법 목록에 추가 · 삭제")):
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setProperty("small", True)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, w=which: self.edit_list(w))
        self.e_text = QPlainTextEdit()
        self.e_text.setPlaceholderText("주고받은 메일이나 통화 내용 — 예: 경도 성적서 원본을 요청함 / 협력사가 분석 일정 지연을 알려 옴" if far else G.cfg(kind)["ph"])
        self.e_result = QPlainTextEdit()
        self.e_result.setPlaceholderText("예: 불량 4개 추가 검출 / 협력사 귀책 인정, 선별비 부담 합의")
        for e in (self.e_text, self.e_result):
            grow_text(e, 70, 600)          # 글에 맞춰 자람 (마감 2) — 창보다 길면 창 안 굴림으로 봄
            if scroll or self.pop is not None:       # 쓰는 줄이 창 밖으로 나가면 굴림을 따라 내림
                e.cursorPositionChanged.connect(lambda e=e: self._follow_later(e))
        self.e_reason = QLineEdit()
        self.l_reason = QLabel()
        self.fields = QWidget()
        fv = QVBoxLayout(self.fields)
        fv.setContentsMargins(0, 0, 0, 0)
        top = AutoGrid(min_w=190, hgap=8, vgap=6)          # 구분 · 방법은 옆에 '추가' 단추가 있어 넉넉히. 좁은 창에서는 다음 줄로 (마감 2 — 예전 5열 고정이 이슈 창 최소 너비를 키움)
        fv.addLayout(top)
        for lab, wdg in [("일시 (시간은 선택)", self.e_date), ("", self.e_band), ("", self.e_time), ("구분", _beside(self.e_kind, self.b_kind)),
                         ("방법", _beside(self.e_method, self.b_method))]:
            top.add(QLabel(lab) if lab else None, wdg)
        fg = QGridLayout()
        fg.setContentsMargins(0, 0, 0, 0)
        fg.setColumnStretch(1, 1)
        fv.addLayout(fg)
        fg.addWidget(QLabel("상대방 · 참석"), 0, 0)
        fg.addWidget(self.e_party, 0, 1, 1, 4)
        # 실행 내용 아래에 결과 (2026-12-31 사용자 — v6.1 은 나란히). 두 칸 모두 창 너비만큼
        for r, (lab, e) in enumerate(((G.text_label(kind) + " *", self.e_text), ("결과 · 합의 사항", self.e_result))):
            fg.addWidget(QLabel(lab), 1 + 2 * r, 0, 1, 5)
            fg.addWidget(e, 2 + 2 * r, 0, 1, 5)
        self.form_note = QLabel(objectName="muted", wordWrap=True)   # 묶음 제목 옆 설명 — 줄바꿈되게 제목과 따로 (마감 2)
        g.addWidget(self.form_note, 0, 0, 1, 4)
        g.addWidget(self.fields, 1, 0, 1, 4)
        g.addWidget(self.l_reason, 2, 0)
        g.addWidget(self.e_reason, 2, 1, 1, 3)
        self.ev_host = QVBoxLayout()           # 증빙 첨부 (v6 lgAddFiles — 메일 · 성적서 · 현장 사진, 캡처 후 Ctrl+V)
        self.ev_host.setContentsMargins(0, 0, 0, 0)
        g.addLayout(self.ev_host, 3, 0, 1, 4)
        self.ev: AttachBox | None = None
        self.b_cancel = QPushButton("취소")
        self.b_cancel.clicked.connect(self._cancel)
        self.b_save = QPushButton("저장", objectName="primary" if self.pop is not None else "")
        self.b_save.clicked.connect(self.commit)
        self.to_ncr = QCheckBox()               # 연결된 NCR 에 남기기 (불량 창 · 새 기록) — 두 창에 모두 보임
        self.to_ncr.setVisible(False)
        g.addWidget(self.to_ncr, 4, 0, 1, 2)
        if self.pop is None:
            g.addWidget(self.b_cancel, 4, 2)
            g.addWidget(self.b_save, 4, 3)
            v.addWidget(self.form)
        else:
            self._build_pop()
        close = QHBoxLayout()
        from .. import nav
        self.b_hist = QPushButton(nav.LABEL, toolTip=nav.TIP)      # v6 불량 진행 창: 진행 현황의 전체 이력 (A3 는 거기서)
        self.b_hist.clicked.connect(self.open_hist)
        self.b_hist.setVisible(kind == "defect" and not far and not self.deferred and nav.available())
        close.addWidget(self.b_hist)
        close.addStretch(1)
        cb = self.b_close = QPushButton("닫기")
        cb.clicked.connect(self.accept if not self.ro else self.reject)
        close.addWidget(cb)
        v.addLayout(close)
        self.rows: list[dict] = []
        self.refresh()
        self._mode(None)

    def _build_pop(self) -> None:
        """팝업: 쓰는 칸 (길어지면 굴림) + 늘 보이는 취소 · 저장."""
        fit_dialog(self.pop, 760, 540, "log_popup")
        pv = QVBoxLayout(self.pop)
        self._fsc = QScrollArea(widgetResizable=True)
        self._fsc.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        hv = QVBoxLayout(host)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.addWidget(self.form)
        hv.addStretch(1)
        self._fsc.setWidget(host)
        pv.addWidget(self._fsc, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        for b in (self.b_cancel, self.b_save):
            foot.addWidget(b)
        pv.addLayout(foot)

    def _at(self) -> QWidget:
        """알림 창을 띄울 곳 — 팝업이 떠 있으면 그 위에 (뒤에 가려지지 않게)."""
        return self.pop if self.pop is not None and self.pop.isVisible() else self

    def _cancel(self) -> None:
        """쓰는 칸 닫기. 팝업은 ✕ · Esc 로도 닫히므로 쓰던 것이 있으면 먼저 물음."""
        if self.pop is not None and self.mode is not None and self._now() != self._snap and QMessageBox.question(
                self._at(), "닫기", "쓰던 내용이 있습니다 — 닫을까요?\n\n닫으면 쓰던 내용은 사라집니다.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self._mode(None)

    def _now(self) -> tuple:
        return self._values(), self.e_time.text(), self.e_reason.text()

    def _follow_later(self, e) -> None:
        """칸 높이를 다시 잰 다음 차례에 따라감 (grow_text 도 다음 차례에 잼)."""
        if self._fsc is None:
            return
        t = getattr(self, "_follow_t", None)
        if t is None:
            t = self._follow_t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(0)
            t.timeout.connect(lambda: self._follow(self._follow_e))
        self._follow_e = e
        t.start()

    def _follow(self, e) -> None:
        """글 칸의 커서가 보이게 굴림 영역을 옮김 (칸이 자라서 창보다 길어졌을 때)."""
        if self._fsc is None or not e.hasFocus():
            return
        r = e.cursorRect()
        p = e.viewport().mapTo(self._fsc.widget(), r.center())
        self._fsc.ensureVisible(p.x(), p.y(), 20, r.height() + 12)

    def open_hist(self) -> bool:
        """'전체 이력 · A3 보고서' (v6 progOpen('defect', id)) — 창을 닫고 진행 현황에서 이 불량을 엶. 쓰던 기록이 있으면 먼저 물음."""
        from .. import nav
        return nav.leave_and_open(self, "defect", self.did, self.draft() is not None or self.editing(), self.accept if not self.ro else self.reject)

    # ---- 보이기 ----
    def _head_ncr(self) -> str:
        from ...domain import ncr_list as NL
        db, n = self.db, (self.book.obj if self.deferred else self.db.by_id("ncrs", self.did)) or {}
        st = R.ncr_label(n)
        bits = [badge(st, NL.ST_CLS.get(st, "mut")), badge(str(n.get("reqType") or "8D 보고서"), "mut"),
                badge(f"연결 불량 {len(n.get('defectIds') or [])}건", "mut")]
        fs = R.far_state(db, n)
        if fs:
            bits.append(badge(f"FAR {fs}", NL.FAR_CLS[fs]))
        for lab, key in (("회신 기한", "dueDate"), ("회신일", "replyDate"), ("유효성 기한", "verifyDue")):
            if n.get(key):
                bits.append(badge(f"{lab} {n[key]}", "mut"))
        return (f"<b>{escape(str(n.get('no') or ''))}</b> {escape(str(n.get('title') or ''))}<br><span style='color:{T['sub']}'>부품</span> "
                f"{escape(str(n.get('partNo') or '-'))} {escape(str(n.get('partName') or ''))}<br>" + " &nbsp;".join(bits))

    def _head(self) -> str:
        if self.kind in ("issue", "qrqc") or self.far:        # 이슈 · 신속대응 상세 창이 위에 내용을 보임
            return ""
        if self.kind == "ncr":
            return self._head_ncr()
        db, d = self.db, self.db.by_id("defects", self.did) or {}
        sv = R.sev_of(db, d)
        st, vf, _ = L.stage_badges(db, d)
        n = R._ncr_of(db, d)
        bits = [badge(f"{sv['grade']} {sv['score']}", "sv" + sv["grade"]), badge(f"{d.get('type') or ''} {locale_num(num(d.get('qty')))}개", "mut"),
                badge(f"처리 {d.get('disposition') or '-'}", "mut"), badge(f"귀책 {d.get('resp') or '-'}", "mut"), badge(st["label"], st["cls"])]
        if vf:
            bits.append(badge(vf["label"], vf["cls"]))
        bits.append(badge(f"{n.get('no')} · {R.ncr_label(n)}", "inf") if n else badge(f"NCR 없음 ({sv['resp']})", "mut"))
        if L.cost_total(d):
            bits.append(badge(f"비용 {L.won(L.cost_total(d))}원", "mut"))
        cs = L.claim_status(d)
        if cs:
            bits.append(badge(f"구상 {cs}", L.CLAIM_CLS[cs]))
        nl = lambda t: escape(str(t)).replace("\n", "<br>")  # noqa: E731
        return (f"<span style='color:{T['sub']}'>현상</span> {nl(d.get('desc') or '-')}<br><span style='color:{T['sub']}'>임시조치</span> "
                f"{nl(K.def_contain_text(db, d) or '-')}<br>" + " &nbsp;".join(bits))

    def refresh(self) -> None:
        if self.book is None:
            return
        self.head.setText(self._head())
        self.head.setVisible(bool(self.head.text()))
        self.book.hide_auto = self.hide_auto.isChecked()
        self.rows = G.entries(self.db, self.book)
        t = self.table
        t.setRowCount(len(self.rows))
        for r, x in enumerate(self.rows):
            who = " · ".join(str(v) for v in (x.get("src"), x.get("party"), x.get("method")) if v)
            body = G._t(x.get("text")).strip() + (f"\n결과: {x['result']}" if x.get("result") else "")
            tags = [("취소됨 — " + str((x.get("void") or {}).get("reason") or "")) if x.get("void") else "",
                    f"수정 {len(x['hist'])}회" if x.get("hist") else "", "사후 기록" if G.is_late(x) else "",
                    "자동" if x.get("auto") else ("원본에서 수정" if x.get("ro") else ""),
                    f"첨부 {len(x['photos'])}" if x.get("photos") else ""]
            for c, val in enumerate([G.lg_when(x), str(x.get("kind") or ""), who, body, " · ".join(v for v in tags if v)]):
                it = QTableWidgetItem(val)
                if x.get("auto") or x.get("void"):
                    it.setForeground(Qt.gray)
                t.setItem(r, c, it)
        fit_rows(t)
        n_auto = sum(1 for x in self.rows if x.get("auto"))
        self.count.setText(("메일 · 연락 기록" if self.far else G.cfg(self.kind)["count"]) + f" — 직접 기록 {len(self.rows) - n_auto}"
                           + (f" · 자동 {n_auto}" if n_auto else ""))
        self._sel()

    def _hide(self) -> None:
        self.refresh()

    def selected(self) -> int | None:
        """고른 줄이 직접 쓴 기록이면 그 자리(own 의 번호)."""
        r = self.table.currentRow()
        if r < 0 or r >= len(self.rows):
            return None
        return self.rows[r].get("_i")

    def select_own(self, i: int) -> None:
        for r, x in enumerate(self.rows):
            if x.get("_i") == i:
                self.table.selectRow(r)
                return

    def _sel(self) -> None:
        r = self.table.currentRow()
        ids = list((self.rows[r].get("photos") or [])) if 0 <= r < len(self.rows) else []
        if self._sel_box is None or self._sel_box.ids() != ids:
            if self._sel_box is not None:
                self._sel_box.setParent(None)
                gone(self._sel_box)
            self._sel_box = AttachBox(self.db, ids, editable=False, mode="chip")
            for j, x in enumerate(self._sel_box.items):
                if x.get("_missing") and x["id"] in self.pending:
                    self._sel_box.items[j] = dict(self.pending[x["id"]])
            self._sel_box.render()
            self._sel_box.setVisible(bool(ids))
            self.sel_ev.addWidget(self._sel_box)
        i = self.selected()
        x = self.book.own[i] if i is not None else None
        busy = self.mode is not None
        ok = x is not None and not x.get("sys") and not busy and not self.ro
        up, down = G.can_move(self.book, i) if ok else (False, False)
        self.btn["add"].setEnabled(not busy and not self.ro)
        self.btn["edit"].setEnabled(ok and not x.get("void"))
        self.btn["void"].setEnabled(ok and not x.get("void"))
        self.btn["del"].setEnabled(ok)
        self.btn["up"].setEnabled(up)
        self.btn["down"].setEnabled(down)

    # ---- 쓰는 칸 ----
    def _fill(self, v: dict, kinds: list[str]) -> None:
        self.e_date.set_iso(v["date"])
        self.e_band.setCurrentIndex(max(0, self.e_band.findData(v["band"])))
        self.e_time.setText(v["time"])
        self.e_time.setVisible(v["band"] == "")
        self.e_kind.clear()
        for k in kinds:
            self.e_kind.addItem(k, k)
        self.e_kind.setCurrentIndex(max(0, self.e_kind.findData(v["kind"])))
        self.e_party.setText(v["party"])
        self._fill_methods(v["method"])
        self.e_text.setPlainText(v["text"])
        self.e_result.setPlainText(v["result"])
        self.e_reason.setText("")

    def _fill_methods(self, cur: str) -> None:
        ms = ["", *G.methods_of(self.db)]
        self.e_method.clear()
        for x in ms if cur in ms else [*ms, cur]:       # 목록에서 지운 방법을 쓴 기록도 그 값 그대로
            self.e_method.addItem(x, x)
        self.e_method.setCurrentIndex(self.e_method.findData(cur))

    def edit_list(self, which: str) -> None:
        """구분 · 방법 목록에 항목 더하기 · 지우기. 더하면 그 항목을 고름. 쓰던 다른 칸은 그대로."""
        cb = self.e_kind if which == "kind" else self.e_method
        cur = cb.currentData() or ""
        dlg = ListDialog(self._at(), self.db, self.writer, which, self.kind)
        dlg.exec()
        new = dlg.last
        gone(dlg)
        if which == "method":
            self._fill_methods(new or cur)
            return
        K = G.kinds_of(self.db, self.kind)
        cur = new or cur
        cb.clear()
        for k in K if cur in K else [cur, *K]:
            cb.addItem(k, k)
        cb.setCurrentIndex(max(0, cb.findData(cur)))

    def _form_head(self, title: str, note: str) -> None:
        if self.pop is not None:              # 제목은 팝업의 제목 줄에
            no = (self.db.by_id(self.coll, self.did) or {}).get("no") or ""
            self.pop.setWindowTitle(f"{title} — {no}")
        else:
            self.form.setTitle(title)
        self.form_note.setText(f"— {note}")

    def _mode(self, m: tuple | None) -> None:
        self.mode = m
        self.form.setVisible(m is not None and not self.ro)
        if m is None:
            if self.pop is not None:
                self.pop.done(QDialog.Accepted)
            self._sel()
            return
        kind = m[0]
        self._ev_box(list((self.book.own[m[1]].get("photos") or [])) if kind == "edit" else [], kind)
        self.fields.setVisible(kind != "void")
        self.l_reason.setVisible(kind != "add")
        self.e_reason.setVisible(kind != "add")
        n = G.ncr_target(self.db, self.book) if (kind == "add" and self.book is not None and not self.deferred) else None
        self.to_ncr.setVisible(n is not None)
        if n is not None:
            self.to_ncr.setText(f"NCR {n.get('no') or ''} 에 남기기")
            self.to_ncr.setToolTip("체크하면 이 기록을 연결된 NCR 의 진행 기록으로 저장합니다. 불량 창과 NCR 창에 모두 보입니다 (고치기는 NCR 창에서).")
        if kind == "add":
            C = G.cfg(self.kind)
            self._form_head("메일 · 연락 기록 남기기" if self.far else C["ch"], f"{C['hint']} 저장한 기록을 고치면 수정 이력이 남습니다")
            self._fill(G.far_defaults(self.db, self.did) if self.far else G.draft_defaults(self.db, self.kind), G.kinds_of(self.db, self.kind))
        elif kind == "edit":
            x = self.book.own[m[1]]
            self._form_head("기록 수정", "원문은 이력으로 보존됩니다")
            K = G.kinds_of(self.db, self.kind)
            ks = K if x.get("kind") in K else [str(x.get("kind") or "")] + K
            self._fill(G.edit_defaults(x), ks)
            self.l_reason.setText("수정 사유 *" if G.cfg(self.kind)["reason"] else "수정 사유 (선택)")
            self.e_reason.setPlaceholderText("예: 협력사 회신 메일 확인 후 수량 정정")
        else:
            self._form_head("기록 취소 처리", "기록은 지우지 않고 취소 표시로 남습니다")
            self.l_reason.setText("취소 사유 *")
            self.e_reason.setText("")
            self.e_reason.setPlaceholderText("예: 다른 건 기록을 잘못 입력")
        self._sel()
        if self.pop is not None:
            self._snap = self._now()
            self.pop.show()
            (self.e_reason if kind == "void" else self.e_text).setFocus()

    def _ev_box(self, ids: list, kind: str) -> None:
        if self.ev is not None:
            self.ev.setParent(None)
            gone(self.ev)
            self.ev = None
        if kind == "void" or self.ro:
            return
        self.ev = AttachBox(self.db, ids, mode="chip", paste="focus", accept=A.RD_ACCEPT,
                            add_label="📎 증빙 첨부" if kind == "add" else "📎 증빙 추가",
                            empty="메일 · 성적서 · 현장 사진 (캡처 후 Ctrl+V 가능)" if kind == "add" else "",
                            notify=lambda m: QMessageBox.information(self._at(), "증빙", m))
        for j, r in enumerate(self.ev.items):          # 아직 저장하지 않은 새 증빙 (새 건)
            if r.get("_missing") and r["id"] in self.pending:
                self.ev.items[j] = dict(self.pending[r["id"]])
        self.ev.paste_scope = self.form
        self.ev.render()
        self.ev_host.addWidget(self.ev)

    def _ev_recs(self) -> dict:
        """아직 저장하지 않은 새 증빙 (앞서 붙인 것 + 지금 칸의 것)."""
        recs = dict(self.pending)
        if self.ev is not None:
            recs.update({r["id"]: r for r in self.ev.new_recs()})
        return recs

    @staticmethod
    def _used(logs) -> set:
        return {i for x in logs or [] for i in [*(x.get("photos") or []), *(j for h in (x.get("hist") or []) for j in (h.get("photos") or []))]}

    def add_files(self, ops: FileOps) -> None:
        """새 건 (NCR 발행) 을 저장할 때: 기록이 쓰는 새 증빙을 함께 (v6 tlCommit — 쓰던 기록에 붙인 것까지, isNew 를 뺀 모양)."""
        used = self._used(self.book.own) if self.book else set()
        if self.draft() is not None and self.ev is not None:
            used |= set(self.ev.ids())
        have = {x["id"] for x in ops.put}
        ops.put += [A.strip_new(r) for k, r in self._ev_recs().items() if k in used and k not in have]

    def draft(self) -> dict | None:
        """쓰는 칸(새 기록)에 쓰던 값 — 없으면 None (v6 tlDraftHas: 내용 · 결과 · 상대방).
        창을 저장할 때 함께 저장하는 것은 내용이 있을 때뿐이다 (v6 saveNcr — ncr_form.save_ncr 이 거름)."""
        if self.mode != ("add",) or not (any(x.strip() for x in (self.e_text.toPlainText(), self.e_result.toPlainText(), self.e_party.text()))
                                         or (self.ev is not None and self.ev.items)):
            return None
        return self._values()

    def editing(self) -> bool:
        """저장한 기록을 고치는 중 (v6 tl.edit != null)."""
        return bool(self.mode) and self.mode[0] == "edit"

    def _values(self) -> dict:
        band = self.e_band.currentData()
        t = self.e_time.text().strip()
        return {"date": self.e_date.iso(), "band": band, "time": t if (band == "" and _HM.match(t)) else "", "kind": self.e_kind.currentData() or "",
                "party": self.e_party.text(), "method": self.e_method.currentData() or "", "text": self.e_text.toPlainText(),
                "result": self.e_result.toPlainText(), "photos": self.ev.ids() if self.ev is not None else []}

    def _act(self, k: str) -> None:
        i = self.selected()
        if k == "add":
            self._mode(("add",))
        elif i is None:
            return
        elif k in ("edit", "void"):
            self._mode((k, i))
        elif k == "del":
            x = self.book.own[i]
            q = (f"이 기록을 삭제할까요?\n\n{G.lg_when(x)} · {x.get('kind') or ''}{' · 취소됨' if x.get('void') else ''}\n{str(x.get('text') or '')[:60]}\n\n"
                 "삭제하면 실행 기록과 기록 출력에서 바로 사라집니다.")
            if QMessageBox.question(self, "기록 삭제", q) == QMessageBox.Yes:
                self._persist(self._built(("del", x.get("id")), lambda bk: G.del_log(self.db, bk, i)))
        else:
            b = self._built(("move", k, self.book.own[i].get("id")), lambda bk: G.move_log(self.db, bk, i, -1 if k == "up" else 1))
            if self._persist(b):
                self.select_own(i)

    def _built(self, what: tuple, make):
        """make(기록장) 의 저장 묶음. what: 하는 일과 그 기록 · 적은 내용. 두 번 만들 수 있으므로 사본으로 — 새 건 (deferred) 은 저장하지 않고 self.book 에 바로."""
        if self.deferred or self.db.revs is None:
            return make(self.book)
        return again.build(self.db, self, what, lambda: make(copy.deepcopy(self.book)))

    def commit(self) -> bool:
        """쓰는 칸의 '저장' — 새 기록 · 수정 · 취소 처리."""
        if self.ro or self.mode is None:
            return False
        kind = self.mode[0]
        files = FileOps(put=[A.strip_new(r) for r in self._ev_recs().values()]) if kind in ("add", "edit") else None
        coll, oid = self.coll, self.did
        if kind == "add":
            n = G.ncr_target(self.db, self.book) if (not self.to_ncr.isHidden() and self.to_ncr.isChecked()) else None
            v = self._values()
            b = self._built(("add", again.mark(v), n is not None), lambda bk: G.add_log(self.db, bk, **v, to_ncr=n is not None))
            if n is not None:
                coll, oid = "ncrs", n["id"]
        elif kind == "edit":
            b = self._built(("edit", self.book.own[self.mode[1]].get("id")), lambda bk: G.edit_log(self.db, bk, self.mode[1], **self._values(), reason=self.e_reason.text()))
            if not b.error and not b.changes and not b.message:      # 바뀐 것 없음 — 그냥 닫음
                self._mode(None)
                return True
        else:
            b = self._built(("void", self.book.own[self.mode[1]].get("id")), lambda bk: G.void_log(self.db, bk, self.mode[1], self.e_reason.text()))
        if self.deferred and self.ev is not None and not b.error:
            self.pending.update({r["id"]: r for r in self.ev.new_recs()})
        if not self._persist(b, files, coll, oid):
            return False
        self._mode(None)
        return True

    def _persist(self, b, files: FileOps | None = None, coll: str | None = None, oid: str | None = None) -> bool:
        """바로 저장 (v6 tlPersist). files: 기록이 쓰는 새 증빙 — 기록과 함께 저장 (기록이 거부되면 증빙도 저장하지 않음).
        확인에 걸리거나 저장하지 못하면 화면의 기록을 저장된 상태로 되돌림."""
        if b.error:
            QMessageBox.warning(self._at(), "저장 전 확인", b.error)
            self._reload()
            return False
        if self.deferred:                 # 새 건 — 창을 저장할 때 함께 저장 (v6 tlPersist 가 저장하지 않음)
            self.refresh()
            self.on_deferred()
            return True
        if not b.changes and not b.message:
            return False
        if files is not None:                    # 저장할 기록이 쓰는 새 증빙만 (v6 tlCommit — 기록에서 뺀 새 증빙은 저장하지 않음)
            used = set().union(*[self._used(d.get("logs")) for c, _, d in b.changes if c == (coll or self.coll) and d] or [set()])
            files.put = [r for r in files.put if r["id"] in used]
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=(coll or self.coll, oid or self.did), files=files or None)
        self._reload()
        if not ok:
            QMessageBox.critical(self._at(), "저장하지 못했습니다", err)
            return False
        self.changed = True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if warns:
            QMessageBox.information(self._at(), "저장 알림", "\n".join(warns))
        return True

    def _reload(self) -> None:
        if self.deferred:
            self.refresh()
            return
        self.book = G.open_book(self.db, self.kind, self.did, far=self.far)
        self.refresh()
