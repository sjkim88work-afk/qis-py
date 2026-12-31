"""PostgreSQL 저장소 (qis_server/pg.py) — 같은 저장이 SQLite 와 같은 결과인지, 겹침 · 끊김에서 안전한지."""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_api_v1 import G, base_db, ro
from test_shared import ADMIN, KIM, LEE, VIEW, share  # noqa: F401
from test_writer_server import (I1, STEPS, TIMES, as_member, att, content, fail_commit, kept, kwargs, live, put, server,
                                swap, tree)
from write_dump import SCRIPT, TODAY

from qis.api_v1 import NotFound, Query, route
from qis.shared import member
from qis.write import Writer
from qis.write.attach import FileOps
from qis.write.schema import SCHEMA_4
from qis.write.writer import _Conn
from qis_server.pg import DBError, PostgresDB, _pg

from .conftest import PG_URL

# 표 → 줄을 가려내는 열 (만드는 순서: 가리키는 대상이 먼저)
TABLES = {"records": "coll,id", "record_versions": "coll,id,rev", "audit": "id", "files": "id", "suppliers": "id", "parts": "id",
          "ncrs": "id", "defects": "id", "receipts": "id", "ncr_defects": "ncr_id,defect_ref"}
KIM_USER = {"id": 7, "username": "kim", "name": "김", "role": "editor", "state": "on"}


def dump(q) -> dict:
    """표의 모든 줄 — 시각과 이력 번호 (되돌린 묶음의 번호를 PostgreSQL 은 건너뜀) 는 뺌."""
    out = {t: [{k: v for k, v in dict(r).items() if k not in TIMES and (t, k) != ("audit", "id")}
               for r in q(f"SELECT * FROM {t} ORDER BY {key}")] for t, key in TABLES.items()}
    out["meta"] = [dict(r) for r in q("SELECT k,v FROM meta WHERE k IN ('seq','rel','schema') ORDER BY k")]
    return out


def load(db, path) -> None:
    """qis.db 의 내용을 빈 PostgreSQL 로."""
    con = ro(path)
    with db.tx() as c:
        for t, key in TABLES.items():
            for r in con.execute(f"SELECT * FROM {t} ORDER BY {key}"):
                c.execute(f"INSERT INTO {t}({','.join(r.keys())}) VALUES({','.join('?' * len(r))})", tuple(r))
        c.execute("SELECT setval(pg_get_serial_sequence('audit','id'), (SELECT MAX(id) FROM audit))")
        c.execute("UPDATE meta SET v=? WHERE k='seq'", tuple(con.execute("SELECT v FROM meta WHERE k='seq'").fetchone()))
    con.close()


def writer(db, d, user=KIM_USER, **cfg) -> Writer:
    return server(db, d, lambda c: user, **cfg)


def kill(pid) -> None:
    with psycopg.connect(PG_URL, autocommit=True) as c:
        assert c.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,)).fetchone()[0]


PID = "SELECT pg_backend_pid() p"


def pid_of(c) -> int:
    return c.execute(PID).fetchone()["p"]


def idle_pid(db) -> int:
    """지금 이 스레드가 쓸 연결 (묶음 밖이면 쉬는 연결)."""
    return db.q1(PID)["p"]


# ---------------------------------------------------------------- 새 DB
def test_new_db(pg, pg_url):
    assert (pg.get_meta("schema"), pg.get_meta("rel"), pg.seq()) == ("4", "1", 0) and pg.get_meta("created")
    with pg.tx() as c:
        assert pg.next_seq(c) == 1
    again = PostgresDB(pg_url)                                      # 다시 열어도 그대로
    assert again.seq() == 1 and again.has_table("users") and not again.has_table("members") and not again.has_table("v_ncr")
    again.close()


def test_same_columns_as_sqlite(pg):
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_4)
    for t in ("meta", *TABLES, "v_ncr", "v_supplier_month"):
        want = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        assert [r["n"] for r in pg.q("SELECT column_name n FROM information_schema.columns WHERE table_schema=current_schema() "
                                     "AND table_name=? ORDER BY ordinal_position", (t,))] == want, t
    con.close()


def test_two_start_at_once(pg_url):
    gate = threading.Barrier(4)

    def start(_):
        gate.wait()
        db = PostgresDB(pg_url)
        db.close()
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(start, range(4)))
    db = PostgresDB(pg_url)
    assert db.seq() == 0
    db.close()


