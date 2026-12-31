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

    def copy(self, rel, *a, **k):
        if not once:
            once.append(1)
            assert writer(src, data).sync([put("defects", "d1", 2, supplierId="s1", date="2026-12-01", photos=["fb1"])], owners=[("defects", "d1")],
                                          files=FileOps(put=[att("fb1")], drop=["fa1"]))["files"]["saved"]
        real(self, rel, *a, **k)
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


def test_saves_go_on_while_the_backup_disk_hangs(src, data, box, monkeypatch):
    """저장을 막은 동안에는 백업 디스크에 쓰지 않음 — 그 디스크가 멈춰도 저장은 되고, 서버도 멈출 수 있음."""
    fill(src, data)
    go, stuck, late = threading.Event(), threading.Event(), []
    real_tx, real_copy = src.tx, B._Files.copy

    @contextmanager
    def tx(**kw):                                               # 다 베낀 뒤, 저장을 막기 바로 앞에 붙은 첨부
        if not late:
            late.append(path_of(data / "files", "zz1"))
            late[0].parent.mkdir()
            late[0].write_text("{}")
        with real_tx(**kw) as c:
            yield c

    def copy(self, rel, *a, **k):
        if "zz1" in rel:
            stuck.set()
            go.wait(20)
        real_copy(self, rel, *a, **k)
    monkeypatch.setattr(src, "tx", tx)
    monkeypatch.setattr(B._Files, "copy", copy)
    monkeypatch.setattr(src, "_lock_wait", 1)
    monkeypatch.setattr(B, "STOP_WAIT", 0.2, raising=False)
    b = B.Backups(src, data, box, every=0.02)
    b.start()
    try:
        assert stuck.wait(20)
        assert writer(src, data).sync([put("issues", "i7", 0, title="멈춘 사이")])["results"][0]["ok"]
        t = time.monotonic()
        b.stop()
        assert time.monotonic() - t < 3
    finally:
        go.set()
        b._thread.join(20)
    assert all(any(k.endswith("zz/zz1.json") for k in snap(box / n)) for n in names(box))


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
    monkeypatch.setattr(B._Files, "copy", lambda self, *a, **k: (copied.append(bool(inside)), real_copy(self, *a, **k))[1])
    run(src, data, box, "manual")
    assert len(copied) == 3000 and not any(copied) and max(held) < 1


# ---------------------------------------------------------------- 보관 · 남의 파일
def fake_backup(box, name) -> None:
    d = box / name
    d.mkdir()
    (d / "backup.json").write_text(json.dumps({"qis": B.MARK, "name": name}))
    (d / "db.dump").write_text("x")


def test_old_ones_go_and_other_files_stay(src, data, box):
    for i in range(35):
        fake_backup(box, f"qis_2026010{i // 30 + 1}_0200{i:02d}")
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


def test_a_busy_day_does_not_push_out_a_month(src, data, box):
    """단추를 여러 번 눌러도 지난 30일의 백업은 하루에 하나 (그날의 마지막 것) 씩 남음."""
    for d in range(1, 32):
        for h in ("02", "15"):
            fake_backup(box, f"qis_202601{d:02d}_{h}0000")
    for i in range(40):
        fake_backup(box, f"qis_20260201_09{i:02d}00")
    r = run(src, data, box, "manual")
    left = [n for n in names(box) if n != r["name"]]
    assert left == [f"qis_202601{d:02d}_150000" for d in range(4, 32)] + [f"qis_20260201_09{i:02d}00" for i in range(11, 40)] and r["kept"] == len(left) + 1


def refuse_note(db, k="last_backup") -> None:
    """DB 가 백업의 결과를 받지 않음."""
    with db.tx() as c:
        c.execute(f"CREATE FUNCTION qis_t_no() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.k LIKE '{k}' THEN RAISE EXCEPTION 'no'; END IF; RETURN NEW; END $$")
        c.execute("CREATE TRIGGER qis_t_no BEFORE INSERT OR UPDATE ON meta FOR EACH ROW EXECUTE FUNCTION qis_t_no()")


