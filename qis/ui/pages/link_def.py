"""등록된 불량 연결 창 — 이슈 · 신속대응 · 정기검사 이력에서 엶. 목록과 저장할 묶음은 qis/domain/link_def.py."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout

from ...domain import again
from ...domain import Db
from ...domain import link_def as LD
from ..fit import fit_dialog
from ..undo import Track
from .issue_form import _confirm
from .sup import _fit, _item, _table


class LinkDefectDialog(QDialog):
    def __init__(self, db: Db, writer, kind: str, rid: str, parent=None, notify=None):
        super().__init__(parent)
        self.db, self.writer, self.kind, self.rid = db, writer, kind, rid
        self.notify = notify or (lambda m: None)
        self.saved = False
        self.start = [d.get("id") for d in LD.current(db, kind, rid)]
        self.ids = list(self.start)
        fit_dialog(self, 900, 560, "link_defect")
        v = QVBoxLayout(self)
        self.help = QLabel(objectName="muted", wordWrap=True)
        v.addWidget(self.help)
        self.q = QLineEdit(placeholderText="품번 · 품명 · 유형 · 협력사 · NCR 번호 · 내용 검색")
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        v.addWidget(self.q)
        t = self.table = _table(len(LD.HEAD))
        t.setObjectName("linkDefects")
        t.setHorizontalHeaderLabels(LD.HEAD)
        t.itemChanged.connect(self._checked)
        t.cellClicked.connect(self._clicked)
        v.addWidget(t, 1)
        self.foot = QLabel(objectName="muted", wordWrap=True)
        bar = QHBoxLayout()
        bar.addWidget(self.foot, 1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(lambda _=False: self.save())
        bar.addWidget(c)
        bar.addWidget(self.b_save)
        v.addLayout(bar)
        self.refresh()
        self.q.setFocus()

    def refresh(self) -> None:
        o = LD.choices(self.db, self.kind, self.rid, self.q.text())
        self.one, self.rows = o["one"], o["rows"]
        self.setWindowTitle(o["title"])
        self.help.setText(o["help"])
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.rows))
        for r, x in enumerate(self.rows):
            it = QTableWidgetItem()
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if x["id"] in self.ids else Qt.Unchecked)
            t.setItem(r, 0, it)
            for k, val in enumerate(x["cells"], 1):
                t.setItem(r, k, _item(escape(val), right=k == 4))
        _fit(t, 300)
        t.setColumnWidth(0, 52)
        t.blockSignals(False)
        self._more = o["more"]
        self._foot()

    def _foot(self) -> None:
        t = "연결할 수 있는 불량이 없습니다." if not self.rows else f"{len(self.ids)}건 고름"
        self.foot.setText(t + (f" · {self._more}건이 더 있습니다. 검색으로 좁히세요." if self._more else ""))
        self.b_save.setEnabled(self.writer is not None and set(self.ids) != set(self.start))

    def set_on(self, rid: str, on: bool) -> None:
        if on:
            self.ids = [rid] if self.one else [*(i for i in self.ids if i != rid), rid]
        else:
            self.ids = [i for i in self.ids if i != rid]
        self.table.blockSignals(True)
        for r, x in enumerate(self.rows):
            self.table.item(r, 0).setCheckState(Qt.Checked if x["id"] in self.ids else Qt.Unchecked)
        self.table.blockSignals(False)
        self._foot()

    def _checked(self, it: QTableWidgetItem) -> None:
        if it.column() == 0:
            self.set_on(self.rows[it.row()]["id"], it.checkState() == Qt.Checked)

    def _clicked(self, r: int, c: int) -> None:
        """줄의 다른 칸을 눌러도 고름 (첫 칸은 표시 상자가 스스로 바뀜)."""
        if c:
            rid = self.rows[r]["id"]
            self.set_on(rid, rid not in self.ids)

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: LD.set_links(self.db, self.kind, self.rid, self.ids))
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        if b.changes:
            tr = Track(self.db, self.writer)
            touched = set(self.ids) ^ set(self.start)
            mains = [(LD.KINDS[self.kind], self.rid), *(("defects", i) for i in touched)]
            ok, err, warns = tr.save(b.changes, main=mains)
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err)
                return False
            self.saved = True
            self.notify(" · ".join(x for x in (b.message, *warns) if x))
            tr.offer(b.message)
        self.done(QDialog.Accepted)
        return True

    def reject(self) -> None:
        if not self.saved and set(self.ids) != set(self.start) and not _confirm(
                self, "고른 내용이 있습니다", "저장하지 않고 닫으면 고른 내용이 사라집니다.", ok="저장 안 하고 닫기"):
            return
        super().reject()


def link_defects(parent, db: Db, writer, kind: str, rid: str, notify=None) -> bool:
    """창을 띄움. 돌려줌: 저장했는지."""
    if writer is None or not db.by_id(LD.KINDS[kind], rid):
        return False
    dlg = LinkDefectDialog(db, writer, kind, rid, parent=parent, notify=notify)
    dlg.exec()
    return dlg.saved