@pytest.mark.parametrize(("v", "why"), [("5", "더 새"), ("3", "알 수 없는"), ("x", "알 수 없는")])
def test_other_schema_version_is_refused(pg, pg_url, v, why):
    with pg.tx() as c:
        c.execute("UPDATE meta SET v=? WHERE k='schema'", (v,))
    with pytest.raises(DBError, match=why):
        PostgresDB(pg_url)
    assert pg.get_meta("schema") == v


def test_users_and_sessions(pg):
    add = "INSERT INTO users(username,name,role,state,pw_hash) VALUES(?,?,?,?,'h') RETURNING id"
    with pg.tx() as c:
        uid = c.execute(add, ("Admin", "관리자", "admin", "on")).fetchone()["id"]
        c.execute("INSERT INTO sessions(token_hash,user_id,created_at,last_seen,expires_at) VALUES('t',?,'','','')", (uid,))
    for bad in (("aDMIN", "x", "viewer", "on"), ("a", "x", "owner", "on"), ("b", "x", "viewer", "pending")):
        with pytest.raises(psycopg.IntegrityError), pg.tx() as c:
            c.execute(add, bad)
    u = pg.q1("SELECT * FROM users")
    assert (u["must_change"], u["fail_count"], u["locked_until"]) == (1, 0, None) and {"created_at", "updated_at"} <= set(u)
    assert pg.q1("SELECT * FROM sessions")["admin_until"] is None


def test_audit_is_append_only(pg):
    with pg.tx() as c:
        pg.audit(c, user=KIM_USER, action="test", label="가", detail={"a": [1, "나"]})
    for sql in ("UPDATE audit SET label='x'", "DELETE FROM audit", "TRUNCATE audit"):
        with pytest.raises(psycopg.Error, match="append-only"), pg.tx() as c:
            c.execute(sql)
    r = pg.q1("SELECT * FROM audit")
    assert (r["label"], r["username"], json.loads(r["detail"])) == ("가", "kim", {"a": [1, "나"]})


# ---------------------------------------------------------------- 묶음
def test_tx_rolls_back(pg):
    err = ZeroDivisionError("x")
    with pytest.raises(ZeroDivisionError) as e, pg.tx() as c:
        pg.next_seq(c)
        c.execute("INSERT INTO records(coll,id,seq,data) VALUES('defects','d1',1,'{}')")
        raise err
    assert e.value is err and pg.seq() == 0 and pg.q("SELECT * FROM records") == []
    with pg.tx() as c:
        assert pg.next_seq(c) == 1


def test_statement_error_saves_nothing_and_db_is_usable(pg, tmp_path):
    w = writer(pg, tmp_path)
    real = w._run
    w._run = lambda c, ch: (real(c, ch), c.execute("SELECT * FROM 없는표"))
    before = dump(pg.q)
    with pytest.raises(psycopg.errors.UndefinedTable):
        w.sync([put("issues", "i1", 0, title="x")], files=FileOps(put=[att("fa1")]), owners=I1)
    assert dump(pg.q) == before and tree(tmp_path) == []
    assert writer(pg, tmp_path).sync([put("issues", "i1", 0, title="x")])["results"][0]["ok"]


def test_swallowed_error_is_not_reported_as_saved(pg):
    """오류를 삼킨 묶음의 COMMIT 은 PostgreSQL 이 말없이 취소함 → 실패로 알림."""
    with pytest.raises(DBError, match="저장하지 않았습니다"), pg.tx() as c:
        pg.next_seq(c)
        try:
            c.execute("SELECT 1/0")
        except psycopg.Error:
            pass
    assert pg.seq() == 0


def test_savepoint(pg):
    with pg.tx() as c:
        pg.next_seq(c)
        c.execute("SAVEPOINT att")
        pg.next_seq(c)
        c.execute("ROLLBACK TO att")
        c.execute("RELEASE att")
    assert pg.seq() == 1


def test_bundles_do_not_nest_and_end(pg):
    with pg.tx() as c:
        for other in (pg.tx, pg.read_tx):
            with pytest.raises(RuntimeError), other():
                pass
        pg.next_seq(c)
    assert pg.seq() == 1
    with pytest.raises(RuntimeError):                               # 끝난 묶음의 연결은 이제 다른 스레드의 것일 수 있음
        c.execute("SELECT 1")


