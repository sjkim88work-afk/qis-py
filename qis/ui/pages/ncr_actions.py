"""NCR 빠른 처리 화면 — 묻고(v6 askConfirm) · 저장하고 · 알림. 규칙은 qis/domain/ncr_actions.py (v6.1 과 같음 — tests/test_ncr_actions_golden.py).

목록(NcrPage)과 NCR 창(NcrDialog)이 같이 쓴다. ask 를 바꿔 끼우면 시험에서 물음에 답할 수 있다.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QVBoxLayout)

from ...domain import Db, again
from ...domain import logs as G
from ...domain import ncr_actions as A
from ..widgets import Combo, grow_text


def ask_box(parent, title: str, body: str, ok: str, alt: str = ""):
    """확인 · (다른 길) · 취소 — 돌려줌: True · 'alt' · False."""
    m = QMessageBox(QMessageBox.Question, title, body, parent=parent)
    b_ok = m.addButton(ok, QMessageBox.AcceptRole)
    b_alt = m.addButton(alt, QMessageBox.ActionRole) if alt else None
    m.addButton("취소", QMessageBox.RejectRole)
    m.exec()
    c = m.clickedButton()
    return True if c is b_ok else ("alt" if alt and c is b_alt else False)


class Actions:
    """빠른 처리 묶음. open_form(nid, mode) = 처리 뒤 창을 열 때 (회신 화면 열기 · 재대책 뒤 회신 화면).
    offer(단추 글, 할 일) = 저장 뒤 안내와 함께 고를 수 있는 일 (v6 offerAction — 회신 접수 뒤 '지금 평가하기')."""

    def __init__(self, parent, db: Db, writer, notify: Callable[[str], None], refresh: Callable[[], None],
                 open_form: Callable[[str, str], object] | None = None, ask=None,
                 offer: Callable[[str, Callable[[], object]], None] | None = None, on_start: Callable[[], None] | None = None):
        self.parent, self.db, self.writer, self.notify, self.refresh = parent, db, writer, notify, refresh
        self.open_form = open_form or (lambda nid, mode: None)
        self.offer = offer
        self.on_start = on_start or (lambda: None)      # 빠른 처리를 시작할 때 (목록: 앞의 '지금 평가하기' 단추를 숨김 — 다른 NCR 을 가리키지 않게)
        self.ask = ask or (lambda title, body, ok, alt="": ask_box(parent, title, body, ok, alt))

    def _built(self, nid: str, what: tuple, make):
        """what: 하는 일과 적은 내용 — 내용이 다른 독촉 둘은 서로 다른 기록."""
        return again.build(self.db, self.db, ("ncrs", nid, *what), make)

    def _save(self, b, nid: str, main: bool = True, undo: bool = False) -> bool:
        if b.error:
            QMessageBox.warning(self.parent, "저장 전 확인", b.error)
            return False
        if not b.changes:
            return False
        from ..undo import Track
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(b.changes, main=("ncrs", nid) if main else None)
        if not ok:
            QMessageBox.critical(self.parent, "저장하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if undo:
            t.offer(b.message)                   # 10초 안에 되돌리기 (v6 offerUndo)
        if warns:
            QMessageBox.information(self.parent, "저장 알림", "\n".join(warns))
        self.refresh()
        if b.action and self.offer:                    # v6 offerAction — '지금 평가하기' 는 회신 화면을 엶
            self.offer(b.action, lambda: self.open_form(nid, "reply"))
        return True

    def can(self) -> bool:
        return self.writer is not None

    def notify_done(self, nid: str) -> bool:
        self.on_start()
        n = self.db.by_id("ncrs", nid)
        if not n or not self.can():
            return False
        from ...domain.progress import sup_name
        if not self.ask(A.question(self.db, "notify", nid), f"{n.get('no')} · {sup_name(self.db, n.get('supplierId'))}\n\n"
                        f"오늘({self.db.today}) 날짜로 통보 완료를 기록하고, 대책 요청일 · 회신 기한을 다시 계산합니다.", "통보 완료"):
            return False
        return self._save(self._built(nid, ("quick_notify",), lambda: A.quick_notify(self.db, nid)), nid)

    def reply(self, nid: str) -> bool:
        """회신 접수 (회신이 있고 보완요청이면 재회신 접수)."""
        self.on_start()
        n = self.db.by_id("ncrs", nid)
        q = A.question(self.db, "reply", nid) if n else ""
        if not q or not self.can():
            return False
        resub = bool(n.get("replyDate"))
        body = ("재회신 접수일만 기록합니다. 상태가 ‘대책서 검토’로 바뀝니다. 대책서 파일 첨부와 재제출 평가는 NCR의 ‘협력사 회신’ 화면에서 이어서 합니다."
                if resub else "회신일만 기록합니다. 대책서 파일 첨부와 평가는 NCR의 ‘협력사 회신’ 화면에서 이어서 합니다.")
        r = self.ask(q, body, "재회신 접수" if resub else "회신 접수", "회신 화면 열기")
        if r == "alt":
            self.open_form(nid, "reply")
            return False
        if not r:
            return False
        return self._save(self._built(nid, ("quick_reply",), lambda: A.quick_reply(self.db, nid)), nid)

    def nudge(self, nid: str, values: dict | None = None) -> bool:
        """독촉 기록 — 창에서 방법 · 상대 · 내용을 고르고 저장 (values 를 주면 창 없이: 시험용)."""
        self.on_start()
        if not self.db.by_id("ncrs", nid) or not self.can():
            return False
        d = A.nudge_defaults(self.db, nid)
        mail = False
        if values is None:
            dlg = NudgeDialog(self.parent, self.db, nid, d)
            if not dlg.exec():
                return False
            values, mail = dlg.values(), dlg.mail.isChecked() if dlg.mail else False
        v = {**d, **values}
        b = self._built(nid, ("nudge", v["method"], v["party"], v["text"]), lambda: A.nudge(self.db, nid, v["method"], v["party"], v["text"]))
        if b.error:
            QMessageBox.warning(self.parent, "저장 전 확인", b.error)
            return False
        ok = self._save(b, nid)
        if ok and mail:
            m = A.nudge_mail(self.db, nid)
            if m:
                q = QUrl(f"mailto:{m[0]}")
                from urllib.parse import quote
                q.setQuery(f"subject={quote(m[1])}&body={quote(m[2])}")
                QDesktopServices.openUrl(q)
        return ok

    def rework(self, nid: str) -> bool:
        self.on_start()
        q = A.question(self.db, "rework", nid)
        if not q or not self.can():
            return False
        if not self.ask(q, "· 이번 검증 결과(무효)와 검증 LOT는 이력으로 남깁니다\n· 대책서 회신 · 승인을 비우고 오늘 날짜로 대책서를 다시 요청합니다\n"
                           "· 에스컬레이션 횟수에 계속 포함됩니다", "재대책 요청"):
            return False
        return self._save(self._built(nid, ("rework",), lambda: A.rework(self.db, nid)), nid)

    def force(self, nid: str, values: dict | None = None) -> bool:
        """강제 종결 — 창에서 사유를 고르고 저장 (values 를 주면 창 없이: 시험용)."""
        self.on_start()
        if not self.can() or not A.can_force(self.db, nid):
            return False
        if values is None:
            dlg = ForceDialog(self.parent, self.db, nid)
            if not dlg.exec():
                return False
            values = dlg.values()
        return self._save(self._built(nid, ("force_close", values["reason"], values.get("text", "")), lambda: A.force_close(self.db, nid, values["reason"], values.get("text", ""))), nid, undo=True)

    def unforce(self, nid: str) -> bool:
        self.on_start()
        if not self.can() or not A.can_unforce(self.db, nid):
            return False
        n = self.db.by_id("ncrs", nid)
        if not self.ask(f"{n.get('no')} 강제 종결을 취소할까요?", "강제 종결 전 단계로 돌아갑니다. 강제 종결했던 기록은 이력에 남습니다.", "강제 종결 취소"):
            return False
        return self._save(self._built(nid, ("unforce",), lambda: A.unforce(self.db, nid)), nid)

    def delete(self, nid: str) -> bool:
        self.on_start()
        q = A.question(self.db, "delete", nid)
        if not q or not self.can():
            return False
        if not self.ask(q, "\n".join(A.delete_info(self.db, nid)) + "\n\n삭제 후 10초 안에 되돌릴 수 있습니다. 첨부 파일은 남겨 둡니다.", "삭제"):
            return False
        return self._save(self._built(nid, ("delete_ncr",), lambda: A.delete_ncr(self.db, nid)), nid, undo=True)

    def rca(self, nid: str) -> str:
        """RCA 요청 · 열기. 돌려줌: 한 일 (open · link · none · new · '')."""
        self.on_start()
        t = A.rca_target(self.db, nid)
        k = t.get("kind", "")
        if k == "open":
            from .rca_case import open_case_window
            dlg = open_case_window(self.parent, self.db, self.writer, t["case"].get("id"), notify=self.notify)
            if dlg is not None and dlg.changed:
                self.refresh()
        elif k == "link" and self.can():
            if self._save(self._built(nid, ("rca_link",), lambda: A.rca_link(self.db, nid)), nid):
                self.notify(f"RCA {t['case'].get('CaseNo') or ''} 에 이 NCR 을 연결했습니다 (연결 불량의 RCA)")
        elif k == "none":
            QMessageBox.information(self.parent, "RCA", t["message"])
        elif k == "new" and self.can():
            from .rca_new import from_ncr
            if from_ncr(self.parent, self.db, self.writer, nid, notify=self.notify):
                self.refresh()
        return k


class ForceDialog(QDialog):
    """강제 종결 — 지금까지의 대응 · 사유 · 내용."""

    def __init__(self, parent, db: Db, nid: str):
        super().__init__(parent)
        n = db.by_id("ncrs", nid) or {}
        d = A.force_info(db, nid)
        self.setWindowTitle(f"{n.get('no')} 강제 종결")
        self.setMinimumWidth(480)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(d["facts"], wordWrap=True))
        f = QFormLayout()
        self.reason = Combo()
        self.reason.addItems(A.FORCE_REASONS)
        self.reason.setCurrentText(d["reason"])
        self.text = QPlainTextEdit(placeholderText="예: 3회 독촉했으나 회신 없음")
        grow_text(self.text, 70)
        f.addRow("사유", self.reason)
        f.addRow("내용", self.text)
        v.addLayout(f)
        self.err = QLabel("", objectName="muted")
        v.addWidget(self.err)
        v.addWidget(QLabel(f"NCR 을 종결하고 연결 불량 {d['defects']}건의 협력사 대응을 끝냅니다. 미회신 · 강제 종결 건수는 ‘협력사 품질 › NCR 대응 현황’에 남습니다. "
                           "나중에 NCR 창에서 취소할 수 있습니다.", objectName="muted", wordWrap=True))
        bb = QDialogButtonBox()
        bb.addButton("강제 종결", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _ok(self) -> None:
        if self.values()["reason"] == "기타" and not self.values()["text"].strip():
            self.err.setText("사유가 ‘기타’이면 내용을 입력하세요")      # 창을 닫지 않고 알림
            return
        self.accept()

    def values(self) -> dict:
        return {"reason": self.reason.currentText(), "text": self.text.toPlainText()}


class NudgeDialog(QDialog):
    def __init__(self, parent, db: Db, nid: str, d: dict):
        super().__init__(parent)
        n = db.by_id("ncrs", nid) or {}
        self.setWindowTitle(f"{n.get('no')} 회신 독촉")
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.method = Combo()
        for m in G.methods_of(db):
            self.method.addItem(m, m)
        self.method.setCurrentIndex(max(0, self.method.findData(d["method"])))
        self.party = QLineEdit(d["party"])
        self.text = QPlainTextEdit(d["text"])
        grow_text(self.text, 70)          # 글에 맞춰 자람 (마감 2)
        f.addRow("방법", self.method)
        f.addRow("상대 (협력사 담당)", self.party)
        f.addRow("내용", self.text)
        v.addLayout(f)
        self.mail = None
        if d["email"]:
            self.mail = QCheckBox(f"저장 후 메일 초안 열기 ({d['email']})")
            self.mail.setChecked(True)
            v.addWidget(self.mail)
        else:
            v.addWidget(QLabel("협력사 기준정보에 담당자 메일이 없어 메일 초안은 열지 않습니다.", objectName="muted"))
        v.addWidget(QLabel("진행 기록에 ‘협력사 연락’으로 남고, 협력사 F/U에 독촉 횟수가 표시됩니다.", objectName="muted"))
        bb = QDialogButtonBox()
        bb.addButton("독촉 기록", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def values(self) -> dict:
        return {"method": self.method.currentData(), "party": self.party.text(), "text": self.text.toPlainText()}
