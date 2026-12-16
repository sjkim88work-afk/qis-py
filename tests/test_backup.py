"""백업 · 복원 (6단계-사2a) — qis/backup.py.

- v6 골든 (tools/make_backup_golden.py): 같은 DB 에서 export · inspect_file 이 v6 과 같음, 이 프로그램의 백업을 v6 restore.check 가 받아들임.
- 백업: DB 사본 = 지금 기록 그대로 · JSON = v6 export 모양 · meta last_backup · 변경 이력. 있는 파일은 덮어쓰지 않음 (_2 …).
  중간에 실패하면 (os.replace · 쓰기 · 검사) 백업 파일 · 임시 파일 · qis.db 모두 그대로.
- 보관 개수 (qis.json backup_keep) · 첨부 사본 · 매일 자동 (due).
- 복원: 원본 검사 (손상 · 스키마 · 관계형 표 판 · QIS DB 아님) → 거부하면 아무것도 바뀌지 않음.
  어느 걸음에서 실패하든 (복사 · 옮기기 · 바꾸기 · 건수 · 다시 열기 · 읽기) qis.db 는 처음과 같고 다시 열리며, 남는 파일이 없음.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from qis import backup as B
from qis.write import Writer
from qis.write.relational import REL_VERSION

sys_path = Path(__file__).resolve().parent.parent / "tools"
import sys  # noqa: E402

sys.path.insert(0, str(sys_path))
import make_backup_golden as MG  # noqa: E402

shutil_copy2 = shutil.copy2
GOLD = json.loads((Path(__file__).parent / "golden" / "backup_v61.json").read_text(encoding="utf-8"))


def fhash(p: Path) -> str:
    return hashlib.sha1(Path(p).read_bytes()).hexdigest()


def rec_hash(p: Path) -> str:
    """기록 · 기록 판 · 순번 (DB 를 연 채 WAL 에 있는 것까지)."""
    c = sqlite3.connect(str(p))
    rows = c.execute("SELECT coll,id,rev,seq,data,deleted FROM records ORDER BY coll,id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    seq = c.execute("SELECT v FROM meta WHERE k='seq'").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n, seq)).encode()).hexdigest()


def tree(d: Path) -> dict:
    return {str(p.relative_to(d)): fhash(p) for p in sorted(Path(d).rglob("*")) if p.is_file()} if Path(d).exists() else {}


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    MG.make(d, "extra")
    return d


@pytest.fixture
def w(data):
    x = Writer(data, backup=False)
    yield x
    x.close()


def fixed(monkeypatch, s="2026-12-16 09:30:15"):
    t = datetime.fromisoformat(s)

    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return t if tz is None else t.astimezone(tz)
    monkeypatch.setattr(B, "datetime", D)
    return t


# ---------------------------------------------------------------- v6 골든
def test_golden_tool_cases():
    assert list(GOLD["cases"]) == MG.CASES and GOLD["extra"] == [list(x) for x in json.loads(json.dumps(MG.EXTRA))]


@pytest.mark.parametrize("case", MG.CASES)
def test_export_and_inspect_same_as_v6(tmp_path, case):
    g = GOLD["cases"][case]
    p = MG.make(tmp_path / case, case)
    info = B.inspect_file(p)
    assert {k: info[k] for k in g["inspect"]} == g["inspect"]
    c = sqlite3.connect(str(p))
    ex = B.export(c)
    c.close()
    assert ex["meta"]["saved"].endswith("Z")
    ex["meta"]["saved"] = ""
    assert json.dumps(ex, ensure_ascii=False) == json.dumps(g["export"], ensure_ascii=False)     # 키 순서까지


@pytest.mark.parametrize("case", MG.CASES)
def test_our_backup_passes_v6_check(tmp_path, case):
    g = GOLD["cases"][case]
    p = MG.make(tmp_path / case, case)
    w = Writer(p.parent, backup=False)
    info = B.run(w, "manual")
    w.close()
    ours = B.check(Path(info["dir"]) / "db" / info["db"])
    assert {k: ours[k] for k in g["check_ours"]} == g["check_ours"]


# ---------------------------------------------------------------- 백업
def test_run_makes_db_json_meta_audit(data, w, monkeypatch):
    fixed(monkeypatch)
    h0 = rec_hash(data / "qis.db")
    (data / "files" / "ab").mkdir(parents=True)
    (data / "files" / "ab" / "abc.json").write_text('{"id":"abc"}', encoding="utf-8")
    info = B.run(w, "manual")
    root = data / "backup"
    assert info["db"] == "qis_20261216_0930.sqlite" and info["dir"] == str(root) and info["files_copied"] == 1
    assert B.records_text(root / "db" / info["db"]) == B.records_text(w.db.conn)
    assert B.inspect_file(root / "db" / info["db"])["integrity"] == "ok"
    ex = json.loads((root / "json" / "QIS_서버백업_20261216.json").read_text(encoding="utf-8"))
    c = sqlite3.connect(str(data / "qis.db"))
    want = B.export(c)
    c.close()
    ex["meta"]["saved"] = want["meta"]["saved"] = ""
    assert ex == want
    assert (root / "files" / "ab" / "abc.json").read_text(encoding="utf-8") == '{"id":"abc"}'
    assert json.loads(w.db.get_meta("last_backup")) == info
    a = w.db.q1("SELECT action,label,detail FROM audit ORDER BY id DESC LIMIT 1")
    assert (a["action"], a["label"], json.loads(a["detail"])) == ("backup", info["db"], info)
    assert rec_hash(data / "qis.db") == h0
    assert not list(root.rglob("*.tmp"))


def test_reason_stamp(data, w, monkeypatch):
    fixed(monkeypatch)
    assert B.run(w, "restore")["db"] == "qis_20261216_093015_restore.sqlite"


def test_never_overwrites(data, w, monkeypatch):
    fixed(monkeypatch)
    root = data / "backup"
    (root / "db").mkdir(parents=True)
    (root / "json").mkdir(parents=True)
    (root / "db" / "qis_20261216_0930.sqlite").write_bytes(b"old db")
    (root / "json" / "QIS_서버백업_20261216.json").write_bytes(b"old json")
    i1 = B.run(w, "manual")
    i2 = B.run(w, "manual")
    assert (i1["db"], i2["db"]) == ("qis_20261216_0930_002.sqlite", "qis_20261216_0930_003.sqlite")
    assert (root / "db" / "qis_20261216_0930.sqlite").read_bytes() == b"old db"
    assert (root / "json" / "QIS_서버백업_20261216.json").read_bytes() == b"old json"
    assert sorted(x.name for x in (root / "json").iterdir()) == ["QIS_서버백업_20261216.json", "QIS_서버백업_20261216_002.json",
                                                                 "QIS_서버백업_20261216_003.json"]
    made = [i1["db"], i2["db"]]
    for _ in range(10):                                        # 열 번째 넘어서도 이름순 = 만든 순서 (보관 개수 정리가 오래된 것부터 지움)
        made.append(B.run(w, "manual")["db"])
    names = sorted(x.name for x in (root / "db").glob("qis_*.sqlite"))
    assert names == ["qis_20261216_0930.sqlite", *made] and made[-1] == "qis_20261216_0930_013.sqlite"


def test_put_new_refuses_existing(tmp_path):
    a, b = tmp_path / "a.tmp", tmp_path / "b"
    a.write_text("new")
    b.write_text("old")
    with pytest.raises(B.BackupError):
        B._put_new(a, b)
    assert b.read_text() == "old"


@pytest.mark.parametrize("where", ["db", "json"])
def test_crash_in_backup_leaves_nothing(data, w, monkeypatch, where):
    fixed(monkeypatch)
    h0, f0 = rec_hash(data / "qis.db"), w.db.get_meta("last_backup")
    real = os.replace

    def boom(a, b):
        if (where == "db" and str(b).endswith(".sqlite")) or (where == "json" and str(b).endswith(".json")):
            raise OSError("디스크 꽉 참 (시험)")
        return real(a, b)
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        B.run(w, "manual")
    root = data / "backup"
    assert not list(root.rglob("*.tmp"))
    assert not list((root / "json").iterdir())
    assert [x.name for x in (root / "db").iterdir()] == ([] if where == "db" else ["qis_20261216_0930.sqlite"])
    assert rec_hash(data / "qis.db") == h0 and w.db.get_meta("last_backup") == f0
    assert w.db.q1("SELECT COUNT(*) n FROM audit WHERE action='backup'")["n"] == 0


def test_crash_while_writing_json(data, w, monkeypatch):
    fixed(monkeypatch)
    real = B.json.dumps
    monkeypatch.setattr(B.json, "dumps", lambda *a, **k: (_ for _ in ()).throw(MemoryError("시험")) if isinstance(a[0], dict) and "meta" in a[0] else real(*a, **k))
    with pytest.raises(MemoryError):
        B.run(w, "manual")
    assert not list((data / "backup" / "json").iterdir()) and not list((data / "backup").rglob("*.tmp"))


def test_bad_copy_is_refused(data, w, monkeypatch):
    fixed(monkeypatch)
    monkeypatch.setattr(B, "_integrity", lambda con: "*** 손상 (시험)")
    with pytest.raises(B.BackupError, match="검사 실패"):
        B.run(w, "manual")
    assert not list((data / "backup" / "db").iterdir())


def test_prune_keeps_n_and_ignores_others(data, monkeypatch):
    (data / "qis.json").write_text(json.dumps({"backup_keep": 2}), encoding="utf-8")
    w = Writer(data, backup=False)
    try:
        d = data / "backup" / "db"
        d.mkdir(parents=True)
        for n in ("qis_20261201_0200.sqlite", "qis_20261202_0200.sqlite", "py_qis_20261201_000000.sqlite", "other.sqlite"):
            (d / n).write_bytes(b"x")
        fixed(monkeypatch)
        info = B.run(w, "auto")
        assert sorted(x.name for x in d.iterdir()) == sorted(["qis_20261202_0200.sqlite", info["db"], "py_qis_20261201_000000.sqlite",
                                                              "other.sqlite"])
    finally:
        w.close()


def test_mirror_files_new_or_changed_only(tmp_path):
    src, dst = tmp_path / "files", tmp_path / "b" / "files"
    (src / "ab").mkdir(parents=True)
    (src / "ab" / "a1.json").write_text("1")
    (src / "ab" / "note.txt").write_text("x")
    assert B.mirror_files(src, dst) == 1 and B.mirror_files(src, dst) == 0
    (src / "ab" / "a1.json").write_text("22")
    assert B.mirror_files(src, dst) == 1 and (dst / "ab" / "a1.json").read_text() == "22"
    assert not (dst / "ab" / "note.txt").exists() and B.mirror_files(tmp_path / "none", dst) == 0


def test_due(data, w):
    n = datetime(2026, 12, 16, 1, 59)
    assert not B.due(w, n)                                     # 2시 전
    assert B.due(w, n.replace(hour=2))                         # 백업한 적 없음
    B.run(w, "auto")
    assert not B.due(w, datetime.now().replace(hour=23))       # 오늘 했음  # noqa: DTZ005
    assert B.due(w, (datetime.now() + timedelta(days=1)).replace(hour=3))  # noqa: DTZ005
    with w.db.tx() as c:
        c.execute("UPDATE meta SET v='깨짐' WHERE k='last_backup'")
    assert B.last(w) is None and B.due(w, n.replace(hour=2))
    w.cfg["backup_hour"] = 5
    assert not B.due(w, n.replace(hour=4))


def test_note_error(data, w):
    B.note_error(w, RuntimeError("시험 오류"))
    assert json.loads(w.db.get_meta("last_backup_error"))["error"] == "시험 오류"


# ---------------------------------------------------------------- 검사
def _bad(tmp_path, kind) -> Path:
    p = tmp_path / f"{kind}.sqlite"
    if kind == "text":
        p.write_bytes(b"not a database at all" * 100)
        return p
    MG.make(tmp_path / kind, "base")
    B.copy_db(tmp_path / kind / "qis.db", p)
    c = sqlite3.connect(str(p))
    if kind == "schema3":
        c.execute("UPDATE meta SET v='3' WHERE k='schema'")
    elif kind == "schema5":
        c.execute("UPDATE meta SET v='5' WHERE k='schema'")
    elif kind == "rel9":
        c.execute("UPDATE meta SET v='9' WHERE k='rel'")
    elif kind == "rel_next":
        c.execute("UPDATE meta SET v=? WHERE k='rel'", (str(int(REL_VERSION) + 1),))
    elif kind == "noaudit":
        c.execute("DROP TABLE audit")
    elif kind == "index":                      # 열리고 읽히지만 색인이 표와 어긋남 (integrity_check 만 잡음)
        c.execute("PRAGMA writable_schema=ON")
        c.execute("UPDATE sqlite_master SET sql='CREATE INDEX ix_records_seq ON records(rev)' WHERE name='ix_records_seq'")
        c.commit()
        c.close()
        c = sqlite3.connect(str(p))
    elif kind == "norecords":
        c.execute("DROP TABLE records")
    c.commit()
    c.close()
    if kind == "corrupt":                      # records 표의 첫 쪽 머리를 망가뜨림
        c = sqlite3.connect(str(p))
        root, size = c.execute("SELECT rootpage FROM sqlite_master WHERE name='records'").fetchone()[0], c.execute("PRAGMA page_size").fetchone()[0]
        c.close()
        b = bytearray(p.read_bytes())
        off = (root - 1) * size
        b[off:off + 12] = b"\x0d\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff"
        p.write_bytes(bytes(b))
    return p


@pytest.mark.parametrize("kind,msg", [("text", "QIS 백업 DB가 아닙니다"), ("schema3", "스키마 3"), ("schema5", "스키마 5"),
                                      ("rel9", r"관계형 표\(판 9\)"), ("rel_next", "더 새 판"), ("noaudit", "audit"), ("index", "손상됐습니다"), ("norecords", "QIS 백업 DB가 아닙니다"),
                                      ("corrupt", "손상|아닙니다")])
def test_check_refuses(tmp_path, kind, msg):
    p = _bad(tmp_path, kind)
    h = fhash(p)
    with pytest.raises(B.RestoreError, match=msg):
        B.check(p)
    assert fhash(p) == h and not Path(str(p) + "-shm").exists()       # 원본은 바꾸지 않음
    with pytest.raises(B.RestoreError, match="없습니다"):
        B.check(tmp_path / "없음.sqlite")


# ---------------------------------------------------------------- 복원 (주 창 없이 — 연결을 직접 닫고 엶)
class Host:
    """주 창 대신: Writer 하나를 닫고 · 다시 열고 · 기록을 읽음."""

    def __init__(self, data):
        self.data = data
        self.w = Writer(data, backup=False)
        self.calls = []

    def close(self):
        self.calls.append("close")
        self.w.close()

    def reopen(self):
        self.calls.append("reopen")
        self.w.reopen()

    def load(self):
        self.calls.append("load")
        return B.records_text(self.w.db.conn)


def _backup_then_change(data) -> tuple[Host, Path, str]:
    h = Host(data)
    info = B.run(h.w, "manual")
    src = Path(info["dir"]) / "db" / info["db"]
    old = B.records_text(src)
    r = h.w.sync([{"coll": "suppliers", "id": "s_after", "data": {"id": "s_after", "name": "백업 뒤 협력사"}}])
    assert r["results"][0]["ok"]
    return h, src, old


def test_restore_success(data):
    h, src, old = _backup_then_change(data)
    now_text = B.records_text(h.w.db.conn)
    src_h = fhash(src)
    res, loaded = B.restore(data, data / "qis.db", src, close=h.close, reopen=h.reopen, load=h.load)
    try:
        assert loaded == old == B.records_text(data / "qis.db") and now_text != old
        keep = Path(res["kept"])
        assert keep.parent == data and keep.name.startswith("restore_before_") and "qis.db" in res["moved"]
        assert B.records_text(keep / "qis.db") == now_text                  # 지금 DB 는 보관 폴더에 그대로
        assert res["records"] == B.check(src)["records"] and fhash(src) == src_h
        assert not (data / "qis.db.restoring").exists()
        assert (keep / B.DONE_MARK).exists() and B.unfinished_notice(data) == ""     # 마쳤다는 표시 — 켤 때 알리지 않음
        r = h.w.sync([{"coll": "suppliers", "id": "s_new", "data": {"id": "s_new", "name": "복원 뒤"}}])   # 다시 연 Writer 로 저장됨
        assert r["results"][0]["ok"] and "s_new" in B.records_text(data / "qis.db")
    finally:
        h.w.close()


def test_restore_same_file_refused(data):
    h = Host(data)
    try:
        with pytest.raises(B.RestoreError, match="지금 쓰고 있는"):
            B.restore(data, data / "qis.db", data / "qis.db", close=h.close, reopen=h.reopen, load=h.load)
        assert h.calls == []
    finally:
        h.w.close()


CRASH = ["copy", "copy_short", "copy_seq", "copy_users", "move_main", "move_wal", "replace", "count", "reopen", "load"]


@pytest.mark.parametrize("where", CRASH)
def test_restore_crash_rolls_back(data, monkeypatch, where):
    h, src, old = _backup_then_change(data)
    before = B.records_text(h.w.db.conn)
    real_replace, real_check, real_copy = os.replace, B.check, B.copy_db
    seen = {"reopen": 0}

    def replace(a, b):
        a, b = Path(a), Path(b)
        if where == "move_main" and b.name == "qis.db" and b.parent.name.startswith("restore_before_"):
            raise OSError("옮기기 실패 (시험)")
        if where == "move_wal" and b.name == "qis.db-wal" and b.parent.name.startswith("restore_before_"):
            raise OSError("옮기기 실패 (시험)")
        if where == "replace" and a.name == "qis.db.restoring":
            raise OSError("바꾸기 실패 (시험)")
        return real_replace(a, b)
    monkeypatch.setattr(os, "replace", replace)
    if where == "copy":
        def copy(s, d):
            real_copy(s, d)
            Path(d).write_bytes(Path(d).read_bytes()[: 4096])       # 반쯤 쓴 사본
        monkeypatch.setattr(B, "copy_db", copy)
    if where == "copy_short":                 # 온전한 DB 지만 기록 하나가 빠진 사본 (복사하는 동안 원본이 바뀐 경우 같은)
        def copy(s, d):
            real_copy(s, d)
            c = sqlite3.connect(str(d))
            c.execute("DELETE FROM records WHERE rowid=(SELECT MAX(rowid) FROM records WHERE deleted=0)")
            c.commit()
            c.close()
        monkeypatch.setattr(B, "copy_db", copy)
    if where in ("copy_seq", "copy_users"):    # 기록 건수는 같지만 순번 · 사용자 수가 다른 사본
        def copy(s, d):
            real_copy(s, d)
            c = sqlite3.connect(str(d))
            if where == "copy_seq":
                c.execute("UPDATE meta SET v=CAST(v AS INTEGER)-1 WHERE k='seq'")
            else:
                c.execute("INSERT INTO users(username,name,created_at) VALUES('x','x','')")
            c.commit()
            c.close()
        monkeypatch.setattr(B, "copy_db", copy)
    if where == "count":
        n = {"i": 0}

        def check(p):
            r = real_check(p)
            n["i"] += 1
            if Path(p).name == "qis.db" and n["i"] >= 3:          # 바꾼 뒤의 검사만
                r = {**r, "records": {**r["records"], "defects": 0}}
            return r
        monkeypatch.setattr(B, "check", check)
    reopen0 = h.reopen
    if where == "reopen":
        def reopen():
            seen["reopen"] += 1
            if seen["reopen"] == 1:
                h.calls.append("reopen")
                h.w.close()
                raise RuntimeError("다시 열기 실패 (시험)")
            reopen0()
        h.reopen = reopen
    load = h.load
    if where == "load":
        def load():
            raise ValueError("읽기 실패 (시험)")
    if where == "move_wal":                     # 닫은 뒤에도 -wal 이 남은 경우 (빈 파일) — qis.db 를 옮긴 다음 걸음에서 실패
        close0 = h.close

        def close():
            close0()
            (data / "qis.db-wal").touch()
        h.close = close
    with pytest.raises(B.RestoreError) as ei:
        B.restore(data, data / "qis.db", src, close=h.close, reopen=h.reopen, load=load)
    try:
        assert "되돌리지도 못했습니다" not in str(ei.value)
        if where.startswith("copy"):
            assert "close" not in h.calls                  # 사본이 틀리면 지금 DB 는 닫지도 않음
        assert B.records_text(data / "qis.db") == before                 # qis.db 는 처음 그대로
        assert B.check(data / "qis.db")["integrity"] == "ok"
        assert not (data / "qis.db.restoring").exists()
        assert not [x for x in data.iterdir() if x.name.startswith("restore_before_")]     # 되돌렸으면 보관 폴더도 없음
        r = h.w.sync([{"coll": "suppliers", "id": "s_x", "data": {"id": "s_x", "name": "되돌린 뒤"}}])   # 다시 열려 저장됨
        assert r["results"][0]["ok"]
    finally:
        h.w.close()


def test_restore_keep_dir_never_reused(data, monkeypatch):
    fixed(monkeypatch)
    (data / "restore_before_20261216_093015").mkdir()
    (data / "restore_before_20261216_093015" / "qis.db").write_bytes(b"older")
    h, src, _ = _backup_then_change(data)
    try:
        res, _ = B.restore(data, data / "qis.db", src, close=h.close, reopen=h.reopen, load=h.load)
        assert Path(res["kept"]).name == "restore_before_20261216_093015_002"
        assert (data / "restore_before_20261216_093015" / "qis.db").read_bytes() == b"older"
    finally:
        h.w.close()


def test_fill_files_missing_only(tmp_path):
    src, dst = tmp_path / "b" / "files", tmp_path / "files"
    (src / "ab").mkdir(parents=True)
    (src / "ab" / "a1.json").write_text("from backup")
    (src / "ab" / "a2.json").write_text("from backup")
    (dst / "ab").mkdir(parents=True)
    (dst / "ab" / "a1.json").write_text("mine")
    assert B.fill_files(dst, src) == (1, [])
    assert (dst / "ab" / "a1.json").read_text() == "mine" and (dst / "ab" / "a2.json").read_text() == "from backup"
    assert B.fill_files(dst, tmp_path / "none") == (0, [])


def test_find_server_db(tmp_path):
    assert B.find_server_db(tmp_path) is None
    MG.make(tmp_path / "srv" / "data", "base")
    assert B.find_server_db(tmp_path / "srv") == tmp_path / "srv" / "data" / "qis.db"
    assert B.find_server_db(tmp_path / "srv" / "data") == tmp_path / "srv" / "data" / "qis.db"


def test_server_db_with_wal_is_copied_whole(tmp_path, data, monkeypatch):
    """서버판 qis.db 에 WAL 이 남아 있으면 (켜져 있다 꺼진 채) 그 내용까지 가져옴 — 원본 폴더는 바꾸지 않음."""
    srv = tmp_path / "srv"
    MG.make(srv, "base")
    c = sqlite3.connect(str(srv / "qis.db"))
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("INSERT INTO records(coll,id,rev,seq,data) VALUES('suppliers','s_wal',1,16,'{\"id\":\"s_wal\"}')")
    c.commit()
    keep_open = c                                    # 닫으면 WAL 이 합쳐지므로 연 채로 사본을 뜸
    t0 = tree(srv)
    h = Host(data)
    copies = []
    real_td = B.tempfile.TemporaryDirectory

    def td(*a, **k):
        copies.append(k.get("prefix"))
        return real_td(*a, **k)
    monkeypatch.setattr(B.tempfile, "TemporaryDirectory", td)
    try:
        res, loaded = B.restore(data, data / "qis.db", srv / "qis.db", close=h.close, reopen=h.reopen, load=h.load)
        assert "s_wal" in loaded and res["records"]["suppliers"] == 4
        assert copies == ["qis_read_"]               # 원본은 복원 한 번에 한 번만 복사 (검사 · 사본 뜨기 모두 그 사본으로)
        assert not [x for x in data.iterdir() if x.name.startswith("qis_read_")]
        assert tree(srv) == t0                       # -shm 까지 원본 폴더는 그대로
    finally:
        h.w.close()
        keep_open.close()


def test_restore_double_failure_keeps_original(data, monkeypatch):
    """복원도 되돌리기도 실패하면 (디스크가 빠짐 같은) 원래 DB 는 보관 폴더에 그대로 있고 그 자리를 알려 줌."""
    h, src, _ = _backup_then_change(data)
    before = B.records_text(h.w.db.conn)
    h.load = lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)"))
    monkeypatch.setattr(B, "_back", lambda dest, keep, moved: (_ for _ in ()).throw(OSError("되돌리기 실패 (시험)")))
    with pytest.raises(B.RestoreError, match="되돌리지도 못했습니다") as ei:
        B.restore(data, data / "qis.db", src, close=h.close, reopen=h.reopen, load=h.load)
    keep = next(x for x in data.iterdir() if x.name.startswith("restore_before_"))
    assert str(keep) in str(ei.value) and B.records_text(keep / "qis.db") == before
    assert not (data / "qis.db.restoring").exists()


def test_rollback_drops_restored_wal(data):
    """되돌릴 때 복원한 DB 의 -wal · -shm 이 남으면 원래 DB 위에 적용될 수 있음 — 지우고 원래 것만 제자리로."""
    h, src, _ = _backup_then_change(data)
    before = B.records_text(h.w.db.conn)
    n = {"i": 0}
    close0 = h.close

    def close():
        close0()
        n["i"] += 1
        if n["i"] == 2:                                  # 복원한 DB 를 닫은 뒤 (되돌리기 직전)
            (data / "qis.db-wal").write_bytes(b"restored wal")
            (data / "qis.db-shm").write_bytes(b"restored shm")
    h.close = close
    h.load = lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)"))
    with pytest.raises(B.RestoreError):
        B.restore(data, data / "qis.db", src, close=h.close, reopen=h.reopen, load=h.load)
    try:
        assert B.records_text(data / "qis.db") == before
        assert not (data / "qis.db-wal").exists() or (data / "qis.db-wal").read_bytes() != b"restored wal"
        assert not (data / "qis.db-shm").exists() or (data / "qis.db-shm").read_bytes() != b"restored shm"
    finally:
        h.w.close()


def test_writer_reopen_closes_old_connection(data):
    w = Writer(data, backup=False)
    old = w.db.conn
    w.reopen()
    try:
        with pytest.raises(sqlite3.ProgrammingError):
            old.execute("SELECT 1")
        assert w.db.conn is not old and w.db.q1("SELECT COUNT(*) n FROM records")["n"] > 0
    finally:
        w.close()


def test_index_corrupt_is_openable_but_refused(tmp_path):
    p = _bad(tmp_path, "index")
    info = B.inspect_file(p)                                    # 열리고 건수도 읽힘
    assert info["integrity"] != "ok" and info["records"]["defects"] == 5


def test_restore_reopen_fails_after_revert(data):
    """되돌린 뒤 다시 열지 못하면: broken RestoreError, 원래 DB 는 제자리 (그 자리를 알림)."""
    h, src, _ = _backup_then_change(data)
    before = B.records_text(h.w.db.conn)
    h.load = lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)"))
    n = {"i": 0}
    reopen0 = h.reopen

    def reopen():
        n["i"] += 1
        if n["i"] == 2:                                          # 되돌린 뒤 다시 열기
            raise RuntimeError("다시 열기 실패 (시험)")
        reopen0()
    with pytest.raises(B.RestoreError) as ei:
        B.restore(data, data / "qis.db", src, close=h.close, reopen=reopen, load=h.load)
    assert ei.value.broken and f"제자리({data / 'qis.db'})" in str(ei.value) and "다시 켜세요" in str(ei.value)
    assert B.records_text(data / "qis.db") == before
    assert not [x for x in data.iterdir() if x.name.startswith("restore_before_")]


def test_restore_aside_fails_and_reopen_fails(data, monkeypatch):
    h, src, _ = _backup_then_change(data)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("시험")) if Path(b).parent.name.startswith("restore_before_")
                        else real(a, b))
    with pytest.raises(B.RestoreError) as ei:
        B.restore(data, data / "qis.db", src, close=h.close, reopen=lambda: (_ for _ in ()).throw(RuntimeError("열기 실패")), load=h.load)
    assert ei.value.broken and "그대로 있습니다" in str(ei.value) and (data / "qis.db").exists()


def test_aside_rollback_keeps_original_wal(tmp_path, monkeypatch):
    """-wal 을 옮기다 실패하면 옮긴 qis.db 만 되돌리고, 그 자리의 원래 -wal 은 지우지 않음."""
    dest = tmp_path / "qis.db"
    dest.write_bytes(b"main")
    Path(str(dest) + "-wal").write_bytes(b"original wal")
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("시험")) if str(a).endswith("-wal") else real(a, b))
    with pytest.raises(OSError):
        B._aside(dest, tmp_path / "keep")
    assert dest.read_bytes() == b"main" and Path(str(dest) + "-wal").read_bytes() == b"original wal"
    assert not (tmp_path / "keep").exists()


def test_move_across_disks_cleans_partial(tmp_path, monkeypatch):
    import errno
    a, b = tmp_path / "a", tmp_path / "k" / "b"
    b.parent.mkdir()
    a.write_bytes(b"x" * 1000)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda x, y: (_ for _ in ()).throw(OSError(errno.EXDEV, "다른 디스크")) if Path(x) == a else real(x, y))

    def copy(x, y):
        Path(y).write_bytes(b"x" * 10)
        raise OSError(errno.ENOSPC, "디스크 꽉 참 (시험)")
    monkeypatch.setattr(B.shutil, "copy2", copy)
    with pytest.raises(OSError):
        B._move(a, b)
    assert a.read_bytes() == b"x" * 1000 and list(b.parent.iterdir()) == []
    monkeypatch.setattr(B.shutil, "copy2", shutil_copy2)
    B._move(a, b)
    assert b.read_bytes() == b"x" * 1000 and not a.exists()


# ---------------------------------------------------------------- 켤 때 되돌리기 (복원이 qis.db 를 옮긴 뒤 · 바꾸기 전에 멈춤)
CRASH_SCRIPT = r"""
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[1], "tools"))
import make_backup_golden as MG
from qis import backup as B
from qis.write import Writer
data = Path(sys.argv[2])
MG.make(data, "extra")
w = Writer(data, backup=False)
info = B.run(w, "manual")
src = Path(info["dir"]) / "db" / info["db"]
assert w.sync([{"coll": "suppliers", "id": "s_after", "data": {"id": "s_after", "name": "백업 뒤"}}])["results"][0]["ok"]
Path(sys.argv[3]).write_text(B.records_text(w.db.conn), encoding="utf-8")
real = os.replace
def replace(a, b):
    if str(a).endswith(".restoring") and sys.argv[4] == "replace":
        os._exit(7)                                   # qis.db 를 옮긴 뒤 · 바꾸기 전에 꺼짐
    if str(a).endswith("-wal") and sys.argv[4] == "wal":
        os._exit(7)                                   # qis.db 만 옮긴 뒤 꺼짐 (-wal 은 그 자리)
    return real(a, b)