def test_result_that_cannot_be_recorded(src, data, box):
    """결과를 DB 에 적지 못해도 되풀이하지 않고, 옛 백업을 밀어내지 않고, 관리자 화면에 알림."""
    fill(src, data)
    for i in range(30):
        fake_backup(box, f"qis_20260101_0200{i:02d}")
    ours = names(box)
    refuse_note(src)
    b = B.Backups(src, data, box, every=0.02)
    b.start()
    try:
        wait(lambda: len(B.finished(box)) > 30)
        time.sleep(1.5)
        s = b.state()
    finally:
        b.stop()
    assert set(ours) < set(names(box)) and len(names(box)) == 31
    new = names(box)[-1]
    assert s["last"]["name"] == new and "적지 못" in s["error"]["why"] and not s["stale"]
    with src.tx() as c:
        c.execute("DROP TRIGGER qis_t_no ON meta")
    run(src, data, box, "command")                              # 명령으로 한 백업이 적힘 — 옛 알림은 버림
    assert b.state()["error"] is None and b.state()["last"]["reason"] == "command"
    left = len(names(box))
    with src.tx() as c:
        c.execute("DELETE FROM meta WHERE k='last_backup'")
    again = B.Backups(src, data, box, every=0.02)               # 서버를 다시 켜 기억이 없어도 — 끝난 폴더를 봄
    again.start()
    time.sleep(0.5)
    again.stop()
    assert len(names(box)) == left


def test_failure_that_cannot_be_recorded(src, data, box, monkeypatch):
    fill(src, data)
    refuse_note(src, "last_backup%")
    calls = []
    monkeypatch.setattr(src, "backup_to", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(DBError("백업하지 못했습니다 — 시험")))
    b = B.Backups(src, data, box, every=0.02)
    b.start()
    try:
        wait(lambda: calls)
        time.sleep(0.6)
        s = b.state()
    finally:
        b.stop()
    assert len(calls) == 1 and s["error"]["why"] == "시험" and s["last"] is None


def test_due_looks_at_the_backup_folder(src, data, box, opened, tmp_path):
    fill(src, data)
    now = datetime.now(KST) + timedelta(seconds=1)
    r = run(src, data, box, "auto")
    with src.tx() as c:
        c.execute("DELETE FROM meta WHERE k='last_backup'")
    assert due(src, now) and not due(src, now, now.hour, box) and due(src, now + timedelta(days=1), now.hour, box)
    restore(box / r["name"], to := opened(), tmp_path / "new")
    assert due(to, now, now.hour, box)                          # 다른 DB 의 백업 — 되살린 DB 는 제 백업을 새로 만듦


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
    f = B._Files(data / "files", data.parent / "copy")          # 모두 저장을 막은 동안 붙은 것이어도
    (data / "stage").mkdir()
    f.freeze(data / "stage")
    f.settle()
    assert snap(data.parent / "copy") == snap(data / "files")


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


def test_unexpected_error(src, data, box, caplog, monkeypatch, capsys):
    """생각하지 못한 오류도 관리자 화면에 남고, 한 시간 쉬고, 명령은 까닭을 말하고 끝남. 오류의 글 (이름 · 내용이 들어 있을 수 있음) 은 옮기지 않음."""
    fill(src, data)
    calls = []

    def bad(*a):
        calls.append(1)
        "비밀\udcff".encode()
    monkeypatch.setattr(B._Files, "sync", bad)
    b = B.Backups(src, data, box, every=0.02)
    b.start()
    try:
        wait(lambda: calls)
        time.sleep(0.6)
        s = b.state()
    finally:
        b.stop()
    assert len(calls) == 1 and "UnicodeEncodeError" in s["error"]["why"]
    assert "비밀" not in failed(src, data, box, caplog, "UnicodeEncodeError") + caplog.text
    for k, v in (("DB_URL", make_conninfo(PG_URL, dbname=src.q1("SELECT current_database() d")["d"])), ("DATA", data), ("BACKUP", box)):
        monkeypatch.setenv(f"QIS_SERVER_{k}", str(v))
    assert main(["backup"]) == 1 and "UnicodeEncodeError" in capsys.readouterr().err


