"""백업과 되살리기 (qis_server/backup.py) — 저장하는 중에도 DB 와 첨부가 맞는지, 도중에 멈추거나 실패해도 옛 백업과 원본이 그대로인지."""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_writer_server import att, drop, put

import qis_server.auth as A
import qis_server.backup as B
from qis.write.attach import FileOps, path_of
from qis_server.__main__ import main
from qis_server.auth import SYSTEM
from qis_server.backup import KST, BackupBusy, BackupError, RestoreError, due, restore, run
from qis_server.pg import BACKUP_KEY, LOCK_KEY, DBError, PostgresDB

from .conftest import PG_URL
from .test_import import snap
from .test_pg import FAKE_DUMP, dump, kill, writer

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def new_url():
    """부를 때마다 빈 DB 하나 (스키마는 public — 진짜 서버와 같음) 의 주소."""
    if not PG_URL:
        pytest.skip("QIS_TEST_PG_URL 이 없음")
    names = []

    def make(owner: str = "") -> str:
        names.append("qis_t_" + uuid.uuid4().hex[:12])
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"CREATE DATABASE {names[-1]} TEMPLATE template0 {f'OWNER {owner}' if owner else ''}")
        return make_conninfo(PG_URL, dbname=names[-1])
    yield make
    with psycopg.connect(PG_URL, autocommit=True) as c:
        for n in names:
            c.execute(f"DROP DATABASE IF EXISTS {n} WITH (FORCE)")


@pytest.fixture()
def opened(new_url):
    """빈 DB 를 만들어 연 PostgresDB."""
    made = []

    def make(url: str = "") -> PostgresDB:
        made.append(PostgresDB(url or new_url()))
        return made[-1]
    yield make
    for db in made:
        db.close()


@pytest.fixture()
def src(opened):
    return opened()


@pytest.fixture()
def data(tmp_path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture()
def box(tmp_path) -> Path:
    """백업 폴더."""
    d = tmp_path / "backup"
    d.mkdir()
    return d


def fill(db, d) -> None:
    """고친 · 지운 기록, 붙인 · 바꾼 · 뺀 첨부, 사용자와 로그인."""
    w = writer(db, d)
    own = [("defects", "d1")]
    assert w.sync([put("suppliers", "s1", 0, name="가 100%"), put("defects", "d1", 0, supplierId="s1", date="2026-12-01", qty=3, photos=["fa1", "fa2"])],
                  files=FileOps(put=[att("fa1"), att("fa2")]))["files"]["saved"]
    assert w.sync([put("defects", "d1", 1, supplierId="s1", date="2026-12-01", qty=4, photos=["fa1"])], owners=own,
                  files=FileOps(put=[att("fa1", "Yg==")], drop=["fa2"], replace={"fa1"}))["files"]["saved"]
    assert w.sync([put("issues", "i1", 0, title="지울 것")])["results"][0]["ok"]
    assert w.sync([drop("issues", "i1", 1)])["results"][0]["ok"]


def names(box) -> list:
    return sorted(p.name for p in box.iterdir())


def meta(db, k):
    v = db.get_meta(k)
    return json.loads(v) if v else None


def at(*ymd_hm) -> datetime:
    return datetime(*ymd_hm, tzinfo=KST)


# ---------------------------------------------------------------- 백업 → 되살리기
def test_backup_and_restore(src, data, box, opened, tmp_path):
    fill(src, data)
    r = run(src, data, box, "manual")
    assert names(box) == [r["name"]] and names(box / r["name"]) == ["backup.json", "db.dump", "files"]
    assert snap(box / r["name"] / "files") == snap(data / "files") and (r["records"], r["reason"]) == (3, "manual")
    assert {k: v for k, v in meta(src, "last_backup").items() if k in r} == {k: v for k, v in r.items() if k in meta(src, "last_backup")}
    assert src.get_meta("last_backup_error") is None
    assert src.q1("SELECT action, label FROM audit ORDER BY id DESC LIMIT 1") == {"action": "backup", "label": r["name"]}
    before, was = dump(src.q), snap(box)
    to, there = opened(), tmp_path / "new"
    out = restore(box / r["name"], to, there)
    got = dump(to.q)
    assert got["records"] == before["records"] and got["record_versions"] == before["record_versions"] and got["defects"] == before["defects"]
    assert got["audit"][:-1] == before["audit"][:-1] and got["audit"][-1]["action"] == "backup.restore"      # 백업한 줄은 백업 뒤에 적힘
    assert snap(there / "files") == snap(data / "files") and snap(box) == was
    assert (out["records"], out["files"], out["missing"]) == (3, 3, [])                     # fa1 · _versions · _trash
    assert to.get_meta("last_backup") is None and to.seq() == src.seq()
    assert writer(to, there).sync([put("issues", "i9", 0, title="이어서")])["seq"] == src.seq() + 1
    with pytest.raises(psycopg.Error, match="append-only"), to.tx() as c:
        c.execute("DELETE FROM audit")


def test_restore_ends_sessions_and_changes_the_id(src, data, box, opened, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))
    auth = A.Auth(src)
    auth.create_user(SYSTEM, "kim", "김", "editor", "first-pass-1")
    token = auth.login("kim", "first-pass-1", "")[0]
    r = run(src, data, box, "manual")
    assert auth.session(token) and src.db_id() == src.db_id()
    to = opened()
    mine = to.db_id()
    restore(box / r["name"], to, tmp_path / "new")
    assert to.q("SELECT * FROM sessions") == [] and A.Auth(to).session(token) is None
    assert A.Auth(to).login("kim", "first-pass-1", "")[1]["username"] == "kim"
    assert len({src.db_id(), to.db_id(), mine}) == 3