def test_seq_inside_tx_and_from_another_thread(pg):
    with ThreadPoolExecutor(1) as ex:
        with pg.tx() as c:
            pg.next_seq(c)
            assert pg.seq() == 1 and pg.q1("SELECT v FROM meta WHERE k='seq'")["v"] == "1"
            assert ex.submit(pg.seq).result(10) == 0                # 기다리지 않고, 저장된 값만
        assert ex.submit(pg.seq).result(10) == 1


@pytest.mark.parametrize("same", [True, False])
def test_second_tx_waits_for_the_first(pg, pg_url, same):
    other = pg if same else PostgresDB(pg_url)                      # 다른 프로세스와 같음
    started = threading.Event()

    def second():
        started.set()
        with other.tx() as c:
            return other.next_seq(c)
    with ThreadPoolExecutor(1) as ex:
        with pg.tx() as c:
            f = ex.submit(second)
            started.wait()
            with pytest.raises(TimeoutError):
                f.result(0.3)
            assert pg.next_seq(c) == 1
        assert f.result(10) == 2                                    # 기다린 뒤에는 앞 저장을 봄
    if not same:
        other.close()


def test_read_tx(pg):
    with ThreadPoolExecutor(1) as ex:
        def save():
            with pg.tx() as c:
                return pg.next_seq(c)
        with pg.read_tx() as c:
            assert pg.seq() == 0
            assert ex.submit(save).result(10) == 1                  # 저장을 막지 않음
            assert pg.seq() == 0 and c.execute("SELECT v FROM meta WHERE k='seq'").fetchone()["v"] == "0"
    assert pg.seq() == 1
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction), pg.read_tx() as c:
        c.execute("UPDATE meta SET v='9' WHERE k='seq'")
    with pg.tx(), ThreadPoolExecutor(1) as ex:
        def read():
            with pg.read_tx() as c:
                return c.execute("SELECT v FROM meta WHERE k='seq'").fetchone()["v"]
        assert ex.submit(read).result(10) == "1"                    # 저장 잠금을 기다리지 않음


# ---------------------------------------------------------------- SQL 옮기기
def test_percent_question_and_backslash(pg):
    text = "100% 선별 \\ ? %s"
    with pg.tx() as c:
        c.execute("INSERT INTO records(coll,id,seq,data) VALUES(?,?,?,?)", ("ncrs", "n1", 1, text))
    assert pg.q1("SELECT data, '5%?' x FROM records WHERE data LIKE '%선별%' AND id=?", ("n1",)) == {"data": text, "x": "5%?"}
    assert pg.q("SELECT 1 FROM records WHERE data LIKE ?", ("%별 \\ ?%",))      # \ 는 SQLite 처럼 그냥 글자
    assert not pg.q("SELECT 1 FROM records WHERE lower(data) LIKE lower(?)", ("%\\선%",))


@pytest.mark.parametrize(("sql", "want"), [
    ("a=? AND b='?%'", "a=%s AND b='?%%'"),
    ("a LIKE ? OR b LIKE lower(?)", "a LIKE %s ESCAPE '' OR b LIKE lower(%s) ESCAPE ''"),
    ("a LIKE 'x''%' AND b=?", "a LIKE 'x''%%' ESCAPE '' AND b=%s"),
    ("a LIKE ? ESCAPE '!'", "a LIKE %s ESCAPE '!'"),
    ("a LIKE 'x''y' ESCAPE '!'", "a LIKE 'x''y' ESCAPE '!'"),
])
def test_sql_translation(sql, want):
    assert _pg(sql) == want


def test_json_text(pg):
    rows = {"a": {"no": "N-1"}, "b": {"no": "N-1", "memo": "\0 깨진 글자 \\u0000"}, "c": {"no": 5}, "d": {"x": float("nan")}, "e": {}}
    with pg.tx() as c:
        for i, d in rows.items():
            c.execute("INSERT INTO records(coll,id,seq,data) VALUES('ncrs',?,1,?)", (i, json.dumps(d)))
        c.execute("INSERT INTO records(coll,id,seq,data) VALUES('ncrs','f',1,NULL)")
    q = f"SELECT id FROM records WHERE {pg.json_text('data', 'no')}=? ORDER BY id"
    assert [r["id"] for r in pg.q(q, ("N-1",))] == ["a", "b"]
    assert pg.q(q, ("5",)) == []                                    # SQLite 처럼 숫자 5 와 글자 "5" 는 다름
    for bad in (("data", "no') OR 1=1 --"), ("a b", "no"), ("data", ""), ("data", "번호")):
        with pytest.raises(ValueError):
            pg.json_text(*bad)