def test_a_name_that_is_not_utf8_in_the_list(src, data, box, monkeypatch):
    """이름을 글자로 쓸 수 없는 파일이 있어도 목록 (backup.json) 이 써지고 그대로 읽힘."""
    fill(src, data)
    real = B._Files.sync

    def sync(self):
        real(self)
        one = next(iter(self.have))
        for d in (self.have, getattr(self, "sums", {})):
            if one in d:
                d["zz/\udcff.json"] = d[one]
    monkeypatch.setattr(B._Files, "sync", sync)
    m = json.loads((box / run(src, data, box, "manual")["name"] / "backup.json").read_text(encoding="utf-8"))
    assert "zz/\udcff.json" in m["list"]


def test_a_file_whose_name_is_not_utf8(src, data, box, opened, tmp_path):
    fill(src, data)
    odd = os.path.join(os.fsencode(data / "files"), b"zz\xff.json")
    try:
        with open(odd, "wb") as f:
            f.write(b"{}")
    except OSError:
        pytest.skip("이 디스크는 그런 이름을 받지 않음")
    for k in range(2):                                          # 새로 베낄 때 · 지난 백업과 이을 때
        r = run(src, data, box, "manual")
        there = tmp_path / f"new{k}"
        restore(box / r["name"], opened(), there)
        with open(os.path.join(os.fsencode(there / "files"), b"zz\xff.json"), "rb") as f:
            assert f.read() == b"{}"


