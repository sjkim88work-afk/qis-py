"""누르면 하는 일 — v6 onclick (함수 이름, 인자…) 을 이 프로그램의 창 · 화면으로 잇는다 (대시보드 · 진행 현황이 같이 씀).

쓰는 화면이 가진 것: db · writer · readonly_reason · nav(화면, 거르기) · refresh() · note(글). dashGo 는 대시보드의 m() (기준월) 을 씀.
아직 없는 화면 · 창 (NOT_YET) 은 안내만 한다.
"""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ..domain import dash as D

NOT_YET: dict[str, str] = {}          # 아직 없는 화면 (이름 → 안내) — 6단계-사1 에서 설정 화면이 생겨 비었음


class ActRunner:
    # ---- 누르면 하는 일 (v6 onclick) ----
    def _done(self, changed: bool) -> None:
        if changed:
            self.refresh()

    def _not_yet(self, what: str) -> None:
        QMessageBox.information(self, what, f"{what} 화면은 이 버전에 없습니다.")

    def run(self, a) -> object:
        """Act (함수 이름, 인자…) 를 이 프로그램의 창 · 화면으로."""
        if not a:
            return None
        fn, args = a[0], list(a[1:])
        db, w, rr, note = self.db, self.writer, self.readonly_reason, self.note
        if fn == "go":
            key = args[0]
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            if len(args) > 1:       # 협력사 품질은 기간 ({from, to} — 대시보드 파레토 카드), 그 밖은 정기검사 거르기 이름
                return self.nav(key, args[1] if isinstance(args[1], dict) else {"ipf": args[1]})
            return self.nav(key, None)
        if fn == "dashGo":
            key, filt = D.dash_go(args[0], self.m())
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            return self.nav(key, filt)
        if fn in ("editDefect", "openLog", "openCost", "editInv", "editIca", "ncrFromDefect") and args and not db.by_id("defects", args[0]):
            return None
        if fn == "editDefect":
            from .pages.defect_form import DefectForm
            dlg = DefectForm(db, w, args[0] if args else None, parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.saved_any or dlg.saved_id is not None)
            return dlg
        if fn == "openLog":
            from .pages.logbook import LogDialog
            dlg = LogDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "openCost":
            from .pages.cost import CostDialog
            dlg = CostDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editInv":
            from .pages.inv import InvDialog
            dlg = InvDialog(db, w, args[0], stage=args[2] if len(args) > 2 else "", parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editIca":
            from .pages.ica import IcaDialog
            while True:                   # 재대책 뒤에는 v6 처럼 창을 다시 엶
                dlg = IcaDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
                ok = dlg.exec()
                self._done(bool(ok))
                if not (ok and dlg.reopen):
                    return dlg
        if fn == "ncrFromDefect":
            from .pages.ncr_form import issue_from_defect
            dlg = issue_from_defect(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editNcr":
            from .pages.ncr_form import open_ncr_window
            if not db.by_id("ncrs", args[0]):
                return None
            mode = args[2] if len(args) > 2 and args[2] else None        # v6 editNcr(id, preset, mode) — 'issue' (발행 · 통보) · 'verify' (검증)
            dlg = open_ncr_window(self, db, w, args[0], mode=mode, notify=note, readonly_reason=rr)
            self._done(dlg.changed)
            return dlg
        if fn in ("ncrQuickNotify", "ncrNudge", "ncrQuickReply"):
            from .pages.ncr_actions import Actions
            ac = Actions(self, db, w, note, self.refresh, open_form=lambda nid, mode: self.run(("editNcr", nid, None, mode)))
            return {"ncrQuickNotify": ac.notify_done, "ncrNudge": ac.nudge, "ncrQuickReply": ac.reply}[fn](args[0])
        if fn == "ppmScarIssue":
            from ..domain.ppm import ppm_scar_preset
            from .pages.ncr_form import NcrDialog
            p = ppm_scar_preset(db, args[0])
            if not p:
                return None
            dlg = NcrDialog(db, w, None, parent=self, notify=note, readonly_reason=rr, preset=p)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "supCert":
            from .pages.cert import CertDialog
            if not db.by_id("suppliers", args[0]):
                return None
            dlg = CertDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "issOpen":
            from .pages.issue_form import open_issue
            dlg = open_issue(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editIssue":
            from .pages.issue_form import IssueFormDialog, open_issue
            dlg = IssueFormDialog(db, w, None, parent=self, notify=note)
            dlg.exec()
            if dlg.saved_id:
                self.refresh()
                if dlg.open_after:
                    open_issue(self, db, w, dlg.saved_id, notify=note, readonly_reason=rr)
                    self.refresh()
            return dlg
        if fn == "qqOpen":
            from .pages.qrqc_form import open_qrqc
            dlg = open_qrqc(self, db, w, args[0], notify=note, readonly_reason=rr, crit=args[1] if len(args) > 1 else "")
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editQrqc":
            from .pages.qrqc_form import QrqcFormDialog, open_qrqc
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
            if kind == "rca":
                return self.run(("czOpenCase", rid))
            if kind == "insp":              # v6 openCase: 부품 id → 그 부품의 정기검사 이력
                p = db.by_id("parts", rid)
                return self.run(("inspHistory", p.get("partNo"))) if p else None
            return None
        if fn == "czOpenCase":
            from .pages.rca_case import open_case_window
            dlg = open_case_window(self, db, w, args[0], tab=args[1] if len(args) > 1 else "", notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "czFromDefect":
            from .pages.rca_new import from_defect
            ch = from_defect(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(ch)
            return ch
        if fn == "saOpen":                  # 협력사 심사 (심사 현황에서)
            from .pages.supaudit import AuditDialog
            if not db.by_id("saudits", args[0]):
                return None
            dlg = AuditDialog(db, w, args[0], parent=self, focus=args[1] if len(args) > 1 else "", notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.saved_any)
            return dlg
        if fn == "inspHistory":
            from .pages.insp import open_history
            dlg = open_history(self, db, w, args[0] if args else None, notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editInsp":
            from .pages.insp import edit_insp
            ch = edit_insp(self, db, w, args[0] if args else None, args[1] if len(args) > 1 else None, notify=note, readonly_reason=rr)
            self._done(ch)
            return ch
        if fn == "inspModelCycles":
            from .pages.insp import model_cycles
            ch = model_cycles(self, db, w, notify=note)
            self._done(ch)
            return ch
        return None