def test_id_and_sessions_are_not_in_the_dump(src, data, box, opened):
    """손으로 pg_restore 해도 옛 번호 · 로그인이 살아나지 않음."""
    fill(src, data)
    r = run(src, data, box, "manual")
    from qis_server.pg import pg_program
    out = subprocess.run([pg_program("pg_restore"), "-f", "-", str(box / r["name"] / "db.dump")], capture_output=True, text=True).stdout
    assert "CREATE TABLE public.db_id" in out and src.db_id() not in out and "COPY public.sessions" not in out and "COPY public.records" in out


def test_db_id_is_added_to_an_old_db(new_url, opened):
    url = new_url()
    db = opened(url)
    with db.tx() as c:
        c.execute("DROP TABLE db_id")
    again = opened(url)
    assert len(again.db_id()) == 32 and opened(url).db_id() == again.db_id()


def test_role_without_superuser(new_url, opened, data, box, tmp_path):
    """진짜 설치와 같은 권한 없는 사용자로: 표 만들기 · 백업 · 되살리기 · 끊긴 제 연결 끝내기."""
    role = "qis_t_" + uuid.uuid4().hex[:12]
    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'test-only' NOSUPERUSER NOCREATEDB NOCREATEROLE")
    try:
        one, two = (opened(make_conninfo(new_url(role), user=role, password="test-only")) for _ in range(2))
        assert one.q1("SELECT rolsuper s FROM pg_roles WHERE rolname=current_user") == {"s": False}
        fill(one, data)
        r = run(one, data, box, "manual")
        restore(box / r["name"], two, tmp_path / "new")
        assert two.seq() == one.seq()
        lost = one._connect()
        one._lost.append(lost.qis_session)
        with one.tx():
            pass
        with pytest.raises(psycopg.OperationalError):
            lost.execute("SELECT 1")
        one.close(), two.close()
    finally:
        with psycopg.connect(PG_URL, autocommit=True) as c:
            for d in c.execute("SELECT datname FROM pg_database WHERE datdba=%s::regrole", (role,)).fetchall():
                c.execute(f"DROP DATABASE {d[0]} WITH (FORCE)")
            c.execute(f"DROP ROLE {role}")