def test_nul_in_a_record_does_not_break_saving(pg, tmp_path):
    w = writer(pg, tmp_path)
    assert w.sync([put("suppliers", "s1", 0, name="가\0나")])["results"][0]["ok"]
    r = w.sync([put("suppliers", "s2", 0, name="다른 곳")])
    assert r["results"][0]["ok"] and r["warnings"] == []
    assert json.loads(pg.q1("SELECT data FROM records WHERE id='s1'")["data"])["name"] == "가\0나"
    assert pg.q1("SELECT name FROM suppliers WHERE id='s1'")["name"] == "가나"      # PostgreSQL 글자에는 NUL 을 둘 수 없음


# ---------------------------------------------------------------- SQLite 와 같은 결과
@pytest.mark.parametrize("mode", ["warn", "enforce", "off"])
def test_writer_golden_on_pg(share, pg, tmp_path, mode):  # noqa: F811
    """test_writer_server 의 단계를 함께 쓰기 (SQLite) 와 서버 (PostgreSQL) 에 — 단계마다 결과 · 표 · 첨부가 같음."""
    b = tmp_path / "server"
    shutil.copytree(share / "files", b / "files")
    load(pg, share / "qis.db")
    pcs = {acc: Writer(share, rules_mode=mode, account=acc, backup=False, today=TODAY) for acc in (ADMIN, KIM, LEE, VIEW)}
    lite = _Conn(share / "qis.db")
    start = dump(lite.q)
    try:
        assert dump(pg.q) == start
        for i, (acc, changes, kw, _) in enumerate(STEPS):
            ra = pcs[acc].sync(changes, **kwargs(kw))
            rb = writer(pg, b, member(lite.conn, acc), rules_mode=mode).sync(changes, **kwargs(kw))
            assert ra == rb, f"단계 {i}"
            assert dump(lite.q) == dump(pg.q), f"단계 {i}"
            assert tree(share) == tree(b), f"단계 {i}"
        end = dump(pg.q)
        assert all(end[t] != start[t] for t in TABLES if t != "receipts")
    finally:
        lite.close()
        for w in pcs.values():
            w.close()


@pytest.mark.parametrize("mode", ["warn", "enforce"])
def test_v61_script_on_pg(share, pg, tmp_path, mode):  # noqa: F811
    """저장 골든의 변경 묶음 (수량 글자 · 틀린 달 · 5MB 넘음 · 틀린 id …) 도 같음."""
    load(pg, share / "qis.db")
    lite = _Conn(share / "qis.db")
    try:
        for i, step in enumerate(SCRIPT):
            changes = [{**ch, "rev": (lite.q1("SELECT rev FROM records WHERE coll=? AND id=?", (ch["coll"], ch["id"])) or {"rev": 0})["rev"]}
                       for ch in step]
            ra = server(lite, share, as_member(ADMIN), rules_mode=mode).sync(changes)
            assert ra == writer(pg, tmp_path, member(lite.conn, ADMIN), rules_mode=mode).sync(changes), f"단계 {i}"
            assert dump(lite.q) == dump(pg.q), f"단계 {i}"
        assert pg.seq() > 20
    finally:
        lite.close()


def test_rebuild_relational(share, pg):  # noqa: F811
    load(pg, share / "qis.db")
    before = dump(pg.q)
    w = writer(pg, share)
    with pg.tx() as c:
        w.rel.rebuild(c)
    assert dump(pg.q) == before


LISTS = ("suppliers", "suppliers/ppm", "parts", "defects", "ncrs", "receipts")
PARAMS = [{}, {"limit": "3"}, {"limit": "3", "offset": "2"}, {"q": "HINGE"}, {"q": "가\\b"}, {"q": "50%"}, {"q": "_"}, {"supplier_id": "s1"},
          {"part_no": "QP-10299"}, {"from": "2026-10", "to": "2026-11"}, {"from": "2026-10-10", "to": "2026-11-30"}]


