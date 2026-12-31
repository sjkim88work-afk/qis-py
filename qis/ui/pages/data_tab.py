"""설정 › 데이터 · 백업 탭 (6단계-사2a) — v6.1 srvPanel 의 묶음 셋 + v6 메뉴 '파일 › 백업' 의 일 (지금 백업 · 백업 폴더 열기 · 복원).

파이썬판에는 메뉴 막대가 없어 v6 메뉴의 일을 이 탭의 단추로 둔다. 데이터를 바꾸는 일 (복원) 은 v6 과 같은 확인을 거친 뒤
주 창(host)의 swap_db 로 한다 — 실패하면 qis.db · 메모리 모두 그대로 (qis/backup.py).
보기 전용이면 쓰는 단추를 모두 끔 (변경 이력 보기는 읽기만 해서 켬).
v6.1 의 '읽기 전용 공유' (공유본) 는 파이썬판에서 뺐음 (2026-12-17 — docs/재작성_계획.md 6단계-아).
가져오기 (서버판 data 폴더 · 개인판 HTML 백업 JSON) 도 뺐음 (2026-12-17 사용자 — 혼자 쓰고 v6.1 의 qis.db 를 그대로 읽으므로 필요 없음).
"""
from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ... import backup as B
from ..theme import T


T_PLACE = "데이터는 이 PC의 데이터 폴더(qis.db · 첨부)에 저장됩니다."
T_PLACE_SHARED = "데이터는 회사 네트워크의 공유 폴더(qis.db · 첨부)에 저장됩니다."
T_RESTORE_SHARED = "함께 쓰는 동안에는 복원할 수 없습니다 — 다른 PC 가 열고 있는 데이터를 바꾸게 됩니다."
T_PLACE_SERVER = "데이터는 회사의 QIS 서버에 저장됩니다."
T_NOT_HERE = "백업과 복원은 이 PC 가 아니라 서버에서 합니다. 필요하면 관리자에게 말하세요."
T_AUTO = "하루 한 번(새벽 2시 이후 처음 켜져 있을 때) 프로그램이 DB · 첨부를 백업 폴더에 저장합니다."
T_RESTORE = "백업 DB 파일(backup/db/qis_*.sqlite)로 지금 데이터를 바꿉니다. 지금 DB는 지우지 않고 데이터 폴더의 restore_before_날짜 폴더에 보관합니다."
T_AUDIT = "언제 · 무엇을 바꿨는지 모든 저장 · 삭제가 기록됩니다."
T_SQL = "SQLite DB 파일로 내려받습니다 — DB Browser · Excel · Power BI(ODBC)에서 조회"


# 시험에서 바꿔 끼움
def _pick_file(parent, title: str, folder: str, filt: str) -> str:
    return QFileDialog.getOpenFileName(parent, title, folder, filt)[0]