# ---------------------------------------------------------------- 손상된 첨부
def rot(p) -> bytes:
    """크기와 시각은 그대로인데 내용이 달라짐 (디스크의 손상) → 그 내용."""
    st, b = p.stat(), bytearray(p.read_bytes())
    b[len(b) // 2] ^= 1
    with open(p, "r+b") as f:
        f.write(b)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    return bytes(b)


@pytest.fixture()
def days(monkeypatch):
    """며칠 뒤로."""
    def go(n: float):
        monkeypatch.setattr(B, "stamp", lambda: (datetime.now(timezone.utc) + timedelta(days=n)).isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    return go


def test_damage_in_a_backup_is_found_within_a_week(src, data, box, opened, tmp_path, days):
    """지난 백업과 이은 파일이 손상됨 — 이레 안에 찾아 원본에서 다시 베낌."""
    fill(src, data)
    good = snap(data / "files")
    bad = rot(path_of(box / run(src, data, box, "auto")["name"] / "files", "fa1"))
    found = []
    for d in range(1, 8):
        days(d)
        r = run(src, data, box, "auto")
        found.append(r.get("repaired", 0))
    assert snap(data / "files") == good and snap(box / r["name"] / "files") == good != bad
    assert sum(found) == 1
    restore(box / r["name"], opened(), tmp_path / "new")


def test_damage_in_the_live_files_does_not_reach_the_backup(src, data, box, days):
    """원본이 손상됨 — 백업의 온전한 것을 지키고 (원본도 건드리지 않음) 고칠 때까지 알림."""
    fill(src, data)
    p = path_of(data / "files", "fa1")
    good, r = p.read_bytes(), run(src, data, box, "auto")
    keep, st = box / r["name"], p.stat()
    bad = rot(p)
    for d in range(1, 9):
        days(d)
        r = run(src, data, box, "auto")
        assert path_of(box / r["name"] / "files", "fa1").read_bytes() == good and p.read_bytes() == bad
    assert r["damaged"] == 1 and meta(src, "last_backup")["damaged"] == 1 and r["bad"] == {"fa/fa1.json": "live"}
    shutil.copy2(path_of(keep / "files", "fa1"), p)             # 관리자가 백업에서 되돌려 놓음
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert run(src, data, box, "auto")["damaged"] == 0


def test_saved_again_at_the_same_size_and_time(src, data, box, days):
    """크기와 시각이 같아도 그사이 저장했다는 이력이 있으면 원본이 맞음."""
    fill(src, data)
    p = path_of(data / "files", "fa1")
    run(src, data, box, "auto")
    st = p.stat()
    assert writer(src, data).sync([put("defects", "d1", 2, supplierId="s1", date="2026-12-01", qty=4, photos=["fa1"])], owners=[("defects", "d1")],
                                  files=FileOps(put=[att("fa1", "Yw==")], replace={"fa1"}))["files"]["saved"]
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert p.stat().st_size == st.st_size
    for d in range(1, 9):
        days(d)
        r = run(src, data, box, "auto")
    assert path_of(box / r["name"] / "files", "fa1").read_bytes() == p.read_bytes() and r["damaged"] == 0
    assert r["replaced"] == 1 == meta(src, "last_backup")["replaced"] and list(r["changed"]) == ["fa/fa1.json"]      # 백업의 것도 온전했으므로 알림 — 옛것이 남아 있는 한 달 동안
    assert path_of(box / r["changed"]["fa/fa1.json"][1] / "files", "fa1").read_bytes() != p.read_bytes()
    days(45)
    assert run(src, data, box, "auto")["replaced"] == 0


def no_links(monkeypatch) -> None:
    def no(*a, **k):
        raise OSError(errno.EPERM, "x")
    monkeypatch.setattr(B.os, "link", no)


def test_live_damage_without_hard_links(src, data, box, days, monkeypatch):
    """하드 링크가 없는 백업 디스크 — 모두 새로 베끼지만 손상된 원본이 온전한 것의 자리를 차지하지 않음."""
    no_links(monkeypatch)
    fill(src, data)
    p = path_of(data / "files", "fa1")
    good = p.read_bytes()
    run(src, data, box, "auto")
    bad = rot(p)
    for d in range(1, 9):
        days(d)
        r = run(src, data, box, "auto")
        assert path_of(box / r["name"] / "files", "fa1").read_bytes() == good and p.read_bytes() == bad and r["bad"] == {"fa/fa1.json": "live"}
    assert B._spoiled(box / r["name"] / "files", B._listed(B._manifest(box / r["name"]))) == {}


def unreadable(monkeypatch, *ends) -> None:
    real, copy2 = open, shutil.copy2

    def bad(p, mode="r", *a, **k):
        if "r" in mode and any(str(p).endswith(e) for e in ends):
            raise OSError(errno.EIO, "x", str(p))
        return real(p, mode, *a, **k)
    monkeypatch.setattr(B, "open", bad, raising=False)
    monkeypatch.setattr(B.shutil, "copy2", lambda a, b, **k: (bad(a).close(), copy2(a, b, **k))[1])


@pytest.mark.parametrize("live_too", [False, True])
def test_live_damage_and_an_unreadable_backup_without_hard_links(src, data, box, days, monkeypatch, live_too):
    """백업의 것도 읽을 수 없음 — 나머지는 백업하고, 원본을 읽을 수 있으면 손상됐다는 표시와 함께 넣음. 고칠 때까지 알림."""
    no_links(monkeypatch)
    fill(src, data)
    p = path_of(data / "files", "fa1")
    first = run(src, data, box, "auto")["name"]
    # 모두 읽지 못하는 것은 따로 봄 (test_no_attachment_can_be_read)
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["fb1"])], files=FileOps(put=[att("fb1")]))["files"]["saved"]
    bad = rot(p)
    unreadable(monkeypatch, f"{first}/files/fa/fa1.json", *([str(p)] if live_too else []))
    for d in range(1, 4):
        days(d)
        r = run(src, data, box, "auto")
        assert r["bad"] == {"fa/fa1.json": "unread" if live_too else "both"} and r["missing"] == r["repaired"] == 0
        got = box / r["name"]
        if live_too:
            assert not path_of(got / "files", "fa1").exists()
        else:
            assert path_of(got / "files", "fa1").read_bytes() == bad and B._spoiled(got / "files", B._listed(B._manifest(got))) == {"fa/fa1.json": "내용이 다름"}


def test_unreadable_file_that_comes_at_the_last_moment(src, data, box, monkeypatch, caplog):
    """저장을 막은 동안 처음 본 파일을 읽을 수 없음 (하드 링크가 없는 디스크)."""
    no_links(monkeypatch)
    fill(src, data)
    unreadable(monkeypatch, "zz1.json")
    real = src.tx

    @contextmanager
    def tx(**kw):
        p = path_of(data / "files", "zz1")
        p.parent.mkdir(exist_ok=True)
        p.write_text("{}")
        with real(**kw) as c:
            yield c
    monkeypatch.setattr(src, "tx", tx)
    r = run(src, data, box, "auto")
    assert r["bad"] == {"zz/zz1.json": "unread"} and "zz/zz1.json" in caplog.text