def answer(con, path, p):
    try:
        return route(Query(con), path, p)
    except (ValueError, NotFound) as e:
        return type(e).__name__, str(e)


def test_api_v1_same_as_sqlite(tmp_path, pg):
    path = base_db(tmp_path / "a")
    lite = _Conn(path)
    blanks = [put("defects", f"e{i}", 0, partNo=f"P{i % 2}", date=d) for i, d in enumerate(["", "2026-10-02", "틀림", "2026-10-02"])]
    blanks += [put("ncrs", f"e{i}", 0, title=t, issueDate=d, no=n, defectIds=["e3", "e1", "e2", "e0"])
               for i, (t, d, n) in enumerate([("가\\b", "", ""), ("가b", "2026-10-03", ""), ("50% 선별", "", "Z1"), ("50 선별", "2026-10-03", "a1")])]
    blanks += [put("suppliers", "e1", 0), put("suppliers", "e2", 0, name="가\\b"), put("suppliers", "e3", 0, name="abc"),
               put("suppliers", "e4", 0, name="Abd"), put("parts", "e1", 0), put("parts", "e2", 0, partNo="a", supplierId="e1")]
    blanks += [put("receipts", f"e{i}", 0, supplierId=s, month=m, date=d, qty=10)
               for i, (s, m, d) in enumerate([("e1", "2026-10", ""), ("e2", "2026-10", "2026-10-01"), ("e1", "", ""), ("s1", "2026-10", "")])]
    r = server(lite, tmp_path, lambda c: {**KIM_USER, "role": "admin"}, rules_mode="off").sync(blanks)
    assert all(x["ok"] for x in r["results"])
    lite.close()
    load(pg, path)
    con = ro(path)
    try:
        with pg.read_tx() as c:
            for addr in LISTS:
                for p in PARAMS:
                    want = answer(con, f"/api/v1/{addr}", p)
                    assert answer(c, f"/api/v1/{addr}", p) == want, (addr, p)
            for coll in ("suppliers", "defects", "ncrs"):
                for x in [*con.execute(f"SELECT id FROM {coll}"), {"id": "없음"}]:
                    addr = f"/api/v1/{coll}/{x['id']}"
                    assert answer(c, addr, {}) == answer(con, addr, {}), addr
            for case in G.values():
                if case["meth"] in ("suppliers", "supplier_ppm", "parts", "defects", "ncrs", "receipts") and "ok" in case:
                    assert getattr(Query(c), case["meth"])(case["arg"]) == getattr(Query(con), case["meth"])(case["arg"])
    finally:
        con.close()


# ---------------------------------------------------------------- 겹친 저장
@pytest.mark.parametrize("same", [True, False])
def test_parallel_writers(pg, pg_url, tmp_path, same):
    """세 곳이 15건씩 — same: 한 서버의 세 스레드, 아니면 연결 셋 (서버 셋)."""
    dbs = [pg] * 3 if same else [PostgresDB(pg_url) for _ in range(3)]

    def run(n):
        return [writer(dbs[n], tmp_path).sync([put("issues", f"i{n}_{i}", 0, title="t", no="ISS-2612-001", at="2026-12-01")]) for i in range(15)]
    with ThreadPoolExecutor(3) as ex:
        got = [r for rs in ex.map(run, range(3)) for r in rs]
    assert all(r["results"][0]["ok"] for r in got)
    assert pg.seq() == 45 and sorted(r["seq"] for r in got) == list(range(1, 46))
    assert all(r["seq"] == r["seq0"] + 1 for r in got)
    nos = [json.loads(r["data"])["no"] for r in pg.q("SELECT data FROM records")]
    assert len(set(nos)) == 45                                      # 문서번호도 겹치지 않음
    if not same:
        for db in dbs:
            db.close()


