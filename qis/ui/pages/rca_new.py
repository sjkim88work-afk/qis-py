"""RCA 만들기 — 새 RCA 창 (v6 czNewCaseModal) 과 불량 · NCR · 이슈에서 RCA 요청 (v6 czFromDefect · czFromNcr · issRoute 'rca').

규칙 · 물음 · 저장 묶음은 qis/domain/rca_new.py. 여기서는 묻고, 저장하고 (기존 저장 경로 save_changes), 만든 RCA 창을 연다.
저장이 거부되면 파일 · 메모리는 그대로 (save_changes). 보기 전용이면 만들지 않고 안내만 한다 (이미 있는 RCA 는 보기 전용으로 엶).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from ...domain import Db
from ...domain import qrqc_rca as QR
from ...domain import rca_case as C
from ...domain import rca_new as N
from .. import guard
from ..fit import fit_dialog
from ..widgets import Combo, grow_text
from ..picker import part_picker
from .defect_form import built_or_wait, save_changes
from .issue_form import _confirm

RO_MSG = "보기 전용 — 이 DB 에는 RCA 를 만들 수 없습니다"


def ask_text(q: dict) -> str:
    """v6 askConfirm 의 글 · 줄 · 덧붙임을 한 덩어리로."""
    return "\n".join([x for x in [q.get("msg") or ""] if x] + [f"· {x}" for x in q.get("items") or []] + ([q["note"]] if q.get("note") else []))


def ask(parent, q: dict, ok: str = "") -> bool:
    return _confirm(parent, q["title"], ask_text(q), ok or q.get("ok") or "확인")


def seq0(db: Db) -> int:
    """v6 db.meta.caseSeq — 이 프로그램을 켜 둔 동안 지운 RCA 번호를 다시 쓰지 않게 (v6 도 새로 열면 잊음)."""
    return getattr(db, "case_seq", 0)


def save_new(parent, db: Db, writer, d, notify: Callable[[str], None], src: tuple | None = None) -> str | None:
    """만든 RCA 묶음을 저장. 돌려줌: 저장한 RCA id (거부 · 저장할 것 없음이면 None).
    src: RCA 를 요청한 기록 (coll, id) — 남이 먼저 고쳤으면 연결만 말없이 빠지지 않게 함께 거부됨 (함께 쓰기)."""
    if d is None:
        return None
    if not d.changes or not d.ret:
        if d.toast:
            notify(d.toast)
        return None
    ok, err, side = save_changes(db, writer, d.changes, main=[("cases", d.ret), *([src] if src and db.revs is not None else [])])
    if not ok:
        QMessageBox.warning(parent, "저장하지 못했습니다", err)
        return None
    db.case_seq = max(seq0(db), d.seq)
    notify(" · ".join(x for x in (d.toast, *side) if x))
    return d.ret


T_WAIT = ("앞서 요청한 RCA가 저장됐는지 아직 확인하지 못했습니다 — RCA가 두 건이 되지 않도록 이번에는 만들지 않았습니다.\n"
          "열린 창을 모두 닫고 목록이 새로 고쳐지면, 만들어졌는지 확인한 뒤 다시 하세요.")


def _built(parent, db: Db, make, by=None):
    """새 RCA 의 저장 묶음. 불량 · NCR · 이슈 · 신속대응 어디서 요청하든 한 가지 일로 봄 — 같은 일로 두 건을 만들지 않게."""
    return built_or_wait(parent, db, "rca", make, T_WAIT, by)


def _open(parent, db: Db, writer, cid: str, notify, readonly_reason: str = ""):
    from .rca_case import open_case_window
    return open_case_window(parent, db, writer, cid, notify=notify, readonly_reason=readonly_reason)


def from_defect(parent, db: Db, writer, did: str, notify: Callable[[str], None] = lambda m: None, readonly_reason: str = "") -> bool:
    """불량의 'RCA 요청' (v6 czFromDefect). 돌려줌: 저장한 것이 있음."""
    p = N.defect_plan(db, did)
    k = p["kind"]
    if k == "open":
        dlg = _open(parent, db, writer, p["case"]["id"], notify, readonly_reason)
        return bool(dlg is not None and dlg.changed)
    if not k:
        return False
    if writer is None:
        QMessageBox.information(parent, "RCA", readonly_reason or RO_MSG)
        return False
    if k == "new" and not ask(parent, p["ask"]):
        return False
    cid = save_new(parent, db, writer, _built(parent, db, lambda: N.from_defect(db, did, seq0=seq0(db))), notify, ("defects", did))
    if not cid:
        return False
    _open(parent, db, writer, cid, notify)
    return True


def from_ncr(parent, db: Db, writer, nid: str, notify: Callable[[str], None] = lambda m: None) -> bool:
    """NCR 의 'RCA 요청' 중 새 RCA (v6 czFromNcr — 열기 · 연결 · 불량 없음은 ncr_actions)."""
    if writer is None:
        QMessageBox.information(parent, "RCA", RO_MSG)
        return False
    if not ask(parent, N.ncr_ask(db, nid)):
        return False
    cid = save_new(parent, db, writer, _built(parent, db, lambda: N.from_ncr(db, nid, seq0=seq0(db))), notify, ("ncrs", nid))
    if not cid:
        return False
    _open(parent, db, writer, cid, notify)
    return True


def from_issue(parent, db: Db, writer, iid: str, notify: Callable[[str], None] = lambda m: None) -> bool:
    """이슈의 처리 방향 'RCA 요청' → 'RCA 만들기' (v6 issRoute 'rca')."""
    q = N.issue_ask(db, iid)
    if not q:
        return False
    if writer is None:
        QMessageBox.information(parent, "RCA", RO_MSG)
        return False
    if not ask(parent, q):
        return False
    d = _built(parent, db, lambda: N.from_issue(db, iid, seq0=seq0(db)))
    if d is None or not d.changes or not d.ret:
        return False
    ok, err, side = save_changes(db, writer, d.changes, main=[("cases", d.ret), ("issues", iid)])
    if not ok:
        QMessageBox.warning(parent, "저장하지 못했습니다", err)
        return bool(db.by_id("cases", d.ret))
    db.case_seq = max(seq0(db), d.seq)
    notify(" · ".join(x for x in (d.toast, *side) if x))
    _open(parent, db, writer, d.ret, notify)
    return True


def from_qrqc(parent, db: Db, writer, rid: str, notify: Callable[[str], None] = lambda m: None, readonly_reason: str = "") -> bool:
    """신속대응의 'RCA로 넘기기' (v6 에 없음). 이미 넘겼으면 그 RCA 를 엶. 돌려줌: 저장한 것이 있음."""
    p = QR.plan(db, rid)
    if p["kind"] == "open":
        dlg = _open(parent, db, writer, p["case"]["id"], notify, readonly_reason)
        return bool(dlg is not None and dlg.changed)
    if not p["kind"]:
        return False
    if writer is None:
        QMessageBox.information(parent, "RCA", readonly_reason or RO_MSG)
        return False
    if not ask(parent, p["ask"]):
        return False
    d = _built(parent, db, lambda: QR.handover(db, rid, seq0=seq0(db)))
    if d is None:
        return False
    ok, err, side = save_changes(db, writer, d.changes, main=[("cases", d.ret), ("qrqcs", rid)])
    if not ok:
        QMessageBox.warning(parent, "저장하지 못했습니다", err)
        return bool(db.by_id("cases", d.ret))
    db.case_seq = max(seq0(db), d.seq)
    notify(" · ".join(x for x in (d.toast, *side) if x))
    _open(parent, db, writer, d.ret, notify)
    return True


class NewCaseDialog(QDialog):
    """새 RCA (v6 czNewCaseModal). '등록' 하면 저장하고 그 RCA 창을 엶 (saved_id)."""

    def __init__(self, db: Db, writer, parent=None, notify: Callable[[str], None] | None = None):
        super().__init__(parent)
        self._mine = object()                   # 이 창에서 보낸 것임을 가림 (고쳐서 다시 누를 수 있게)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.saved_id: str | None = None
        self.setWindowTitle("새 RCA")
        fit_dialog(self, 640, 560, "rca_new")
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.w: dict[str, object] = {}
        self.w["Title"] = QLineEdit(placeholderText="예: 도어래치 스프링 파단")
        f.addRow("제목 *", self.w["Title"])
        self.w["Origin"] = self._combo(C.opts(db, "Origin"), N.NEW_DEFAULT["Origin"])
        f.addRow("발생원천", self.w["Origin"])
        part = QLineEdit(placeholderText="번호·품명·협력사로 검색")
        self.pick = part_picker(part, db)
        self.w["part"] = part
        f.addRow("품번", part)
        self.w["DefectType"] = self._combo(C.opts(db, "DefectType"), "")
        f.addRow("불량유형", self.w["DefectType"])
        self.w["DefectQty"] = QLineEdit()
        f.addRow("불량수량 (EA)", self.w["DefectQty"])
        self.w["Description"] = QPlainTextEdit()
        grow_text(self.w["Description"], 90)          # 글에 맞춰 자람 (마감 2)
        f.addRow("불량내용", self.w["Description"])
        for k, lab in (("SevS", "심각도 S"), ("ImpI", "영향도 I"), ("Response", "대응방향")):
            self.w[k] = self._combo(C.opts(db, k), "")
            f.addRow(lab, self.w[k])
        v.addLayout(f)
        hp = QLabel(N.NEW_HELP, objectName="muted", wordWrap=True)
        v.addWidget(hp)
        self.msg = QLabel(objectName="muted", wordWrap=True)
        v.addWidget(self.msg)
        foot = QHBoxLayout()
        foot.addStretch(1)
        b0 = QPushButton("취소")
        b0.clicked.connect(self.reject)
        foot.addWidget(b0)
        self.b_ok = QPushButton("등록", objectName="primary")
        self.b_ok.clicked.connect(self.register)
        foot.addWidget(self.b_ok)
        v.addLayout(foot)
        self._first = guard.snapshot(self)        # 닫을 때 바뀐 것이 있는지 견줌

    def reject(self) -> None:
        """취소 · Esc · ✕ — 쓰던 내용이 있으면 먼저 물음."""
        if guard.changed(self, self._first) and not guard.discard_ok(self):
            return
        super().reject()

    @staticmethod
    def _combo(L: list, cur: str) -> QComboBox:
        cb = Combo()
        for val, t in L:
            cb.addItem(t, val)
        cb.setCurrentIndex(max(0, cb.findData(cur)))
        return cb

    def values(self) -> dict:
        o = {}
        for k, w in self.w.items():
            o[k] = w.currentData() if isinstance(w, QComboBox) else w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text()
        return o

    def register(self) -> bool:
        if self.writer is None:
            self.msg.setText(RO_MSG)
            return False
        form = self.values()
        chk = N.new_check(self.db, form)
        if "error" in chk:
            self.msg.setText(chk["error"])
            self.w["Title"].setFocus()
            return False
        if "ask" in chk and not ask(self, chk["ask"]):
            return False
        cid = save_new(self, self.db, self.writer, _built(self, self.db, lambda: N.new_case(self.db, form, seq0=seq0(self.db)), by=self._mine), self.notify)
        if not cid:
            return False
        self.saved_id = cid
        self.accept()
        return True


def new_case(parent, db: Db, writer, notify: Callable[[str], None] = lambda m: None) -> str | None:
    """'+ 새 RCA' — 등록하면 그 RCA 창을 엶. 돌려줌: 만든 RCA id."""
    dlg = NewCaseDialog(db, writer, parent=parent, notify=notify)
    dlg.exec()
    if dlg.saved_id:
        _open(parent, db, writer, dlg.saved_id, notify)
    return dlg.saved_id
