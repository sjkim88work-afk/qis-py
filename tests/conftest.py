"""시험 준비 — v6.x 가 만든 것과 같은 모양의 qis.db 를 시험마다 새로 만든다.

fixtures/sample_v6.json 은 qis-desktop v6.1 의 시험 데이터(tests/sample_backup.json)를 v6 으로 가져온 뒤
records 표를 그대로 꺼낸 것이다 (협력사 3 · 부품 1 · 불량 5 · NCR 2 · 입고 3 · 설정 1).
"""
import json
import os
import sqlite3
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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
    from qis.ui.theme import QSS, app_font
    app = QApplication.instance() or QApplication([])
    app.setFont(app_font())
    app.setStyleSheet(QSS)
    return app