def test_two_threads_replace_the_same_attachment(pg, tmp_path):
    assert writer(pg, tmp_path).sync([put("issues", "i1", 0, title="처음", files=["fo1"])],
                                     files=FileOps(put=[att("fo1", "T0")]), owners=I1)["files"]["saved"]
    texts, gate = ["T0"], threading.Barrier(2)
    for n in range(1, 6):
        def replace(who):
            gate.wait()
            return writer(pg, tmp_path).sync([put("issues", "i1", n, title=f"{who}{n}", files=["fo1"])], files=swap(f"{who}{n}"), owners=I1)  # noqa: B023
        with ThreadPoolExecutor(2) as ex:
            got = dict(zip("AB", ex.map(replace, "AB")))
        won = [w for w, r in got.items() if r["results"][0]["ok"]]
        assert len(won) == 1 and [r["files"]["saved"] for w, r in got.items() if w not in won] == [False]
        texts.append(f"{won[0]}{n}")
        assert live(tmp_path, "fo1") == content("fo1", texts[-1])
        assert json.loads(pg.q1("SELECT data FROM records WHERE id='i1'")["data"])["title"] == texts[-1]
    assert kept(tmp_path, "fo1") == sorted(content("fo1", t) for t in texts[:-1])


def test_two_threads_replace_without_a_record(pg, tmp_path):
    """주인 기록 없이 — 둘 다 저장되고 앞의 내용은 모두 보관됨."""
    writer(pg, tmp_path).sync([], files=FileOps(put=[att("fo1", "T0")]))
    gate = threading.Barrier(2)

    def replace(t):
        gate.wait()
        return writer(pg, tmp_path).sync([], files=swap(t))["files"]["saved"]
    with ThreadPoolExecutor(2) as ex:
        assert list(ex.map(replace, "AB")) == [True, True]
    left = live(tmp_path, "fo1")
    assert sorted([left, *kept(tmp_path, "fo1")]) == sorted(content("fo1", t) for t in ("T0", "A", "B"))


# ---------------------------------------------------------------- 끊긴 연결
def test_idle_connection_loss_is_invisible(pg):
    for use in (pg.seq, lambda: pg.has_table("meta")):
        kill(idle_pid(pg))
        use()
    kill(idle_pid(pg))
    with pg.tx() as c:
        assert pg.next_seq(c) == 1
    kill(idle_pid(pg))
    with pg.read_tx() as c:
        assert c.execute("SELECT v FROM meta WHERE k='seq'").fetchone()["v"] == "1"


def test_loss_inside_tx_is_reported_not_retried(pg):
    with pytest.raises(psycopg.OperationalError), pg.tx() as c:
        pg.next_seq(c)
        kill(pid_of(c))
        pg.next_seq(c)
    assert pg.seq() == 0
    with pytest.raises(psycopg.OperationalError), pg.tx() as c:     # 마지막 문장 뒤 COMMIT 에서 끊김
        pg.next_seq(c)
        kill(pid_of(c))
    assert pg.seq() == 0


@pytest.mark.parametrize("at", ["write", "commit"])
def test_loss_during_an_attachment_save(pg, tmp_path, at):
    keep = writer(pg, tmp_path).sync([put("issues", "i1", 0, title="처음", files=["fo1", "fo2"])],
                                     files=FileOps(put=[att("fo1", "T1"), att("fo2", "T2")]), owners=I1)
    assert keep["files"]["saved"]
    before, files = dump(pg.q), tree(tmp_path)
    w = writer(pg, tmp_path)
    real, seen = w._run, []

    def run(c, changes):
        seen.append(live(tmp_path, "fo1"))
        if at == "write":
            kill(pid_of(c))
        return real(c, changes)
    w._run = run
    if at == "commit":
        seq = pg.seq

        def last():                                                 # seq 는 COMMIT 바로 앞에 읽음
            n = seq()
            if seen:
                kill(idle_pid(pg))
            return n
        pg.seq = last
    with pytest.raises(psycopg.OperationalError):
        w.sync([put("issues", "i1", 1, title="고침", files=["fo1", "fo3"])],
               files=FileOps(put=[att("fo3", "N"), att("fo1", "NEW")], drop=["fo2"], replace={"fo1"}), owners=I1)
    pg.__dict__.pop("seq", None)
    assert seen == [content("fo1", "NEW")]                          # 파일을 쓴 뒤에 끊김
    assert dump(pg.q) == before and tree(tmp_path) == files
    assert writer(pg, tmp_path).sync([put("issues", "i1", 1, title="다시")])["results"][0]["ok"]


def test_commit_done_but_answer_lost(pg, tmp_path):
    fail_commit(pg, really=True)
    with pytest.raises(sqlite3.OperationalError):
        writer(pg, tmp_path).sync([put("issues", "i1", 0, title="x", files=["fo1"])], files=FileOps(put=[att("fo1", "T1")]), owners=I1)
    assert live(tmp_path, "fo1") == content("fo1", "T1") and pg.seq() == 1


