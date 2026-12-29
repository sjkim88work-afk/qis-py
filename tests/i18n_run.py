"""영문 화면 점검 (tests/test_i18n.py 가 따로 실행 — 화면 부품에 끼워 넣은 것이 다른 시험에 남지 않게). 결과를 JSON 으로 적음."""
import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QLabel, QLineEdit, QPushButton,  # noqa: E402
                               QTableWidget, QTableWidgetItem, QWidget)

data, out = Path(sys.argv[1]), Path(sys.argv[2])
app = QApplication([])

from qis import firstrun, i18n  # noqa: E402
from qis.db import Store  # noqa: E402
from qis.paths import db_path  # noqa: E402
from qis.ui import lang, theme  # noqa: E402

app.setStyleSheet(theme.use("new"))
lang.start("en")
from qis.ui.main_window import MENU, MainWindow  # noqa: E402
from qis.ui.rich import HTML_ROLE  # noqa: E402
from qis.write import Writer  # noqa: E402

HAN = re.compile("[가-힣]")
res: dict = {}

# ---- 화면 부품: 보이는 글은 영문, 꺼내는 글은 한국어 ----
lb = QLabel("완료")
c = QComboBox()
c.addItems(["국내", "국외", "우리 회사만의 말"])
c.setCurrentText("국외")
e = QLineEdit("완료")
b = QPushButton("저장", toolTip="삭제")
res["parts"] = {"label": [lb.property("text"), lb.text()], "combo": [c.itemData(1, Qt.DisplayRole), c.currentText(), c.itemText(2)],
                "edit": [e.property("text"), e.text()], "button": [b.property("text"), b.text(), b.toolTip()]}
t = QTableWidget(1, 1)
t.setItem(0, 0, QTableWidgetItem("완료"))
res["parts"]["cell"] = [t.itemDelegate().displayText("완료", t.locale()), t.item(0, 0).text()]

# ---- 주 창의 모든 화면: 기록에 적힌 글 말고는 한글이 남지 않음 ----
firstrun.create_empty(data)
recs = json.loads((ROOT / "tests" / "fixtures" / "sample_v6.json").read_text(encoding="utf-8"))["records"]
w = Writer(data, rules_mode="off", backup=False)
w.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in recs])
w.close()
store, w = Store(db_path(data)), Writer(data, backup=False)
win = MainWindow(store, w, "", data_dir=data)
win.resize(1440, 880)
left: dict = {}


def note(where: str, s) -> None:
    if isinstance(s, str) and HAN.search(s):
        s = re.sub("<[^>]*>", "", s)
        x = s
        for k in sorted((k for k in i18n._KEEP if k in s), key=len, reverse=True):
            x = x.replace(k, "")
        if HAN.search(x) and s not in ("한국어", "언어 (Language)"):
            left.setdefault(s[:100], where)


names = []
for _g, items in MENU:
    for key, _l in items:
        win.go(key)
        app.processEvents()
        names.append(win.head_title.property("text"))
        for o in win.findChildren(QWidget):
            if not isinstance(o, QLineEdit):
                note(key, o.property("text"))
            for p in ("title", "windowTitle", "toolTip", "placeholderText"):
                note(f"{key} {p}", o.property(p))
            if isinstance(o, QComboBox):
                for i in range(o.count()):
                    note(f"{key} combo", o.itemData(i, Qt.DisplayRole))
            elif isinstance(o, QTableWidget) or (isinstance(o, QAbstractItemView) and o.objectName() == "" and hasattr(o, "horizontalHeader")):
                m = o.model()
                for j in range(m.columnCount() if m else 0):
                    note(f"{key} head", m.headerData(j, Qt.Horizontal))
                    for i in range(m.rowCount()):
                        h = m.index(i, j).data(HTML_ROLE)
                        note(f"{key} cell", i18n.tr_html(h) if h else i18n.tr(m.index(i, j).data()))
res["left"], res["names"] = left, names
out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
os._exit(0)