# ---------------------------------------------------------------- 저장하는 사이
def test_deleting_after_the_snapshot(src, data, box, opened, tmp_path, monkeypatch):
    """DB 를 뜨는 사이 첨부를 뺌 — 백업의 기록이 가리키는 첨부는 백업에 있음. 저장은 백업을 기다리지 않음."""
    fill(src, data)
    real, took = src.backup_to, []

    def slow(*a, **k):
        t = time.monotonic()
        r = writer(src, data).sync([put("defects", "d1", 2, supplierId="s1", date="2026-12-01", photos=["fb1"])], owners=[("defects", "d1")],
                                   files=FileOps(put=[att("fb1")], drop=["fa1"]))
        took.append(time.monotonic() - t)
        assert r["files"] == {"saved": True, "trash_failed": []} and not path_of(data / "files", "fa1").exists()
        real(*a, **k)
    monkeypatch.setattr(src, "backup_to", slow)
    r = run(src, data, box, "manual")
    assert took[0] < 5
    out = restore(box / r["name"], to := opened(), tmp_path / "new")
    assert out["missing"] == [] and json.loads(to.q1("SELECT data FROM records WHERE id='d1'")["data"])["photos"] == ["fa1"]
    assert path_of(tmp_path / "new" / "files", "fa1").exists() and not path_of(tmp_path / "new" / "files", "fb1").exists()


def test_saving_while_the_files_are_copied(src, data, box, opened, tmp_path, monkeypatch):
    """첨부를 베끼는 사이 붙이고 바꾸고 뺌 — 백업은 DB 를 뜬 시점의 첨부와 똑같음."""
    fill(src, data)
    real, once = B._Files.copy, []

    def copy(self, rel, *a):
        if not once:
            once.append(1)
            assert writer(src, data).sync([put("defects", "d1", 2, supplierId="s1", date="2026-12-01", photos=["fb1"])], owners=[("defects", "d1")],
                                          files=FileOps(put=[att("fb1")], drop=["fa1"]))["files"]["saved"]
        real(self, rel, *a)
    monkeypatch.setattr(B._Files, "copy", copy)
    r = run(src, data, box, "manual")
    assert snap(box / r["name"] / "files") == snap(data / "files")
    assert restore(box / r["name"], opened(), tmp_path / "new")["missing"] == []


def test_backups_while_others_save(src, data, box, opened, tmp_path):
    """세 사람이 첨부를 붙이고 빼는 동안 백업 세 번 — 모두 되살아나고 빠진 첨부가 없음."""
    stop, errors, slowest = threading.Event(), [], [0.0]

    def work(k):
        w, rev, old = writer(src, data), 0, None
        while not stop.is_set():
            fid = f"f{k}x{rev}"
            t = time.monotonic()
            try:
                r = w.sync([put("issues", f"i{k}", rev, title=str(rev), photos=[fid])], owners=[("issues", f"i{k}")],
                           files=FileOps(put=[att(fid)], drop=[old] if old else []))
                assert r["files"]["saved"], r
            except Exception as e:  # noqa: BLE001
                errors.append(e)
                return
            slowest[0] = max(slowest[0], time.monotonic() - t)
            rev, old = rev + 1, fid
    ts = [threading.Thread(target=work, args=(k,)) for k in range(3)]
    for t in ts:
        t.start()
    try:
        time.sleep(0.3)
        made = [run(src, data, box, "manual") for _ in range(3)]
    finally:
        stop.set()
        for t in ts:
            t.join()
    assert not errors and slowest[0] < 5 and len({r["name"] for r in made}) == 3
    for k, r in enumerate(made):
        to = opened()
        out = restore(box / r["name"], to, tmp_path / f"new{k}")
        assert out["missing"] == [] and out["records"] == 3
        live = {x["id"] for x in to.q("SELECT id FROM files WHERE deleted=0")}
        assert live == {json.loads(x["data"])["photos"][0] for x in to.q("SELECT data FROM records")}