def test_closed(pg):
    pg.close()
    with pytest.raises(DBError, match="닫"):
        pg.seq()


# ---------------------------------------------------------------- 비밀
SECRET = "s3cr3t-Pw"


def everything_said(e) -> str:
    out = []
    while e is not None:
        out += [str(e), repr(e), repr(e.args)]
        e = e.__cause__ or e.__context__
    return "\n".join(out)


@pytest.mark.parametrize("url", [
    f"postgresql://qis_app:{SECRET}@127.0.0.1:1/none",
    f"postgresql://qis_app:{SECRET}/x@127.0.0.1:1/none",            # 주소를 잘못 적음 — libpq 의 글에 비밀번호 조각이 나옴
    f"postgresql://qis_app:x:{SECRET}@127.0.0.1:{SECRET}/none",
    f"postgresql://qis_app:x@{SECRET}@127.0.0.1:1/none",
    f"password {SECRET}",
])
def test_bad_address_never_shows_it(url, caplog):
    caplog.set_level("DEBUG")
    with pytest.raises(DBError, match="PostgreSQL 에 연결할 수 없습니다") as e:
        PostgresDB(url)
    assert SECRET not in everything_said(e.value) + caplog.text and "qis_app" not in everything_said(e.value)


def test_wrong_password(pg_url, caplog):
    caplog.set_level("DEBUG")
    url = make_conninfo(pg_url, dbname="qis_none_" + SECRET, password=SECRET)
    with pytest.raises(DBError) as e:
        PostgresDB(url)
    assert SECRET not in everything_said(e.value) + caplog.text


def test_repr_and_attributes_hide_the_url(pg, pg_url, tmp_path, monkeypatch):
    pw = conninfo_to_dict(PG_URL).get("password")
    if not pw:
        pytest.skip("비밀번호 없는 시험 DB")
    pg.seq()
    assert pw not in f"{pg!r} {pg} {vars(pg)}"
    fake = tmp_path / "pg_dump"
    fake.write_text('#!/bin/sh\necho "args $*" >&2\necho "env $PGPASSWORD" >&2\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.setenv("QIS_PG_BIN", str(tmp_path))
    with pytest.raises(DBError, match="args --format=custom") as e:
        pg.backup_to(tmp_path / "b" / "x.dump")
    assert "env ***" in str(e.value) and pw not in everything_said(e.value)      # 환경변수로는 받았고, 글에는 없음
    assert list((tmp_path / "b").iterdir()) == []


# ---------------------------------------------------------------- 백업
def test_backup_without_pg_dump(pg, tmp_path, monkeypatch):
    monkeypatch.setenv("QIS_PG_BIN", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(DBError, match="pg_dump 를 찾을 수 없습니다"):
        pg.backup_to(tmp_path / "x.dump")
    assert list(tmp_path.iterdir()) == []


def test_backup_and_restore(pg, pg_url, tmp_path):
    from qis_server.pg import pg_program
    w = writer(pg, tmp_path / "d")
    assert w.sync([put("suppliers", "s1", 0, name="가 100%"), put("defects", "d1", 0, supplierId="s1", date="2026-12-01", qty=3)],
                  files=FileOps(put=[att("fa1")]))["files"]["saved"]
    dest = tmp_path / "b" / "qis.dump"
    dest.parent.mkdir()
    dest.write_text("예전 백업")
    pg.backup_to(dest)
    assert [p.name for p in dest.parent.iterdir()] == ["qis.dump"] and dest.read_bytes()[:5] == b"PGDMP"
    name = "qis_t_" + uuid.uuid4().hex[:12]
    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name} TEMPLATE template0")
    try:
        r = subprocess.run([pg_program("pg_restore"), "--no-owner", "--exit-on-error", "-d", make_conninfo(PG_URL, dbname=name), str(dest)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        back = PostgresDB(make_conninfo(pg_url, dbname=name))
        try:
            assert dump(back.q) == dump(pg.q)
            assert writer(back, tmp_path / "e").sync([put("issues", "i1", 0, title="이어서")])["seq"] == pg.seq() + 1
            with pytest.raises(psycopg.Error, match="append-only"), back.tx() as c:
                c.execute("DELETE FROM audit")
        finally:
            back.close()
    finally:
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"DROP DATABASE {name} WITH (FORCE)")