def test_no_attachment_can_be_read(src, data, box, monkeypatch, caplog):
    fill(src, data)
    unreadable(monkeypatch, ".json")
    assert "연결" not in failed(src, data, box, caplog, "하나도 읽을 수 없습니다")


def test_change_log_from_a_clock_that_was_ahead(src, data, box, days):
    """이력의 시각이 앞서 있음 (시계가 틀렸던 때) — 저장한 것으로 여기지 않음."""
    fill(src, data)
    p = path_of(data / "files", "fa1")
    good = p.read_bytes()
    with src.tx() as c:
        c.execute("INSERT INTO audit(ts,action,coll,rec_id) VALUES('2099-01-01T00:00:00.000Z','file.replace','files','fa1')")
    run(src, data, box, "auto")
    rot(p)
    for d in range(1, 9):
        days(d)
        r = run(src, data, box, "auto")
    assert r["bad"] == {"fa/fa1.json": "live"} and path_of(box / r["name"] / "files", "fa1").read_bytes() == good


@pytest.mark.parametrize("links", [True, False])
def test_one_attachment_that_cannot_be_read(src, data, box, opened, tmp_path, monkeypatch, capsys, caplog, links):
    """새 첨부 하나를 읽지 못해도 나머지는 백업하고, 어느 것인지 로그와 명령이 말함."""
    if not links:
        no_links(monkeypatch)
    fill(src, data)
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["fb1"])], files=FileOps(put=[att("fb1")]))["files"]["saved"]
    real = open

    def bad(p, mode="r", *a, **k):
        if str(p).endswith("fb1.json") and "r" in mode:
            raise OSError(errno.EIO, "x", str(p))
        return real(p, mode, *a, **k)
    monkeypatch.setattr(B, "open", bad, raising=False)
    for k, v in (("DB_URL", make_conninfo(PG_URL, dbname=src.q1("SELECT current_database() d")["d"])), ("DATA", data), ("BACKUP", box)):
        monkeypatch.setenv(f"QIS_SERVER_{k}", str(v))
    for _ in range(2):
        assert main(["backup"]) == 0
        out = capsys.readouterr().out
        assert "fb/fb1.json" in out and "(i5)" in out and "fb/fb1.json" in caplog.text
    last = meta(src, "last_backup")
    assert (last["damaged"], last["missing"], last["files"]) == (1, 0, 3) and "fb1" not in json.dumps(last)
    out = restore(box / last["name"], opened(), tmp_path / "new")
    assert [i for i, _ in out["missing"]] == ["fb1"] and names(data) == ["files"]


def test_damage_on_both_sides(src, data, box, opened, tmp_path, days):
    """둘 다 기억한 값과 다름 — 어느 쪽도 덮지 않고, 되살릴 때 손상됐다고 알림."""
    fill(src, data)
    a, first = path_of(data / "files", "fa1"), run(src, data, box, "auto")
    b = path_of(box / first["name"] / "files", "fa1")
    rot(a)
    b.write_bytes(b.read_bytes()[:-2] + b" }")
    os.utime(b, ns=(a.stat().st_atime_ns, a.stat().st_mtime_ns))
    was = a.read_bytes(), b.read_bytes()
    for d in range(1, 9):
        days(d)
        r = run(src, data, box, "auto")
    assert r["bad"] == {"fa/fa1.json": "both"} and (a.read_bytes(), path_of(box / r["name"] / "files", "fa1").read_bytes()) == was
    refuses(box / r["name"], opened(), tmp_path / "new", "손상")