def test_save_lock_is_held_only_for_the_changes(src, data, box, monkeypatch):
    """첨부가 많아도 저장을 막는 동안에는 베끼지 않음 (달라진 것만)."""
    root = data / "files"
    for i in range(3000):
        p = path_of(root, f"{i % 50:02d}x{i}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")
    held, inside = [], []
    real_tx, real_copy = src.tx, B._Files.copy

    @contextmanager
    def tx(**kw):
        with real_tx(**kw) as c:
            t = time.monotonic()
            inside.append(1)
            yield c
            inside.pop()
        held.append(time.monotonic() - t)
    monkeypatch.setattr(src, "tx", tx)
    copied = []
    monkeypatch.setattr(B._Files, "copy", lambda self, *a: (copied.append(bool(inside)), real_copy(self, *a))[1])
    run(src, data, box, "manual")
    assert len(copied) == 3000 and not any(copied) and max(held) < 1


# ---------------------------------------------------------------- 보관 · 남의 파일
def fake_backup(box, name) -> None:
    d = box / name
    d.mkdir()
    (d / "backup.json").write_text(json.dumps({"qis": B.MARK, "name": name}))
    (d / "db.dump").write_text("x")


def test_only_thirty_are_kept_and_other_files_stay(src, data, box):
    for i in range(35):
        fake_backup(box, f"qis_202601{i % 28 + 1:02d}_0200{i:02d}")
    ours = names(box)
    (box / "메모.txt").write_text("x")
    (box / "qis_20250101_020000").mkdir()                       # 이름은 같지만 이 프로그램의 표시가 없음
    (box / "qis_20250101_020000" / "a.txt").write_text("x")
    fake_backup(box, "qis_20250102_020000_복사본")
    (box / "qis_20250103_020000").symlink_to(box / ours[0])
    (box / "qis_20260101_020000_0badc0de.part").mkdir()         # 만들다 죽은 백업
    (box / "남의것.part").mkdir()
    r = run(src, data, box, "auto")
    left = set(names(box))
    assert left == {*ours[6:], r["name"], "메모.txt", "qis_20250101_020000", "qis_20250102_020000_복사본", "qis_20250103_020000", "남의것.part"}
    assert r["kept"] == 30


def test_old_ones_are_not_deleted_when_the_new_one_fails(src, data, box, monkeypatch):
    for i in range(31):
        fake_backup(box, f"qis_20260101_0200{i:02d}")
    ours = names(box)
    monkeypatch.setattr(src, "backup_to", lambda *a, **k: (_ for _ in ()).throw(DBError("백업하지 못했습니다 — 시험")))
    with pytest.raises(BackupError, match="시험"):
        run(src, data, box, "auto")
    assert names(box) == ours and "시험" in meta(src, "last_backup_error")["why"] and src.get_meta("last_backup") is None


def test_unchanged_files_share_the_space(src, data, box):
    """지난 백업과 같은 첨부는 디스크를 더 쓰지 않음 (하드 링크). 지난 백업을 지워도 남음."""
    fill(src, data)
    one, two = (run(src, data, box, "manual")["name"] for _ in range(2))
    a, b = (path_of(box / n / "files", "fa1") for n in (one, two))
    assert a.stat().st_ino == b.stat().st_ino != path_of(data / "files", "fa1").stat().st_ino
    shutil.rmtree(box / one)
    assert snap(box / two / "files") == snap(data / "files")


def test_without_hard_links(src, data, box, monkeypatch):
    fill(src, data)
    run(src, data, box, "manual")

    def no(*a, **k):
        raise OSError(errno.EPERM, "x")
    monkeypatch.setattr(B.os, "link", no)
    assert snap(box / run(src, data, box, "manual")["name"] / "files") == snap(data / "files")


# ---------------------------------------------------------------- 실패
def failed(db, data, box, caplog, match) -> str:
    was = names(box) if box.is_dir() else None
    with pytest.raises(BackupError, match=match) as e:
        run(db, data, box, "auto")
    assert (names(box) if box.is_dir() else None) == was
    err = meta(db, "last_backup_error")
    assert err["why"] == str(e.value) and datetime.fromisoformat(err["at"]).tzinfo
    said = str(e.value) + caplog.text + db.get_meta("last_backup_error")
    pw = conninfo_to_dict(PG_URL).get("password")
    assert not pw or pw not in said
    return str(e.value)


