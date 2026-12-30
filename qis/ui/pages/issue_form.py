"""이슈 — 등록 · 수정 창과 상세 창 (v6.1 editIssue · issShow · issDetailHTML · issRoute · issReopen · delIssue).

저장할 묶음 · 확인 · 안내 글은 qis/domain/issue_form.py 가 만든다 (v6.1 과 같은 결과 — tests/test_issue_form_golden.py).
상세 창: 위에 이슈 내용, 왼쪽에 기록 (불량 · NCR 창과 같은 기록 부품 — 바로 저장), 오른쪽에 처리 방향 · 후속 건.
처리 방향: '불량 등록' (불량 창을 이슈 내용으로 채워 엶 — 저장하면 이슈에 연결) · '종결' (사유를 물음).
'신속대응' (신속대응 등록 창을 이슈 내용으로 채워 엶 — 저장하면 신속대응 창이 열림).
'RCA 요청' 은 RCA 를 만들고 그 창을 엶 (qis/ui/pages/rca_new.py, 6단계-가4).
사진: 등록 · 수정 창의 사진 칸 (qis/ui/attach_box.py — 저장할 때 기록과 함께), 상세 창 위에 작은 그림 (누르면 크게 보기).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import issue_form as IF
from ...write.attach import FileOps
from ..attach_box import AttachBox, photo_puts
from ..attach_box import head as att_head
from ..rich import badge
from ..picker import part_picker
from ..undo import Track
from .defect_form import DateField, save_changes
from .logbook import BANDS, LogDialog
from ..fit import fit_dialog
from ..widgets import grow_text
from ..theme import T
from ..gone import gone

UI_ASK: dict[str, Callable] = {}       # 시험에서 물음을 바꿔 끼움: 'confirm'(제목, 글) → bool · 'reason'(제목, 글, 안내) → str | None


def _confirm(parent, title: str, body: str, ok: str = "확인") -> bool:
    if "confirm" in UI_ASK:
        return UI_ASK["confirm"](title, body)
    m = QMessageBox(QMessageBox.Question, "확인", f"{title}\n\n{body}".strip(), parent=parent)
    b = m.addButton(ok, QMessageBox.AcceptRole)
    m.addButton("취소", QMessageBox.RejectRole)
    m.exec()
    return m.clickedButton() is b


def _reason(parent, title: str, body: str, label: str, ph: str = "") -> str | None:
    """사유를 묻는 물음 (v6 askConfirm input) — 비우면 다시 물음, 취소면 None."""
    if "reason" in UI_ASK:
        return UI_ASK["reason"](title, body, label)
    while True:
        t, ok = QInputDialog.getMultiLineText(parent, title, (body + "\n\n" if body else "") + f"{label} *" + (f"  ({ph})" if ph else ""))
        if not ok:
            return None
        if t.strip():
            return t.strip()
        QMessageBox.warning(parent, title, f"{label}를 입력하세요")


class IssueFormDialog(QDialog):
    """이슈 등록 · 수정 창 (v6 editIssue). 저장하면 saved_id · open_after (저장하고 기록 · 분류로)."""

    def __init__(self, db: Db, writer, iid: str | None = None, parent=None, notify: Callable[[str], None] | None = None):
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.f = IF.open_form(db, iid)
        self.iid = iid
        self.saved_id: str | None = None
        self.open_after = False
        i = db.by_id("issues", iid) if iid else None
        self.setWindowTitle(f"{(i or {}).get('no') or ''} 수정" if iid else "이슈 등록")
        fit_dialog(self, 760, 620, "issue_new")
        outer = QVBoxLayout(self)
        sc = QScrollArea(widgetResizable=True)       # 사진 칸이 붙어 길어짐 — 작은 화면에서는 굴려 봄 (저장 단추는 늘 아래에)
        sc.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        sc.setWidget(body)
        outer.addWidget(sc, 1)
        v = QVBoxLayout(body)
        g = QGridLayout()
        v.addLayout(g)
        val = self.f.values
        self.w: dict[str, QWidget] = {}
        self.w["title"] = QLineEdit(val["title"], placeholderText="예: 도어 래치 스프링 미조립 의심")
        g.addWidget(QLabel("무엇이 (제목) *"), 0, 0)
        g.addWidget(self.w["title"], 0, 1, 1, 3)
        self.d_date = DateField(val["date"])
        self.d_band = QComboBox()
        for k, lab in BANDS:
            self.d_band.addItem(lab, k)
        self.d_band.setCurrentIndex(max(0, self.d_band.findData(val["band"])))
        self.d_time = QLineEdit(val["time"], placeholderText="HH:MM")
        self.d_time.setFixedWidth(70)
        self.d_time.setVisible(val["band"] == "")
        self.d_band.activated.connect(self._band)
        row = QHBoxLayout()
        for x in (self.d_date, self.d_band, self.d_time):
            row.addWidget(x)
        row.addStretch(1)
        g.addWidget(QLabel("언제 * (날짜는 필수 · 시간은 선택)"), 1, 0)
        g.addLayout(row, 1, 1, 1, 3)
        self.w["source"] = QComboBox()
        for x in self.f.lists["source"]:
            self.w["source"].addItem(x, x)
        self.w["source"].setCurrentIndex(max(0, self.w["source"].findData(val["source"])))
        self.w["loc"] = QLineEdit(val["loc"], placeholderText="예: 조립 2라인")
        self.w["owner"] = QLineEdit(val["owner"])
        self.w["partNo"] = QLineEdit(val["partNo"], placeholderText="품번 · 품명 · 차종 · 협력사로 검색 (모르면 비워 두기)")
        self.pick = part_picker(self.w["partNo"], db)
        self.w["qty"] = QLineEdit(val["qty"])
        self.w["urg"] = QComboBox()
        for x in self.f.lists["urg"]:
            self.w["urg"].addItem(x, x)
        self.w["urg"].setCurrentIndex(max(0, self.w["urg"].findData(val["urg"])))
        for r, (a, ka, b, kb) in enumerate((("어디서 *", "source", "세부 위치", "loc"), ("담당", "owner", "긴급도 *", "urg"),
                                            ("품목 (추정 · 선택)", "partNo", "발견 수량 (선택)", "qty")), start=2):
            g.addWidget(QLabel(a), r, 0)
            g.addWidget(self.w[ka], r, 1)
            g.addWidget(QLabel(b), r, 2)
            g.addWidget(self.w[kb], r, 3)
        self.w["desc"] = QPlainTextEdit(val["desc"])
        self.w["desc"].setPlaceholderText("확인한 사실 — 무엇이 · 어떻게 · 몇 개")
        grow_text(self.w["desc"], 80)          # 글에 맞춰 자람 (마감 2)
        g.addWidget(QLabel("현상"), 5, 0)
        g.addWidget(self.w["desc"], 5, 1, 1, 3)
        self.special = QCheckBox("특별특성(CC/SC) 관련", checked=self.f.special)
        self.contain = QCheckBox("즉시 조치 (격리 · 보류) 했음", checked=self.f.contain)
        g.addWidget(self.special, 6, 1)
        g.addWidget(self.contain, 6, 2, 1, 2)
        self.w["containText"] = QLineEdit(val["containText"], placeholderText="예: 2라인 재공 120EA 보류 · 적색라벨, 창고 LOT 홀드")
        g.addWidget(QLabel("즉시 조치 내용"), 7, 0)
        g.addWidget(self.w["containText"], 7, 1, 1, 3)
        if not iid:
            self.w["shareTo"] = QLineEdit(placeholderText="예: 생산팀장, 품질팀")
            g.addWidget(QLabel("공유 대상 (기록에 ‘공유’로 남음)"), 8, 0)
            g.addWidget(self.w["shareTo"], 8, 1, 1, 3)
        hint = QLabel("모르는 칸은 비워 두세요. 품목 · 귀책 · 불량 유형은 처리 방향을 정할 때 정합니다. 긴급 · 특별특성 건은 즉시 조치 내용을 꼭 남기세요.",
                      objectName="muted", wordWrap=True)
        v.addWidget(hint)
        # 사진 (v6 editIssue 의 photoBox) — 저장할 때 기록과 함께
        v.addWidget(att_head("사진", "클릭 · 끌어다 놓기 · Ctrl+V"))
        self.photos = AttachBox(db, (i or {}).get("photos") or [], editable=writer is not None, mode="photo", paste="window",
                                notify=lambda m: QMessageBox.information(self, "사진", m),
                                confirm_remove="이슈 창에서 저장을 눌러야 최종 삭제됩니다. 취소하면 사진이 유지됩니다.")
        v.addWidget(self.photos)
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.buttons: dict[str, QPushButton] = {}
        self.deleted = False
        if iid:
            b = QPushButton("삭제")
            b.clicked.connect(self.delete)
            bar.insertWidget(0, b)
            self.buttons["삭제"] = b
        labs = ["취소", "저장"] if iid else ["취소", "저장 (분류는 나중에)", "저장하고 기록 · 분류로"]
        for lab in labs:
            b = QPushButton(lab, objectName="primary" if lab in ("저장", "저장하고 기록 · 분류로") else "")
            b.clicked.connect(lambda _=False, x=lab: self.reject() if x == "취소" else self.save(open_after=x != "저장 (분류는 나중에)"))
            bar.addWidget(b)
            self.buttons[lab] = b
        outer.addLayout(bar)

    def _band(self, _=None) -> None:
        self._collect()
        IF.set_band(self.f, self.d_band.currentData(), self.db.now_min())   # 시계는 한 곳 (Db.now_min)
        self.d_time.setText(self.f.values["time"])
        self.d_time.setVisible(self.f.values["band"] == "")

    def _collect(self) -> None:
        v = self.f.values
        for k, w in self.w.items():
            v[k] = w.toPlainText() if isinstance(w, QPlainTextEdit) else w.currentData() if isinstance(w, QComboBox) else w.text()
        v["date"], v["band"] = self.d_date.iso(), self.d_band.currentData()
        v["time"] = self.d_time.text().strip() if v["band"] == "" else ""
        self.f.special, self.f.contain = self.special.isChecked(), self.contain.isChecked()

    def save(self, open_after: bool = True) -> bool:
        self._collect()
        err = IF.check_issue(self.db, self.f)
        if err:
            QMessageBox.warning(self, "저장 전 확인", err)
            return False
        if IF.needs_confirm(self.f) and not _confirm(self, *IF.URG_MSG, ok="그래도 저장"):
            return False
        b = IF.save_issue(self.db, self.f, photos=self.photos.ids())
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        ph = self.photos
        files = FileOps(put=photo_puts(ph, b.record["id"]), drop=list(ph.removed), replace=set(ph.dirty))
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("issues", b.record["id"]), files=files)
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved_id, self.open_after = b.record["id"], open_after
        saved = self.db.by_id("issues", self.saved_id) or {}
        msg = "" if open_after else b.message
        if msg and saved.get("no") and saved["no"] != b.record.get("no"):
            msg = msg.replace(str(b.record.get("no")), str(saved["no"]), 1)
        self.notify(" · ".join(x for x in (msg, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True

    def delete(self) -> bool:
        if not delete_issue(self, self.db, self.writer, self.iid, self.notify):
            return False
        self.deleted = True
        self.accept()
        return True


def delete_issue(parent, db: Db, writer, iid: str, notify) -> bool:
    """이슈 삭제 (v6 delIssue) — 물음에 함께 지워지는 기록 수 · 끊기는 후속 건. 지운 뒤 10초 동안 되돌리기 (v6 offerUndo)."""
    q = IF.delete_info(db, iid)
    body = "\n".join(q["items"]) + (f"\n\n{q['note']}" if q["note"] else "") + "\n\n사진 · 첨부 파일은 남겨 둡니다."
    if not _confirm(parent, q["title"], body, ok="삭제"):
        return False
    b = IF.delete_issue(db, iid)
    if b.error:
        QMessageBox.warning(parent, "삭제하지 못했습니다", b.error)
        return False
    t = Track(db, writer)
    ok, err, warns = t.save(b.changes)
    if not ok:                 # 묶음의 앞부분은 저장됐을 수 있음 (저장된 것은 메모리에도 반영됨)
        QMessageBox.critical(parent, "삭제하지 못했습니다", err + "\n\n일부는 이미 저장됐을 수 있습니다 — 예: 불량의 이슈 연결은 끊겼지만 이슈는 남아 있음. "
                             "목록을 확인하고 다시 삭제하세요.")
        return False
    notify(" · ".join(x for x in (b.message, *warns) if x))
    t.offer(b.message)
    return True


class IssueDialog(QDialog):
    """이슈 상세 창 (v6 issShow)."""

    def __init__(self, db: Db, writer, iid: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = "",
                 route: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.iid = db, writer, iid
        self.notify = notify or (lambda m: None)
        self.readonly_reason = readonly_reason
        self.changed = False
        self.closed_by_delete = False
        self.route = IF.first_route(db, iid, route)
        fit_dialog(self, 1180, 860, "issue_form")
        v = QVBoxLayout(self)
        if writer is None:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        self.head = QLabel(wordWrap=True, textFormat=Qt.RichText)
        v.addWidget(self.head)
        self.ph_host = QVBoxLayout()           # 이슈 사진 (v6 issPhotos — 누르면 크게 보기). 붙이기 · 빼기는 '수정' 창에서
        self.ph_host.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.ph_host)
        self.ph_box: AttachBox | None = None
        body = QHBoxLayout()
        v.addLayout(body, 1)
        self.logbox = QVBoxLayout()
        body.addLayout(self.logbox, 3)
        side = QVBoxLayout()
        body.addLayout(side, 2)
        self.route_box = QFrame(objectName="panel")
        rv = QVBoxLayout(self.route_box)
        rv.addWidget(QLabel(f"<b>처리 방향</b> <span style='color:{T['sub']};font-size:12px'>이슈 내용이 넘어갑니다. 여러 번 보낼 수 있습니다. "
                            "FAR · NCR은 불량 등록 뒤에 합니다</span>", wordWrap=True))
        self.rgroup = QButtonGroup(self)
        self.rbtn: dict[str, QRadioButton] = {}
        for r in IF.ROUTES:
            b = QRadioButton(f"{r['l']} — {r['w']}")
            self.rgroup.addButton(b)
            b.toggled.connect(lambda on, k=r["k"]: on and self._set_route(k))
            rv.addWidget(b)
            self.rbtn[r["k"]] = b
        self.prev = QLabel(wordWrap=True, textFormat=Qt.RichText)
        rv.addWidget(self.prev)
        self.cta = QPushButton(objectName="primary")
        self.cta.clicked.connect(self.go_route)
        rv.addWidget(self.cta)
        side.addWidget(self.route_box)
        self.follow_box = QFrame(objectName="panel")
        self.fv = QVBoxLayout(self.follow_box)
        side.addWidget(self.follow_box)
        side.addStretch(1)
        bar = QHBoxLayout()
        self.b_del = QPushButton("삭제", objectName="danger")
        self.b_del.clicked.connect(self.delete)
        self.b_reopen = QPushButton("다시 열기")
        self.b_reopen.clicked.connect(self.reopen)
        self.b_edit = QPushButton("수정")
        self.b_edit.clicked.connect(self.edit)
        self.b_close = QPushButton("닫기")
        self.b_close.clicked.connect(self.reject)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save_all)
        self.b_offer = QPushButton()          # 안내 단추 (v6 offerAction — 이슈에서 등록한 귀책 미정 불량의 'FAR 요청', 12초 뒤 숨김)
        self.b_offer.hide()
        self.b_offer.clicked.connect(self._offer_go)
        self._offer_fn = None
        self._offer_timer = QTimer(self, singleShot=True, interval=12000)
        self._offer_timer.timeout.connect(lambda: (self.b_offer.hide(), self.offer_msg.hide()))
        self.offer_msg = QLabel(objectName="muted", wordWrap=True)
        self.offer_msg.hide()
        for b in (self.b_del, self.b_reopen):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.offer_msg)
        bar.addWidget(self.b_offer)
        for b in (self.b_edit, self.b_close, self.b_save):
            bar.addWidget(b)
        v.addLayout(bar)
        self.logw: LogDialog | None = None
        self.refresh()

    # ---- 보이기 ----
    def refresh(self) -> None:
        d = IF.detail(self.db, self.iid)
        if not d:
            self.reject()
            return
        ro = self.writer is None or d["closed"]
        self.setWindowTitle(f"{d['no']} 이슈")
        bits = [f"<span style='color:{T['sub']};font-family:monospace'>{escape(d['no'])}</span>", badge(*d["urg"])]
        if d["special"]:
            bits.append(badge("CC/SC 특별특성", "svA"))
        bits += [badge(*d["status"]), f"<b style='font-size:17px'>{escape(d['title'])}</b>"]
        kv = "".join(f"<td style='padding:6px 18px 0 0;vertical-align:top'><span style='color:{T['sub']};font-size:12px'>{escape(k)}</span><br>"
                     + (f"<b style='color:{T['ok'] if c == 'ok' else T['red']}'>{escape(val)}</b>" if c else f"<b>{escape(val)}</b>")
                     + (f"<br>{escape(s)}" if s else "") + "</td>" for k, val, s, c in d["kv"])
        desc = (f"<div style='background:{T['bg']};padding:8px 10px;margin-top:8px'>{escape(d['desc']).replace(chr(10), '<br>')}</div>"
                if d["desc"] else "")
        self.head.setText(" ".join(bits) + f"<table><tr>{kv}</tr></table>" + desc)
        ids = list((self.db.by_id("issues", self.iid) or {}).get("photos") or [])
        if self.ph_box is None or self.ph_box.ids() != ids:
            if self.ph_box is not None:
                self.ph_box.setParent(None)
                gone(self.ph_box)
            self.ph_box = AttachBox(self.db, ids, editable=False, mode="chip")
            self.ph_box.setVisible(bool(ids))
            self.ph_host.addWidget(self.ph_box)
        # 기록 (닫힌 이슈 · 보기 전용이면 보기만)
        if self.logw is None or self.logw.ro != ro:
            if self.logw is not None:
                self.logw.setParent(None)
                gone(self.logw)
            self.logw = LogDialog(self.db, self.writer, self.iid, parent=self, notify=self._log_saved, kind="issue", ro=ro)
            self.logw.setWindowFlags(Qt.Widget)
            self.logw.b_close.hide()
            self.logbox.addWidget(self.logw)
        else:
            self.logw._reload()
        # 처리 방향
        self.route_box.setVisible(not ro)
        for k, b in self.rbtn.items():
            b.blockSignals(True)
            b.setChecked(k == self.route)
            b.blockSignals(False)
        r = IF.ROUTE_BY[self.route]
        warn = (f"<div style='color:{T['warn']}'>진행 중인 후속 건 {len(d['open'])}건 — 종결해도 후속 건은 각자 계속 진행됩니다</div>"
                if self.route == "close" and d["open"] else "")
        self.prev.setText(f"<span style='color:{T['sub']};font-size:12px'><b>누르면 만들어지는 것</b></span><ul style='margin:2px 0'>"
                          + "".join(f"<li>{escape(x)}</li>" for x in r["m"]) + "</ul>" + warn)
        self.cta.setText(r["cta"])
        # 후속 건
        while self.fv.count():
            it = self.fv.takeAt(0)
            if it.widget():
                gone(it.widget())
        self.fv.addWidget(QLabel(f"<b>후속 건</b> <span style='color:{T['sub']};font-size:12px'>이 이슈에서 만든 기록</span>"))
        self.follow_btns: list[QPushButton] = []
        for x in d["follow"]:
            b = QPushButton(f"[{x['tag'][0]}] {x['text']}  " + " · ".join(t for t, _ in x["badges"]))
            b.setStyleSheet("text-align:left")
            b.clicked.connect(lambda _=False, y=x: self.open_follow(y["kind"], y["id"]))
            self.fv.addWidget(b)
            self.follow_btns.append(b)
        if not d["follow"]:
            self.fv.addWidget(QLabel("아직 없습니다 — 처리 방향을 정하면 여기에 이어집니다.", objectName="muted", wordWrap=True))
        self.b_link = QPushButton("등록된 불량 연결")
        self.b_link.setVisible(not ro)
        self.b_link.clicked.connect(lambda _=False: self.link_defects())
        self.fv.addWidget(self.b_link)
        if d["note"]:
            self.note = QLabel(d["note"], objectName="muted", wordWrap=True)
            self.fv.addWidget(self.note)
        # 아래 단추
        w_ok = self.writer is not None
        self.b_del.setVisible(w_ok)
        self.b_reopen.setVisible(w_ok and d["closed"])
        self.b_edit.setVisible(w_ok)
        self.b_save.setVisible(w_ok)

    def _set_route(self, k: str) -> None:
        self.route = k
        self.refresh()

    def _log_saved(self, msg: str) -> None:
        self.changed = True
        self.notify(msg)
        self.refresh()

    # ---- 처리 방향 ----
    def go_route(self) -> str:
        k = self.route
        if self.writer is None:
            return ""
        if k == "close":
            q = IF.close_question(self.db, self.iid)
            body = "\n".join([q["msg"], *q["items"]]).strip()
            r = _reason(self, q["title"], body, "종결 사유", q["ph"])
            if r is None:
                return ""
            self._save(IF.close_issue(self.db, self.iid, r))
        elif k == "defect":
            self.add_defect()
        elif k == "qrqc":
            self.add_qrqc()
        else:
            from .rca_new import from_issue
            if from_issue(self, self.db, self.writer, self.iid, notify=self.notify):
                self.changed = True
                self.refresh()
        return k

    def add_defect(self):
        """불량 등록 창을 이슈 내용으로 채워 엶 — 저장하면 이슈의 후속 건으로 연결 (v6 issRoute 'defect' · issAfterDefect)."""
        from .defect_form import DefectForm
        dlg = DefectForm(self.db, self.writer, None, parent=self, notify=self.notify, preset=IF.defect_preset(self.db, self.iid),
                         issue_id=self.iid)
        dlg.exec()
        if dlg.saved_any:                 # 연결이 거부돼도 불량은 저장됐을 수 있음 — 다시 그림
            self.changed = True
            self.refresh()
        if dlg.saved_id:
            if dlg.offer:
                did = dlg.saved_id
                self.offer(*dlg.offer, lambda: self.open_inv(did))
        return dlg

    def link_defects(self) -> bool:
        """이미 등록한 불량을 골라 이 이슈의 후속 건으로 연결."""
        from .link_def import link_defects
        ok = link_defects(self, self.db, self.writer, "issue", self.iid, notify=self.notify)
        if ok:
            self.changed = True
            self.refresh()
        return ok

    def add_qrqc(self):
        """신속대응 등록 창을 이슈 내용으로 채워 엶 — 저장하면 그 신속대응 창을 엶 (v6 issRoute 'qrqc' · saveQrqc → qqOpen)."""
        from ...domain import qrqc_form as QF
        from .qrqc_form import QrqcFormDialog, open_qrqc
        dlg = QrqcFormDialog(self.db, self.writer, None, parent=self, notify=self.notify, pre=QF.issue_preset(self.db, self.iid))
        dlg.exec()
        if dlg.saved_any:
            self.changed = True
            self.refresh()
        if dlg.saved_id:
            open_qrqc(self, self.db, self.writer, dlg.saved_id, notify=self.notify, readonly_reason=self.readonly_reason)
            self.refresh()
        return dlg

    def offer(self, text: str, label: str, fn: Callable[[], object]) -> None:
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
        """FAR 요청 (v6 editInv(id, 'inv_farReq'))."""
        from .inv import InvDialog
        if not self.db.by_id("defects", did):
            return None
        dlg = InvDialog(self.db, self.writer, did, focus="inv_farReq", parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.changed = True
            self.refresh()
        return dlg

    def open_follow(self, kind: str, rid: str):
        if kind == "defect":
            from .defect_form import DefectForm
            dlg = DefectForm(self.db, self.writer, rid, parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        elif kind == "ncr":
            from .ncr_form import open_ncr_window
            dlg = open_ncr_window(self, self.db, self.writer, rid, notify=self.notify, readonly_reason=self.readonly_reason)
            self.changed = self.changed or dlg.changed
            self.refresh()
            return dlg
        elif kind == "qrqc":
            from .qrqc_form import open_qrqc
            dlg = open_qrqc(self, self.db, self.writer, rid, notify=self.notify, readonly_reason=self.readonly_reason)
            if dlg is not None:
                self.changed = self.changed or dlg.changed
            self.refresh()
            return dlg
        else:                                 # RCA (6단계-가2a)
            from .rca_case import open_case_window
            dlg = open_case_window(self, self.db, self.writer, rid, notify=self.notify, readonly_reason=self.readonly_reason)
            if dlg is not None:
                self.changed = self.changed or dlg.changed
            self.refresh()
            return dlg
        dlg.exec()
        if dlg.saved_id:
            self.changed = True
        self.refresh()
        return dlg

    # ---- 아래 단추 ----
    def _save(self, b) -> bool:
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("issues", self.iid))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.changed = True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        self.refresh()
        return True

    def reopen(self) -> bool:
        no = (self.db.by_id("issues", self.iid) or {}).get("no")
        r = _reason(self, f"{no} 이슈를 다시 열까요?", "", "다시 여는 사유", "예: 동일 현상 재발")
        return r is not None and self._save(IF.reopen_issue(self.db, self.iid, r))

    def delete(self) -> bool:
        if not delete_issue(self, self.db, self.writer, self.iid, self.notify):
            return False
        self.changed = self.closed_by_delete = True
        self.accept()
        return True

    def edit(self):
        """수정 창 (v6 editIssue(id)) — 저장하면 상세를 다시 그림, 거기서 삭제하면 이 창도 닫음."""
        dlg = IssueFormDialog(self.db, self.writer, self.iid, parent=self, notify=self.notify)
        dlg.exec()
        if dlg.deleted:
            self.changed = self.closed_by_delete = True
            self.accept()
        elif dlg.saved_id:
            self.changed = True
            self.refresh()
        return dlg

    def save_all(self) -> bool:
        """v6 issSaveAll — 쓰던 기록이 있으면 저장하고 창을 닫음. 고치는 중인 기록이 있으면 먼저 끝내라고 함."""
        lw = self.logw
        if lw is not None and lw.editing():
            QMessageBox.information(self, "저장", "수정 중인 기록을 먼저 저장하거나 취소하세요")
            return False
        if lw is not None and lw.draft() is not None and not lw.commit():
            return False
        self.notify("저장했습니다")
        self.accept()
        return True


def open_issue(parent, db: Db, writer, iid: str, notify=None, readonly_reason: str = "", route: str = "") -> IssueDialog | None:
    if not db.by_id("issues", iid):
        return None
    dlg = IssueDialog(db, writer, iid, parent=parent, notify=notify, readonly_reason=readonly_reason, route=route)
    dlg.exec()
    return dlg