os.replace = replace
def close():
    w.close()
    if sys.argv[4] == "wal":
        Path(str(data / "qis.db") + "-wal").write_bytes(b"")
B.restore(data, data / "qis.db", src, close=close, reopen=w.reopen, load=lambda: None)
"""


@pytest.mark.parametrize("at", ["replace", "wal"])
def test_hard_crash_then_start_puts_original_back(tmp_path, at):
    import subprocess

    from qis.__main__ import open_store
    data, before = tmp_path / "data", tmp_path / "before.json"
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, "-c", CRASH_SCRIPT, str(root), str(data), str(before), at], capture_output=True, text=True, check=False)
    assert r.returncode == 7, r.stderr
    keep = next(x for x in data.iterdir() if x.name.startswith("restore_before_"))
    assert not (data / "qis.db").exists() and (keep / "qis.db").exists() and (data / "qis.db.restoring").exists()
    staged = fhash(data / "qis.db.restoring")
    older = data / "restore_before_20000101_000000"                 # 예전 복원의 보관 폴더 — 가장 새 것을 써야 함
    older.mkdir()
    MG.make(older, "base")
    store, note = open_store(data)
    try:
        assert "원래 DB 를 되돌렸습니다" in note and str(keep) in note
        assert B.records_text(data / "qis.db") == before.read_text(encoding="utf-8")       # 꺼지기 전 (복원 전) 그대로
        assert store.counts()["suppliers"] == 5
        aside = [x for x in data.iterdir() if x.name.startswith("qis.db.restoring.")]
        assert len(aside) == 1 and fhash(aside[0]) == staged and not (data / "qis.db.restoring").exists()   # 사본은 지우지 않음
        assert not keep.exists() and (older / "qis.db").exists()
    finally:
        store.close()
    assert B.recover(data, data / "qis.db") == ""                    # 두 번째는 할 일 없음


def test_recover_without_original_creates_nothing(tmp_path):
    from qis.__main__ import open_store
    from qis.db import DBError
    data = tmp_path / "data"
    data.mkdir()
    (data / "qis.db.restoring").write_bytes(b"staged")
    with pytest.raises(DBError) as ei:
        open_store(data)
    assert "원래 DB 를 찾지 못해 그대로 둡니다" in str(ei.value) and "없습니다" in str(ei.value)
    assert sorted(x.name for x in data.iterdir()) == ["qis.db.restoring"]          # 빈 DB 를 만들지 않음
    (data / "qis.db").write_bytes(b"x")
    assert B.recover(data, data / "qis.db") == ""                                   # qis.db 가 있으면 건드리지 않음


def test_recover_needs_restoring_marker(tmp_path):
    """qis.db 가 없어도 .restoring 이 없으면 복원이 멈춘 것이 아님 — 예전 보관 폴더를 마음대로 되돌리지 않음."""
    data = tmp_path / "data"
    MG.make(data / "restore_before_20261201_000000", "base")
    assert B.recover(data, data / "qis.db") == ""
    assert not (data / "qis.db").exists() and (data / "restore_before_20261201_000000" / "qis.db").exists()


def _crash_state(tmp_path) -> tuple[Path, Path, str]:
    """복원이 qis.db (+ -wal) 를 보관 폴더로 옮긴 뒤 · 바꾸기 전에 꺼진 상태를 만듦."""
    data = tmp_path / "data"
    keep = data / "restore_before_20261201_000000"
    MG.make(keep, "base")
    before = B.records_text(keep / "qis.db")
    Path(str(keep / "qis.db") + "-wal").write_bytes(b"")
    (data / "qis.db.restoring").write_bytes(b"staged")
    return data, keep, before


def test_recover_move_fails_keeps_everything(tmp_path, monkeypatch):
    """원래 DB 를 제자리로 옮기다 (-wal 에서) 실패하면 옮긴 qis.db 도 보관 폴더로 되돌리고 .restoring 도 그대로 — 다음에 다시 함."""
    data, keep, before = _crash_state(tmp_path)
    real = B._move

    def move(a, b):
        if str(a).endswith("-wal") and "restore_before_" in str(a):
            raise OSError("옮기기 실패 (시험)")
        return real(a, b)
    monkeypatch.setattr(B, "_move", move)
    note = B.recover(data, data / "qis.db")
    assert "옮기지 못했습니다" in note and str(keep) in note
    assert not (data / "qis.db").exists() and (keep / "qis.db").exists() and Path(str(keep / "qis.db") + "-wal").exists()
    assert (data / "qis.db.restoring").read_bytes() == b"staged"
    monkeypatch.setattr(B, "_move", real)
    assert "원래 DB 를 되돌렸습니다" in B.recover(data, data / "qis.db")             # 다음에 켤 때
    assert B.records_text(data / "qis.db") == before and not (data / "qis.db.restoring").exists()


def test_recover_puts_original_back_before_renaming(tmp_path, monkeypatch):
    """원래 DB 를 먼저 제자리로 — .restoring 의 이름을 바꾸지 못해도 원래 DB 로 켜짐."""
    data, keep, before = _crash_state(tmp_path)
    real = os.replace
    order = []

    def rep(a, b):
        order.append(Path(a).name)
        if str(a).endswith(".restoring"):
            raise OSError("이름 바꾸기 실패 (시험)")
        return real(a, b)
    monkeypatch.setattr(os, "replace", rep)
    note = B.recover(data, data / "qis.db")
    assert order[:2] == ["qis.db", "qis.db-wal"] and order[-1] == "qis.db.restoring"
    assert "원래 DB 를 되돌렸습니다" in note and B.records_text(data / "qis.db") == before
    monkeypatch.setattr(os, "replace", real)
    assert B.recover(data, data / "qis.db") == ""                                    # qis.db 가 있으면 다시 하지 않음


def test_missing_db_names_kept_db(tmp_path):
    """qis.db 가 없으면 (.restoring 이 없어도) 오류 글에 보관된 DB 의 자리를 알림. 아무것도 만들지 않음."""
    from qis.__main__ import open_store
    from qis.db import DBError
    data = tmp_path / "data"
    MG.make(data / "restore_before_20261201_000000", "base")
    MG.make(data / "restore_before_20261202_000000", "base")
    with pytest.raises(DBError) as ei:
        open_store(data)
    msg = str(ei.value)
    assert "QIS 데이터 파일이 없습니다" in msg and "보관된 DB 가 있습니다" in msg
    assert msg.index("20261202") < msg.index("20261201")                               # 가장 새 것부터
    assert not (data / "qis.db").exists()


def test_unfinished_notice(tmp_path):
    import time
    from qis.__main__ import open_store
    data = tmp_path / "data"
    MG.make(data, "base")
    keep = data / "restore_before_20261201_000000"
    MG.make(keep, "base")
    t = keep.stat().st_mtime
    assert "끝났다는 기록이 없습니다" in B.unfinished_notice(data, t + 60) and str(keep) in B.unfinished_notice(data, t + 60)
    assert B.unfinished_notice(data, t + B.RECENT_SEC + 1) == ""                     # 오래된 보관 폴더는 알리지 않음
    store, note = open_store(data)
    store.close()
    assert ("끝났다는 기록이 없습니다" in note) == (time.time() - t < B.RECENT_SEC)
    (keep / B.DONE_MARK).write_text("x", encoding="utf-8")
    assert B.unfinished_notice(data, t + 60) == ""
