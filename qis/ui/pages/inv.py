"""귀책 조사(FAR) — '귀책 조사 중' 목록(불량 관리의 둘째 보기)과 요청 · 회신 · 판정 창.

규칙(목록 · 칸 · 자동 채움 · 저장)은 qis/domain/inv.py 에 있다. 저장은 불량 창과 같은 save_changes(Writer → Db).
FAR 요청서는 저장한 뒤 PDF 로 (양식: qis/domain/def_print.py).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableView, QVBoxLayout, QWidget)

from ...i18n import on, tr
from ...domain import Db, rules as R
from ..attach_box import PhotoPicker
from ..attach_box import head as att_head
from ...domain import inv as V
from ...domain.def_print import FAR_PH_MAX, inv_photo_ids
from ...domain.js import locale_num, num, or_
from ...domain.progress import sup_name
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..widgets import grow_text, list_panel, segment, toolbar
from .defect_form import DateField, save_changes
from ..fit import fit_dialog
from ..flow import FlowRow
from ..help import TermHint
from ..theme import T

HEAD = ["등록일", "불량", "협력사", "수량", "상태", "FAR 요청", "FAR 회신", "사내 분석", "판정", "검토 기한"]
ID_ROLE = Qt.UserRole + 2
NEXT_ROLE = Qt.UserRole + 3
STATUS = [("open", "조사 중", "open"), ("late", "기한 경과", "chipLate"), ("done", "판정 완료", "chipDone"), ("all", "전체", "all")]


class InvModel(QAbstractTableModel):
    def __init__(self, db: Db):
        super().__init__()
        self.db = db
        self.rows: list[dict] = []

    def set_rows(self, ds: list[dict]) -> None:
        self.beginResetModel()
        self.rows = [{"id": d.get("id"), **V.inv_cells(self.db, d)} for d in ds]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEAD)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return tr(HEAD[section]) if orientation == Qt.Horizontal and role == Qt.DisplayRole else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = self.rows[index.row()], index.column()
        if role == ID_ROLE:
            return r["id"]
        if role == NEXT_ROLE:
            return r["next"]
        if role == Qt.DisplayRole and c in (0, 2, 3, 6):          # 한 줄 칸은 보통 글 (줄바꿈 없이)
            return r["cells"][c]
        if role == HTML_ROLE and c not in (0, 2, 3, 6):
            txt = r["cells"][c]
            lines = txt.split("\n")
            if c == 4:
                return badge(txt, r["cls"])
            if c == 1:
                head, sub = (lines + [""])[:2]
                return f"<b>{escape(head)}</b><br>{muted(sub)}"
            return f"<span style='white-space:nowrap'>{escape(lines[0])}</span>" + "".join("<br>" + muted(x) for x in lines[1:])
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignRight if c == 3 else Qt.AlignLeft) | Qt.AlignTop)
        return None


class InvView(QWidget):
    """'귀책 조사 중' 보기 (v6 renderInv)."""

    def __init__(self, db: Db, open_inv: Callable[[str, str], None], open_defect: Callable[[str], None]):
        super().__init__()
        self.db, self.open_inv, self.open_defect = db, open_inv, open_defect
        self.status = "open"
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.kpi = QLabel()
        self.kpi.setWordWrap(on())                    # 영문은 글이 길어 좁은 창에서 줄을 바꿈
        self.kpi.setTextFormat(Qt.RichText)
        v.addWidget(self.kpi)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.chips: dict[str, QPushButton] = {}
        for k, lab, _ in STATUS:
            b = QPushButton(lab, checkable=True, autoExclusive=True)
            b.clicked.connect(lambda _=False, k=k: self.set_status(k))
            self.chips[k] = b
        segment(bh, list(self.chips.values()))
        self.q = QLineEdit(placeholderText="검색 (부품·품명·유형·협력사·판정)")
        self.q.setMinimumWidth(240)
        self.q.setMaximumWidth(420)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        bh.addWidget(TermHint("FAR", "귀책", "원인 불명"))
        bh.addStretch(1)
        bh.addWidget(QLabel("두 번 누르면 다음 단계 창 · 오른쪽 단추로 요청 · 회신 · 판정 · 불량", objectName="muted"))
        pv.addWidget(bar)
        self.model = InvModel(db)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setItemDelegate(HtmlDelegate(self.table))
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.doubleClicked.connect(self._double)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        pv.addWidget(self.table, 1)
        self.empty = QLabel(objectName="muted")
        pv.addWidget(self.empty)
        v.addWidget(box, 1)
        self.chips["open"].setChecked(True)
        self.refresh()

    def set_status(self, k: str) -> None:
        self.status = k
        self.chips[k].setChecked(True)
        self.refresh()

    def refresh(self) -> None:
        db = self.db
        k = V.inv_kpis(db)
        far_days = num(db.settings.get("farDays")) or 5
        ntf_days = num(db.settings.get("ntfDays")) or 30

        def kp(lab, n, sub, cls=""):
            col = {"bad": T["red"], "warn": T["warn"]}.get(cls if n else "", T["ink"])
            return (f"<td style='padding:6px 18px 6px 0'><span style='color:{T["sub"]};font-size:12px'>{lab}</span><br>"
                    f"<b style='font-size:18px;color:{col}'>{n}</b> <span style='color:{T["sub"]};font-size:11px'>{sub}</span></td>")
        self.kpi.setText("<table><tr>" + kp("조사 중", k["open"], "귀책 미정 · 판정 전", "warn")
                         + kp("FAR 요청 전", k["pre"], "협력사 분석 요청 필요", "warn")
                         + kp("FAR 회신 지연", k["late"], f"요청 + {far_days}영업일 기준", "bad")
                         + kp("판정 대기", k["judge"], "FAR 회신 접수됨")
                         + kp("원인 불명 검토 기한 경과", k["ntf"], f"등록 + {ntf_days}일", "bad")
                         + kp("이번 달 판정", k["doneM"], db.today[:7]) + "</tr></table>")
        for key, lab, kk in STATUS:
            self.chips[key].setText(f"{lab} {k[kk]}")
        rows = V.inv_rows(db, self.status, self.q.text())
        self.model.set_rows(rows)
        self.table.resizeColumnsToContents()
        fit_rows(self.table)
        self.empty.setText("" if rows else ("진행 중인 귀책 조사가 없습니다. 불량 등록에서 귀책을 ‘미정’으로 두면 여기에 나타납니다."
                                            if self.status == "open" else "조건에 맞는 건이 없습니다."))

    def _double(self, index: QModelIndex):
        did = index.data(ID_ROLE)
        self.open_inv(did, index.data(NEXT_ROLE) or "")

    def _menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        did, nx = index.data(ID_ROLE), index.data(NEXT_ROLE)
        m = QMenu(self)
        for k, lab in (("req", "요청"), ("reply", "회신"), ("judge", "판정")):
            a = m.addAction(lab + (" (다음 단계)" if k == nx else ""))
            a.triggered.connect(lambda _=False, k=k: self.open_inv(did, k))
        m.addSeparator()
        m.addAction("불량").triggered.connect(lambda: self.open_defect(did))
        m.exec(self.table.viewport().mapToGlobal(pos))


class InvDialog(QDialog):
    """FAR 요청 · 회신 · 판정 창 (v6 editInv). 고른 단계의 칸만 보이고, 저장은 모든 칸을 한 번에."""

    def __init__(self, db: Db, writer, did: str, stage: str = "", focus: str = "", parent=None,
                 notify: Callable[[str], None] | None = None, readonly_reason: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.f = V.open_inv(db, did, focus=focus, stage=stage)
        d = db.by_id("defects", did)
        self.ro = writer is None
        self.setWindowTitle(f"{V.INV_STG[self.f.stage]} — {or_(d.get('date'), '')} {or_(d.get('partName'), d.get('partNo'), d.get('fgName'), d.get('fgNo'), '')}")
        fit_dialog(self, 860, 720, "inv")
        outer = QVBoxLayout(self)
        if self.ro:
            outer.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        steps = V.inv_steps(db, d)
        cells = []
        for x in steps:
            col = T["red"] if x["late"] else T["pri"] if x["state"] == "cur" else T["ink"] if x["state"] == "past" else T["mute2"]
            body = x["text"][len(x["l"]):]
            cells.append(f"<td style='padding:4px 14px 4px 0;color:{col}'>{escape(x['l'])}<br><b>{escape(body)}</b></td>")
        top = QLabel("<table><tr>" + "".join(cells) + "</tr></table>" + (f"<span style='color:{T['ok']}'><b>판정 완료</b></span>"
                                                                         if (d.get("inv") or {}).get("verdict") else ""))
        th = QHBoxLayout()
        th.addWidget(top)
        th.addWidget(TermHint("FAR", "귀책", "원인 불명"))
        th.addStretch(1)
        outer.addLayout(th)
        sv = R.sev_of(db, d)
        outer.addWidget(QLabel(f"<b>{escape(str(or_(d.get('partNo'), d.get('fgNo'), '')))} {escape(str(or_(d.get('partName'), d.get('fgName'), '')))}</b> "
                               f"{badge(sv['grade'] + ' ' + str(sv['score']), 'sv' + sv['grade'])}<br>"
                               f"<span style='color:{T['sub']}'>{escape(str(d.get('date') or ''))} · {escape(str(d.get('source') or ''))} · "
                               f"{escape(str(d.get('type') or ''))} · {locale_num(num(d.get('qty')))}EA · "
                               f"{escape(sup_name(db, d.get('supplierId')) or '협력사 미지정')}</span>"))
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        self.v = QVBoxLayout(body)
        sc.setWidget(body)
        outer.addWidget(sc, 1)
        self.w: dict[str, QWidget] = {}
        self._build(d)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("닫기" if self.ro else "취소")
        c.clicked.connect(self.reject)
        bar.addWidget(c)
        self.save_btn = QPushButton("저장")
        self.save_btn.setVisible(not self.ro)
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        outer.addLayout(bar)
        if self.ro:
            for x in self.w.values():
                x.setEnabled(False)

    # ---- 칸 ----
    def _line(self, k, ph=""):
        e = QLineEdit(self.f.values.get(k, ""), placeholderText=ph)
        e.textEdited.connect(lambda t, k=k: self._set(k, t))
        self.w[k] = e
        return e

    def _text(self, k, ph=""):
        e = QPlainTextEdit(self.f.values.get(k, ""))
        e.setPlaceholderText(ph)
        grow_text(e, 64)          # 글에 맞춰 자람 (마감 2)
        self.w[k] = e
        return e

    def _date(self, k):
        e = DateField(self.f.values.get(k, ""))
        e.dateChanged.connect(lambda _, k=k, e=e: self._set(k, e.iso()))
        self.w[k] = e
        return e

    def _combo(self, k, labels=None):
        c = QComboBox()
        for x in self.f.lists[k]:
            c.addItem((labels or {}).get(x, x), x)
        cur = self.f.values.get(k, "") if k != "cause_sup" else self.f.cause_sup
        c.setCurrentIndex(max(0, c.findData(cur)))
        c.activated.connect(lambda _, k=k, c=c: self._set(k, c.currentData()))
        self.w[k] = c
        return c

    def _sec(self, title, note, key) -> QGridLayout:
        g = QGroupBox(f"{title}  —  {note}")
        g.setVisible(self.f.stage == key)
        lay = QGridLayout(g)
        self.v.addWidget(g)
        return lay

    def _build(self, d: dict) -> None:
        db, f = self.db, self.f
        iv = d.get("inv") or {}
        S = db.settings
        # 요청
        g = self._sec("FAR 요청", "협력사에 원인 분석을 요청합니다. 귀책 인정 요구가 아닙니다", "req")
        g.addWidget(QLabel("FAR 요청일"), 0, 0)
        g.addWidget(self._date("farReq"), 1, 0)
        g.addWidget(QLabel(f"FAR 회신 기한 (요청 + {num(S.get('farDays')) or 5}영업일)"), 0, 1)
        g.addWidget(self._date("farDue"), 1, 1)
        g.addWidget(QLabel("요청 목적"), 0, 2)
        g.addWidget(self._combo("farPurpose"), 1, 2)
        g.addWidget(QLabel("요청 분석 항목"), 2, 0, 1, 3)
        iw = QWidget()
        items = FlowRow(iw) if on() else QHBoxLayout(iw)      # 영문은 길어서 줄바꿈
        self.item_boxes = []
        for x in V.FAR_ITEMS:
            cb = QCheckBox(x, checked=x in f.items)
            cb.toggled.connect(self._items)
            self.item_boxes.append(cb)
            self.w["item_" + x] = cb
            items.addWidget(cb)
        g.addWidget(iw, 3, 0, 1, 3)
        g.addWidget(QLabel("시료 (수량 · 송부 방법)"), 4, 0)
        g.addWidget(self._line("sample", "예: 3EA 택배 송부"), 5, 0)
        g.addWidget(QLabel("시료 발송일"), 4, 1)
        g.addWidget(self._date("farShipDate"), 5, 1)
        g.addWidget(QLabel("송장 · 반출증 번호"), 4, 2)
        g.addWidget(self._line("farShipRef"), 5, 2)
        self.cost = QCheckBox("비용 청구 가능성 통보 — FAR 요청서에 ‘귀사 부품 원인으로 확인되면 비용을 청구할 수 있다’는 문구를 넣습니다",
                              checked=f.cost_notice)
        self.cost.toggled.connect(lambda on: setattr(self.f, "cost_notice", on))
        self.w["costNotice"] = self.cost
        g.addWidget(self.cost, 6, 0, 1, 3)
        g.addWidget(att_head("FAR 요청서에 넣을 사진", f"(불량 사진 · 진행 기록 사진 · 체크 해제하면 제외 · 최대 {FAR_PH_MAX}장)"), 7, 0, 1, 3)
        # v6 renderInvPhotos — 불량 사진 + 취소되지 않은 진행 기록의 사진 (겹치면 한 번)
        self.picker = PhotoPicker(db, inv_photo_ids(d), f.photo_excl, limit=FAR_PH_MAX, editable=self.writer is not None,
                                  empty="이 불량에 등록된 사진이 없습니다. 불량 화면의 사진 칸이나 진행 기록에 사진을 첨부하면 여기에 나타나고 FAR 요청서에 들어갑니다.",
                                  missing="사진을 불러오지 못했습니다. 사진이 든 백업 파일로 복원하면 다시 나타납니다.")
        self.picker.excl = f.photo_excl
        g.addWidget(self.picker, 8, 0, 1, 3)
        self.print_btn = QPushButton("FAR 요청서 출력" if self.ro else "저장 후 FAR 요청서 출력")
        self.print_btn.setToolTip("협력사에 보낼 요청서를 PDF 파일로 저장합니다")
        self.print_btn.clicked.connect(self.print_far)
        g.addWidget(self.print_btn, 9, 0)
        self.logo_note = QLabel("등록한 회사 로고가 없습니다. 설정 › 로고 · 서명에서 등록하면 요청서 위쪽에 들어갑니다.", objectName="muted", wordWrap=True)
        g.addWidget(self.logo_note, 9, 1, 1, 2)
        if S.get("logo"):
            self.logo_note.hide()
        # 회신
        g = self._sec("FAR 회신", "협력사 분석 결과와 당사 검토", "reply")
        if not iv.get("farReq"):
            g.addWidget(QLabel("FAR 요청일이 없습니다. ‘요청’에서 FAR 요청을 먼저 입력하세요.", objectName="muted"), 0, 0, 1, 3)
        g.addWidget(QLabel("FAR 회신일"), 1, 0)
        g.addWidget(self._date("farRecv"), 2, 0)
        g.addWidget(QLabel("협력사 분석 판정"), 1, 1)
        g.addWidget(self._combo("farVerdict"), 2, 1)
        g.addWidget(QLabel("당사 검토"), 1, 2)
        g.addWidget(self._combo("farReview"), 2, 2)
        g.addWidget(QLabel("FAR 회신 요약 (협력사 분석 결과)"), 3, 0, 1, 3)
        g.addWidget(self._text("farResult", "예: 파단면 관찰 결과 피로 파괴, 열처리 경도 HRC 38 (규격 42~48) 미달"), 4, 0, 1, 3)
        g.addWidget(QLabel("검토 의견 · 비고"), 5, 0, 1, 3)
        g.addWidget(self._line("farNote", "예: 경도 측정 성적서 원본 추가 요청"), 6, 0, 1, 3)
        # 판정
        g = self._sec("귀책 판정", f"원인 불명 검토 기한 {R.ntf_due(db, d) if d.get('date') else '-'}", "judge")
        r = 0
        if d.get("resp") != "미정" and not iv.get("verdict"):
            g.addWidget(QLabel(f"이 불량의 귀책은 현재 <b>{escape(str(d.get('resp') or '협력사'))}</b>입니다. 판정을 입력하면 판정 결과로 바뀝니다."), r, 0, 1, 3)
            r += 1
        cs = R.def_case(db, d)
        g.addWidget(QLabel("사내 분석 메모" + (f" — RCA {cs.get('CaseNo')} · {cs.get('Stage') or ''} 에서 관리" if cs else "")), r, 0, 1, 3)
        rca = self._text("rca", "예: 동일 LOT 재현시험 3/3 재현, 조립 토크 정상 범위 확인")
        if cs:                      # RCA 로 관리하는 불량: v6 은 이 메모를 숨은 칸으로 둠 → 여기서 고치지 않음
            rca.setReadOnly(True)
            rca.setToolTip("RCA 에서 관리하는 건이라 이 창에서는 고치지 않습니다")
        g.addWidget(rca, r + 1, 0, 1, 3)
        g.addWidget(QLabel("귀책 판정"), r + 2, 0)
        g.addWidget(self._combo("verdict"), r + 3, 0)
        g.addWidget(QLabel("판정일"), r + 2, 1)
        g.addWidget(self._date("verdictDate"), r + 3, 1)
        g.addWidget(QLabel("원인 품번 (협력사 귀책이면 필요)"), r + 4, 0)
        cp = QLineEdit(f.cause_part, placeholderText="품번 · 품명으로 검색")
        cp.editingFinished.connect(lambda: self._set("cause_part", cp.text()))
        self.w["cause_part"] = cp
        g.addWidget(cp, r + 5, 0)
        g.addWidget(QLabel("원인 협력사"), r + 4, 1)
        labels = {str(x.get("id")): str(x.get("name") or "") for x in db.c["suppliers"]}
        labels[""] = "협력사 미지정"
        g.addWidget(self._combo("cause_sup", labels), r + 5, 1)
        self.share_lbl = QLabel("협력사 부담 비율 (%)")
        g.addWidget(self.share_lbl, r + 4, 2)
        g.addWidget(self._line("share", "합의 비율"), r + 5, 2)
        g.addWidget(QLabel("판정 근거 · 비용 처리 (FAR·RCA 결론 요약, 원인 불명: 사내 부담 / 협의 비율 등)"), r + 6, 0, 1, 3)
        g.addWidget(self._line("basis"), r + 7, 0, 1, 3)
        g.addWidget(QLabel("판정하면 불량의 귀책이 바뀝니다 — 협력사: 원인 부품 지정 후 NCR 발행 · 사내: 사내 대책·RCA · "
                           "공동: 분담 비율로 구상 · 원인 불명: 완료 처리 (재발 시 재조사).", objectName="muted"), r + 8, 0, 1, 3)
        self.hint = QLabel("", objectName="warnNote")     # 창 안의 안내 (v6 toast): 협력사 귀책인데 원인 품번이 없음
        self.hint.setStyleSheet(f"color:{T['warn']};font-weight:600")
        self.hint.setWordWrap(True)
        self.hint.setVisible(False)
        g.addWidget(self.hint, r + 9, 0, 1, 3)
        self._share_vis()
        self.v.addStretch(1)

    def _share_vis(self):
        on = self.f.values.get("verdict") == "공동"
        self.share_lbl.setVisible(on)
        self.w["share"].setVisible(on)

    def _items(self):
        self.f.items = [cb.text() for cb in self.item_boxes if cb.isChecked()]

    def _set(self, k, v):
        before = dict(self.f.values), self.f.cause_sup
        hint = V.set_value(self.db, self.f, k, v if v is not None else "")
        for kk, vv in self.f.values.items():
            if kk != k and before[0].get(kk) != vv:
                w = self.w.get(kk)
                if isinstance(w, DateField):
                    w.blockSignals(True)
                    w.set_iso(vv)
                    w.blockSignals(False)
                elif isinstance(w, QLineEdit):
                    w.setText(vv)
        if self.f.cause_sup != before[1]:
            c = self.w["cause_sup"]
            c.setCurrentIndex(max(0, c.findData(self.f.cause_sup)))
        if k == "verdict":
            self._share_vis()
        if hint:
            self.notify(hint)
        if k in ("verdict", "cause_part"):
            need = self.f.values.get("verdict") == "협력사" and not self.f.cause_part.strip()
            self.hint.setText("협력사 귀책 — 원인 품번을 지정해야 NCR을 발행할 수 있습니다" if need else "")
            self.hint.setVisible(need)

    def print_far(self) -> str:
        """저장한 뒤 FAR 요청서 PDF (v6 '저장 후 FAR 요청서 출력'). 보기 전용이면 저장 없이."""
        from . import ncr_print
        if ncr_print.busy() or not (self.ro or self.save()):
            return ""
        return ncr_print.save_defect_pdf(self.parentWidget() or self, self.db, "far", self.f.did, self.notify)

    def save(self) -> bool:
        if self.ro:
            return False
        for k in ("farResult", "rca"):
            self.f.values[k] = self.w[k].toPlainText()
        self.f.cause_part = self.w["cause_part"].text()
        prev = ((self.db.by_id("defects", self.f.did) or {}).get("inv") or {}).get("verdict") or ""
        b = V.save_inv(self.db, self.f)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("defects", self.f.did))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        d = self.db.by_id("defects", self.f.did)
        offer = V.ncr_after_verdict(self.db, d, prev) if d else ""
        self.notify(" · ".join(x for x in (b.message, offer, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True
