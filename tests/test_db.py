"""v6 데이터 읽기 시험."""
import json
import sqlite3

import pytest

from conftest import make_db
from qis.db import DBError, Store
from qis.lock import AlreadyRunning, InstanceLock
from qis.paths import db_path


def test_reads_v6_records(data_dir):
    s = Store(db_path(data_dir))
    assert s.schema == 4
    assert s.counts() == {"defects": 5, "doc": 1, "ncrs": 2, "parts": 1, "receipts": 3, "suppliers": 3}
    d = s.records("defects")
    assert len(d) == 5 and {x["id"] for x in d} == {"d1", "d2", "d3", "d4", "d5"}
    assert "owners" in s.settings()
    s.close()


def test_opens_read_only(data_dir):
    p = db_path(data_dir)
    before = p.read_bytes()
    s = Store(p)
    with pytest.raises(sqlite3.OperationalError):
        s.con.execute("UPDATE records SET rev=rev+1")
    s.close()
    assert p.read_bytes() == before          # 파일을 바꾸지 않음


def test_refuses_newer_schema(tmp_path):
    p = make_db(tmp_path / "new", schema=5)
    with pytest.raises(DBError, match="더 새 판"):
        Store(p)


def test_missing_or_not_qis(tmp_path):
    with pytest.raises(DBError, match="없습니다"):
        Store(tmp_path / "none.db")
    bad = tmp_path / "bad.db"
    sqlite3.connect(bad).execute("CREATE TABLE x(a)").connection.close()
    with pytest.raises(DBError, match="QIS 데이터 파일이 아닙니다"):
        Store(bad)


def test_db_url_in_qis_json(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "qis.json").write_text(json.dumps({"db_url": "sqlite:///other.db"}), encoding="utf-8")
    assert db_path(d) == d / "other.db"
    (d / "qis.json").write_text(json.dumps({"db_url": ""}), encoding="utf-8")
    assert db_path(d) == d / "qis.db"


def test_lock_blocks_second_instance(tmp_path):
    """v6 과 같은 qis.lock — 같은 데이터 폴더를 두 번 열 수 없음."""
    a = InstanceLock(tmp_path).acquire()
    with pytest.raises(AlreadyRunning):
        InstanceLock(tmp_path).acquire()
    a.release()
    InstanceLock(tmp_path).acquire().release()


def test_bad_config_stops_like_v6(data_dir, tmp_path):
    """잘못된 db_url · 깨진 qis.json — v6 과 같이 열지 않음 (다른 파일을 열어 거기에 저장하지 않게)."""
    from qis.__main__ import main
    from qis.paths import ConfigError
    cfg = data_dir / "qis.json"
    for text, msg in ((json.dumps({"db_url": "D:/share/qis.db"}), "db_url 형식"),
                      (json.dumps({"db_url": "postgresql://x/y"}), "PostgreSQL"),
                      ("{ 깨진 json", "형식이 올바르지 않습니다"),
                      ("[1, 2]", "형식이 올바르지 않습니다")):
        cfg.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError, match=msg):
            db_path(data_dir)
        out = tmp_path / "st.json"
        assert main(["--data", str(data_dir), "--selftest", str(out)]) == 1
        assert msg in json.loads(out.read_text(encoding="utf-8"))["error"]
    for ok in ("", "sqlite", "sqlite://", "sqlite:///"):
        cfg.write_text(json.dumps({"db_url": ok}), encoding="utf-8")
        assert db_path(data_dir) == data_dir / "qis.db"
