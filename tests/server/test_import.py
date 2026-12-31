"""qis.db → 서버 DB 옮기기 (qis_server/importdb.py) — 하나도 빠지거나 바뀌지 않고, 실패하면 아무것도 남지 않는지."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import psycopg
import pytest
from test_api_v1 import base_db, ro
from test_shared import share  # noqa: F401
from test_writer_server import I1, att, body_of, drop, put
from write_dump import TODAY

from qis.write import Writer
from qis.write.attach import FileOps
from qis_server import importdb
from qis_server.importdb import ImportError_, import_db
from qis_server.pg import _Tx

from .conftest import PG_URL
from .test_pg import LISTS, TABLES, answer, kill, pid_of, writer

COPIED = {t: TABLES[t] for t in ("records", "record_versions", "audit", "files")}
MONTH = {"no": "ISS-2612-001", "at": "2026-12-01"}


def make_src(d: Path) -> Path:
    """쓰던 qis.db: 고친 · 지운 기록, 붙인 · 바꾼 · 뺀 첨부."""
    p = base_db(d)
    w = Writer(d, user_name="홍길동", backup=False, today=TODAY)
    one = [put("issues", "i1", 0, title="첨부", photos=["fa1", "fa2"], **MONTH)]
    assert w.sync(one, files=FileOps(put=[att("fa1"), att("fa2")]), owners=I1)["results"][0]["ok"]
    two = [put("issues", "i1", 1, title="바꿈 100% \\ ? 😀", photos=["fa1"], **MONTH)]
    assert w.sync(two, files=FileOps(put=[att("fa1", "Yg==")], drop=["fa2"], replace={"fa1"}), owners=I1)["results"][0]["ok"]
    assert w.sync([put("issues", "i2", 0, title="지울 것", no="ISS-2612-002", at="2026-12-02")])["results"][0]["ok"]
    assert w.sync([drop("issues", "i2", 1), put("defects", "dx", 0, date="2026-12-01", partNo="QP-NEW", supplierId="s1", qty="5")])["results"][1]["ok"]
    w.close()
    return p


@pytest.fixture()
def src(tmp_path) -> Path:
    return make_src(tmp_path / "pc")


@pytest.fixture()
def data(tmp_path) -> Path:
    d = tmp_path / "server"
    d.mkdir()
    return d


def edit(p: Path, *sqls) -> None:
    """원본을 QIS 를 거치지 않고 고침 (이력의 트리거도 끔)."""
    con = sqlite3.connect(p)
    con.execute("DROP TRIGGER IF EXISTS audit_no_update")
    for s in sqls:
        con.execute(*(s if isinstance(s, tuple) else (s,)))
    con.commit()
    con.close()


def rows(q) -> dict:
    """옮기는 표의 모든 줄 · 모든 열 (옛 사용자 번호만 뺌)."""
    return {t: [{k: v for k, v in dict(r).items() if k != "user_id"} for r in q(f"SELECT * FROM {t} ORDER BY {key}")]
            for t, key in COPIED.items()}


def of(p: Path) -> dict:
    con = ro(p)
    try:
        return rows(con.execute)
    finally:
        con.close()


def snap(d: Path) -> dict:
    """폴더 안의 모든 것 (파일은 내용까지)."""
    return {str(p.relative_to(d)): p.read_bytes() if p.is_file() else None for p in sorted(d.rglob("*"))}


def assert_empty(pg, data) -> None:
    for t in (*TABLES, "users"):
        assert pg.q(f"SELECT * FROM {t}") == [], t
    assert pg.seq() == 0 and pg.get_meta("created")
    assert snap(data) == {}


def refused(pg, data, src, match, files=None) -> str:
    before = snap(src.parent) if src.parent.is_dir() else None
    with pytest.raises(ImportError_, match=match) as e:
        import_db(src, files, pg, data)
    assert_empty(pg, data)
    assert before is None or snap(src.parent) == before
    return str(e.value)


# ---------------------------------------------------------------- 그대로 옮김
def test_everything_arrives(pg, src, data):
    want = of(src)
    r = import_db(src, None, pg, data)
    assert rows(pg.q) == want and all(want.values())
    con = ro(src)
    assert str(pg.seq()) == con.execute("SELECT v FROM meta WHERE k='seq'").fetchone()[0] != "0"
    for t in set(TABLES) - set(COPIED):                             # 관계형 표는 새로 만들어도 같음
        assert pg.q(f"SELECT * FROM {t} ORDER BY {TABLES[t]}") == [dict(x) for x in con.execute(f"SELECT * FROM {t} ORDER BY {TABLES[t]}")], t
    con.close()
    assert pg.get_meta("rel") == "1"
    assert {t: r[t] for t in COPIED} == {t: len(x) for t, x in want.items()}
    assert snap(data / "files") == snap(src.parent / "files")
    assert r["copied"] == len([v for v in snap(data / "files").values() if v is not None]) == 3        # fa1 · _versions · _trash
    assert (r["missing"], r["members"], r["skipped"], r["nul"]) == ([], 0, [], 0)


def test_deleted_arrive_as_deleted(pg, src, data):
    import_db(src, None, pg, data)
    assert pg.q1("SELECT deleted FROM records WHERE id='i2'")["deleted"] == 1
    f = pg.q1("SELECT * FROM files WHERE id='fa2'")
    assert f["deleted"] == 1 and f["deleted_at"] and f["deleted_by"] == "홍길동"
    names = [p for p in snap(data / "files") if p.endswith(".json")]
    assert not (data / "files/fa/fa2.json").exists() and any(n.startswith("_trash/fa2_") for n in names)


def test_source_untouched(pg, src, data):
    before, stat = snap(src.parent), src.stat()
    import_db(src, None, pg, data)
    assert snap(src.parent) == before and src.stat().st_mtime_ns == stat.st_mtime_ns


def test_old_user_ids_cleared(pg, src, data):
    con = ro(src)
    old = [tuple(r) for r in con.execute("SELECT user_id,username,name FROM audit ORDER BY id")]
    con.close()
    assert any(r[0] is not None for r in old)
    import_db(src, None, pg, data)
    assert [tuple(r.values()) for r in pg.q("SELECT user_id,username,name FROM audit ORDER BY id")] == [(None, *r[1:]) for r in old]


def crash(src: Path, d: Path) -> Path:
    """켜진 채 꺼진 것과 같은 사본 (첨부까지): 마지막 저장 (w1) 은 -wal 에만 있음."""
    con = sqlite3.connect(src)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("INSERT INTO records(coll,id,seq,data) VALUES('issues','w1',(SELECT v FROM meta WHERE k='seq')+1,'{\"id\":\"w1\"}')")
    con.execute("UPDATE meta SET v=v+1 WHERE k='seq'")
    con.commit()
    shutil.copytree(src.parent / "files", d / "files")
    for suf in ("", "-wal"):
        shutil.copy2(f"{src}{suf}", d / f"qis.db{suf}")
    con.close()
    bare = sqlite3.connect(f"{(d / 'qis.db').as_uri()}?immutable=1", uri=True)
    assert not bare.execute("SELECT 1 FROM records WHERE id='w1'").fetchone()       # 본 파일에는 없음
    bare.close()
    return d / "qis.db"


@pytest.mark.parametrize("via", ["바로", "파일 링크", "폴더 링크"])
def test_wal_content_arrives(pg, src, data, tmp_path, via):
    p = crash(src, tmp_path / "crashed")
    before, given = snap(p.parent), p
    if via == "파일 링크":
        given = tmp_path / "links" / "qis.db"
        given.parent.mkdir()
        given.symlink_to(p)
    elif via == "폴더 링크":
        (tmp_path / "link").symlink_to(p.parent)
        given = tmp_path / "link" / "qis.db"
    r = import_db(given, None, pg, data)
    assert pg.q1("SELECT data FROM records WHERE id='w1'")["data"] == '{"id":"w1"}'
    assert (r["records"], r["copied"], r["missing"]) == (len(of(src)["records"]), 3, [])
    assert snap(p.parent) == before and snap(data / "files") == snap(p.parent / "files")


def test_named_files_folder_may_be_a_link(pg, src, data, tmp_path):
    (tmp_path / "link").symlink_to(src.parent / "files")
    (src.parent / "files/zz").symlink_to(tmp_path)                  # 그 안의 링크는 여전히 따라가지 않음
    r = import_db(src, tmp_path / "link", pg, data)
    assert (r["copied"], r["skipped"], r["missing"]) == (3, ["zz"], [])


def test_unfinished_source_behind_a_link(pg, src, data, tmp_path):
    Path(f"{src}-journal").write_bytes(b"\xd9\xd5\x05\xf9" + b"\0" * 600)
    (tmp_path / "links").mkdir()
    (tmp_path / "links/qis.db").symlink_to(src)
    refused(pg, data, tmp_path / "links/qis.db", "끝나지 않은 저장")


def test_shared_folder_members_are_counted_not_copied(pg, share, data):  # noqa: F811
    assert import_db(share / "qis.db", None, pg, data)["members"] == 4
    assert pg.q("SELECT * FROM users") == [] and not pg.has_table("members")


def test_only_seq_is_carried_from_meta(pg, src, data):
    edit(src, "INSERT INTO meta VALUES('last_backup','{\"at\":\"2099-01-01\"}')", "INSERT INTO meta VALUES('last_backup_error','x')",
         "UPDATE meta SET v='옛날' WHERE k='created'", "UPDATE meta SET v='0' WHERE k='rel'")
    import_db(src, None, pg, data)
    m = {r["k"]: r["v"] for r in pg.q("SELECT * FROM meta")}
    assert set(m) == {"schema", "seq", "rel", "created"} and m["created"] != "옛날" and (m["schema"], m["rel"]) == ("4", "1")


# ---------------------------------------------------------------- 옮긴 뒤
def test_saving_continues(pg, src, data):
    import_db(src, None, pg, data)
    seq, last = pg.seq(), pg.q1("SELECT MAX(id) n FROM audit")["n"]
    w = writer(pg, data)
    r = w.sync([put("issues", "i1", 2, title="서버에서 고침", photos=["fa1"], **MONTH)],
               files=FileOps(put=[att("fa1", "Yw==")], replace={"fa1"}), owners=I1)
    assert r["results"][0] == {"coll": "issues", "id": "i1", "ok": True, "rev": 3} and r["seq"] == seq + 1
    assert [(d / "files/fa/fa1.json").read_text() for d in (data, src.parent)] == [body_of(att("fa1", x)) for x in ("Yw==", "Yg==")]
    assert len(list((data / "files/_versions").iterdir())) == 2
    r = w.sync([put("issues", "i3", 0, title="새 것", **MONTH)])      # 옮긴 번호와 겹침 → 다음 번호 (지운 i2 의 002 는 비어 있음)
    assert r["results"][0]["data"]["no"] == "ISS-2612-002" and r["seq"] == seq + 2
    new = pg.q("SELECT id,action FROM audit WHERE id>? ORDER BY id", (last,))
    assert [x["action"] for x in new] == ["file.replace", "update", "create"] and new[0]["id"] == last + 1
    assert pg.q1("SELECT data FROM record_versions WHERE id='i1' AND rev=2")["data"] == \
        next(x["data"] for x in of(src)["records"] if x["id"] == "i1")


def test_route_same_on_both(pg, src, data):
    import_db(src, None, pg, data)
    con = ro(src)
    ones = [f"{c}/{r['id']}" for c in ("suppliers", "defects", "ncrs") for r in con.execute(f"SELECT id FROM {c}")]
    try:
        with pg.read_tx() as c:
            for a in (*LISTS, *ones):
                assert answer(con, f"/api/v1/{a}", {}) == answer(c, f"/api/v1/{a}", {}), a
    finally:
        con.close()
    assert len(ones) > 5


# ---------------------------------------------------------------- 거부
@pytest.mark.parametrize("sql", [
    "INSERT INTO records(coll,id,seq,data) VALUES('issues','x',1,'{}')", "INSERT INTO record_versions(coll,id,rev) VALUES('issues','x',1)",
    "INSERT INTO audit(ts,action) VALUES('t','x')", "INSERT INTO files(id) VALUES('x')",
    "INSERT INTO users(username,name,role,pw_hash) VALUES('a','a','admin','h')"])
def test_refuses_non_empty_target(pg, src, data, sql):
    with pg.tx() as c:
        c.execute(sql)
    before = (rows(pg.q), pg.q("SELECT * FROM users"))
    with pytest.raises(ImportError_, match="비어 있지 않"):
        import_db(src, None, pg, data)
    assert (rows(pg.q), pg.q("SELECT * FROM users"), snap(data)) == (*before, {})


def test_target_filled_while_copying_files(pg, src, data, monkeypatch):
    """먼저 본 뒤 첨부를 복사하는 사이에 다른 사람이 저장함."""
    real = importdb._Copied.copy

    def copy(self, a, rel):
        if not pg.seq():
            writer(pg, data).sync([put("issues", "먼저".encode().hex(), 0, title="x")])
        return real(self, a, rel)
    monkeypatch.setattr(importdb._Copied, "copy", copy)
    with pytest.raises(ImportError_, match="비어 있지 않"):
        import_db(src, None, pg, data)
    assert len(pg.q("SELECT * FROM records")) == 1 and snap(data) == {}


def test_refuses_files_folder_in_use(pg, src, data):
    (data / "files/ab").mkdir(parents=True)
    (data / "files/ab/ab1.json").write_text("{}")
    before = snap(data)
    with pytest.raises(ImportError_, match="첨부 폴더"):
        import_db(src, None, pg, data)
    assert snap(data) == before and pg.seq() == 0 and pg.q("SELECT * FROM records") == []


def test_empty_files_folder_is_kept(pg, src, data, monkeypatch):
    (data / "files/ab").mkdir(parents=True)
    before = snap(data)
    with monkeypatch.context() as m:
        m.setattr(importdb.Relational, "rebuild", lambda *a: 1 / 0)
        with pytest.raises(ImportError_, match="ZeroDivisionError"):
            import_db(src, None, pg, data)
        assert snap(data) == before
    assert import_db(src, None, pg, data)["copied"] == 3


@pytest.mark.parametrize("v", ["3", "5", "x"])
def test_wrong_schema(pg, src, data, v):
    edit(src, ("UPDATE meta SET v=? WHERE k='schema'", (v,)))
    refused(pg, data, src, "스키마")


def test_not_a_qis_db(pg, data, tmp_path):
    d = tmp_path / "x"
    refused(pg, data, d / "qis.db", "없습니다")
    d.mkdir()
    (d / "qis.db").write_bytes(b"not a database, just some text" * 200)
    refused(pg, data, d / "qis.db", "아니거나")
    (d / "qis.db").write_bytes(b"")
    refused(pg, data, d / "qis.db", "QIS DB")
    (d / "qis.db").unlink()
    con = sqlite3.connect(d / "qis.db")
    con.execute("CREATE TABLE meta(k,v)")
    con.close()
    refused(pg, data, d / "qis.db", "QIS DB")
    refused(pg, data, d, "없습니다")


def test_damaged_source(pg, src, data):
    b = bytearray(src.read_bytes())
    for at in range(4096 * 3, len(b), 4096):
        b[at:at + 200] = b"\xff" * 200
    src.write_bytes(b)
    refused(pg, data, src, "손상")


def test_unfinished_source(pg, src, data):
    """함께 쓰기 (journal_mode=DELETE) 의 저장이 도중에 끊긴 원본 — 반만 쓴 내용을 읽지 않음."""
    Path(f"{src}-journal").write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\0" * 600)
    refused(pg, data, src, "끝나지 않은 저장")


def test_source_changed_meanwhile(pg, src, data, monkeypatch):
    real = importdb.Relational.rebuild

    def rebuild(self, c):
        edit(src, "UPDATE meta SET v=v+1 WHERE k='seq'")
        return real(self, c)
    monkeypatch.setattr(importdb.Relational, "rebuild", rebuild)
    with pytest.raises(ImportError_, match="원본이 바뀌"):
        import_db(src, None, pg, data)
    assert_empty(pg, data)


@pytest.mark.parametrize("v", ["1", "", "x", None])
def test_seq_behind_records(pg, src, data, v):
    """순번이 기록보다 뒤면 다음 저장의 순번이 겹침."""
    edit(src, ("UPDATE meta SET v=? WHERE k='seq'", (v,)))
    refused(pg, data, src, "순번")


@pytest.mark.parametrize(("sql", "match"), [
    ("UPDATE records SET data='{\"id\":\"s1\"}'||char(0) WHERE id='s1'", "records 표의 suppliers/s1"),
    ("UPDATE record_versions SET data='a'||char(0)||'b' WHERE id='i1'", "record_versions 표의 issues/i1/1"),
    ("UPDATE audit SET detail=char(0) WHERE id=2", "audit 표의 2"),
    ("UPDATE records SET updated_by=x'4142' WHERE id='s1'", "records 표의 suppliers/s1"),
    ("UPDATE records SET updated_by=CAST(x'ff41' AS TEXT) WHERE id='s1'", "records 표의 suppliers/s1"),
    ("UPDATE records SET rev=3000000000 WHERE id='s1'", "records 표의 suppliers/s1"),
    ("UPDATE files SET size=1.5 WHERE id='fa1'", "files 표의 fa1"),
    ("UPDATE records SET data='{틀림' WHERE id='s1'", "records 표의 suppliers/s1"),
    ("UPDATE records SET data='[1]' WHERE id='s1'", "records 표의 suppliers/s1")])
def test_value_that_cannot_be_kept(pg, src, data, sql, match):
    edit(src, sql)
    refused(pg, data, src, match)


CANNOT_BUILD = {
    "suppliers/x1": ("suppliers", '{"id":"x1","name":"a\\ud83d"}'),                 # 반쪽 글자
    "defects/x1": ("defects", '{"id":"x1","qty":1' + "0" * 400 + "}"),              # 401자리 수량
    "ncrs/x1": ("ncrs", '{"id":"x1","defectIds":["d1","\\ud83d"]}'),
    "ncrs/x2": ("ncrs", '{"id":"x2","defectIds":["d1","d1\\u0000"]}'),              # NUL 을 빼면 같은 연결이 둘
}


def add_record(p: Path, where: str, deleted: int = 0) -> None:
    coll, data = CANNOT_BUILD[where]
    edit(p, ("INSERT INTO records(coll,id,seq,data,deleted) VALUES(?,?,1,?,?)", (coll, where.split("/")[1], data, deleted)))


@pytest.mark.parametrize("deleted", [0, 1])                         # 지운 기록도 관계형 표에 들어감
@pytest.mark.parametrize("where", CANNOT_BUILD)
def test_record_the_tables_cannot_hold(pg, src, data, monkeypatch, where, deleted):
    add_record(src, where, deleted)
    monkeypatch.setattr(importdb._Copied, "copy", lambda *a: pytest.fail("첨부를 복사하기 전에 거부해야 함"))
    refused(pg, data, src, f"records 표의 {where}")


def test_half_character_outside_the_tables_is_kept(pg, src, data):
    """관계형 표로 가지 않는 곳의 반쪽 글자는 JSON 의 글자 그대로 옮겨짐."""
    t = '{"id":"x1","name":"a","memo":"\\ud83d"}'
    edit(src, ("INSERT INTO records(coll,id,seq,data) VALUES('suppliers','x1',1,?)", (t,)))
    import_db(src, None, pg, data)
    assert pg.q1("SELECT data FROM records WHERE id='x1'")["data"] == t


def test_unexpected_error_is_told_without_its_text(pg, src, data, monkeypatch, caplog):
    def rebuild(self, c):
        raise RuntimeError("password=hunter2")
    monkeypatch.setattr(importdb.Relational, "rebuild", rebuild)
    why = refused(pg, data, src, "RuntimeError")
    assert "hunter2" not in why + caplog.text and "RuntimeError" in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize("err", [KeyboardInterrupt, SystemExit])
def test_stopping_cleans_up_and_passes_through(pg, src, data, monkeypatch, err):
    def rebuild(self, c):
        raise err
    monkeypatch.setattr(importdb.Relational, "rebuild", rebuild)
    with pytest.raises(err):
        import_db(src, None, pg, data)
    assert_empty(pg, data)


def test_nul_where_the_store_already_drops_it(pg, src, data):
    """이력의 제목 · 첨부 이름은 서버가 저장할 때도 NUL 을 뺌 (원본은 기록 · 첨부 파일에 있음) → 같게 옮기고 알림."""
    w = Writer(src.parent, user_name="홍길동", backup=False, today=TODAY)
    a = {**att("fn1"), "name": "가\0나.txt"}
    assert w.sync([put("suppliers", "sn", 0, name="다\0라")], files=FileOps(put=[a]))["results"][0]["ok"]
    w.close()
    r = import_db(src, None, pg, data)
    assert r["nul"] == 3                                            # 첨부 이름 · 붙임 이력 · 기록 이력
    assert json.loads(pg.q1("SELECT data FROM records WHERE id='sn'")["data"])["name"] == "다\0라"
    assert pg.q1("SELECT name FROM files WHERE id='fn1'")["name"] == "가나.txt"
    assert [x["label"] for x in pg.q("SELECT label FROM audit ORDER BY id DESC LIMIT 2")] == ["다라", "가나.txt"]


# ---------------------------------------------------------------- 첨부
def test_missing_attachment_reported(pg, src, data):
    w = Writer(src.parent, user_name="홍길동", backup=False, today=TODAY)
    logs = [{"photos": ["lost2"], "hist": [{"photos": ["lost3"]}]}]
    w.sync([put("defects", "m1", 0, photos=["lost1", "fa1"], logs=logs, inv={"farDocs": ["lost4"], "photoExcl": ["no1"]}),
            put("defects", "m2", 0, photos=["gone1"])])
    w.sync([drop("defects", "m2", 1)])                              # 지운 기록의 첨부는 알리지 않음
    w.close()
    edit(src, "INSERT INTO files(id,name) VALUES('row1','a.pdf')", "INSERT INTO files(id,deleted) VALUES('row2',1)")
    with pytest.raises(importdb.MissingFiles, match="5개") as e:       # 아무것도 쓰기 전에, 어느 기록의 것인지
        import_db(src, None, pg, data)
    assert e.value.items == [(f"lost{i}", "불량 (m1)") for i in (1, 2, 3, 4)] + [("row1", "첨부 목록에만 있음")]
    assert_empty(pg, data)
    assert import_db(src, None, pg, data, missing_ok=True)["missing"] == ["lost1", "lost2", "lost3", "lost4", "row1"]


def test_removed_attachment_still_named_is_not_missing(pg, src, data):
    """QIS 에서 뺀 첨부 (files 표에 deleted=1) 를 기록이 아직 가리킴 — 없어도 되는 것이라 멈추지 않음."""
    w = Writer(src.parent, user_name="홍길동", backup=False, today=TODAY)
    w.sync([put("defects", "m1", 0, photos=["old1", "fa1"])])
    w.close()
    edit(src, "INSERT INTO files(id,deleted) VALUES('old1',1)")
    assert import_db(src, None, pg, data)["missing"] == []


def test_import_makes_a_new_id(pg, src, data):
    was = pg.db_id()
    import_db(src, None, pg, data)
    assert pg.db_id() != was


def test_no_files_folder(pg, src, data, tmp_path):
    only = tmp_path / "only"
    only.mkdir()
    shutil.copy2(src, only)
    r = import_db(only / "qis.db", None, pg, data, missing_ok=True)
    assert (r["copied"], r["missing"]) == (0, ["fa1"]) and r["records"]


def test_named_files_folder_must_exist(pg, src, data, tmp_path):
    refused(pg, data, src, "첨부 폴더", files=tmp_path / "없음")


def test_links_are_not_followed(pg, src, data, tmp_path):
    out = tmp_path / "secret"
    out.mkdir()
    (out / "zz1.json").write_text("비밀")
    f = src.parent / "files"
    (f / "zz").symlink_to(out)
    (f / "fa/fa1.json").unlink()
    (f / "fa/fa1.json").symlink_to(out / "zz1.json")
    r = import_db(src, None, pg, data, missing_ok=True)
    assert (r["skipped"], r["missing"], r["copied"]) == (["fa/fa1.json", "zz"], ["fa1"], 2)
    assert "비밀".encode() not in snap(data).values() and not (data / "files/zz").exists()


# ---------------------------------------------------------------- 실패하면 아무것도 남지 않음
def test_corrupted_copy(pg, src, data, monkeypatch):
    real = os.fsync

    def fsync(fd):                                                  # 디스크가 한 글자를 잘못 씀
        os.pwrite(fd, b"X", 5)
        real(fd)
    monkeypatch.setattr(importdb.os, "fsync", fsync)
    refused(pg, data, src, "원본과 다릅니다")


def test_failure_leaves_nothing(pg, src, data, monkeypatch):
    seen = []

    def rebuild(self, c):
        seen.append((c.execute("SELECT COUNT(*) n FROM records").fetchone()["n"], len(snap(data))))
        raise psycopg.OperationalError("connection to server at 10.0.0.1 password=hunter2")
    with monkeypatch.context() as m:
        m.setattr(importdb.Relational, "rebuild", rebuild)
        why = refused(pg, data, src, "DB")
    assert seen[0][0] > 10 and seen[0][1] >= 3 and "hunter2" not in why and "10.0.0.1" not in why
    import_db(src, None, pg, data)                                  # 까닭을 고친 뒤 다시 하면 됨
    assert rows(pg.q) == of(src)


@pytest.mark.parametrize(("table", "sql"), [
    ("records", "UPDATE records SET data=data||' ' WHERE id='s1'"), ("audit", "INSERT INTO audit(id,ts,action) VALUES(99999,'t','x')"),
    ("record_versions", "DELETE FROM record_versions WHERE id='i1'"), ("files", "UPDATE files SET size=size+1 WHERE id='fa1'")])
def test_difference_aborts(pg, src, data, monkeypatch, table, sql):
    real = importdb._compare

    def compare(c, *a):
        c.execute(sql)
        real(c, *a)
    monkeypatch.setattr(importdb, "_compare", compare)
    refused(pg, data, src, f"{table} 표")


def fetches(monkeypatch) -> list:
    """비교할 때 읽은 줄 수들."""
    got, real = [], _Tx.execute

    def execute(self, sql, args=()):
        if sql.startswith("FETCH"):
            got.append(int(sql.split()[1]))
        return real(self, sql, args)
    monkeypatch.setattr(_Tx, "execute", execute)
    return got


@pytest.mark.parametrize("nth", [2, 3, -1])                         # 묶음의 마지막 줄 · 다음 묶음의 첫 줄 · 표의 마지막 줄
def test_difference_at_the_edge_of_a_batch(pg, src, data, monkeypatch, nth):
    monkeypatch.setattr(importdb, "ROWS", 3)
    got, real = fetches(monkeypatch), importdb._compare
    x = of(src)["records"][nth]

    def compare(c, *a):
        c.execute("UPDATE records SET data=data||' ' WHERE coll=? AND id=?", (x["coll"], x["id"]))
        real(c, *a)
    with monkeypatch.context() as m:
        m.setattr(importdb, "_compare", compare)
        refused(pg, data, src, f"records 표의 {x['coll']}/{x['id']}$")
    assert max(got) == 3
    import_db(src, None, pg, data)
    assert rows(pg.q) == of(src) and len(got) > 10


def test_big_rows_are_read_a_few_at_a_time(pg, src, data, monkeypatch):
    monkeypatch.setattr(importdb, "CHARS", 1000)
    edit(src, *(("INSERT INTO record_versions(coll,id,rev,data) VALUES('issues','i1',?,?)", (n, "x" * 900)) for n in range(100, 140)))
    got = fetches(monkeypatch)
    import_db(src, None, pg, data)
    assert rows(pg.q) == of(src) and got.count(2) >= 20 and got.count(1) >= 1
    big = [r for r in of(src)["record_versions"] if len(r["data"] or "") == 900]
    assert len(big) == 40 and max(got) < 20


def test_new_folders_reach_the_disk_before_commit(pg, src, data, monkeypatch):
    done, seen, real, rebuild = set(), [], os.fsync, importdb.Relational.rebuild

    def fsync(fd):
        done.add(os.fstat(fd).st_ino)
        real(fd)

    def after(self, c):
        seen.append({p for p in (data, *data.rglob("*")) if p.stat().st_ino not in done})
        return rebuild(self, c)
    monkeypatch.setattr(importdb.os, "fsync", fsync)
    monkeypatch.setattr(importdb.Relational, "rebuild", after)
    import_db(src, None, pg, data)
    assert seen == [set()] and (data / "files/_trash").is_dir()


def test_folders_that_cannot_be_opened(pg, src, data, monkeypatch):
    """윈도우는 폴더를 열 수 없음 — 그냥 넘어감."""
    real = os.open
    monkeypatch.delattr(importdb.os, "O_DIRECTORY")
    monkeypatch.setattr(importdb.os, "open", lambda p, *a, **k: pytest.fail("폴더를 엶") if os.path.isdir(p) else real(p, *a, **k))
    assert import_db(src, None, pg, data)["copied"] == 3


def test_connection_lost_midway(pg, src, data, monkeypatch):
    def rebuild(self, c):
        kill(pid_of(c))
        c.execute("SELECT 1")
    monkeypatch.setattr(importdb.Relational, "rebuild", rebuild)
    why = refused(pg, data, src, "DB")
    assert PG_URL not in why


def fail_commit(db, monkeypatch, after=False) -> None:
    """다음 COMMIT 한 번에서 연결이 끊김. after: DB 에는 저장됐는데 응답만 잃음."""
    real = db.tx

    class Bundle:
        def __enter__(self):
            monkeypatch.setattr(db, "tx", real)
            self.t = real()
            return self.t.__enter__()

        def __exit__(self, et, e, tb):
            err = e or psycopg.OperationalError("server closed the connection")
            self.t.__exit__(*((None,) * 3 if after and not et else (type(err), err, None)))
            raise err
    monkeypatch.setattr(db, "tx", Bundle)


def test_commit_fails(pg, src, data, monkeypatch):
    fail_commit(pg, monkeypatch)
    refused(pg, data, src, "DB")


def test_only_the_answer_to_commit_is_lost(pg, src, data, monkeypatch):
    """저장은 됐는데 응답을 받지 못함 — 첨부를 지우면 안 됨."""
    fail_commit(pg, monkeypatch, after=True)
    r = import_db(src, None, pg, data)
    assert rows(pg.q) == of(src) and r["copied"] == 3 and snap(data / "files") == snap(src.parent / "files")


def test_commit_result_unknown(pg, src, data, monkeypatch):
    fail_commit(pg, monkeypatch, after=True)
    monkeypatch.setattr(importdb, "_committed", lambda *a: None)
    with pytest.raises(ImportError_, match="알 수 없습니다"):
        import_db(src, None, pg, data)
    assert snap(data / "files") == snap(src.parent / "files")       # 저장됐을 수 있으므로 지우지 않음


# ---------------------------------------------------------------- 많은 기록
def test_many_records(pg, tmp_path, data):
    """묶어 보내는 줄 수 · 나눠 읽는 줄 수를 넘는 기록. 큰 기록도 하나."""
    p = base_db(tmp_path / "big")
    n = 1500
    big = json.dumps({"id": "bom", "rows": ["가" * 100] * 30000}, ensure_ascii=False)
    con = sqlite3.connect(p)
    con.executemany("INSERT INTO records(coll,id,seq,data) VALUES('defects',?,?,?)",
                    [(f"b{i}", 100 + i, json.dumps({"id": f"b{i}", "date": "2026-12-01", "partNo": "QP-10299", "supplierId": "s1", "qty": i}))
                     for i in range(n)])
    con.execute("INSERT INTO records(coll,id,seq,data) VALUES('doc','bom',9999,?)", (big,))
    con.execute("UPDATE meta SET v='9999' WHERE k='seq'")
    con.commit()
    con.close()
    t = time.monotonic()
    import_db(p, None, pg, data)
    assert time.monotonic() - t < 60
    assert rows(pg.q) == of(p) and len(pg.q("SELECT 1 FROM defects WHERE supplier_id='s1'")) >= n


# ---------------------------------------------------------------- 명령
def run(*args, url="", data="") -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("QIS_SERVER_")}
    env |= {"PYTHONIOENCODING": "utf-8"} | ({"QIS_SERVER_DB_URL": url} if url else {}) | ({"QIS_SERVER_DATA": str(data)} if data else {})
    return subprocess.run([sys.executable, "-m", "qis_server", *map(str, args)], cwd=Path(__file__).resolve().parents[2], env=env,
                          capture_output=True, encoding="utf-8", timeout=120)


def test_command(pg, pg_url, src, data):
    edit(src, "INSERT INTO files(id,name) VALUES('row1','a.pdf')")
    r = run("import", src, url=pg_url, data=data)
    assert (r.returncode, r.stdout) == (1, "") and "row1 ← 첨부 목록에만 있음" in r.stderr and "--allow-missing" in r.stderr
    assert_empty(pg, data)
    r = run("import", src, "--allow-missing", url=pg_url, data=data)
    assert (r.returncode, r.stderr) == (0, "")
    n = len(of(src)["records"])
    assert str(n) in r.stdout and "row1" in r.stdout and len(pg.q("SELECT 1 FROM records")) == n
    assert (data / "files/fa/fa1.json").exists()
    r = run("import", src, url=pg_url, data=data)                   # 두 번째는 거부
    assert (r.returncode, r.stdout) == (1, "") and "비어 있지 않" in r.stderr and "Traceback" not in r.stderr


@pytest.mark.parametrize("where", ["suppliers/x1", "defects/x1"])
def test_command_names_the_record(pg, pg_url, src, data, where):
    add_record(src, where)
    r = run("import", src, url=pg_url, data=data)
    assert (r.returncode, r.stdout) == (1, "") and f"records 표의 {where}" in r.stderr and "Traceback" not in r.stderr
    assert_empty(pg, data)


def test_command_failures(src, data):
    r = run("import", src, data=data)
    assert r.returncode == 1 and "QIS_SERVER_DB_URL" in r.stderr
    r = run("import", src, url="postgresql://u:hunter2@127.0.0.1:1/x", data=data)
    assert r.returncode == 1 and "연결할 수 없습니다" in r.stderr and "hunter2" not in r.stderr and "Traceback" not in r.stderr
    for args in ((), ("import",), ("import", "a", "b"), ("다른것",)):
        assert run(*args).returncode == 2, args
