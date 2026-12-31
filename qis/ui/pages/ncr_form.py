"""NCR 발행 · 수정 창 — v6.1 editNcr 와 같은 탭 · 단계 화면 (발행 · 통보 / 협력사 회신 / 검증 · 종결 + 진행 기록).

칸 값 · 칸을 바꿀 때 함께 바뀌는 값 · 저장할 묶음은 qis/domain/ncr_form.py (v6.1 과 같음 — tests/test_ncr_form_golden.py).
진행 기록 탭은 불량의 진행 기록 창을 그대로 넣은 것이다. 기록은 할 때마다 바로 저장하고(기록만 바뀜),
다른 칸의 바꾼 값은 이 창의 '저장'에서만 저장한다 (v6 과 같음). 저장하지 않은 바꾼 값이 있으면 아래에 표시한다.
협력사 회신 화면의 대책서 평가 입력은 ncr_eval.py (평가는 창의 '저장'에서 함께 저장).
통보서 · 8D 출력은 ncr_print.py (v6 과 같은 HTML → PDF 파일).
첨부: 통보서 · 대책서 · 특채 문서 상자와 통보서 사진 고르기 (qis/ui/attach_box.py — 저장할 때 기록과 함께, v6 과 같은 모양).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt
from shiboken6 import isValid
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db, rules as R
from ...domain import contain as K
from ...domain import ica as I
from ...domain import ncr_form as F
from ...domain import ncr_list as NL
from ...domain.js import locale_num, num, or_
from ...domain.progress import sup_name
from ... import attach as A
from ...write.attach import FileOps
from ..attach_box import AttachBox, PhotoPicker
from ..attach_box import head as att_head
from ..rich import badge
from ..tables import RowTable
from .defect_form import DateField, save_changes
from .ncr_eval import EvalBox
from ..fit import fit_dialog
from ..grid import AutoGrid
from ..widgets import Combo, grow_text, need_text
from ..picker import part_picker
from ..theme import T
from ..gone import gone

TAB_KEYS = [k for k, _ in F.NCR_TABS]


class NcrDialog(QDialog):
    def __init__(self, db: Db, writer, nid: str | None = None, parent=None, notify: Callable[[str], None] | None = None,
                 readonly_reason: str = "", preset: dict | None = None, mode: str | None = None, form: F.NcrForm | None = None):
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.ro = writer is None
        self.f = form or F.open_ncr(db, nid, preset, mode)
        self.nid = self.f.nid
        self.saved_id: str | None = None
        self.reopen = ""                     # 닫은 뒤 다시 열 화면 (재대책 요청 → 회신)
        self.follow: tuple | None = None     # 종결 뒤 안내 단추 ('defect' · 'issue', id, 단추 글) — 목록이 띄움 (v6 ncrAfterClose)
        self.changed = False                 # 무엇이든 저장했는지 (닫은 뒤 목록을 다시 그리려고)
        self._ready = False
        self.w: dict[str, QWidget] = {}
        self.lab: dict[str, QLabel] = {}
        fit_dialog(self, 1040, 860, "ncr_form")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        self.track = QHBoxLayout()
        self._track_key = None               # 지금 단계 막대에 보이는 것
        v.addLayout(self.track)
        self.banner = QLabel(wordWrap=True)
        self.banner.setTextFormat(Qt.RichText)
        v.addWidget(self.banner)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)
        self.pages: dict[str, QWidget] = {}
        self.docbox: dict[str, AttachBox] = {}       # 첨부 상자 (noticeDocs · replyDocs · concDocs)
        for k, lab in F.NCR_TABS:
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            inner = QWidget()
            sc.setWidget(inner)
            self.pages[k] = inner
            self.tabs.addTab(sc, lab)
        self._build_a()
        self._build_n()
        self._build_t()
        self._build_r()
        self._build_b()
        self._build_c()
        self._build_d()
        from .ncr_actions import Actions
        self.actions = Actions(self, db, writer, self.notify, lambda: None)
        foot = QHBoxLayout()
        self.b_del = QPushButton("삭제", objectName="danger")
        self.b_del.clicked.connect(self.delete)
        foot.addWidget(self.b_del)
        self.b_rca = QPushButton("RCA 요청")
        self.b_rca.clicked.connect(self.rca)
        foot.addWidget(self.b_rca)
        self.b_force = QPushButton(R.FORCED)
        self.b_force.clicked.connect(self.force)
        foot.addWidget(self.b_force)
        self.dirty = QLabel("", objectName="muted")
        foot.addWidget(self.dirty, 1)
        self.b_8d = QPushButton("8D 출력", toolTip="8D 보고서를 PDF 파일로 저장 (저장하지 않은 바꾼 값이 있으면 먼저 저장)")
        self.b_8d.clicked.connect(self.print_8d)
        foot.addWidget(self.b_8d)
        from .. import nav
        self.b_hist = QPushButton(nav.LABEL, toolTip=nav.TIP)      # v6 ncrFoot: 회신 화면이 아니면 (A3 는 진행 현황의 전체 이력에서, 건 종결 뒤)
        self.b_hist.clicked.connect(self.open_hist)
        foot.addWidget(self.b_hist)
        self.b_cancel = QPushButton("취소")
        self.b_cancel.clicked.connect(self.reject)
        foot.addWidget(self.b_cancel)
        self.b_notice = QPushButton("통보서 출력" if self.ro else "저장 후 통보서 출력" if self.nid else "발행 후 통보서 출력",
                                    toolTip="부적합 통보서를 PDF 파일로 저장")
        self.b_notice.clicked.connect(self.print_notice)
        foot.addWidget(self.b_notice)
        self.b_save = QPushButton("저장" if self.nid else "발행", objectName="primary")
        self.b_save.clicked.connect(self.save)
        self.b_save.setVisible(not self.ro)
        foot.addWidget(self.b_save)
        v.addLayout(foot)
        self._load()
        self.set_mode(self.f.mode)
        self._ready = True

    # ---- 칸 만들기 ----
    def _grid(self, k: str) -> AutoGrid:
        """칸 묶음 — v6 `.fg` (칸 190 이상으로 자동 열). 3열을 다 쓰던 칸은 한 줄 전체."""
        lay = self.pages[k].layout()
        if lay is None:
            lay = QVBoxLayout(self.pages[k])
        g = AutoGrid(full_at=3)
        lay.addLayout(g)
        return g

    def _page(self, k: str) -> QVBoxLayout:
        lay = self.pages[k].layout()
        return lay if lay is not None else QVBoxLayout(self.pages[k])

    def _field(self, key: str) -> QWidget:
        kind = F.KINDS[key]
        if kind == "select":
            w = Combo()
            for val in self.f.lists[key]:
                if key == "basis" and val == "공정 감사" and self.f.values[key] != val:
                    continue                     # 심사 지적은 '협력사 심사 · 평가' 메뉴에 따로 기록 (이미 이 근거로 발행한 NCR 은 그대로 보임)
                lab = (sup_name(self.db, val) or "-") if key == "supplierId" else (val or "-" if key != "notifyMethod" else val)
                w.addItem(lab, val)
            w.activated.connect(lambda _=0, key=key, w=w: self.set(key, w.currentData()))
        elif kind == "date":
            w = DateField("")
            w.dateChanged.connect(lambda _d, key=key, w=w: self.set(key, w.iso()))
        elif kind == "area":
            w = QPlainTextEdit()
            grow_text(w, 64)          # 글에 맞춰 자람 (마감 2)
            w.textChanged.connect(lambda key=key, w=w: self.set(key, w.toPlainText(), reload=False))
        else:
            w = QLineEdit()
            if kind in ("number", "month"):      # 다 쓴 뒤에 정리 (쓰는 중에 지우지 않게)
                w.editingFinished.connect(lambda key=key, w=w: self.set(key, w.text()))
            else:
                w.textEdited.connect(lambda t, key=key: self.set(key, t))
            if key == "partNo":                  # 번호 · 품명 · 협력사로 찾는 목록 (v6 data-combo="parts")
                w.setPlaceholderText("번호·품명·협력사로 검색")
                self.pick = part_picker(w, self.db)
                self.pick.picked.connect(lambda t, key=key: self.set(key, t))
        w.setEnabled(not self.ro)
        self.w[key] = w
        return w

    def _put(self, g: AutoGrid, row: int, col: int, label: str, key: str, span: int = 1) -> None:
        lab = QLabel(label, objectName="muted")
        self.lab[key] = lab
        g.add(lab, self._field(key), span=span, at=(row, col))

    def _build_a(self):
        g = self._grid("a")
        for i, (lab, key) in enumerate([("NCR 번호 (비우면 저장 때 자동)", "no"), ("발행일 *", "issueDate"), ("협력사 *", "supplierId"), ("담당자", "owner"),
                                        ("품번", "partNo"), ("품명", "partName")]):
            self._put(g, i // 3, i % 3, lab, key)
        self._put(g, 2, 0, "제목", "title", 3)
        self._put(g, 3, 0, "재발 — 이전 NCR 번호", "repeatOf")
        self.rep = QLabel("", objectName="muted", wordWrap=True)
        g.addWidget(self.rep, 3, 1)
        self.rep_btn = QPushButton("재발로 연결")
        self.rep_btn.clicked.connect(self._rep_link)
        g.addWidget(self.rep_btn, 3, 2)
        self._put(g, 4, 0, "발행 근거", "basis")
        self.basis_hint = QLabel("", objectName="muted", wordWrap=True)
        g.addWidget(self.basis_hint, 4, 1, 1, 2)
        self.audit = QWidget()
        ga = AutoGrid(self.audit, full_at=3)
        ga.setContentsMargins(0, 0, 0, 0)
        self._put(ga, 0, 0, "감사일", "auditDate")
        self._put(ga, 0, 1, "감사 구분", "auditType")
        self._put(ga, 0, 2, "감사 번호 · 보고서", "auditRef")
        self._put(ga, 1, 0, "지적 내용", "finding", 3)
        g.addWidget(self.audit, 5, 0, 1, 3)
        self.ppm = QWidget()
        gp = AutoGrid(self.ppm, full_at=4)
        gp.setContentsMargins(0, 0, 0, 0)
        for i, (lab, key) in enumerate([("대상 기간 시작 (YYYY-MM)", "ppmFrom"), ("대상 기간 끝 (YYYY-MM)", "ppmTo"), ("기간 PPM 실적", "ppmVal"),
                                        ("목표 PPM", "ppmTarget")]):
            self._put(gp, 0, i, lab, key)
        self._put(gp, 1, 0, "월별 실적", "ppmDetail", 3)
        pb = QPushButton("입고 · 불량 실적에서 계산")
        pb.clicked.connect(self._ppm_fill)
        pb.setEnabled(not self.ro)
        gp.addWidget(pb, 1, 3)
        g.addWidget(self.ppm, 6, 0, 1, 3)
        # 대응 수준 · 회신 기한 · 연결 불량
        g2 = self._grid("a")
        g2.addWidget(QLabel("<b>대응 수준 · 회신 기한</b>"), 0, 0, 1, 3)
        self._put(g2, 1, 0, "요구 회신 유형 (대응 수준)", "reqType")
        self._put(g2, 1, 1, "현장 감사", "siteAudit")
        self.rt_warn = QLabel("", wordWrap=True)
        g2.addWidget(self.rt_warn, 2, 0, 1, 3)
        self._put(g2, 3, 0, "대책 요청일", "requestDate")
        self._put(g2, 3, 1, "회신 기한", "dueDate")
        lay = self._page("a")
        lay.addWidget(QLabel("<b>연결된 불량</b>  —  발행 근거가 ‘불량’이면 1건 이상 필요합니다"))
        self.links = QTableWidget(0, 6)
        self.links.setHorizontalHeaderLabels(["발생일", "부품", "유형", "수량", "심각도", ""])
        self.links.verticalHeader().hide()
        self.links.setEditTriggers(QTableWidget.NoEditTriggers)
        self.links.setFixedHeight(150)
        lay.addWidget(self.links)
        row = QHBoxLayout()
        self.cand = Combo()
        row.addWidget(self.cand, 1)
        self.add_btn = QPushButton("추가")
        self.add_btn.clicked.connect(self._add_link)
        row.addWidget(self.add_btn)
        lay.addLayout(row)
        lay.addStretch(1)

    def _build_n(self):
        g = self._grid("n")
        g.addWidget(QLabel("<b>부적합 통보서 내용</b> — 협력사 송부용 통보서 양식에 들어갑니다"), 0, 0, 1, 3)
        for i, (lab, key) in enumerate([("수신 담당자 (Name)", "supAttn"), ("수신 부서 (Department)", "supDept"), ("Project", "project"),
                                        ("Incoming Date (입고일)", "recvDate"), ("Lot No.", "lotNo"), ("Lot Size", "lotQty"),
                                        ("Defect Q'ty / Sample Size", "defectQtyText")]):
            self._put(g, 1 + i // 3, i % 3, lab, key)
        self.w["lotQty"].editingFinished.connect(lambda: self.set("lotQty", F.fmt_qty_txt(self.w["lotQty"].text())))
        for i, (lab, key) in enumerate([("Specification (도면사양)", "spec"), ("Actual (실제)", "actual"), ("Defect Description (불량 내용 서술)", "defectDesc"),
                                        ("Supplied part Situation (공급품 현황)", "supplySit")]):
            self._put(g, 4 + i, 0, lab, key, 3)
        lay = self._page("n")
        lay.addWidget(QLabel("Inventory Check (재고 현황)", objectName="muted"))
        self.stock = RowTable(self.f.stock, [("loc", "구분", "text"), ("stocked", "Quantity Stocked (재고보유수량)", "text"),
                                             ("ng", "Check Quality (확인된 불량수량)", "text")],
                              new_row=lambda: {"loc": "", "stocked": "", "ng": ""}, on_change=self._other, readonly=self.ro, height=120)
        lay.addWidget(self.stock)
        g2 = self._grid("n")
        self._put(g2, 0, 0, "Remark (요구사항) — 비우면 기본 문구로 출력", "requirements", 2)
        rb = QPushButton("기본 문구 넣기")
        rb.clicked.connect(self._fill_req)
        rb.setEnabled(not self.ro)
        g2.addWidget(rb, 0, 2)
        lay.addWidget(att_head("통보서에 넣을 사진", "(연결된 불량의 사진 · 체크 해제하면 제외)"))
        self.ph_host = QVBoxLayout()
        lay.addLayout(self.ph_host)
        self.picker: PhotoPicker | None = None
        self._new_id: str | None = None     # 새 NCR 이 저장되지 못한 뒤 다시 저장할 때 같은 id 로 — 두 건이 생기지 않게
        self._pick_ids: list | None = None
        lay.addStretch(1)

    def _doc_box(self, lay, key: str, add: str, max_mb: float, accept: str, field: str) -> AttachBox:
        """NCR 첨부 파일 상자 (v6 dkInit · concInit) — 모든 파일을 문서로. 저장할 때 기록과 함께."""
        b = AttachBox(self.db, self.f.docs.get(field) or [], editable=not self.ro, mode="doc", add_label=add, max_mb=max_mb, accept=accept,
                      notify=lambda m: QMessageBox.information(self, "첨부", m))
        b.changed.connect(lambda k=key: self._doc_changed(k))
        self.docbox[field] = b
        lay.addWidget(b)
        return b

    def _build_t(self):
        g = self._grid("t")
        g.addWidget(QLabel("<b>협력사 통보</b> — 통보일을 넣으면 대책 요청일 · 회신 기한이 통보일 기준으로 맞춰집니다"), 0, 0, 1, 3)
        self._put(g, 1, 0, "통보 여부", "notifyYN")
        self._put(g, 1, 1, "통보일", "notifyDate")
        self._put(g, 1, 2, "통보 방법", "notifyMethod")
        lay = self._page("t")
        lay.addWidget(QLabel("순서: 발행 정보 → 통보서 내용 → 창 아래 ‘저장 후 통보서 출력’으로 통보서를 보냄 → 여기에 통보일 · 방법을 기록하고 보낸 파일을 첨부",
                             objectName="muted", wordWrap=True))
        lay.addWidget(QLabel("발송한 통보서 파일 — 보낸 PDF · 메일(.msg) · 엑셀 등 (파일당 20MB, 끌어다 놓아도 됨)", objectName="muted"))
        self._doc_box(lay, "notice", "+ 발송한 통보서 첨부", A.DOC_MB, A.RD_ACCEPT, "noticeDocs")
        lay.addStretch(1)

    def _build_r(self):
        g = self._grid("r")
        g.addWidget(QLabel("<b>대책서 회신 · 판정</b>"), 0, 0, 1, 3)
        self.resub = QLabel("", wordWrap=True)
        g.addWidget(self.resub, 1, 0, 1, 3)
        self._put(g, 2, 0, "대책서 회신일", "replyDate")
        self._put(g, 2, 1, "대책 타당성", "validity")
        rw = QWidget()
        rl = QVBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(att_head("협력사 대책서 파일", "— 받은 8D · 간이 대책서 원본 (PDF · PPT · Excel · Word · 이미지, 파일당 20MB) · 끌어다 놓아도 됩니다"))
        self._doc_box(rl, "reply", "+ 대책서 파일 첨부", A.DOC_MB, A.RD_ACCEPT, "replyDocs")
        g.addWidget(rw, 3, 0, 1, 3)
        self.d8_title = QLabel("<b>협력사 대책서 (8D) 회신 내용</b>")
        g.addWidget(self.d8_title, 30, 0, 1, 3)
        self.d8_lab = {}
        for i, (key, lab) in enumerate(F.D8):
            box = QVBoxLayout()
            ql = QLabel(lab, objectName="muted")
            self.d8_lab[key] = ql
            box.addWidget(ql)
            box.addWidget(self._field(key))
            holder = QWidget()
            holder.setLayout(box)
            self.d8_lab[key + "_w"] = holder
            g.addWidget(holder, 31 + i, 0, 1, 3)
        lay = self._page("r")
        lay.addWidget(QLabel(f"<b>대책서 평가 (점검 기준·점수)</b> <span style='font-size:12px;color:{T['sub']}'>— 항목별 미흡/부분/충족 → 총점·판정 자동</span>"))
        self.evalbox = EvalBox(self.db, self.f, self._other, readonly=self.ro)
        lay.addWidget(self.evalbox)
        lay.addStretch(1)

    def _build_b(self):
        g = self._grid("b")
        g.addWidget(QLabel(f"<b>D3 봉쇄 회신</b> — 대책 요청 후 {or_(num(self.db.settings.get('d3Days')), 1)}일 안에 선별 · 봉쇄 결과를 먼저 회신"), 0, 0, 1, 3)
        self._put(g, 1, 0, "봉쇄 회신 기한", "d3Due")
        self._put(g, 1, 1, "봉쇄 회신일", "d3Date")
        self._put(g, 2, 0, "클린 포인트 (첫 양품 LOT / 납품일)", "cleanPoint")
        self._put(g, 2, 1, "양품 식별 표시", "cleanMark")
        lay = self._page("b")
        lay.addWidget(QLabel("봉쇄 · 재고 처리 — 재고 위치별 선별 결과", objectName="muted"))
        self.contain = RowTable(self.f.contain, [("loc", "위치", "text"), ("target", "대상 (EA)", "text"), ("sorted", "선별 (EA)", "text"),
                                                 ("ng", "불량 (EA)", "text"), ("act", "처리", "choice", [(a, a or "-") for a in K.CT_ACT]),
                                                 ("done", "완료일", "date")],
                                new_row=lambda: K.ct_row({}), add_label="+ 위치 추가", on_change=self._other, readonly=self.ro)
        lay.addWidget(self.contain)
        lay.addStretch(1)

    def _build_c(self):
        g = self._grid("c")
        g.addWidget(QLabel("<b>유효성 검증</b>"), 0, 0, 1, 3)
        self.vf_info = QLabel("단순 통보는 유효성 검증이 필요 없습니다. 협력사에 통보하면 종결합니다. 같은 불량이 재발했을 때만 검증일과 결과 ‘무효(재발)’을 입력하세요.",
                              wordWrap=True)
        g.addWidget(self.vf_info, 1, 0, 1, 3)
        self.rework_box = QWidget()
        rh = QHBoxLayout(self.rework_box)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.addWidget(QLabel("검증 결과 <b>무효(재발)</b> — 대책이 효과가 없었습니다. 이번 검증 기록은 이력으로 남습니다.", wordWrap=True), 1)
        self.b_rework = QPushButton("재대책 요청")
        self.b_rework.clicked.connect(self.rework)
        rh.addWidget(self.b_rework)
        g.addWidget(self.rework_box, 4, 0, 1, 3)
        self.vf_hist = QLabel("", objectName="muted", wordWrap=True)
        g.addWidget(self.vf_hist, 5, 0, 1, 3)
        self._put(g, 2, 0, f"유효성 검증 기한 (승인+{self.db.settings.get('verifyDays')}일)", "verifyDue")
        self._put(g, 2, 1, "유효성 검증일", "verifyDate")
        self._put(g, 2, 2, "검증 결과", "verifyResult")
        self._put(g, 3, 0, "특채 여부", "concession")
        self._put(g, 3, 1, "협력사 평가 감점 (점)", "penalty")
        lay = self._page("c")
        self.conc_wrap = QWidget()          # v6 concWrap — 특채 '없음' 이면 숨김
        cl = QVBoxLayout(self.conc_wrap)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(att_head("특채 신청서 · 고객 승인 문서", "(PDF · 이미지 · 엑셀 · 워드 등 · 끌어다 놓기 가능)"))
        self._doc_box(cl, "conc", "+ 문서 첨부", A.CONC_MB, "", "concDocs")
        lay.addWidget(self.conc_wrap)
        lay.addWidget(QLabel("유효성 검증 LOT — 대책 적용 후 입고 LOT 별 결과", objectName="muted"))
        self.lots = RowTable(self.f.vlots, [("lot", "LOT No.", "text"), ("date", "입고일", "date"), ("insp", "검사 (EA)", "text"),
                                            ("ng", "불량 (EA)", "text"), ("_v", "판정", "view", lambda r: I.vlot_verdict(r) or "-")],
                             new_row=lambda: {"lot": "", "date": "", "insp": "", "ng": ""}, note=lambda: I.vlot_note(self.db, self.f.vlots),
                             on_change=self._other, readonly=self.ro, height=130)
        lay.addWidget(self.lots)
        lay.addStretch(1)

    def _build_d(self):
        lay = self._page("d")
        from .logbook import LogDialog
        if self.nid:
            self.logw = LogDialog(self.db, self.writer, self.nid, parent=self, notify=self._log_saved, kind="ncr", scroll=False)
        else:                               # 새 NCR — 기록은 창을 저장(발행)할 때 함께 저장 (v6 과 같음)
            self.logw = LogDialog(self.db, None if self.ro else self.writer, None, parent=self, kind="ncr", book=self.f.book,
                                  on_deferred=self._other, scroll=False)
            self.logw.ro = self.ro
        self.logw.setWindowFlags(Qt.Widget)
        self.logw.b_close.hide()             # 창 안에 넣은 것 — 닫기는 NCR 창이 함
        lay.addWidget(self.logw)

    # ---- 값 ↔ 화면 ----
    def set(self, key: str, value, reload: bool = True) -> None:
        if not self._ready or self._loading:
            return
        F.set_value(self.db, self.f, key, value if value is not None else "")
        self._refresh(reload_fields=reload)

    _loading = False

    def _load(self) -> None:
        """f.values → 칸 (신호 없이)."""
        self._loading = True
        try:
            for key, w in self.w.items():
                val = self.f.values.get(key, "")
                if isinstance(w, QComboBox):
                    w.setCurrentIndex(max(0, w.findData(val)))
                elif isinstance(w, DateField):
                    if w.iso() != val:
                        w.set_iso(val)
                elif isinstance(w, QPlainTextEdit):
                    if w.toPlainText() != val:
                        w.setPlainText(val)
                elif w.text() != val:
                    w.setText(val)
                w.setEnabled(not self.ro and key not in self.f.disabled)
        finally:
            self._loading = False
        self._refresh(reload_fields=False)

    def _refresh(self, reload_fields: bool = True) -> None:
        if reload_fields:
            self._load()
            return
        f, db = self.f, self.db
        info = f.values["reqType"] == "단순 통보"
        simple = f.values["reqType"] == "간이 대책서"
        self.audit.setVisible(f.values["basis"] == "공정 감사")
        self.ppm.setVisible(f.values["basis"] == "PPM 초과")
        self.basis_hint.setText(F.basis_hint(f))
        txt, rep = F.rep_hint(db, f)
        self.rep.setText(txt)
        self._rep_no = rep
        self.rep_btn.setVisible(bool(rep) and not self.ro)
        rec = f.sev and f.sev.get("resp")
        self.rt_warn.setText(f"권장 대응은 <b>{rec}</b>인데 <b>{escape(f.values['reqType'])}</b>로 바꿨습니다. 사유를 Remark나 비고에 남겨 두세요."
                             if rec and rec != f.values["reqType"] else "")
        for k in ("replyDate", "validity"):            # 단순 통보는 회신 · 평가가 없음
            self.w[k].setVisible(not info)
            self.lab[k].setVisible(not info)
        self.d8_title.setVisible(not info)
        self.d8_title.setText("<b>협력사 간이 대책서 회신 내용</b>" if simple else "<b>협력사 대책서 (8D) 회신 내용</b>")
        for key, lab in F.D8:
            self.d8_lab[key + "_w"].setVisible(not info and (not simple or key in F.D8_SIMPLE))
            self.d8_lab[key].setText(F.D8_SIMPLE[key] if simple and key in F.D8_SIMPLE else lab)
        self.vf_info.setVisible(info)
        self.w["verifyDue"].setVisible(not info)
        self.lab["verifyDue"].setVisible(not info)
        old = db.by_id("ncrs", f.nid) if f.nid else None
        self.resub.setText(f"보완 대책서 재회신 접수 <b>{escape(str(old['resubPending'].get('date') or ''))}</b> — 재제출 평가를 마치고 저장하면 결과가 반영됩니다."
                           if old and isinstance(old.get("resubPending"), dict) else "")
        self.evalbox.render()
        self._links()
        self._attach_refresh()
        self._banner()
        self._track()
        self.dirty.setText("저장하지 않은 바꾼 값이 있습니다 — 진행 기록과 달리 다른 칸은 '저장'을 눌러야 저장됩니다" if f.other else "")
        rec = db.by_id("ncrs", f.nid) if f.nid else None
        self.rework_box.setVisible(bool(rec) and R.vf_ng(rec.get("verifyResult")) and not R.ncr_forced(rec) and not self.ro)       # v6: 연 때의 기록 기준
        hist = (rec or {}).get("verifyHist") or []
        self.vf_hist.setText("이전 검증 이력: " + " · ".join(f"{i + 1}차 {h.get('date') or ''} {h.get('result') or ''}" for i, h in enumerate(hist)) if hist else "")
        self.b_del.setVisible(bool(f.nid) and f.mode == "issue" and not self.ro)
        self.b_rca.setVisible(bool(f.nid))
        from ...domain import ncr_actions as NA
        undo = bool(f.nid) and NA.can_unforce(db, f.nid)
        self.b_force.setText("강제 종결 취소" if undo else R.FORCED)
        self.b_force.setToolTip("" if undo else "협력사 대응이 되지 않는 NCR 을 사유를 남기고 종결합니다")
        self.b_force.setVisible(bool(f.nid) and not self.ro and (undo or NA.can_force(db, f.nid)))
        self.b_8d.setVisible(bool(f.nid) and f.mode == "verify")                       # v6 ncrFoot: 8D 출력은 검증 · 종결 화면
        from .. import nav
        self.b_hist.setVisible(bool(f.nid) and f.mode != "reply" and nav.available())
        self.b_notice.setVisible(f.mode == "issue" and (not self.ro or bool(f.nid)))     # 통보서는 발행 · 통보 화면 (보기 전용은 저장 없이)
        if f.nid:
            from ...domain.ncr_actions import rca_label
            self.b_rca.setText(rca_label(db, f.nid))
        title = f"NCR {f.values['no'] or ''} — {F.NCR_MODES[f.mode]['t']}" if f.nid else "NCR 발행"
        self.setWindowTitle(title + (" (보기 전용)" if self.ro else ""))

    def _banner(self) -> None:
        f, bits = self.f, []
        if f.sev:
            sv = f.sev
            bits.append(f"연결 불량 심각도 {badge(sv['grade'], 'sv' + sv['grade'])} {sv['score']}점"
                        + (f" (강제 A: {escape(', '.join(sv['forced']))})" if sv["forced"] else "")
                        + (f" (수동 조정: {escape(str(sv['reason']))})" if sv["overridden"] else "") + f" → 권장 대응 <b>{sv['resp']}</b>")
        far = f.far
        if far and far.get("reqDate"):
            n = {"far": far}
            st = R.far_state(self.db, n)
            parts = [f"요청 {far.get('reqDate')}", f"회신 {far['replyDate']}" if far.get("replyDate") else (f"회신 기한 {far['due']}" if far.get("due") else ""),
                     f"협력사 분석 판정: {far['verdict']}" if far.get("verdict") else "", f"당사 검토: {far['review']}" if far.get("review") else ""]
            bits.append((badge(f"FAR {st}", NL.FAR_CLS.get(st, "inf")) if st else "<b>FAR</b>") + " " + escape(" · ".join(x for x in parts if x))
                        + ("" if far.get("src") and self.db.by_id("defects", far["src"]) else " (연결 불량이 없는 NCR — 읽기만 됩니다)"))
        if f.nid:
            n = self.db.by_id("ncrs", f.nid) or {}
            fc = n.get("forceClose")
            if R.ncr_forced(n):
                bits.append(badge(R.FORCED, "mut") + " " + escape(" · ".join(str(x) for x in (fc.get("date"), fc.get("reason"), fc.get("text")) if x)))
            elif R.ncr_status(n) == "종결":
                bits.append(badge("종결", "ok"))
            elif R.ncr_esc(self.db, n):
                bits.append(badge("에스컬레이션", "bad") + f" 대책서 보완요청·반려·검증 무효가 {R.ncr_rejects(self.db, n)}회입니다. 현장 감사나 상위 보고를 검토하세요.")
        self.banner.setText("<br>".join(bits))
        self.banner.setVisible(bool(bits))

    def _track(self) -> None:
        """단계 막대. 보이는 것이 같으면 그대로 둠 — 글자를 칠 때마다 (_other) 지우고 다시 만들면 막대가 잠깐 없어져
        아래 탭이 커졌다 줄고, 굴림 위치가 막대 높이만큼 위로 밀려 쓰던 칸 (대책서 평가의 종합 의견) 이 화면 밖으로 나감."""
        n = {**(self.db.by_id("ncrs", self.f.nid) or {}), "reqType": self.f.values["reqType"]} if self.f.nid else None
        steps = [(x["l"], NL.step_text(self.db, x), bool(x["late"])) for x in NL.ncr_steps(self.db, n)["S"]] if n else []
        key = (self.f.mode, steps)
        if key == self._track_key:
            return
        self._track_key = key
        while self.track.count():
            it = self.track.takeAt(0)
            w = it.widget()
            if w:                          # 숨기고 떼어 낸 뒤 지움 (지워지기 전까지 (0,0) 에 잠깐 보이지 않게)
                w.hide()
                w.setParent(None)
                gone(w)
        for lab, txt, late in steps:
            b = QPushButton(f"{lab}\n{txt}")
            b.setCheckable(True)
            go = F.NCR_STEP_GO.get(lab, ("issue", "a"))
            b.setChecked(go[0] == self.f.mode)
            if late:
                b.setStyleSheet(f"color:{T['red']};font-weight:600")
            b.clicked.connect(lambda _=False, go=go: self.set_mode(go[0], go[1]))
            self.track.addWidget(b)

    def _links(self) -> None:
        f, db = self.f, self.db
        ds = [d for d in (db.by_id("defects", i) for i in f.links) if d]
        t = self.links
        t.setRowCount(len(ds))
        for i, d in enumerate(ds):
            sv = R.sev_of(db, d)
            for c, val in enumerate([d.get("date"), f"{or_(d.get('partNo'), '')} {or_(d.get('partName'), '')}", d.get("type"),
                                     f"{locale_num(num(d.get('qty')))}개", f"{sv['grade']} {sv['score']}"]):
                t.setItem(i, c, QTableWidgetItem(str(or_(val, ""))))
            b = QPushButton("해제")
            b.setEnabled(not self.ro)
            b.clicked.connect(lambda _=False, did=d.get("id"): self.unlink(did))
            t.setCellWidget(i, 5, b)
        cands = F.link_candidates(db, f)
        self.cand.clear()
        if cands:
            self.cand.addItem(f"— 불량 추가 연결 (같은 협력사, NCR 미연결 {len(cands)}건) — 눌러서 고르세요", "")
        else:                                         # 고를 것이 없으면 그렇다고 알림 (빈 목록이 고장처럼 보이지 않게)
            self.cand.addItem("— 연결할 불량 없음 (같은 협력사이면서 다른 NCR 에 묶이지 않은 불량이 없습니다) —"
                              if f.values["supplierId"] else "— 연결할 불량 없음 (NCR 에 묶이지 않은 불량이 없습니다) —", "")
        for d in cands:
            self.cand.addItem(f"{d.get('date') or ''} · {or_(d.get('partNo'), '')} {or_(d.get('partName'), '')} · {or_(d.get('type'), '')} · "
                              f"{locale_num(num(d.get('qty')))}개", d.get("id"))
        self.cand.setEnabled(not self.ro and bool(cands))
        self.add_btn.setEnabled(not self.ro and bool(cands))

    def _attach_refresh(self) -> None:
        """특채 문서 칸 (v6 concShow · renderConc) · 통보서 사진 고르기 (v6 renderNcrPhotos — 연결 불량이 바뀌면 다시)."""
        f = self.f
        self.conc_wrap.setVisible(f.values.get("concession") != "없음")
        cb = self.docbox["concDocs"]
        cb.set_extra("특채 승인으로 표시했지만 승인 문서가 없습니다. 특채 신청서나 고객 승인 문서를 첨부하세요."
                     if f.values.get("concession") == "특채 승인" and not cb.items else "")
        ids = [p for i in f.links for p in ((self.db.by_id("defects", i) or {}).get("photos") or [])]
        if ids == self._pick_ids:
            return
        self._pick_ids = ids
        if self.picker is not None:
            self.picker.setParent(None)
            gone(self.picker)
        self.picker = PhotoPicker(self.db, ids, f.excl, editable=not self.ro,
                                  empty="연결된 불량에 사진이 없습니다. 불량 기록에 사진을 첨부하면 여기에 나타납니다.")
        self.picker.excl = f.excl                     # 같은 목록 (고르면 바로 f.excl)
        self.picker.changed.connect(self._other)
        self.ph_host.addWidget(self.picker)

    def _doc_changed(self, k: str) -> None:
        """v6 dkAdd · dkRemove — 바뀐 값 표시. 새 파일을 붙였는데 날짜가 비어 있으면 오늘로 (고칠 수 있음)."""
        b = self.docbox[{"notice": "noticeDocs", "reply": "replyDocs", "conc": "concDocs"}[k]]
        if self._ready and b.new_recs():
            if k == "notice" and not self.f.values.get("notifyDate"):
                self.set("notifyDate", self.db.today)
                self.notify("통보일을 오늘로 넣었습니다 (통보 완료) — 실제 보낸 날짜로 고칠 수 있습니다")
            elif k == "reply" and not self.f.values.get("replyDate"):
                self.set("replyDate", self.db.today)
                self.notify("대책서 회신일을 오늘로 넣었습니다 — 실제 받은 날짜로 고칠 수 있습니다")
        self._other()

    def set_mode(self, m: str, tab: str | None = None) -> None:
        if m == "reply" and self.f.values["reqType"] == "단순 통보":
            m = "issue"
        self.f.mode = m if m in F.NCR_MODES else "issue"
        self._track_key = None               # 누른 단추가 켜짐 · 꺼짐이 바뀌어 있으므로 막대를 다시 그림
        tabs = F.tabs_of(self.f)
        for i, k in enumerate(TAB_KEYS):
            self.tabs.setTabVisible(i, k in tabs)
        self.tabs.setCurrentIndex(TAB_KEYS.index(tab if tab in tabs else tabs[0]))
        self._refresh(reload_fields=False)

    def go_tab(self, k: str) -> None:
        """다른 화면의 칸으로 가야 하면 화면부터 바꿈 (저장 확인에 걸린 칸)."""
        if k not in F.tabs_of(self.f):
            m = next((x for x, M in F.NCR_MODES.items() if k in M["tabs"]), "issue")
            self.set_mode(m, k)
        else:
            self.tabs.setCurrentIndex(TAB_KEYS.index(k))

    # ---- 단추 ----
    def _other(self) -> None:
        if self._ready:
            self.f.other = True
            self._refresh(reload_fields=False)

    def _rep_link(self) -> None:
        if self._rep_no:
            self.set("repeatOf", self._rep_no)

    def _ppm_fill(self) -> None:
        msg = F.ppm_fill(self.db, self.f)
        self._load()
        self.notify(msg)

    def _fill_req(self) -> None:
        F.fill_req(self.db, self.f)
        self._load()

    def _add_link(self) -> None:
        did = self.cand.currentData()
        if not did:
            self.notify("목록을 눌러 연결할 불량을 먼저 고른 뒤 '추가'를 누르세요")
            self.cand.showPopup()
            return
        F.add_link(self.f, did)
        self._refresh(reload_fields=False)
        self.notify("불량을 연결했습니다 — 창에서 '저장'을 눌러야 반영됩니다")

    def unlink(self, did: str) -> None:
        d = self.db.by_id("defects", did) or {}
        q = f"불량 연결을 해제할까요?\n\n{d.get('date') or ''} · {or_(d.get('partNo'), '')} {or_(d.get('partName'), '')} · {num(d.get('qty'))}개\n\n" \
            "불량 기록 자체는 삭제되지 않습니다. NCR 창에서 저장해야 반영됩니다."
        if QMessageBox.question(self, "연결 해제", q) == QMessageBox.Yes:
            F.unlink(self.f, did)
            self._refresh(reload_fields=False)

    def _log_saved(self, msg: str) -> None:
        """진행 기록을 바로 저장함 — 기록만 저장됐고 다른 칸의 바꾼 값은 그대로 남음 (v6 tlPersist)."""
        self.changed = True
        self.notify(msg)
        self._refresh(reload_fields=False)

    # ---- 삭제 · 재대책 · RCA (v6 delNcr · ncrRework · czFromNcr) ----
    def dirty_now(self) -> bool:
        """v6 mfDirty 와 같게: 다른 칸의 바꾼 값(tl.other), 쓰던 기록(tlDraftHas — 내용 · 결과 · 상대방), 고치는 중인 기록(tl.edit)."""
        lw = self.logw
        return bool(self.f.other or (lw is not None and (lw.draft() is not None or lw.editing())))

    def _leave_ok(self) -> bool:
        """저장하지 않은 바꾼 값이 있으면 버리고 갈지 물음."""
        if not self.dirty_now():
            return True
        return QMessageBox.question(self, "저장하지 않은 변경이 있습니다", "먼저 저장하려면 '아니요'를 누른 뒤 저장하세요. 저장하지 않고 계속할까요?") == QMessageBox.Yes

    def delete(self) -> bool:
        if self.ro or not self.f.nid:
            return False
        if self.actions.delete(self.f.nid):
            self.changed = True
            self.accept()
            return True
        return False

    def rework(self) -> bool:
        if self.ro or not self.f.nid or not self._leave_ok():
            return False
        if self.actions.rework(self.f.nid):
            self.changed, self.saved_id, self.reopen = True, self.f.nid, "reply"
            self.accept()
            return True
        return False

    def force(self) -> bool:
        """강제 종결 · 강제 종결 취소."""
        from ...domain.ncr_actions import can_unforce
        if self.ro or not self.f.nid or not self._leave_ok():
            return False
        fn = self.actions.unforce if can_unforce(self.db, self.f.nid) else self.actions.force
        if fn(self.f.nid):
            self.changed, self.saved_id = True, self.f.nid
            self.accept()
            return True
        return False

    def rca(self) -> str:
        if not self.f.nid:
            return ""
        k = self.actions.rca(self.f.nid)
        if k in ("link", "new") and self.db.by_id("ncrs", self.f.nid).get("caseId"):
            self.changed = True
            self._refresh(reload_fields=False)
        return k

    def open_hist(self) -> bool:
        """'전체 이력 · A3 보고서' (v6 progOpen('ncr', id)) — 창을 닫고 진행 현황에서 이 건을 엶. 고치던 내용이 있으면 먼저 물음."""
        from .. import nav
        if not self.f.nid:
            return False
        return nav.leave_and_open(self, "ncr", self.f.nid, self.dirty_now(), self.reject)

    # ---- 출력 (v6 ncrFoot: '저장 후 통보서 출력' · '8D 출력') ----
    def _printing(self, fn) -> str:
        """출력하는 동안 출력 단추를 막음 — PDF 를 그리는 동안에도 이벤트가 돌아 같은 단추가 다시 눌릴 수 있음."""
        from . import ncr_print
        if ncr_print.busy():
            return ""
        bs = [(b, b.isEnabled()) for b in (self.b_notice, self.b_8d)]
        for b, _ in bs:
            b.setEnabled(False)
        try:
            return fn()
        finally:
            for b, on in bs:
                if isValid(b):
                    b.setEnabled(on)

    def print_notice(self) -> str:
        """저장(또는 발행)한 뒤 통보서 PDF. 보기 전용이면 저장 없이."""
        def run() -> str:
            if self.ro:
                nid = self.f.nid
            else:
                if not self.save():
                    return ""
                nid = self.saved_id
            from .ncr_print import save_pdf
            return save_pdf(self.parentWidget() or self, self.db, "notice", nid, self.notify) if nid else ""
        return self._printing(run)

    def print_8d(self) -> str:
        """바꾼 값이 있으면 저장한 뒤 8D 보고서 PDF (v6: mfDirty ? saveNcr(id) : id)."""
        def run() -> str:
            nid = self.f.nid
            if not nid:
                return ""
            if not self.ro and self.dirty_now():
                if not self.save():
                    return ""
                nid = self.saved_id
            from .ncr_print import save_pdf
            return save_pdf(self.parentWidget() or self, self.db, "8d", nid, self.notify)
        return self._printing(run)

    # ---- 저장 ----
    def save(self) -> bool:
        if self.ro:
            return False
        lack = F.missing(self.db, self.f)
        if lack:
            self.go_tab("a")
            QMessageBox.warning(self, "저장 전 확인", need_text([F.NEED_NCR[k] for k in lack]))
            (self.cand if lack[0] == "links" else self.w[lack[0]]).setFocus()
            return False
        draft = self.logw.draft() if self.logw is not None else None      # 진행 기록에 쓰던 내용도 함께 — 한 번에 저장 (v6 tlPushDraft · 내용이 있을 때만)
        boxes = [self.docbox[k] for k in ("concDocs", "noticeDocs", "replyDocs")]       # v6 concCommit · dkCommit 순서
        for k, b in self.docbox.items():
            self.f.docs[k] = b.ids()
        r = again.build(self.db, self, "save", lambda: F.save_ncr(self.db, self.f, new_id=self._new_id, draft=draft), given=self._new_id)
        if r.error:
            self.go_tab(r.tab)
            QMessageBox.warning(self, "저장 전 확인", r.error)
            return False
        files = FileOps(put=[A.strip_new(x) for b in boxes for x in b.new_recs()], drop=[i for b in boxes for i in b.removed])
        if self.logw is not None:
            self.logw.add_files(files)
        # 잇거나 푸는 불량도 함께 저장돼야 함 — 남이 먼저 고친 불량이 말없이 빠지면 NCR 에만 이어짐 (함께 쓰기)
        main = [("ncrs", r.nid), *(F.relinked(self.db, r.nid, r.changes) if self.db.revs is not None else [])]
        ok, err, warns = save_changes(self.db, self.writer, r.changes, main=main, files=files)
        if not ok:
            if not self.f.nid:
                self._new_id = r.nid
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        for b in boxes:
            b.committed()
        self.saved_id, self.changed, self.follow = r.nid, True, r.follow
        msg = r.message
        saved = self.db.by_id("ncrs", r.nid) or {}
        if r.record and saved.get("no") and saved["no"] != r.record.get("no"):      # 저장 규칙이 번호를 다시 매김 — 저장된 번호로 알림
            msg = msg.replace(str(r.record.get("no")), str(saved["no"]), 1) + f" — 번호가 {saved['no']}(으)로 정해졌습니다"
        self.notify(" · ".join(x for x in (msg, *r.notes, *warns) if x))
        if r.notes or warns:
            QMessageBox.information(self, "저장 알림", "\n".join([*r.notes, *warns]))
        self.accept()
        return True


def issue_from_defect(parent, db: Db, writer, did: str, extra: list[str] | None = None, notify=None, readonly_reason: str = "",
                      ask: Callable[[str, str, str, bool], object] | None = None) -> NcrDialog | None:
    """불량에서 NCR 발행 (v6 ncrFromDefect) — 물을 것을 차례로 묻고 창을 연다. ask(제목, 글, 확인 단추, 새 NCR 단추 있음) → True · False · 'alt'."""
    chk = F.from_defect_check(db, did)
    if not chk:
        return None
    ask = ask or _ask
    form = None
    for kind, title, ok in F.from_defect_questions(chk):
        if kind == "open":
            body = "같은 건이면 기존 NCR에 이 불량을 연결하세요. 다른 건이면 새 NCR을 발행하세요.\n\n" + "\n".join(
                f"{n.get('no')} — {R.ncr_label(n)}" + (f" · {sup_name(db, n.get('supplierId'))}" if n.get("supplierId") else "")
                + (f" · {n.get('partNo')}" if n.get("partNo") else "") + f" · 연결 불량 {len(n.get('defectIds') or [])}건" for n in chk["open"])
            r = ask(title, body, ok, True)
            if not r:
                return None
            if r != "alt":
                form = F.open_with_defect(db, chk["open"][0]["id"], did)
                break
        else:
            body = ("FAR · 사내 RCA로 귀책을 판정하기 전입니다. 그래도 NCR을 발행할까요?" if kind == "inv" else
                    "NCR은 원인 부품 기준으로 협력사에 통보합니다. 원인 품번 없이 발행할까요?")
            if not ask(title, body, ok, False):
                return None
    if form is None:
        form = F.open_ncr(db, None, F.from_defect_preset(db, did, extra))
    dlg = NcrDialog(db, writer, form.nid, parent=parent, notify=notify, readonly_reason=readonly_reason, form=form)
    dlg.exec()
    return dlg


def _ask(title: str, body: str, ok: str, alt: bool):
    m = QMessageBox(QMessageBox.Question, title, body)
    b_ok = m.addButton(ok, QMessageBox.AcceptRole)
    b_alt = m.addButton("새 NCR 발행", QMessageBox.ActionRole) if alt else None
    m.addButton("취소", QMessageBox.RejectRole)
    m.exec()
    c = m.clickedButton()
    return True if c is b_ok else ("alt" if alt and c is b_alt else False)


def open_ncr_window(parent, db: Db, writer, nid: str | None, mode: str | None = None, notify=None, readonly_reason: str = "") -> NcrDialog:
    """NCR 창을 열고 닫힐 때까지 기다림. 재대책 요청 뒤에는 v6 처럼 회신 화면으로 다시 엶. 돌려줌: 마지막 창 (changed 는 하나라도 저장했는지)."""
    any_change = False
    while True:
        dlg = NcrDialog(db, writer, nid, parent=parent, notify=notify, readonly_reason=readonly_reason, mode=mode)
        dlg.exec()
        any_change = any_change or dlg.changed
        if not dlg.reopen:
            dlg.changed = any_change
            return dlg
        nid, mode = dlg.saved_id or nid, dlg.reopen