def test_linked_files_are_read_in_portions(src, data, box, days, monkeypatch):
    """하루에 1/7 쯤만 다시 읽고, 이레면 모두 읽음. 하루에 여러 번 백업해도 그날 읽은 것은 다시 읽지 않음."""
    for i in range(70):
        p = path_of(data / "files", f"{i % 10:02d}x{i}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"i": i}))
    run(src, data, box, "auto")
    read, real = [], B._sha
    monkeypatch.setattr(B, "_sha", lambda p: (read.append(p.name), real(p))[1])
    seen = set()
    for d in range(1, 8):
        days(d)
        read.clear()
        run(src, data, box, "auto")
        assert len(set(read)) == 10 and not seen & set(read)
        seen |= set(read)
    assert len(seen) == 70
    again = list(read)
    for _ in range(7):
        read.clear()
        run(src, data, box, "manual")
        again += read
    assert not read and max(map(again.count, again)) == 2       # 원본 한 번 · 백업 한 번
    days(20)                                                    # 오래 하지 않았으면 한꺼번에
    run(src, data, box, "auto")
    assert len(set(read)) == 70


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
    r = run(db, data, box, "auto")
    assert names(box) == [r["name"]] and names(data) == ["files"]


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


@pytest.mark.parametrize(("what", "match"), [("dump", "손상"), ("short", "손상"), ("nofile", "손상되거나 없습니다"), ("nojson", "백업 폴더가 아닙니다"),
                                             ("badjson", "백업 폴더가 아닙니다"), ("new", "더 새 판")])
def test_restore_of_a_damaged_backup(made, opened, tmp_path, what, match):
    spoil(made, what)
    refuses(made, opened(), tmp_path / "new", match)


def test_restore_checks_every_file(made, opened, tmp_path):
    """크기가 같은 손상도 알아챔 — 어느 기록의 첨부인지 알리고, 시켰을 때만 이어감."""
    rot(path_of(made / "files", "fa1"))
    next((made / "files" / "_trash").iterdir()).unlink()
    to = opened()
    refuses(made, to, tmp_path / "new", "손상")
    with pytest.raises(RestoreError) as e:
        restore(made, to, tmp_path / "new")
    (b, gone, kept), (a, why, who) = e.value.items
    assert (a, who) == ("fa/fa1.json", "불량 2026-12-01 (d1)") and "다름" in why and b.startswith("_trash/fa2_") and gone == "없음" and "보관본" in kept
    out = restore(made, to, tmp_path / "new", allow_damaged=True)
    assert [x[0] for x in out["damaged"]] == [b, a] and out["records"] == 3 and out["files"] == 2 and out["missing"] == []


@pytest.mark.parametrize("gone", ["name", "at", "records", "audit", "schema_name", "dump", "list", "version"])
def test_incomplete_manifest(made, opened, tmp_path, gone, monkeypatch, capsys):
    m = json.loads((made / "backup.json").read_text())
    if gone != "version":
        del m[gone]
        (made / "backup.json").write_text(json.dumps(m))
        refuses(made, opened(), tmp_path / "new", "빠졌거나")
    else:
        (made / "backup.json").write_text(json.dumps({**m, "list": {"fa/fa1.json": 3}}))
    monkeypatch.setenv("QIS_SERVER_DB_URL", "postgresql://x")
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path))
    assert main(["restore", str(made)]) == 1 and "빠졌거나" in capsys.readouterr().err


def test_restore_that_is_done_but_not_finished(made, opened, tmp_path, monkeypatch, new_url, capsys):
    """기록까지 되살아난 뒤의 오류 — '되살리지 않았습니다' 라고 하지 않음."""
    monkeypatch.setenv("QIS_SERVER_DB_URL", new_url())
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path / "new"))
    monkeypatch.setattr(B, "refs", lambda d: (_ for _ in ()).throw(DBError("시험")))
    assert main(["restore", str(made)]) == 1
    err = capsys.readouterr().err
    assert "되살아났지만" in err and "시험" in err and "되살리지 않았습니다" not in err


def test_interrupted_restore_does_not_ask_to_empty(made, opened, tmp_path):
    """남은 첨부를 지우라고 하지 않음 — 지금 쓰는 첨부 폴더를 지우게 될 수 있음."""
    (tmp_path / "new" / "files").mkdir(parents=True)
    (tmp_path / "new" / "files" / "x.json").write_text("{}")
    with pytest.raises(RestoreError) as e:
        restore(made, opened(), tmp_path / "new")
    assert "비운" not in str(e.value) and "지우지 말고" in str(e.value) and "새 이름" in str(e.value)


