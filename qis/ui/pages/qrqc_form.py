"""신속대응 — 등록 · 기본 정보 수정 창과 상세 창 (v6.1 editQrqc · qqShow · qqDetailHTML · qqPick · qqCritSave · qqSaveAll · delQrqc ·
qqToDefect · qqGo).

저장할 묶음 · 확인 · 안내 글은 qis/domain/qrqc_form.py 가 만든다 (v6.1 과 같은 결과 — tests/test_qrqc_golden.py).
상세 창: 위에 기본 정보, 가운데 Exit Criteria 9개 항목 (누르면 상태 · 완료일자 · 확인자 · 상세내용을 적는 팝업 창 — 사용자가 바란 모양, v6.1 은 아래에 칸이 펼쳐짐), 아래 조치 · 진행 기록
(불량 · NCR · 이슈 창과 같은 기록 부품 — 바로 저장). ▲ 이전 · ▼ 다음 은 목록의 순서.
항목 첨부: 파일 선택 · 끌어다 놓기 · 열기 · 빼기 (qis/ui/attach_box.py — '항목 저장' 때 기록과 함께 저장, 뺀 첨부는 휴지통으로).
삭제하면 10초 동안 되돌리기 (v6 offerUndo — qis/ui/undo.py).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import qrqc as Q
from ...domain import qrqc_form as QF
from ...domain import qrqc_rca as QR
from ... import attach as A
from ...i18n import on
from ...write.attach import FileOps
from ..attach_box import AttachBox
from ..attach_box import head as att_head
from ..rich import badge
from ..picker import part_picker
from ..undo import Track
from .defect_form import DateField, save_changes
from .issue_form import _confirm
from .logbook import LogDialog
from ..fit import fit_dialog
from ..grid import FULL, AutoGrid
from ..widgets import grow_text
from ..theme import T
from ..gone import gone

_SBTN = {"R": T["red"], "Y": T["warn"], "G": T["ok"], "NA": T["sub"]}


class QrqcFormDialog(QDialog):
    """신속대응 등록 · 기본 정보 수정 창 (v6 editQrqc). 저장하면 saved_id."""

    def __init__(self, db: Db, writer, rid: str | None = None, parent=None, notify: Callable[[str], None] | None = None, pre: dict | None = None):
        super().__init__(parent)
        self.db, self.writer, self.rid = db, writer, rid
        self.notify = notify or (lambda m: None)
        self.f = QF.open_form(db, rid, pre)
        self.saved_id: str | None = None
        self.saved_any = False            # 저장이 실패했어도 신속대응 기록 자체는 저장됨 (이슈 기록만 거부) — 부른 창은 다시 그림
        self._pin: dict | None = None     # 새 등록이 일부만 저장된 뒤 다시 저장할 때 같은 id · 번호로
        r = db.by_id("qrqcs", rid) if rid else None
        self.setWindowTitle(f"{(r or {}).get('no') or ''} 기본 정보 수정" if rid else "신속대응 등록")
        fit_dialog(self, 780, 640, "qrqc_new")
        v = QVBoxLayout(self)
        g = AutoGrid()                                   # v6 .fg — 이름표는 칸 위, 칸 190 이상으로 자동 열 (마감 2)
        v.addLayout(g)
        val, L = self.f.values, self.f.lists
        self.w: dict[str, QWidget] = {}

        def line(k, ph=""):
            e = QLineEdit(val[k], placeholderText=ph)
            self.w[k] = e
            return e

        def combo(k, items, editable=False):
            c = QComboBox(editable=editable)
            for x in items:
                c.addItem(x, x)
            if editable:
                c.setEditText(val[k])
            else:
                c.setCurrentIndex(max(0, c.findData(val[k])))
            self.w[k] = c
            return c

        def date(k):
            d = DateField(val[k])
            self.w[k] = d
            return d
        pn = line("partNo", "품번 · 품명 · 차종으로 검색")
        self.pick = part_picker(pn, db)                          # 품번 · 품명 · 차종으로 찾는 목록 (v6 data-combo="parts")
        self.pick.picked.connect(lambda _t: self.part_fill())
        pn.editingFinished.connect(self.part_fill)
        owners = list(dict.fromkeys([*(db.settings.get("owners") or []), val["owner"]]))
        cells = [("발견일자 *", date("date")), ("품번", pn), ("품명 *", line("part", "예: 프론트 도어래치")), ("차종", line("model", "예: NE1")),
                 ("발견장소 *", combo("line", L["lines"], True)), ("재발유무", combo("recur", L["recur"])),
                 ("주관부서", combo("dept", L["depts"], True)), ("담당", combo("owner", [x for x in owners if x], True))]
        if on():
            self.w["recur"].setItemData(0, "One-time", Qt.DisplayRole)      # 이 ‘일시’ 는 날짜 · 시각이 아니라 한 번뿐이라는 뜻
        for lab, wd in cells:
            g.add(QLabel(lab), wd)
        self.w["line"].lineEdit().setPlaceholderText("예: 도어래치 조립 2라인")
        self.w["dept"].lineEdit().setPlaceholderText("예: 생산")
        for k, lab, ph in (("issue", "문제내용 (현상 · 수량) *", "예: 스트라이커 체결부 간섭으로 래치 걸림 불량 (3개/6,100개)"),
                           ("action", "조치사항 (봉쇄 · 원인 · 대책 요약)", "봉쇄: …\n원인: …\n대책: …")):
            t = QPlainTextEdit(val[k])
            t.setPlaceholderText(ph)
            grow_text(t, 70)          # 글에 맞춰 자람 (마감 2)
            self.w[k] = t
            g.add(QLabel(lab), t, span=FULL)
        cells = [("예상 완료일자", date("fc")), ("실제 완료일자", date("ac")), ("고객 완료일자", date("cc"))]
        ic = QComboBox()
        for iid, lab in L["issues"]:
            ic.addItem(lab, iid)
        ic.setCurrentIndex(max(0, ic.findData(val["issueId"])))
        self.w["issueId"] = ic
        cells.append(("관련 이슈 (선택)", ic))
        for lab, wd in cells:
            g.add(QLabel(lab), wd)
        v.addWidget(QLabel("Exit Criteria 9개 항목의 계획일은 발견일자 기준으로 정해집니다 (24시간 · 2일 · 7일 · 9일 · 10일 · 14일). "
                           "실제 완료일자를 넣으면 종결로 봅니다.", objectName="muted", wordWrap=True))
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.b_cancel = QPushButton("취소")
        self.b_cancel.clicked.connect(self.reject)
        self.b_save = QPushButton("저장" if rid else "저장하고 항목 · 기록으로", objectName="primary")
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_cancel)
        bar.addWidget(self.b_save)
        v.addLayout(bar)

    def _collect(self) -> None:
        v = self.f.values
        for k, w in self.w.items():
            if isinstance(w, DateField):
                v[k] = w.iso()
            elif isinstance(w, QPlainTextEdit):
                v[k] = w.toPlainText()
            elif isinstance(w, QComboBox):
                v[k] = w.currentText() if w.isEditable() else (w.currentData() or "")
            else:
                v[k] = w.text()

    def part_fill(self) -> None:
        """품번을 고르면 비어 있는 품명 · 차종을 채움 (v6 qqPartFill)."""
        self._collect()
        QF.part_fill(self.db, self.f)
        self.w["part"].setText(self.f.values["part"])
        self.w["model"].setText(self.f.values["model"])

    def save(self) -> bool:
        self._collect()
        b = QF.save_qrqc(self.db, self.f, pin=self._pin)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        rid = b.record["id"]
        iid = self.f.values.get("issueId")
        main = [("qrqcs", rid)] + ([("issues", iid)] if not self.rid and iid else [])     # 이슈의 '분류' 기록도 함께 저장돼야 함
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=main)
        if not ok:
            if not self.rid:
                saved = self.db.by_id("qrqcs", rid)
                t_iss = f"신속대응 등록 — {b.record.get('no')}"
                iss_saved = any(isinstance(lg, dict) and lg.get("text") == t_iss for lg in ((self.db.by_id("issues", iid) or {}).get("logs") or []))
                # 다시 저장하면 같은 기록 · 같은 번호로 (번호는 어딘가에 저장됐을 때만 고정)
                self._pin = {"id": rid, "no": (saved or {}).get("no") or (b.record.get("no") if iss_saved else None)}
                if saved:
                    self.saved_any = True
                    err += f"\n\n신속대응 {saved.get('no')} 은(는) 저장됐습니다. 다시 저장하면 같은 건에 빠진 기록만 더합니다 (새 건이 또 생기지 않음)."
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved_id = rid
        self.saved_any = True
        msg = b.message
        saved = self.db.by_id("qrqcs", rid) or {}
        if msg and saved.get("no") and saved["no"] != b.record.get("no"):      # 저장 규칙이 번호를 다시 매김
            msg = msg.replace(str(b.record.get("no")), str(saved["no"]), 1)
        self.notify(" · ".join(x for x in (msg, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True


def restyle(w: QWidget) -> None:
    """속성으로 고르는 스타일 (theme 의 [late] · [lk]) 을 다시 입힘."""
    w.style().unpolish(w)
    w.style().polish(w)


class CritCard(QPushButton):
    """Exit Criteria 항목 하나 (누르면 적는 팝업 창이 열림)."""

    def __init__(self, on_click):
        super().__init__(objectName="qqCard")
        self.setCheckable(True)
        self.setMinimumHeight(64)
        self.lab = QLabel(textFormat=Qt.RichText, wordWrap=True)
        self.lab.setAttribute(Qt.WA_TransparentForMouseEvents)
        h = QVBoxLayout(self)
        h.setContentsMargins(8, 6, 8, 6)
        h.addWidget(self.lab)
        self.clicked.connect(on_click)

    def set(self, c: dict, on: bool) -> None:
        self.setChecked(on)
        if self.property("lk") != c["rca"]:            # 왼쪽 줄 색: RCA 에 적는 항목은 파랑
            self.setProperty("lk", c["rca"])
            restyle(self)
        bits = [f"{badge(Q.qq_sn(c['s']), Q.QQ_SCLS[c['s']])} <b>{escape(c['name'])}</b>",
                f"<span style='color:{T['sub']}'>{escape(c['note']) if c['note'] else '상세내용 없음'}</span>"]
        meta = " · ".join(x for x in (f"완료 {c['done']}" if c["done"] else "", c["meta"]) if x)
        if meta:
            bits.append(f"<span style='color:{T['sub']};font-size:12px'>{escape(meta)}</span>")
        self.lab.setText("<br>".join(bits))


class CritPopup(QDialog):
    """항목을 적는 팝업 창 — ✕ · Esc · '닫기' 는 적던 내용이 있으면 버릴지 묻고 닫음."""

    def __init__(self, owner: "QrqcDialog"):
        super().__init__(owner)
        self.owner = owner
        self.setWindowModality(Qt.WindowModal)
        fit_dialog(self, 760, 480, "qrqc_crit")

    def reject(self) -> None:
        d = self.owner.draft
        if d is None:
            super().reject()
        else:
            self.owner.pick(d.k)               # 같은 항목 = 닫기 (_fill_editor 가 창을 숨김)


class QrqcDialog(QDialog):
    """신속대응 상세 창 (v6 qqShow)."""

    def __init__(self, db: Db, writer, rid: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = "",
                 crit: str = "", order: Callable[[], list] | list | None = None):
        super().__init__(parent)
        self.db, self.writer, self.rid = db, writer, rid
        self.notify = notify or (lambda m: None)
        self.readonly_reason = readonly_reason
        self.ro = writer is None
        self.order_fn = order if callable(order) else (lambda: list(order or []))
        self.changed = self.closed_by_delete = False
        self.draft: QF.CritDraft | None = None
        fit_dialog(self, 1180, 900, "qrqc_form")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        bv = QVBoxLayout(body)
        sc.setWidget(body)
        v.addWidget(sc, 1)
        self.head = QLabel(wordWrap=True, textFormat=Qt.RichText)
        bv.addWidget(self.head)
        self.now = QFrame(objectName="qqNow")           # 가장 늦은 항목 (없으면 다음 항목) 과 바로 가는 단추
        nh = QHBoxLayout(self.now)
        nh.setContentsMargins(12, 8, 12, 8)
        self.now_t = QLabel(textFormat=Qt.RichText, wordWrap=True)
        nh.addWidget(self.now_t, 1)
        self.b_now = QPushButton(objectName="primary")
        self.b_now.clicked.connect(self.go_now)
        nh.addWidget(self.b_now)
        bv.addWidget(self.now)
        links = QHBoxLayout()
        self.b_issue = QPushButton()
        self.b_issue.clicked.connect(self.open_issue)
        links.addWidget(self.b_issue)
        self.b_case = QPushButton()           # 넘긴 RCA (v6 에 없음)
        self.b_case.clicked.connect(lambda: self.open_case())
        links.addWidget(self.b_case)
        self.def_box = QHBoxLayout()
        links.addLayout(self.def_box)
        links.addStretch(1)
        bv.addLayout(links)
        bv.addWidget(QLabel(f"<b>Exit Criteria</b> <span style='color:{T['sub']};font-size:12px'>항목을 누르면 상태 · 완료일자 · 확인자 · 상세내용을 적는 창이 "
                            "열립니다. 계획일은 발견일자 기준입니다.</span>", wordWrap=True))
        self.legend = QLabel(textFormat=Qt.RichText)
        bv.addWidget(self.legend)
        grid = AutoGrid(min_w=170, hgap=8, vgap=8, fill=True)    # 기한 순 (24HR → 14D) — v6.1 의 카드 9개와 일부러 다름
        bv.addLayout(grid)
        self.cards, self.cols = {}, {}
        for c in Q.QQ_CRIT:
            if c["g"] not in self.cols:
                f = QFrame(objectName="qqCol")
                cv = QVBoxLayout(f)
                cv.setContentsMargins(8, 8, 8, 8)
                hd = QLabel(textFormat=Qt.RichText)
                cv.addWidget(hd)
                cv.addStretch(1)
                self.cols[c["g"]] = (f, hd)
                grid.add(f)
            cd = CritCard(lambda _=False, k=c["k"]: self.pick(k))
            self.cards[c["k"]] = cd
            cv = self.cols[c["g"]][0].layout()
            cv.insertWidget(cv.count() - 1, cd)
        self.editor = self._editor()
        bv.addWidget(QLabel(f"<b>조치 · 진행 기록</b> <span style='color:{T['sub']};font-size:12px'>실제로 한 일과 결과를 날짜별로 남깁니다. "
                            "상태 변경 · 등록 · 종결은 프로그램이 함께 남깁니다.</span>", wordWrap=True))
        self.logbox = QVBoxLayout()
        bv.addLayout(self.logbox)
        self.logw: LogDialog | None = None
        bar = QHBoxLayout()
        self.b_del = QPushButton("삭제", objectName="danger")
        self.b_del.clicked.connect(self.delete)
        self.b_prev = QPushButton("▲ 이전")
        self.b_prev.clicked.connect(lambda: self.go(self._d.get("prev")))
        self.b_next = QPushButton("▼ 다음")
        self.b_next.clicked.connect(lambda: self.go(self._d.get("next")))
        self.b_def = QPushButton("불량 등록")
        self.b_def.clicked.connect(self.add_defect)
        self.b_link = QPushButton("등록된 불량 연결")
        self.b_link.clicked.connect(lambda _=False: self.link_defects())
        self.b_rca = QPushButton("RCA로 넘기기", toolTip="적은 내용을 RCA로 옮기고, 원인 · 대책 · 검증은 RCA에서 이어서 적습니다")
        self.b_rca.clicked.connect(self.to_rca)
        self.b_edit = QPushButton("기본 정보 수정")
        self.b_edit.clicked.connect(self.edit)
        self.b_close = QPushButton("닫기")
        self.b_close.clicked.connect(self.reject)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save_all)
        self.offer_msg = QLabel(objectName="muted", wordWrap=True)
        self.b_offer = QPushButton()          # 안내 단추 (v6 offerAction — 귀책 미정 불량의 'FAR 요청', 12초 뒤 숨김)
        self._offer_fn = None
        self._offer_timer = QTimer(self, singleShot=True, interval=12000)
        self._offer_timer.timeout.connect(lambda: (self.b_offer.hide(), self.offer_msg.hide()))
        self.b_offer.clicked.connect(self._offer_go)
        self.b_offer.hide()
        self.offer_msg.hide()
        for b in (self.b_del, self.b_prev, self.b_next):
            bar.addWidget(b)
        bar.addStretch(1)
        for b in (self.offer_msg, self.b_offer, self.b_def, self.b_link, self.b_rca, self.b_edit, self.b_close, self.b_save):
            bar.addWidget(b)
        v.addLayout(bar)
        self._d: dict = {}
        self.refresh()
        if crit:
            self.pick(crit)

    # ---- 항목 칸 ----
    def _editor(self) -> CritPopup:
        f = CritPopup(self)
        top = QVBoxLayout(f)
        self.ed_title = QLabel(textFormat=Qt.RichText)
        top.addWidget(self.ed_title)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)
        sc.setWidget(body)
        top.addWidget(sc, 1)
        self.ed_rca = QLabel(objectName="muted", wordWrap=True)      # RCA 로 넘긴 항목의 안내
        v.addWidget(self.ed_rca)
        sb = QHBoxLayout()
        self.sbtn = {}
        for st in Q.QQ_ST:
            b = QPushButton(f"{Q.qq_sn(st)} · {Q.QQ_SL[st]}")
            b.setCheckable(True)
            b.setAutoDefault(False)              # 확인자 칸의 Enter 가 상태를 바꾸지 않게
            b.clicked.connect(lambda _=False, x=st: self.cset("s", x))
            self.sbtn[st] = b
            sb.addWidget(b)
        sb.addStretch(1)
        v.addLayout(sb)
        g = AutoGrid()                                   # v6 .fg (완료일자 · 확인자 · 상세내용 한 줄 전체)
        self.ed_done = DateField("")
        self.ed_done.dateChanged.connect(lambda _: self._loading or self.cset("done", self.ed_done.iso()))
        self.ed_checker = QLineEdit()
        self.ed_checker.textEdited.connect(lambda t: self.cset("checker", t))
        self.ed_note = QPlainTextEdit()
        self.ed_note.setPlaceholderText("무엇을 · 어떻게 했는지, 확인한 결과")
        grow_text(self.ed_note, 96)          # 글에 맞춰 자람 (마감 2)
        self.ed_note.textChanged.connect(lambda: self._loading or self.cset("note", self.ed_note.toPlainText(), quiet=True))
        g.add(QLabel("완료일자"), self.ed_done)
        g.add(QLabel("확인자"), self.ed_checker)
        g.add(QLabel("상세내용"), self.ed_note, span=FULL)
        v.addLayout(g)
        v.addWidget(att_head("첨부", "사진 · PDF · 엑셀 · 파워포인트 (파일당 20MB)"))
        self.ed_host = QVBoxLayout()           # v6 qqFiles — 항목 저장 때 기록과 함께 저장
        self.ed_host.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.ed_host)
        v.addStretch(1)
        self.ed_files: AttachBox | None = None
        self._files_of = None
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.ed_fold = QPushButton("닫기")
        self.ed_fold.clicked.connect(f.reject)
        self.ed_save = QPushButton("항목 저장", objectName="primary")
        self.ed_save.clicked.connect(lambda: self.crit_save())
        self.ed_save.setDefault(True)
        self.ed_go = QPushButton("RCA에서 적기", objectName="primary")
        self.ed_go.clicked.connect(self._go_case)
        bar.addWidget(self.ed_fold)
        bar.addWidget(self.ed_save)
        bar.addWidget(self.ed_go)
        top.addLayout(bar)
        return f

    def _go_case(self) -> None:
        """팝업의 'RCA에서 적기' — 팝업을 닫고 RCA 의 그 탭을 엶."""
        if self.draft is None:
            return
        k, self.draft = self.draft.k, None
        self.refresh()
        self.open_case(QR.TAB.get(k, ""))

    def _show_editor(self) -> None:
        if self.draft is not None and self.isVisible() and not self.editor.isVisible():
            self.editor.open()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self._show_editor)      # 항목을 정해 연 창 (crit=) — 이 창이 뜬 다음에 팝업

    def _top(self) -> QDialog:
        """안내 · 확인 창의 부모 — 팝업이 떠 있으면 팝업."""
        return self.editor if self.editor.isVisible() else self

    _loading = False

    def _fill_editor(self) -> None:
        d = self.draft
        if d is None:
            self.editor.hide()
            return
        c = next(x for x in self._d["cards"] if x["k"] == d.k)
        r = self.db.by_id("qrqcs", self.rid) or {}
        cc = Q.QQ_CK[d.k]
        self.editor.setWindowTitle(c["title"])
        self.ed_title.setText(f"<b style='font-size:15px'>{escape(c['title'])}</b> &nbsp; <span style='color:{T['sub']};font-size:12px'>계획일 "
                              f"{escape(Q.qq_plan(r, cc))}" + (f" · <span style='color:{T['red']}'>초과</span>" if c["over"] else "") + "</span>")
        lk = c["rca"]
        ro = self.ro or lk                     # RCA 로 넘긴 항목은 RCA 에서만 적음
        if lk:
            self.ed_rca.setText(f"이 항목은 {self._d['case']['no']} RCA에서 적습니다. 상태와 완료일자는 RCA를 따릅니다. 아래는 신속대응에 적었던 내용입니다.")
        self.ed_rca.setVisible(lk)
        self._loading = True
        for st, b in self.sbtn.items():
            b.setChecked(d.s == st)
            b.setStyleSheet(f"color:{_SBTN[st]};font-weight:600" if d.s == st else "")
            b.setEnabled(not ro)
        self.ed_done.set_iso(d.done)
        self.ed_checker.setText(d.checker)
        if self.ed_note.toPlainText() != d.note:
            self.ed_note.setPlainText(d.note)
        for w in (self.ed_done, self.ed_checker, self.ed_note):
            w.setEnabled(not ro)
        self._loading = False
        if self._files_of is not d:            # 항목을 새로 열 때만 다시 만듦 (붙인 새 파일은 항목 저장까지 상자에)
            if self.ed_files is not None:
                self.ed_files.setParent(None)
                gone(self.ed_files)
            self.ed_files = AttachBox(self.db, d.photos, editable=not ro, mode="chip", accept=A.QQ_ACCEPT, empty="첨부 없음",
                                      notify=lambda m: QMessageBox.information(self._top(), "첨부", m))
            self.ed_files.changed.connect(self._files_changed)
            self.ed_host.addWidget(self.ed_files)
            self._files_of = d
        self.ed_save.setVisible(not ro)
        self.ed_go.setVisible(lk)
        self._show_editor()

    def _files_changed(self) -> None:
        """v6 qqAddFiles · qqRmFile — 항목의 첨부가 바뀜 (저장은 '항목 저장')."""
        if self.draft is not None and self.ed_files is not None:
            self.draft.photos = self.ed_files.ids()
            self.draft.dirty = True

    def _crit_files(self, rid: str) -> FileOps:
        """항목 저장 때의 첨부 (v6 qqAddFiles 가 올린 모양 그대로 — {…attImgRec/attDocRec, isNew:true, defectId}).
        뺀 기존 첨부는 v6 attDrop 처럼 휴지통으로. 붙였다 뺀 새 파일은 저장하지 않음 (v6 은 올렸다가 지움)."""
        b = self.ed_files
        if b is None or self._files_of is not self.draft:
            return FileOps()
        return FileOps(put=[{**r, "defectId": rid} for r in b.new_recs()], drop=list(b.removed))

    def cset(self, key: str, v, quiet: bool = False) -> None:
        """v6 qqSet — 완료(G)로 바꾸면 비어 있는 완료일자 · 확인자를 채움."""
        if self.draft is None or self.ro or self.draft.k in QR.keys_of(self.db, self.db.by_id("qrqcs", self.rid)):
            return
        QF.crit_set(self.db, self.draft, key, v)
        if not quiet:
            self._fill_editor()

    def pick(self, k: str) -> bool:
        """항목 열기 · 닫기 (v6 qqPick) — 적던 내용이 있으면 버릴지 물음."""
        same = self.draft is not None and self.draft.k == k
        if self.draft is not None and self.draft.dirty and not _confirm(
                self._top(), "적던 내용을 버릴까요?", "항목 저장을 누르지 않은 내용은 사라집니다.", ok="버리고 닫기" if same else "버리고 다른 항목 열기"):
            return False
        self.draft = None if same else QF.crit_draft(self.db, self.rid, k)
        self.refresh()
        return True

    def crit_save(self, quiet: bool = False) -> bool:
        """항목 저장 (v6 qqCritSave) — 상태가 바뀌면 기록에 '상태 변경'."""
        if self.draft is None or self.ro:
            return False
        b = QF.crit_save(self.db, self.draft)
        if b.error:
            QMessageBox.warning(self._top(), "저장 전 확인", b.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("qrqcs", self.rid), files=self._crit_files(self.rid))
        if not ok:
            QMessageBox.critical(self._top(), "저장하지 못했습니다", err)
            return False
        if self.ed_files is not None and self._files_of is self.draft:
            self.ed_files.committed()
        self.changed = True
        self.draft = None
        if not quiet:
            self.notify(" · ".join(x for x in (b.message, *warns) if x))
            self.refresh()
        return True

    # ---- 보이기 ----
    def refresh(self) -> None:
        d = QF.detail(self.db, self.rid, self.order_fn())
        if not d:
            self.reject()
            return
        self._d = d
        self.setWindowTitle(d["title"])
        bits = [f"<span style='color:{T['sub']};font-family:monospace'>{escape(d['no'])}</span>", badge(Q.qq_sn(d["ov"]), Q.QQ_SCLS[d["ov"]])]
        if d["recur"]:
            bits.append(badge("재발", "bad"))
        bits.append(f"<b style='font-size:17px'>{escape(d['part'])}</b>")
        kv = "".join(f"<td style='padding:6px 18px 0 0;vertical-align:top'><span style='color:{T['sub']};font-size:12px'>{escape(k)}</span><br>"
                     + (f"<b style='color:{T['ok']}'>{escape(val)}</b>" if cls == "ok" else f"<b>{escape(val)}</b>")
                     + (f"<br>{escape(s)}" if s else "") + "</td>" for k, val, s, cls in d["kv"])
        box = ""
        for lab, t, bg in (("문제내용", d["issue"], T["bg"]), ("조치사항", d["action"], T["card"])):
            if t:
                box += (f"<div style='background:{bg};border:1px solid {T['line']};padding:8px 10px;margin-top:8px'>"
                        f"<span style='color:{T['sub']};font-size:12px'>{lab}</span><br>{escape(t).replace(chr(10), '<br>')}</div>")
        self.head.setText(" ".join(bits) + f"<table><tr>{kv}</tr></table>" + box)
        iss = next((x for x in d["kv"] if x[0] == "관련 이슈"), None)
        self.b_issue.setVisible(iss is not None)
        if iss:
            self.b_issue.setText(f"이슈 {iss[1]} 열기")
        self.b_case.setVisible(d["case"] is not None)
        if d["case"]:
            self.b_case.setText(f"{d['case']['no']} 열기")
        while self.def_box.count():
            it = self.def_box.takeAt(0)
            if it.widget():
                gone(it.widget())
        self.def_btns = []
        for did, lab in d["defects"]:
            b = QPushButton(f"불량 {lab}")
            b.clicked.connect(lambda _=False, x=did: self.open_defect(x))
            self.def_box.addWidget(b)
            self.def_btns.append(b)
        self._now()
        for c in d["cards"]:
            self.cards[c["k"]].set(c, self.draft is not None and self.draft.k == c["k"])
        self._fill_editor()
        if self.logw is None or self.logw.did != self.rid:
            if self.logw is not None:
                self.logw.setParent(None)
                gone(self.logw)
            self.logw = LogDialog(self.db, self.writer, self.rid, parent=self, notify=self._log_saved, kind="qrqc",
                                  readonly_reason=self.readonly_reason, scroll=False)
            self.logw.setWindowFlags(Qt.Widget)
            self.logw.b_close.hide()
            self.logw.setMinimumHeight(420)
            self.logbox.addWidget(self.logw)
        else:
            self.logw._reload()
        w_ok = not self.ro
        for b in (self.b_del, self.b_def, self.b_link, self.b_edit, self.b_save):
            b.setVisible(w_ok)
        self.b_rca.setVisible(w_ok and d["case"] is None and not d["done"])
        self.b_prev.setVisible(bool(d["prev"]))
        self.b_next.setVisible(bool(d["next"]))

    def _now(self) -> None:
        """맨 위 안내 · 기한별 칸의 머리."""
        d, n = self._d, self._d["now"]
        self.now.setVisible(n is not None)
        if n:
            late = n["days"] < 0
            t = f"{n['l']} {-n['days']}일 늦음" if late else f"다음: {n['l']} · 오늘까지" if n["days"] == 0 else f"다음: {n['l']} · {n['days']}일 남음"
            sub = f"계획 {n['plan']}" + (f" · 늦은 항목 {n['more']}개 더 있음" if n["more"] else "")
            col = T["red"] if late else T["ink"]
            self.now_t.setText(f"<b style='color:{col}'>{escape(t)}</b> &nbsp; <span style='color:{T['sub']}'>{escape(sub)}</span>")
            self.b_now.setText("RCA에서 적기" if n["rca"] else "항목 적기")
            self.b_now.setVisible(not self.ro)
            self.now.setProperty("late", late)
            restyle(self.now)
        self.legend.setVisible(d["case"] is not None)
        self.legend.setText(f"<span style='color:{T['pri']}'>▌</span>RCA에 적는 항목 &nbsp; <span style='color:{T['mute3']}'>▌</span>신속대응에 적는 항목")
        by = {c["k"]: c for c in d["cards"]}
        for g, (f, hd) in self.cols.items():
            L = [by[c["k"]] for c in Q.QQ_CRIT if c["g"] == g]
            late = not d["done"] and any(c["over"] for c in L)
            hd.setText(f"<b>{g}</b> <span style='color:{T['red'] if late else T['sub']}'>{escape(L[0]['plan'])}{' · 초과' if late else ''}</span>")
            f.setProperty("late", late)
            restyle(f)

    def go_now(self) -> None:
        """맨 위 안내의 단추 — 그 항목을 적는 곳으로."""
        n = self._d["now"]
        if not n:
            return
        if n["rca"]:
            self.open_case(QR.TAB[n["k"]])
        elif self.draft is None or self.draft.k != n["k"]:
            self.pick(n["k"])

    def _log_saved(self, msg: str) -> None:
        self.changed = True
        self.notify(msg)
        self.refresh()

    def _dirty(self) -> bool:
        lw = self.logw
        return (self.draft is not None and self.draft.dirty) or (lw is not None and (lw.editing() or lw.draft() is not None))

    def go(self, rid: str | None) -> bool:
        """이전 · 다음 건으로 (v6 qqGo) — 쓰던 내용이 있으면 먼저 물음."""
        if not rid:
            return False
        if self._dirty() and not _confirm(self, "작성 중인 내용이 있습니다", "다른 건으로 넘어가면 입력한 내용이 사라집니다.", ok="저장 안 하고 넘어가기"):
            return False
        self.rid, self.draft = rid, None
        self.refresh()
        return True

    # ---- 아래 단추 ----
    def save_all(self) -> bool:
        """v6 qqSaveAll — 쓰던 항목 · 기록이 있으면 저장하고 창을 닫음. 고치는 중인 기록이 있으면 먼저 끝내라고 함."""
        lw = self.logw
        if lw is not None and lw.editing():
            QMessageBox.information(self, "저장", "수정 중인 기록을 먼저 저장하거나 취소하세요")
            return False
        if self.draft is not None and self.draft.dirty and not self.crit_save(quiet=True):
            return False
        if lw is not None and lw.draft() is not None and not lw.commit():
            return False
        self.notify("저장했습니다")
        self.accept()
        return True

    def delete(self) -> bool:
        q = QF.delete_info(self.db, self.rid)
        if not _confirm(self, q["title"], "\n".join(q["items"]) + "\n\n첨부 파일은 남겨 둡니다.", ok="삭제"):
            return False
        b = QF.delete_qrqc(self.db, self.rid)
        if b.error:
            QMessageBox.warning(self, "삭제하지 못했습니다", b.error)
            return False
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(b.changes, main=("qrqcs", self.rid))
        if not ok:
            QMessageBox.critical(self, "삭제하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        t.offer(b.message)                       # 10초 안에 되돌리기 (v6 offerUndo)
        self.changed = self.closed_by_delete = True
        self.accept()
        return True

    def edit(self):
        dlg = QrqcFormDialog(self.db, self.writer, self.rid, parent=self, notify=self.notify)
        dlg.exec()
        if dlg.saved_id:
            self.changed = True
            self.refresh()
        return dlg

    def add_defect(self):
        """불량 등록 창을 신속대응 내용으로 채워 엶 — 저장하면 서로 연결 (관련 이슈가 있으면 이슈에도) (v6 qqToDefect · qqAfterDefect)."""
        from .defect_form import DefectForm
        dlg = DefectForm(self.db, self.writer, None, parent=self, notify=self.notify, preset=QF.defect_preset(self.db, self.rid), qrqc_id=self.rid)
        dlg.exec()
        if dlg.saved_any:                 # 연결이 거부돼도 불량은 저장됐을 수 있음 — 다시 그림
            self.changed = True
            self.refresh()
        if dlg.saved_id:
            if dlg.offer:
                did = dlg.saved_id
                self.offer(*dlg.offer, lambda: self.open_inv(did))
        return dlg

    def to_rca(self) -> bool:
        """'RCA로 넘기기' — 묻고, 저장하고, RCA 창을 엶."""
        from .rca_new import from_qrqc
        if self._dirty():
            QMessageBox.information(self, "RCA로 넘기기", "쓰던 항목이나 기록을 먼저 저장하거나 취소하세요. 저장한 내용만 RCA로 넘어갑니다.")
            return False
        if not from_qrqc(self, self.db, self.writer, self.rid, notify=self.notify, readonly_reason=self.readonly_reason):
            return False
        self._case_changed()
        return True

    def open_case(self, tab: str = ""):
        """넘긴 RCA 를 엶 (tab: 그 항목을 적는 탭)."""
        from .rca_case import open_case_window
        c = QR.case_of(self.db, self.db.by_id("qrqcs", self.rid))
        if not c:
            return None
        dlg = open_case_window(self, self.db, self.writer, c["id"], tab=tab, notify=self.notify, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self._case_changed()
        return dlg

    def _case_changed(self) -> None:
        self.changed = True
        self.refresh()

    def link_defects(self) -> bool:
        """이미 등록한 불량을 골라 이 신속대응에 연결."""
        from .link_def import link_defects
        ok = link_defects(self, self.db, self.writer, "qrqc", self.rid, notify=self.notify)
        if ok:
            self.changed = True
            self.refresh()
        return ok

    def offer(self, text: str, label: str, fn) -> None:
        self.offer_msg.setText(text)
        self.offer_msg.show()
        self.b_offer.setText(label)
        self._offer_fn = fn
        self.b_offer.show()
        self._offer_timer.start()

    def _offer_go(self):
        fn, self._offer_fn = self._offer_fn, None
        self.b_offer.hide()
        self.offer_msg.hide()
        self._offer_timer.stop()
        return fn() if fn else None

    def open_inv(self, did: str):
        from .inv import InvDialog
        if not self.db.by_id("defects", did):
            return None
        dlg = InvDialog(self.db, self.writer, did, focus="inv_farReq", parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.changed = True
            self.refresh()
        return dlg

    def open_issue(self):
        from .issue_form import open_issue
        r = self.db.by_id("qrqcs", self.rid) or {}
        dlg = open_issue(self, self.db, self.writer, r.get("issueId"), notify=self.notify, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.changed = True
            if self.db.by_id("qrqcs", self.rid):
                self.refresh()
            else:
                self.reject()
        return dlg

    def open_defect(self, did: str):
        from .defect_form import DefectForm
        dlg = DefectForm(self.db, self.writer, did, parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        dlg.exec()
        if dlg.saved_id:
            self.changed = True
        if self.db.by_id("qrqcs", self.rid):
            self.refresh()
        return dlg


def open_qrqc(parent, db: Db, writer, rid: str, notify=None, readonly_reason: str = "", crit: str = "", order=None) -> QrqcDialog | None:
    if not db.by_id("qrqcs", rid):
        return None
    dlg = QrqcDialog(db, writer, rid, parent=parent, notify=notify, readonly_reason=readonly_reason, crit=crit, order=order)
    dlg.exec()
    return dlg