def test_backup_folder_missing_or_not_writable(src, data, box, caplog):
    failed(src, data, box / "없음", caplog, "백업 폴더가 없습니다")
    box.chmod(0o500)
    try:
        if os.access(box, os.W_OK):
            pytest.skip("관리자 권한이라 막히지 않음")
        failed(src, data, box, caplog, "권한")
    finally:
        box.chmod(0o700)
    inside = data / "files" / "backup"
    inside.mkdir(parents=True)
    failed(src, data, inside, caplog, "첨부 폴더 안")


@pytest.mark.parametrize(("no", "why"), [(errno.ENOSPC, "가득"), (errno.EDQUOT, "가득"), (errno.EROFS, "권한"), (errno.EIO, "읽거나 쓰지")])
def test_disk_full_while_copying(src, data, box, caplog, monkeypatch, no, why):
    fill(src, data)

    def full(*a, **k):
        raise OSError(no, "x", str(box / "비밀"))
    monkeypatch.setattr(B._Files, "copy", full)
    assert "비밀" not in failed(src, data, box, caplog, why)
    assert run_ok_after(src, data, box, monkeypatch) and src.get_meta("last_backup_error") is None


def run_ok_after(src, data, box, monkeypatch) -> str:
    monkeypatch.undo()
    return run(src, data, box, "auto")["name"]


@pytest.mark.parametrize(("said", "why"), [("aborting because of server version mismatch", "판이 다름"), ("could not write: No space left on device", "쓰지 못함")])
def test_pg_dump_fails(src, data, box, tmp_path, caplog, monkeypatch, said, why):
    fake = tmp_path / "bin" / "pg_dump"
    fake.parent.mkdir()
    fake.write_text(FAKE_DUMP.format(d=tmp_path, said=said, end="exit 1"))
    fake.chmod(0o755)
    monkeypatch.setenv("QIS_PG_BIN", str(fake.parent))
    failed(src, data, box, caplog, why)
    monkeypatch.setenv("QIS_PG_BIN", str(tmp_path / "none"))
    failed(src, data, box, caplog, "pg_dump 를 찾을 수 없습니다")


def test_password_is_not_on_the_command_line(src, data, box, tmp_path, monkeypatch, opened):
    """진짜 프로그램을 감싸 명령줄을 적음 — 백업도 되살리기도."""
    real = os.environ.get("QIS_PG_BIN") or os.path.dirname(shutil.which("pg_dump"))
    d = tmp_path / "bin"
    d.mkdir()
    for n in ("pg_dump", "pg_restore"):
        (d / n).write_text(f'#!/bin/sh\necho "$0 $*" >> "{tmp_path}/args"\nexec "{real}/{n}" "$@"\n')
        (d / n).chmod(0o755)
    monkeypatch.setenv("QIS_PG_BIN", str(d))
    fill(src, data)
    restore(box / run(src, data, box, "manual")["name"], opened(), tmp_path / "new")
    said, pw = (tmp_path / "args").read_text(), conninfo_to_dict(PG_URL).get("password")
    assert "pg_dump" in said and "pg_restore" in said and "postgresql:" not in said and (not pw or pw not in said)


def test_two_at_once(src, data, box, monkeypatch):
    """백업은 한 번에 하나 — 둘째는 기다리지 않고 거부, 앞 백업의 결과와 오류 자리는 그대로."""
    fill(src, data)
    go, on = threading.Event(), threading.Event()
    real = src.backup_to
    monkeypatch.setattr(src, "backup_to", lambda *a, **k: (on.set(), go.wait(20), real(*a, **k)))
    out = []
    t = threading.Thread(target=lambda: out.append(run(src, data, box, "auto")))
    assert not src.backing_up()
    t.start()
    assert on.wait(20) and src.backing_up()
    part = names(box)
    with pytest.raises(BackupBusy):
        run(src, data, box, "manual")
    assert names(box) == part and src.get_meta("last_backup_error") is None
    go.set()
    t.join()
    assert names(box) == [out[0]["name"]] and not src.backing_up()