def _ask(parent, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def _open(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _pick_save(parent, title: str, path: str, filt: str) -> str:
    return QFileDialog.getSaveFileName(parent, title, path, filt)[0]


PICK_FILE, PICK_SAVE, ASK, OPEN = [_pick_file], [_pick_save], [_ask], [_open]


def recs_text(records: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in records.items())


def _local(at: str) -> str:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
        return str(at)


class DataPane(QWidget):
    """page: SettingsPage (writer · ro · host · note). host: 주 창 (data_dir · swap_db · flush)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.writer, self.ro, self.host = page.writer, page.ro, page.host
        self.btn: dict[str, QPushButton] = {}
        self.client = getattr(self.host, "client", None)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        if self.client is not None:
            self._server(v)
            return
        w = self.writer
        data_dir = self.data_dir
        shared = getattr(self.host, "user", None) is not None
        self.place = self._group(v, "함께 쓰기" if shared else "이 PC (QIS 프로그램)", [
            ("저장 위치", f"{T_PLACE_SHARED if shared else T_PLACE}<br><span style='color:{T['sub']}'>{escape(str(data_dir) if data_dir else '')}</span>",
             [("folder", "데이터 폴더 열기", self.open_data, bool(data_dir), "")]),
        ])
        last = B.last(w) if w is not None else None
        lb = f"마지막 백업: {_local(last['at'])} · {escape(str(last.get('db', '')))}" if last else "마지막 백업: 없음"
        root = w.backup_root if w is not None else None
        self._group(v, "백업 · 변경 이력", [
            ("자동 백업", f"{T_AUTO}<br><span style='color:{T['sub']}'>{lb}<br>백업 폴더: {escape(str(root) if root else '')}</span>",
             [("backup", "지금 백업", self.backup_now, not self.ro, ""), ("bfolder", "백업 폴더 열기", self.open_backup, not self.ro, "")]),
            ("백업에서 복원", T_RESTORE_SHARED if shared else T_RESTORE,
             [("restore", "복원…", self.restore, not self.ro and self.host is not None and not shared, "")]),
            ("변경 이력", "관리자로 로그인하면 볼 수 있습니다.", [("audit", "관리자 화면 열기", lambda: self.host.go("admin"), True, "")]) if shared else
            ("변경 이력", T_AUDIT, [("audit", "변경 이력 보기", self.open_audit, self.db_file is not None, "")]),
        ])
        self._group(v, "내보내기", [
            ("SQL로 조회 (QIS.sqlite)", T_SQL, [("sql", "만들기 (내려받기)", self.export_sqlite, not self.ro and self.host is not None, "")]),
        ])

    def _server(self, v) -> None:
        """서버 방식 — 이 PC 에는 데이터가 없어 폴더 열기 · 백업 · 복원을 끔."""
        off = [("backup", "지금 백업", None, False, T_NOT_HERE), ("bfolder", "백업 폴더 열기", None, False, T_NOT_HERE),
               ("restore", "복원…", None, False, T_NOT_HERE)]
        self.place = self._group(v, "서버", [
            ("저장 위치", f"{T_PLACE_SERVER}<br><span style='color:{T['sub']}'>{escape(self.client.url)}</span>",
             [("folder", "데이터 폴더 열기", None, False, T_PLACE_SERVER)])])
        self._group(v, "백업 · 변경 이력", [
            ("백업 · 복원", T_NOT_HERE, off),
            ("변경 이력", T_AUDIT if self.host.user["role"] == "admin" else "기록 하나를 골라 언제 · 누가 · 무엇을 바꿨는지 봅니다. 전체 이력은 관리자만 볼 수 있습니다.",
             [("audit", "변경 이력 보기", self.open_audit, True, "")])])
        self._group(v, "내보내기", [
            ("SQL로 조회 (QIS.sqlite)", T_SQL, [("sql", "만들기 (내려받기)", self.export_sqlite, not self.ro, "")])])

    @property
    def data_dir(self) -> Path | None:
        if self.client is not None:
            return None
        if self.writer is not None:
            return self.writer.data_dir
        return getattr(self.page.db, "data_dir", None)

    def _group(self, v, head: str, rows) -> QFrame:
        v.addWidget(QLabel(f"<b>{escape(head)}</b>"))
        box = QFrame(objectName="panel")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(12, 6, 12, 6)
        for i, (t, d, btns) in enumerate(rows):
            if i:
                line = QFrame(frameShape=QFrame.HLine)
                line.setStyleSheet(f"color:{T['line']}")
                bv.addWidget(line)
            r = QWidget()
            h = QHBoxLayout(r)
            h.setContentsMargins(0, 6, 0, 6)
            info = QVBoxLayout()
            info.addWidget(QLabel(escape(t)))
            dl = QLabel(d, wordWrap=True, objectName="muted")
            info.addWidget(dl)
            h.addLayout(info, 1)
            for key, label, fn, on, tip in btns:
                b = QPushButton(label)
                b.setEnabled(bool(on) and fn is not None)
                if tip:
                    b.setToolTip(tip)
                if fn is not None:
                    b.clicked.connect(lambda _=False, fn=fn: self._safe(fn))
                self.btn[key] = b
                h.addWidget(b)
            bv.addWidget(r)
        v.addWidget(box)
        return box

    def _safe(self, fn) -> None:
        """단추의 일 — 생각하지 못한 오류도 알림으로 (Qt 슬롯에서 예외가 새지 않게)."""
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 알림
            self._tell(f"하지 못했습니다: {type(e).__name__}: {e}", bad=True)

    def _outside_data(self, p: Path) -> str:
        """내보낼 자리가 데이터 폴더 (qis.db · 백업 · 첨부) 안이면 거부할 까닭. 밖이면 ''."""
        q = p.resolve()
        bad = []
        if self.data_dir:
            bad.append(Path(self.data_dir).resolve())
        st = getattr(self.host, "store", None)
        if st is not None and self.client is None:
            dbp = Path(st.path).resolve()
            bad.append(dbp.parent)
        for d in bad:
            if q == d or d in q.parents:
                return f"데이터 폴더 ({d}) 안에는 만들 수 없습니다 — qis.db · 백업 · 첨부를 덮어쓸 수 있습니다. 다른 폴더를 고르세요"
        return ""

    # ---- 알림 ----
    def _tell(self, text: str, bad: bool = False) -> None:
        (QMessageBox.warning if bad else QMessageBox.information)(self.window(), "QIS", text)

    # ---- 일 ----
    def open_data(self) -> None:
        if self.data_dir:
            OPEN[0](self.data_dir)

    def open_backup(self) -> None:
        if self.ro:
            return
        root = self.writer.backup_root
        root.mkdir(parents=True, exist_ok=True)
        OPEN[0](root)

    def backup_now(self) -> None:
        if self.ro:
            return
        try:
            info = B.run(self.writer, "manual")
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
            self._tell(f"백업 실패: {e}", bad=True)
            return
        self._tell(f"백업했습니다.\n\n폴더: {info['dir']}\nDB: {info['db']} · 첨부 {info['files_copied']}개 복사")
        self.page.refresh()

    def restore(self) -> None:
        if self.ro or self.host is None:
            return
        root = self.writer.backup_root
        d = root / "db"
        p = PICK_FILE[0](self.window(), "백업에서 복원", str(d if d.is_dir() else root), "QIS 백업 DB (*.sqlite)")
        if not p:
            return
        p = Path(p)
        try:
            info = B.check(p)
        except B.RestoreError as e:
            self._tell(f"복원할 수 없습니다: {e}", bad=True)
            return
        if not ASK[0](self.window(), "QIS — 복원", f"{p.name}\n기록: {recs_text(info['records']) or '없음'}\n\n"
                      "지금 데이터를 이 백업으로 바꿀까요? (지금 DB는 restore_before_날짜 폴더에 보관)"):
            return
        try:
            r = self.host.swap_db(p, [B.backup_files_dir(p)])
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
            self._tell(f"하지 못했습니다: {e}", bad=True)
            return
        self._tell("복원했습니다." + _pages(r) + (f"\n\n이전 DB 보관: {r['kept']}" if r.get("kept") else "") + _failed(r))

    @property
    def db_file(self) -> Path | None:
        """지금 DB 파일 (변경 이력을 읽는 곳). 보기 전용이어도 읽을 수 있음."""
        st = getattr(self.host, "store", None)
        p = getattr(st, "path", None)
        return Path(p) if p else None

    def open_audit(self) -> None:
        """v6.1 관리 화면의 '변경 이력' 탭 (qis/web/admin.html) — 창으로."""
        from .audit_dlg import AuditDialog
        if self.client is not None:
            AuditDialog(self.client, self.window(), self.host.db).exec()
            return
        p = self.db_file
        if p is None:
            return
        AuditDialog(p, self.window()).exec()

    def export_sqlite(self) -> None:
        """v6 exportSqlite — 지금 데이터 (메모리의 기록) 를 QIS.sqlite 로 (읽기 전용이면 하지 않음 — v6 과 같음)."""
        if self.ro or self.host is None or getattr(self.host, "db", None) is None:
            return
        from ... import __version__
        from ...domain import sqlite_export as SE
        from ...domain.defect_form import now_iso
        d = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or str(Path.home())
        p = PICK_SAVE[0](self.window(), "SQLite 파일로 저장", str(Path(d) / "QIS.sqlite"), "SQLite DB (*.sqlite);;모든 파일 (*.*)")
        if not p:
            return
        p = Path(p)
        why = self._outside_data(p)
        if why:
            self._tell(f"SQLite 만들기 실패: {why}", bad=True)
            return
        try:
            r = SE.export(self.host.db, p, __version__, now_iso())
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
            self._tell(f"SQLite 만들기 실패: {e}", bad=True)
            return
        self._tell(SE.done_text(p.name, r))



def _pages(r: dict) -> str:
    f = r.get("pages_failed") or []
    return f" (화면 {', '.join(f)} 를 그리지 못함 — 프로그램을 다시 켜세요)" if f else ""


def _failed(r: dict) -> str:
    f = r.get("files_failed") or []
    return f"\n\n첨부 {len(f)}개는 채우지 못했습니다 (백업 폴더에 그대로 있음)" if f else ""
