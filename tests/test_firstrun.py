"""첫 실행 (qis/firstrun.py · qis/ui/firstrun_dlg.py) — 데이터가 없는 새 컴퓨터."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from qis import backup as B
from qis import firstrun as F
from qis.db import Store
from qis.write import Writer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_backup_golden as MG  # noqa: E402


@pytest.fixture
def old(tmp_path):
    """쓰던 컴퓨터에서 복사해 온 데이터 폴더 (첨부 2개 · 윈도우 백업 경로가 든 qis.json)."""
    d = tmp_path / "usb" / "QIS"
    MG.make(d, "extra")
    for fid in ("ab1", "cd2"):
        p = d / "files" / fid[:2] / f"{fid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": fid}), encoding="utf-8")
    (d / "qis.json").write_text(json.dumps({"backup_dir": "D:\\QIS백업"}), encoding="utf-8")
    return d


def snap(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file()}


def test_empty_db_same_schema_as_v61(tmp_path):
    p = F.create_empty(tmp_path / "new")
    c = sqlite3.connect(p)
    rows = [list(r) for r in c.execute(
        "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
    c.close()
    assert rows == json.loads((Path(__file__).parent / "golden" / "schema_v61.json").read_text(encoding="utf-8"))
    assert B.check(p)["records"] == {} and [x.name for x in p.parent.iterdir()] == ["qis.db"]


def test_empty_db_can_save(tmp_path):
    F.create_empty(tmp_path)
    w = Writer(tmp_path)
    w.save("suppliers", "s1", {"id": "s1", "code": "A", "name": "가나"})
    B.run(w)                                         # 백업도 됨
    w.close()
    s = Store(tmp_path / "qis.db")
    assert s.counts() == {"suppliers": 1}
    s.close()


def test_import_copies_db_and_files_source_untouched(tmp_path, old):
    before, data = snap(old), tmp_path / "data"
    r = F.import_from(data, old / "qis.db")
    assert r["files"] == r["files_filled"] == 2 and snap(old) == before
    assert B.records_text(data / "qis.db") == B.records_text(old / "qis.db")
    assert (data / "files" / "ab" / "ab1.json").exists() and not (data / "qis.json").exists()
    assert not list(data.glob("*.new*"))


def test_import_reads_wal(tmp_path, old):
    """QIS 를 끄지 않고 복사해 와 -wal 이 남은 경우 — 그 안의 최근 변경도 가져옴."""
    c = sqlite3.connect(old / "qis.db")
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("INSERT INTO records(coll,id,rev,seq,data) VALUES('issues','wal1',1,999,'{\"id\":\"wal1\"}')")
    c.commit()
    copy = tmp_path / "copy"
    copy.mkdir()
    for f in ("qis.db", "qis.db-wal"):
        (copy / f).write_bytes((old / f).read_bytes())
    c.close()
    F.import_from(tmp_path / "data", copy / "qis.db")
    assert "wal1" in B.records_text(tmp_path / "data" / "qis.db")


def test_import_backup_file(tmp_path, old):
    w = Writer(old, backup=False)
    w.cfg["backup_dir"] = str(tmp_path / "bk")
    info = B.run(w)
    w.close()
    r = F.import_from(tmp_path / "data", tmp_path / "bk" / "db" / info["db"])
    assert r["files_filled"] == 2


def test_import_failures_leave_no_db(tmp_path, old, monkeypatch):
    data = tmp_path / "data"
    bad = tmp_path / "bad.db"
    bad.write_text("QIS 아님", encoding="utf-8")
    with pytest.raises(F.FirstRunError):
        F.import_from(data, bad)
    monkeypatch.setattr(B, "fill_files", lambda *a: (1, ["x.json"]))
    with pytest.raises(F.FirstRunError, match="1개를 복사하지 못했습니다"):
        F.import_from(data, old / "qis.db")
    assert not list(data.glob("qis.db*")) and F.needed(data)


def test_never_overwrites_and_keeps_stale_wal(tmp_path):
    MG.make(tmp_path / "a", "base")
    before = (tmp_path / "a" / "qis.db").read_bytes()
    with pytest.raises(F.FirstRunError, match="이미 있습니다"):
        F.create_empty(tmp_path / "a")
    assert (tmp_path / "a" / "qis.db").read_bytes() == before
    b = tmp_path / "b"
    b.mkdir()
    (b / "qis.db-wal").write_bytes(b"old")
    F.create_empty(b)
    assert not (b / "qis.db-wal").exists() and (b / "qis.db-wal.old").read_bytes() == b"old"


def test_needed(tmp_path, monkeypatch):
    assert F.needed(tmp_path)
    (tmp_path / "qis.json").write_text('{"db_url": "sqlite:////Volumes/x/qis.db"}', encoding="utf-8")
    assert not F.needed(tmp_path)                    # 다른 곳의 DB 를 정해 둠 — 디스크가 빠졌을 수 있음
    (tmp_path / "qis.json").unlink()
    (tmp_path / "qis.db.restoring").touch()
    assert not F.needed(tmp_path)
    (tmp_path / "qis.db.restoring").unlink()
    MG.make(tmp_path / "restore_before_20261201_000000", "base")
    assert not F.needed(tmp_path)


# ---------------------------------------------------------------- 창
@pytest.fixture
def dlg(qapp, tmp_path, monkeypatch):
    from qis.ui import firstrun_dlg as D
    said = []
    monkeypatch.setattr(D, "ASK", [lambda p, t: said.append(t) or True])
    monkeypatch.setattr(D, "TELL", [lambda p, t, bad=False: said.append(t)])
    x = D.FirstRunDialog(tmp_path / "data")
    x.said, x.D = said, D
    return x


def test_dialog_import(dlg, old, monkeypatch):
    monkeypatch.setattr(dlg.D, "PICK", [lambda p, d: str(old / "qis.db")])
    dlg.import_btn.click()
    assert dlg.result() == 1 and "사진 · 첨부: 2개" in dlg.said[0] and (dlg.data_dir / "qis.db").exists()


def test_dialog_warns_without_files(dlg, old, tmp_path, monkeypatch):
    lone = tmp_path / "lone.db"
    lone.write_bytes((old / "qis.db").read_bytes())
    monkeypatch.setattr(dlg.D, "PICK", [lambda p, d: str(lone)])
    monkeypatch.setattr(dlg.D, "ASK", [lambda p, t: dlg.said.append(t)])           # 아니요
    dlg.import_btn.click()
    assert "files 폴더를 찾지 못했습니다" in dlg.said[0] and not (dlg.data_dir / "qis.db").exists()


def test_dialog_new_and_quit(dlg):
    dlg.quit_btn.click()
    assert dlg.result() == 0 and not dlg.data_dir.exists()
    dlg.new_btn.click()
    assert dlg.result() == 1 and (dlg.data_dir / "qis.db").exists() and not dlg.said


def test_main_quit_exits_quietly(qapp, tmp_path, monkeypatch):
    from qis import __main__ as M
    from qis.ui import firstrun_dlg as D
    monkeypatch.setattr(D.FirstRunDialog, "exec", lambda self: 0)
    assert M.main(["--data", str(tmp_path / "d")]) == 0
    assert not (tmp_path / "d" / "qis.db").exists()