SCRIPT = """
import sys, time
from pathlib import Path
from qis_server import backup as B
from qis_server.pg import PostgresDB
import os
db = PostgresDB(os.environ["QIS_SERVER_DB_URL"])
real = db.backup_to
def slow(*a, **k):
    real(*a, **k)
    print("DB", flush=True)
    time.sleep(60)
db.backup_to = slow
B.run(db, Path(sys.argv[1]), Path(sys.argv[2]), "auto")
"""


def test_killed_half_way(new_url, opened, data, box):
    """백업하던 프로세스가 죽음 — 끝난 것처럼 보이는 폴더가 없고, 다음 백업이 치우고 이어감."""
    url = new_url()
    db = opened(url)
    fill(db, data)
    p = subprocess.Popen([sys.executable, "-c", SCRIPT, str(data), str(box)], cwd=ROOT, stdout=subprocess.PIPE, text=True,
                         env={**os.environ, "QIS_SERVER_DB_URL": url})
    try:
        assert p.stdout.readline() == "DB\n"
        p.send_signal(signal.SIGKILL)
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    left = names(box)
    assert len(left) == 1 and left[0].endswith(".part") and B.finished(box) == [] and db.get_meta("last_backup") is None
    with pytest.raises(RestoreError, match="끝나지 않은"):
        restore(box / left[0], opened(), data.parent / "new")
    end = time.monotonic() + 10
    while db.backing_up():                                      # DB 서버가 끊긴 연결을 알아챔
        assert time.monotonic() < end
        time.sleep(0.05)
    assert names(box) != left if (r := run(db, data, box, "auto")) is None else names(box) == [r["name"]]


def test_connection_lost_during_a_backup(src, data, box, caplog, monkeypatch):
    fill(src, data)
    real = src.alone

    @contextmanager
    def alone(*keys):
        with real(*keys) as conn:
            kill(conn.info.backend_pid)
            yield conn
    monkeypatch.setattr(src, "alone", alone)
    failed(src, data, box, caplog, "DB")


# ---------------------------------------------------------------- 언제
def said(db, k, when: datetime) -> None:
    with db.tx() as c:
        c.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                  (k, json.dumps({"at": when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "why": "x"})))


def test_due(src, data):
    noon = at(2027, 1, 5, 12, 0)
    assert not due(src, noon)                                   # 쓴 적이 없는 DB — 옮기기 전에 이력을 남기지 않게
    writer(src, data).sync([put("issues", "i1", 0, title="x")])
    assert due(src, noon) and due(src, at(2027, 1, 5, 1, 0))      # 한 번도 한 적이 없음
    said(src, "last_backup", at(2027, 1, 4, 2, 5))
    assert not due(src, at(2027, 1, 5, 1, 59)) and due(src, at(2027, 1, 5, 2, 0))
    assert due(src, at(2027, 1, 9, 9, 0))                         # 서버가 꺼져 있던 사이 지나감
    assert due(src, datetime(2027, 1, 4, 17, 0, tzinfo=timezone.utc)) and not due(src, datetime(2027, 1, 4, 16, 59, tzinfo=timezone.utc))
    said(src, "last_backup", at(2027, 1, 4, 3, 5))
    assert not due(src, at(2027, 1, 5, 2, 59), hour=3) and due(src, at(2027, 1, 5, 3, 0), hour=3)
    said(src, "last_backup", at(2027, 1, 5, 2, 0))
    assert not due(src, noon) and due(src, noon + timedelta(days=1))
    said(src, "last_backup", at(2028, 1, 1, 0, 0))                # 시계가 틀렸던 때의 백업
    assert due(src, noon)


def test_due_again_an_hour_after_a_failure(src, data):
    writer(src, data).sync([put("issues", "i1", 0, title="x")])
    said(src, "last_backup_error", at(2027, 1, 5, 2, 0))
    assert not due(src, at(2027, 1, 5, 2, 59)) and due(src, at(2027, 1, 5, 3, 0))


def wait(ok, sec=20):
    end = time.monotonic() + sec
    while not ok():
        assert time.monotonic() < end, "오지 않음"
        time.sleep(0.02)