def test_clearfiles(src, data, opened, tmp_path, monkeypatch, capsys):
    """옮기다 멈춘 첨부를 치움 — DB 가 비어 있을 때만, 지우지 않고 옆으로."""
    fill(src, data)
    was = snap(data)

    def env(db, d):
        monkeypatch.setenv("QIS_SERVER_DB_URL", make_conninfo(PG_URL, dbname=db.q1("SELECT current_database() d")["d"]))
        monkeypatch.setenv("QIS_SERVER_DATA", str(d))
    env(src, data)
    assert main(["clearfiles"]) == 1 and "비어 있지 않습니다" in capsys.readouterr().err and snap(data) == was
    empty, d = opened(), tmp_path / "half"
    shutil.copytree(data, d)
    env(empty, d)
    assert main(["clearfiles"]) == 0
    (moved,) = d.iterdir()
    assert moved.name.startswith("files_old_") and snap(moved) == snap(data / "files") and moved.name in capsys.readouterr().out
    assert main(["clearfiles"]) == 0 and "치울 것이 없습니다" in capsys.readouterr().out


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


def test_restore_lists_missing_attachments(src, data, box, opened, tmp_path, caplog, new_url, monkeypatch, capsys):
    fill(src, data)
    path_of(data / "files", "fa1").rename(tmp_path / "keep")
    failed(src, data, box, caplog, "첨부가 하나도 없습니다")      # 디스크가 빠진 것일 수 있음 — 빈 백업이 옛 백업을 밀어내지 않게
    (tmp_path / "keep").rename(path_of(data / "files", "fa1"))
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["fb1"])], files=FileOps(put=[att("fb1")]))["files"]["saved"]
    path_of(data / "files", "fa1").unlink()
    r = run(src, data, box, "manual")
    out = restore(box / r["name"], opened(), tmp_path / "new")
    assert r["missing"] == 1 and out["missing"] == [("fa1", "불량 2026-12-01 (d1)")]
    monkeypatch.setenv("QIS_SERVER_DB_URL", new_url())
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path / "new2"))
    assert main(["restore", str(box / r["name"])]) == 0 and "더 옛 백업" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["EINVAL", "EBADF", "ENOTSUP", "EOPNOTSUPP"])
def test_folders_without_fsync(tmp_path, monkeypatch, name):
    """폴더의 fsync 가 없는 디스크 — 백업도 옮기기도 넘어감. 다른 오류는 그대로."""
    from qis_server import importdb
    c = importdb._Copied(tmp_path)
    c.dirs.append(tmp_path)

    def fail(code):
        def fsync(fd):
            raise OSError(code, "x")
        monkeypatch.setattr(os, "fsync", fsync)
    fail(getattr(errno, name))
    c.sync()
    B._fsync(tmp_path)
    fail(errno.EIO)
    for f in (c.sync, lambda: B._fsync(tmp_path)):
        with pytest.raises(OSError):
            f()


def test_only_attachments_that_must_exist_are_missing(src, data, box, opened, tmp_path):
    """뺀 첨부 (deleted=1) 는 기록이 아직 가리켜도 없어도 됨. 기록에만 이름이 있는 것 · 목록에만 있는 것은 없으면 셈 — 백업과 되살리기가 같음."""
    fill(src, data)
    d = json.loads(src.q1("SELECT data FROM records WHERE id='d1'")["data"])
    assert writer(src, data).sync([put("defects", "d1", 2, **{**d, "photos": ["fa1", "fa2"]})])["results"][0]["ok"]       # fa2 는 fill 이 뺌
    r = run(src, data, box, "manual")
    assert r["missing"] == 0 and restore(box / r["name"], opened(), tmp_path / "n1")["missing"] == []
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["no1"])])["results"][0]["ok"]
    with src.tx() as c:
        c.execute("INSERT INTO files(id,name,deleted) VALUES('row1','a.pdf',0)")
    r = run(src, data, box, "manual")
    assert r["missing"] == 2
    got = restore(box / r["name"], opened(), tmp_path / "n2")["missing"]
    assert [i for i, _ in got] == ["no1", "row1"] and "(i5)" in got[0][1] and got[1][1] == "첨부 목록에만 있음"


def test_backup_when_only_a_record_names_an_attachment(src, data, box):
    """첨부를 붙인 적이 없고 옛 기록만 번호를 가리킴 — 디스크가 빠진 것으로 보고 백업을 거부하지 않음."""
    assert writer(src, data).sync([put("issues", "i5", 0, title="x", photos=["no1"])])["results"][0]["ok"]
    assert run(src, data, box, "manual")["missing"] == 1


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
