"""이슈 상세 창과 신속대응 상세 창이 같이 쓰는 것 — 불량 등록 · 등록된 불량 연결 · 저장 뒤 안내 단추 ('FAR 요청') · 기록 저장 뒤 다시 그리기.

쓰는 창은 db · writer · notify · readonly_reason · changed · refresh() 를 가짐.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QPushButton


class LinkedDefects:
    def _make_offer(self) -> None:
        """안내 글 · 단추 (v6 offerAction — 등록한 귀책 미정 불량의 'FAR 요청', 12초 뒤 숨김). 놓는 자리는 창이 정함."""
        self.offer_msg = QLabel(objectName="muted", wordWrap=True)
        self.b_offer = QPushButton()
        self.b_offer.clicked.connect(self._offer_go)
        self._offer_fn = None
        self._offer_timer = QTimer(self, singleShot=True, interval=12000)
        self._offer_timer.timeout.connect(self._hide_offer)
        self._hide_offer()

    def _hide_offer(self) -> None:
        self.b_offer.hide()
        self.offer_msg.hide()

    def offer(self, text: str, label: str, fn: Callable[[], object]) -> None:
        self.offer_msg.setText(text)
        self.offer_msg.show()
        self.b_offer.setText(label)
        self._offer_fn = fn
        self.b_offer.show()
        self._offer_timer.start()

    def _offer_go(self):
        fn, self._offer_fn = self._offer_fn, None
        self._hide_offer()
        self._offer_timer.stop()
        return fn() if fn else None

    def _touched(self) -> None:
        self.changed = True
        self.refresh()

    def _log_saved(self, msg: str) -> None:
        self.changed = True
        self.notify(msg)
        self.refresh()

    def _new_defect(self, **kw):
        """불량 등록 창 (kw: preset · issue_id · qrqc_id) — 저장하면 다시 그리고, 귀책이 미정이면 'FAR 요청' 을 안내."""
        from .defect_form import DefectForm
        dlg = DefectForm(self.db, self.writer, None, parent=self, notify=self.notify, **kw)
        dlg.exec()
        if dlg.saved_any:                 # 연결이 거부돼도 불량은 저장됐을 수 있음 — 다시 그림
            self._touched()
        if dlg.saved_id and dlg.offer:
            did = dlg.saved_id
            self.offer(*dlg.offer, lambda: self.open_inv(did))
        return dlg

    def _link_defects(self, kind: str, rid: str) -> bool:
        from .link_def import link_defects
        ok = link_defects(self, self.db, self.writer, kind, rid, notify=self.notify)
        if ok:
            self._touched()
        return ok

    def open_inv(self, did: str):
        """FAR 요청 (v6 editInv(id, 'inv_farReq'))."""
        from .inv import InvDialog
        if not self.db.by_id("defects", did):
            return None
        dlg = InvDialog(self.db, self.writer, did, focus="inv_farReq", parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self._touched()
        return dlg