def test_daily_backup_runs_by_itself(src, data, box):
    writer(src, data).sync([put("issues", "i1", 0, title="x")])
    now = [at(2027, 1, 5, 12, 0)]
    b = B.Backups(src, data, box, clock=lambda: now[0], every=0.05)
    b.start()
    try:
        wait(lambda: src.get_meta("last_backup"))
        assert meta(src, "last_backup")["reason"] == "auto"
        said(src, "last_backup", now[0])
        time.sleep(0.4)
        assert len(names(box)) == 1
        now[0] = at(2027, 1, 6, 2, 0)
        wait(lambda: len(names(box)) == 2 and not b.running)
    finally:
        b.stop()


def test_daily_backup_survives_errors(src, data, box, caplog, monkeypatch):
    calls = []
    monkeypatch.setattr(B, "due", lambda *a: calls.append(1) or (_ for _ in ()).throw(RuntimeError("비밀 글")))
    b = B.Backups(src, data, box, every=0.02)
    b.start()
    try:
        wait(lambda: len(calls) > 2)
    finally:
        b.stop()
    assert "비밀 글" not in caplog.text and "RuntimeError" in caplog.text


def test_stopping_during_a_backup(src, data, box, monkeypatch, tmp_path):
    """서버를 멈추면 하던 백업을 그만두고 치움. 실패로 적지 않음 — 다시 켜면 이어서 함."""
    fill(src, data)
    fake = tmp_path / "pg_dump"
    fake.write_text("#!/bin/sh\nexec sleep 60\n")
    fake.chmod(0o755)
    monkeypatch.setenv("QIS_PG_BIN", str(tmp_path))
    b = B.Backups(src, data, box, every=0.05)
    b.start()
    wait(lambda: names(box))
    time.sleep(0.3)
    t = time.monotonic()
    b.stop()
    assert time.monotonic() - t < 5 and names(box) == [] and src.get_meta("last_backup_error") is None and not src.backing_up()


# ---------------------------------------------------------------- 되살리기를 거부함
@pytest.fixture()
def made(src, data, box) -> Path:
    fill(src, data)
    return box / run(src, data, box, "manual")["name"]


def refuses(made, to, there, match) -> None:
    was, db0, there0 = snap(made), dump(to.q), snap(there) if there.is_dir() else None
    ident = to.db_id()
    with pytest.raises(RestoreError, match=match):
        restore(made, to, there)
    assert snap(made) == was and dump(to.q) == db0 and (snap(there) if there.is_dir() else None) == there0 and to.db_id() == ident


@pytest.mark.parametrize("what", ["record", "user", "file"])
def test_restore_into_something_used(made, opened, tmp_path, what):
    to, there = opened(), tmp_path / "new"
    there.mkdir()
    if what == "record":
        writer(to, there).sync([put("issues", "z1", 0, title="지금 쓰는 것")])
    elif what == "user":
        with to.tx() as c:
            c.execute("INSERT INTO users(username,name,role,pw_hash) VALUES('a','a','admin','h')")
    else:
        (there / "files").mkdir()
        (there / "files" / "x.json").write_text("{}")
    refuses(made, to, there, "이미 파일이 있습니다" if what == "file" else "비어 있지 않습니다")


def test_restore_into_the_running_database(made, src, data):
    refuses(made, src, data, "비어 있지 않습니다")


def spoil(made, what) -> None:
    m = json.loads((made / "backup.json").read_text())
    if what == "dump":
        with open(made / "db.dump", "r+b") as f:
            f.seek(200)
            f.write(b"XXXX")
    elif what == "short":
        os.truncate(made / "db.dump", 100)
    elif what == "nofile":
        path_of(made / "files", "fa1").unlink()
    elif what == "nojson":
        (made / "backup.json").unlink()
    elif what == "badjson":
        (made / "backup.json").write_text("{")
    else:
        (made / "backup.json").write_text(json.dumps({**m, "schema": 99}))


@pytest.mark.parametrize(("what", "match"), [("dump", "손상"), ("short", "손상"), ("nofile", "첨부가 모자"), ("nojson", "백업 폴더가 아닙니다"),
                                             ("badjson", "백업 폴더가 아닙니다"), ("new", "더 새 판")])
