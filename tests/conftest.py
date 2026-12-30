"""시험 준비 — v6.x 가 만든 것과 같은 모양의 qis.db 를 시험마다 새로 만든다.

fixtures/sample_v6.json 은 qis-desktop v6.1 의 시험 데이터(tests/sample_backup.json)를 v6 으로 가져온 뒤
records 표를 그대로 꺼낸 것이다 (협력사 3 · 부품 1 · 불량 5 · NCR 2 · 입고 3 · 설정 1).
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# PDF 출력 시험(QtWebEngine): 컨테이너 · CI 의 리눅스는 크롬 샌드박스를 못 쓰는 경우가 있어 시험에서만 끔 (프로그램은 그대로 씀)
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
# 창 크기 (qis/ui/fit.py): offscreen 화면은 800×800 이라 시험에서는 화면을 1920×1080 으로 봄. 크기 시험은 시험마다 바꿈
os.environ["QIS_SCREEN"] = "1920x1080"
from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)      # QtWebEngine 은 QApplication 을 만들기 전에 이것이 필요
FIX = Path(__file__).parent / "fixtures"

# v6 스키마 4 중 이 프로그램이 읽는 표 (모양은 v6 과 같음)
SCHEMA = """
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE records (coll TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL,
  data TEXT, deleted INTEGER NOT NULL DEFAULT 0, updated_at TEXT, updated_by TEXT, PRIMARY KEY (coll, id));
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL, created_at TEXT);
"""


def make_db(folder: Path, schema: int = 4, records: list | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "qis.db"
    src = json.loads((FIX / "sample_v6.json").read_text(encoding="utf-8"))
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO meta(k,v) VALUES(?,?)", [("schema", str(schema)), ("seq", "15")])
    for r in records if records is not None else src["records"]:
        con.execute("INSERT INTO records(coll,id,rev,seq,data) VALUES(?,?,?,?,?)",
                    (r["coll"], r["id"], r["rev"], r["seq"], json.dumps(r["data"], ensure_ascii=False)))
    con.commit()
    con.close()
    return p


@pytest.fixture()
def data_dir(tmp_path):
    d = tmp_path / "data"
    make_db(d)
    return d


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    from qis.ui import theme
    app = QApplication.instance() or QApplication([])
    theme.load_fonts()
    app.setStyleSheet(theme.use("v61"))         # 화면 시험은 v6.1 테마로 (골든 · 모양 비교 기준)
    app.setFont(theme.app_font())
    return app


@pytest.fixture(autouse=True)
def ui_ini(tmp_path_factory, monkeypatch):
    """창 크기 기억 (qis/ui/fit.py) 을 시험마다 새 파일에 — 사용자 설정을 건드리지 않고, 앞 시험의 크기가 새지 않게."""
    p = tmp_path_factory.mktemp("ui") / "ui.ini"     # tmp_path 밖에 — 폴더 안 파일 목록을 보는 시험에 끼지 않게
    p.write_text("[ui]\ntheme=v61\n", encoding="utf-8")     # 화면 시험은 v6.1 테마로 (기본은 새 스타일 — 디자인-4). main() 도 이 값을 읽음
    monkeypatch.setenv("QIS_UI_INI", str(p))
    return p


@pytest.fixture(autouse=True)
def prog_open_reset():
    """주 창이 걸어 두는 '진행 현황에서 열기' (qis.ui.nav.PROG_OPEN) 를 시험마다 비움 — 앞 시험의 닫히지 않은 주 창이 다음 시험으로 새지 않게."""
    from qis.ui import nav
    nav.PROG_OPEN.clear()
    yield
    nav.PROG_OPEN.clear()


@pytest.fixture(autouse=True)
def log_popup_cleanup(monkeypatch):
    """시험이 만든 진행 기록 팝업을 닫고 그 창을 지움 — 다음 시험의 붙여넣기에 끼지 않게, 부모 없는 창이 파이썬이 꺼질 때까지 남지 않게
    (남으면 Qt 가 죽는 일이 있음. 프로그램에서는 주 창이 부모라 해당 없음).
    app.topLevelWidgets() 로 찾지 않음 — 반쯤 지워진 다른 창까지 건드려 Qt 가 죽음."""
    lb = sys.modules.get("qis.ui.pages.logbook")
    if lb is None:
        yield
        return
    made, init = [], lb._FormPopup.__init__

    def keep(self, *a, **k):
        init(self, *a, **k)
        made.append(self)
    monkeypatch.setattr(lb._FormPopup, "__init__", keep)
    yield
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QDialog
    from shiboken6 import isValid
    for x in made:
        if not isValid(x):
            continue
        x.hide()
        r = x.parentWidget().window() if x.parentWidget() is not None else None
        if isinstance(r, QDialog):
            r.deleteLater()
            QApplication.instance().sendPostedEvents(r, QEvent.DeferredDelete)


@pytest.fixture()
def v61_rules(monkeypatch):
    """v6.1 골든과 비교하는 시험: v6.1 에 없는 규칙을 끔 (수동 종결 불량만 남은 NCR 을 진행 현황에서 빼는 것)."""
    from qis.domain import prog, progress, qrqc_form
    monkeypatch.setattr(progress, "HAND_CLOSE", False)
    monkeypatch.setattr(progress, "FU_RULES", False)
    monkeypatch.setattr(progress, "LINKS", False)
    monkeypatch.setattr(prog, "SHOW_YEAR", False)
    monkeypatch.setattr(qrqc_form, "CRIT_LOG", False)