def test_restore_of_a_damaged_backup(made, opened, tmp_path, what, match):
    spoil(made, what)
    refuses(made, opened(), tmp_path / "new", match)


def test_restore_that_fails_leaves_nothing(made, opened, tmp_path, monkeypatch):
    to = opened()
    fake = tmp_path / "bin" / "pg_restore"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\necho 'pg_restore: error: unsupported version (1.99) in file header' >&2\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv("QIS_PG_BIN", str(fake.parent))
    refuses(made, to, tmp_path / "new", "판이 다름")
    monkeypatch.undo()
    assert restore(made, to, tmp_path / "new")["records"] == 3


def test_restore_while_saving_or_backing_up(made, opened, tmp_path):
    to = opened()
    for key in (LOCK_KEY, BACKUP_KEY):
        with to.alone(key) as conn:
            assert conn is not None
            refuses(made, to, tmp_path / "new", "쓰는 중")


def test_restore_lists_missing_attachments(src, data, box, opened, tmp_path, caplog):
    fill(src, data)
    path_of(data / "files", "fa1").rename(tmp_path / "keep")
    failed(src, data, box, caplog, "첨부가 하나도 없습니다")      # 디스크가 빠진 것일 수 있음 — 빈 백업이 옛 백업을 밀어내지 않게
    (tmp_path / "keep").rename(path_of(data / "files", "fa1"))
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["fb1"])], files=FileOps(put=[att("fb1")]))["files"]["saved"]
    path_of(data / "files", "fa1").unlink()
    r = run(src, data, box, "manual")
    out = restore(box / r["name"], opened(), tmp_path / "new")
    assert r["missing"] == 1 and out["missing"] == [("fa1", "불량 2026-12-01 (d1)")]


# ---------------------------------------------------------------- 명령
def test_commands(src, data, box, new_url, tmp_path, monkeypatch, capsys):
    fill(src, data)
    url = make_conninfo(PG_URL, dbname=src.q1("SELECT current_database() d")["d"])
    for k, v in (("DB_URL", url), ("DATA", data), ("BACKUP", box)):
        monkeypatch.setenv(f"QIS_SERVER_{k}", str(v))
    assert main(["backup"]) == 0
    out = capsys.readouterr().out
    name = names(box)[0]
    assert name in out and "기록 3" in out
    monkeypatch.setenv("QIS_SERVER_BACKUP", str(tmp_path / "none"))
    assert main(["backup"]) == 1 and "백업 폴더가 없습니다" in capsys.readouterr().err
    assert main(["restore", str(box / name)]) == 1
    got = capsys.readouterr()
    assert "비어 있지 않습니다" in got.err and "Traceback" not in got.err
    monkeypatch.setenv("QIS_SERVER_DB_URL", new_url())
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path / "new"))
    assert main(["restore", str(box / name)]) == 0
    got = capsys.readouterr()
    assert "되살렸습니다" in got.out and "로그인" in got.out and "기록: 3" in got.out
    pw = conninfo_to_dict(PG_URL).get("password")
    assert not pw or pw not in got.out + got.err


def test_serve_waits_for_the_db(monkeypatch, tmp_path, capsys):
    """DB 가 아직 켜지지 않았으면 기다림. 비밀번호가 틀린 것은 기다리지 않음."""
    import qis_server.pg as PG
    tries = []

    def later(url):
        tries.append(1)
        raise PG.Unreachable("PostgreSQL 에 연결할 수 없습니다 — DB 서버가 켜지는 중") if len(tries) < 4 else DBError("PostgreSQL 에 연결할 수 없습니다 — 비밀번호")
    monkeypatch.setattr(PG, "PostgresDB", later)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setenv("QIS_SERVER_DB_URL", "postgresql://x")
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path))
    assert main(["serve", "--port", "0", "--wait-db", "60"]) == 1 and len(tries) == 4 and "비밀번호" in capsys.readouterr().err
    tries.clear()
    assert main(["serve", "--port", "0"]) == 1 and len(tries) == 1
