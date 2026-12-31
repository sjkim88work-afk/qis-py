"""로그인과 사용자 (qis_server/auth.py) — 비밀번호는 시험마다 새로 만듦."""
from __future__ import annotations

import json
import secrets
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from test_writer_server import att, put, server

import qis_server.auth as A
from qis.write.attach import AttachRefused, FileOps
from qis.write.writer import STOPPED
from qis_server.auth import SYSTEM, Auth, AuthError
from qis_server.pg import DBError, PostgresDB

REAL_COST = A.COST


class Clock:
    """시험이 돌리는 시계."""

    def __init__(self):
        self.t = datetime(2026, 12, 31, 1, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def go(self, **kw):
        self.t += timedelta(**kw)


def new_pw() -> str:
    return "Pw-" + secrets.token_urlsafe(12)


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    """해시를 빠르게 — 세기는 test_password_is_stored_as_scrypt 가 봄."""
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))


@pytest.fixture()
def clock():
    return Clock()


class Env:
    """관리자 boss 와 작성자 kim — 둘 다 비밀번호를 스스로 바꾼 뒤."""

    def __init__(self, db, clock):
        self.db, self.clock, self.auth = db, clock, Auth(db, clock=clock)
        self.pw = {}
        self.boss = self.add("boss", "김관리", "admin", SYSTEM)
        self.kim = self.add("kim", "김작성", "editor", self.boss)

    def add(self, username, name, role, by) -> dict:
        self.pw[username] = new_pw()
        u = self.auth.create_user(by, username, name, role, self.pw[username])
        with self.db.tx() as c:
            c.execute("UPDATE users SET must_change=0 WHERE id=?", (u["id"],))
        return {**u, "must_change": False}

    def login(self, username) -> str:
        return self.auth.login(username, self.pw[username], "10.0.0.1")[0]

    def wrong(self, username="kim", n=1):
        for _ in range(n):
            assert code(self.auth.login, username, new_pw(), "10.0.0.1") == "login"

    def row(self, u) -> dict:
        return self.db.q1("SELECT * FROM users WHERE id=?", (u["id"],))

    def audit(self, action) -> list:
        return [{**r, "detail": json.loads(r["detail"]) if r["detail"] else None}
                for r in self.db.q("SELECT * FROM audit WHERE action=? ORDER BY id", (action,))]


@pytest.fixture()
def env(pg, clock):
    return Env(pg, clock)


def fails(fn, *a) -> AuthError:
    with pytest.raises(AuthError) as e:
        fn(*a)
    return e.value


def code(fn, *a) -> str:
    return fails(fn, *a).code


def together(*fns) -> list:
    """한꺼번에 부름. 결과 또는 AuthError."""
    gate = threading.Barrier(len(fns))

    def run(fn):
        gate.wait()
        try:
            return fn()
        except AuthError as e:
            return e
    with ThreadPoolExecutor(len(fns)) as ex:
        return list(ex.map(run, fns))


# ---------------------------------------------------------------- 비밀번호
def test_password_is_stored_as_scrypt(env, monkeypatch):
    monkeypatch.setattr(A, "COST", REAL_COST)
    pw = new_pw()
    a, b = (env.auth.create_user(env.boss, n, n, "viewer", pw) for n in ("aa", "bb"))
    ha, hb = env.row(a)["pw_hash"], env.row(b)["pw_hash"]
    kind, n, r, p, salt, _ = ha.split("$")
    assert kind == "scrypt" and int(n) >= 2 ** 15 and (int(n), int(r), int(p)) == REAL_COST and len(salt) >= 22
    assert ha != hb and pw not in ha
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))                  # 세기를 바꿔도 옛 해시는 적힌 세기로 확인
    assert env.auth.login("aa", pw, "")[1]["id"] == a["id"]


@pytest.mark.parametrize("pw", ["", "a" * 7, "a" * 201, "가" * 100_000, None, 12345678, "Newuser.1", "newuser.1"])
def test_password_rules(env, pw):
    e = fails(env.auth.create_user, env.boss, "newuser.1", "새 사용자", "viewer", pw)
    assert e.code == "invalid" and "비밀번호" in str(e)
    u = env.auth.create_user(env.boss, "newuser.1", "새 사용자", "viewer", new_pw())
    assert code(env.auth.reset_password, env.boss, u["id"], pw) == "invalid"


def test_password_length_limits_are_inclusive(env):
    for i, pw in enumerate(("가" * 8, "b" * 200)):
        env.auth.create_user(env.boss, f"u{i}x", "이름", "viewer", pw)
        assert env.auth.login(f"u{i}x", pw, "")[0]


@pytest.fixture()
def work(monkeypatch):
    """scrypt 를 부른 기록 [(비밀번호 바이트 수, (n, r, p))]."""
    calls, real = [], A.hashlib.scrypt
    monkeypatch.setattr(A.hashlib, "scrypt", lambda pw, **k: (calls.append((len(pw), (k["n"], k["r"], k["p"]))), real(pw, **k))[1])
    return calls


@pytest.mark.parametrize("n", [201, 800, 801, 100_000])
def test_too_long_password_costs_one_short_hash(env, work, n):
    """확인할 때는 다른 실패와 같은 계산을 한 번 — 계산 없이 빠르게 되풀이할 수 없게."""
    kim, boss, long = env.login("kim"), env.login("boss"), "가" * n
    for fn, args, want in ((env.auth.login, ("kim", long, ""), "login"), (env.auth.login, ("nobody", long, ""), "login"),
                           (env.auth.unlock, (boss, long), "invalid")):
        work.clear()
        assert code(fn, *args) == want
        assert [c for _, c in work] == [A.COST] and work[0][0] < 100
    work.clear()
    assert code(env.auth.change_password, env.kim, long, new_pw(), kim) == "invalid"
    assert len(work) == 2 and max(size for size, _ in work) < 100   # 새 비밀번호와 지금 비밀번호
    assert (env.row(env.kim)["fail_count"], env.row(env.boss)["fail_count"]) == (2, 1)


def test_new_too_long_password_is_never_hashed(env, work):
    t, long = env.login("kim"), "x" * 201
    work.clear()
    assert code(env.auth.create_user, env.boss, "new", "새", "viewer", long) == "invalid"
    assert code(env.auth.change_password, env.kim, env.pw["kim"], long, t) == "invalid"
    assert code(env.auth.reset_password, env.boss, env.kim["id"], long) == "invalid"
    assert work == []


@pytest.fixture()
def full(monkeypatch):
    """계산 자리가 모두 찬 때."""
    monkeypatch.setattr(A, "SLOT_WAIT", 0.05)
    for _ in range(A.HASHES_AT_ONCE):
        assert A._slots.acquire(timeout=5)
    yield
    A._slots.release(A.HASHES_AT_ONCE)


def test_wait_for_a_slot_is_limited(env, request):
    assert A.SLOT_WAIT == 10
    kim, boss = env.login("kim"), env.login("boss")
    before = env.db.q("SELECT * FROM audit")
    request.getfixturevalue("full")
    for fn, args in ((env.auth.login, ("kim", new_pw(), "")), (env.auth.login, ("nobody", new_pw(), "")), (env.auth.unlock, (boss, new_pw())),
                     (env.auth.change_password, (env.kim, new_pw(), new_pw(), kim)), (env.auth.reset_password, (env.boss, env.kim["id"], new_pw()))):
        e = fails(fn, *args)
        assert e.code == "busy" and "잠시 뒤" in str(e)
    assert env.db.q("SELECT * FROM audit") == before and env.row(env.kim)["fail_count"] == env.row(env.boss)["fail_count"] == 0


def test_login_rehashes_with_the_cost_of_now(env, work, monkeypatch):
    old = env.row(env.kim)["pw_hash"]
    monkeypatch.setattr(A, "COST", (2 ** 5, 8, 1))
    env.wrong()
    assert env.row(env.kim)["pw_hash"] == old
    env.login("kim")
    new = env.row(env.kim)["pw_hash"]
    assert new.startswith("scrypt$32$8$1$")
    work.clear()
    assert env.auth.session(env.login("kim")) and env.row(env.kim)["pw_hash"] == new and len(work) == 1


def test_rehash_never_overwrites_a_newer_password(env, monkeypatch):
    monkeypatch.setattr(A, "COST", (2 ** 5, 8, 1))
    fresh, real = new_pw(), A._hash

    def slow(pw):
        if pw == env.pw["kim"]:
            env.auth.reset_password(env.boss, env.kim["id"], fresh)
        return real(pw)
    monkeypatch.setattr(A, "_hash", slow)
    env.login("kim")
    assert code(env.auth.login, "kim", env.pw["kim"], "") == "login"
    assert env.auth.login("kim", fresh, "")


@pytest.mark.parametrize("broken", ["slot", "write"])
def test_login_survives_a_failed_rehash(env, monkeypatch, caplog, broken):
    old, real = env.row(env.kim)["pw_hash"], env.db.short_tx
    monkeypatch.setattr(A, "COST", (2 ** 5, 8, 1))

    def no_slot(pw):
        raise AuthError("busy", "x")

    def no_write(**kw):
        if env.db.q("SELECT * FROM sessions"):                      # 로그인은 저장됨 — 그다음 쓰기
            raise DBError(f"못 씀 {env.pw['kim']}")
        return real(**kw)
    monkeypatch.setattr(*((A, "_hash", no_slot) if broken == "slot" else (env.db, "short_tx", no_write)))
    assert env.auth.session(env.login("kim"))["id"] == env.kim["id"] and env.row(env.kim)["pw_hash"] == old
    assert len(caplog.records) == 1 and env.pw["kim"] not in caplog.text


SALT, H = "A" * 22 + "==", "A" * 43 + "="


@pytest.mark.parametrize("stored", [
    "", "x", "scrypt$16$8$1", f"scrypt$a$8$1${SALT}${H}", f"scrypt$16$8$1$*${H}", f"scrypt$16$8$1${SALT}$", f"bcrypt$16$8$1${SALT}${H}",
    f"scrypt$17$8$1${SALT}${H}", f"scrypt$-16$8$1${SALT}${H}", f"scrypt$16$0$1${SALT}${H}", f"scrypt$16$8$0${SALT}${H}",
    f"scrypt${2 ** 20}$8$1${SALT}${H}", f"scrypt$16$8$100000${SALT}${H}", f"scrypt$16$100000$1${SALT}${H}", f"scrypt$65536$1$1${SALT}${H}"])
def test_unusable_stored_hash_fails_like_a_wrong_password(env, work, caplog, stored):
    with env.db.tx() as c:
        c.execute("UPDATE users SET pw_hash=? WHERE id=?", (stored, env.kim["id"]))
    work.clear()
    e = fails(env.auth.login, "kim", env.pw["kim"], "")
    assert (e.code, str(e)) == ("login", A.LOGIN_FAILED) and [c for _, c in work] == [A.COST]
    assert env.row(env.kim)["fail_count"] == 1
    [r] = caplog.records
    assert r.args == (env.kim["id"],) and (len(stored) < 5 or stored not in r.getMessage())


def test_memory_cap_is_fixed(env, monkeypatch):
    seen, real = [], A.hashlib.scrypt
    monkeypatch.setattr(A.hashlib, "scrypt", lambda pw, **k: (seen.append(k["maxmem"]), real(pw, **k))[1])
    env.login("kim")
    assert seen == [128 * 2 ** 20]


def test_nfc_and_nfd_are_the_same(env):
    pw = "비밀번호-한글-" + secrets.token_hex(4)
    nfd = unicodedata.normalize("NFD", pw)
    assert nfd != pw
    u = env.auth.create_user(env.boss, unicodedata.normalize("NFD", "박한글"), "박", "viewer", nfd)
    assert u["username"] == "박한글"
    for name in ("박한글", unicodedata.normalize("NFD", "박한글")):
        for p in (pw, nfd):
            assert env.auth.login(name, p, "")[1] == u


def test_hashing_is_limited_and_outside_transactions(env, monkeypatch):
    now, most, inside, mu, real = 0, 0, [], threading.Lock(), A.hashlib.scrypt

    def slow(*a, **k):
        nonlocal now, most
        with mu:
            now += 1
            most = max(most, now)
        inside.append(getattr(env.db._local, "c", None) is not None)
        time.sleep(0.02)
        with mu:
            now -= 1
        return real(*a, **k)
    monkeypatch.setattr(A.hashlib, "scrypt", slow)
    t = env.login("boss")
    together(*[lambda: env.auth.login("nobody", new_pw(), "")] * 12)
    env.auth.unlock(t, env.pw["boss"])
    env.auth.create_user(env.boss, "new", "새", "viewer", new_pw())
    env.auth.reset_password(env.boss, env.kim["id"], new_pw())
    env.auth.change_password(env.boss, env.pw["boss"], new_pw(), t)
    assert 1 < most <= A.HASHES_AT_ONCE and len(inside) == 18 and not any(inside)


# ---------------------------------------------------------------- 로그인
def test_login(env, clock):
    token, user = env.auth.login("  KIM ", env.pw["kim"], "10.0.0.7")
    assert user == {"id": env.kim["id"], "username": "kim", "name": "김작성", "role": "editor", "state": "on", "must_change": False}
    assert env.auth.session(token) == user and len(token) >= 43
    s = env.db.q1("SELECT * FROM sessions")
    assert s["token_hash"] == A.hashlib.sha256(token.encode()).hexdigest()
    [a] = env.audit("login")
    assert (a["user_id"], a["username"], a["ip"]) == (env.kim["id"], "kim", "10.0.0.7")
    assert env.auth.login("kim", env.pw["kim"], "")[0] != token


def test_one_text_and_same_work_for_every_failure(env, monkeypatch):
    env.add("off", "중지", "viewer", env.boss)
    off = env.db.q1("SELECT id FROM users WHERE username='off'")["id"]
    env.auth.update_user(env.boss, off, None, None, False)
    env.add("locked", "잠김", "viewer", env.boss)
    env.wrong("locked", 5)
    work, real = [], A.hashlib.scrypt
    monkeypatch.setattr(A.hashlib, "scrypt", lambda *a, **k: (work.append((k["n"], k["r"], k["p"])), real(*a, **k))[1])
    seen = [fails(env.auth.login, *a, "") for a in (
        ("nobody", new_pw()), ("kim", new_pw()), ("locked", env.pw["locked"]), ("locked", new_pw()), ("off", env.pw["off"]),
        ("bad id!", new_pw()), (None, new_pw()), ("x" * 100_000, new_pw()), ("a\0b", new_pw()), ("\ud800", "\ud800" * 9))]
    assert len({(e.code, str(e)) for e in seen}) == 1 and seen[0].code == "login"
    assert "맞지 않" in str(seen[0]) and "잠" in str(seen[0])
    assert work == [A.COST] * len(seen)
    assert env.db.q("SELECT * FROM sessions") == []


def test_failure_is_recorded_without_what_was_typed(env):
    typed = new_pw()
    assert code(env.auth.login, typed, "", "10.0.0.9") == "login"
    env.wrong("KIM")
    a, b = env.audit("login.fail")
    assert (a["user_id"], a["username"], a["label"], a["ip"]) == (None, None, "없는 아이디", "10.0.0.9")
    assert (b["user_id"], b["label"]) == (env.kim["id"], "kim")
    assert env.row(env.kim)["fail_count"] == 1                      # 거부해도 남음


def test_lock(env, clock):
    env.wrong(n=4)
    env.login("kim")                                                # 맞으면 처음부터 다시 셈
    env.wrong(n=4)
    assert env.row(env.kim)["locked_until"] is None
    env.wrong()
    until = env.row(env.kim)["locked_until"]
    assert until and "잠김" in env.audit("login.fail")[-1]["detail"]
    clock.go(minutes=9, seconds=59)
    assert code(env.auth.login, "kim", env.pw["kim"], "") == "login"
    env.wrong(n=6)
    assert env.row(env.kim)["locked_until"] == until                # 늘어나지 않음
    clock.go(seconds=1)
    env.wrong(n=4)                                                  # 풀린 뒤에도 다섯 번
    assert env.login("kim")
    assert (env.row(env.kim)["fail_count"], env.row(env.kim)["locked_until"]) == (0, None)


@pytest.mark.parametrize("before", [0, 1])
def test_parallel_wrong_logins_lock_at_the_limit(env, before):
    env.wrong(n=before)
    together(*[lambda: env.auth.login("kim", new_pw(), "")] * (5 - before - 1))
    assert (env.row(env.kim)["fail_count"], env.row(env.kim)["locked_until"]) == (4, None)
    together(*[lambda: env.auth.login("kim", new_pw(), "")] * 8)
    details = [a["detail"] for a in env.audit("login.fail")]
    assert env.row(env.kim)["locked_until"] and len(details) == 12
    assert [i for i, d in enumerate(details, 1) if "분 잠김" in d] == [5] and len(set(details[5:])) == 1


def test_password_changed_while_checking(env, monkeypatch):
    """확인하는 사이 비밀번호가 바뀌면 새 것으로 다시 확인 — 옛 비밀번호로 들어오지 못하게."""
    fresh, real, once = new_pw(), A.hashlib.scrypt, []

    def slow(*a, **k):
        if not once:
            once.append(1)
            env.auth.reset_password(env.boss, env.kim["id"], fresh)
        return real(*a, **k)
    monkeypatch.setattr(A.hashlib, "scrypt", slow)
    assert code(env.auth.login, "kim", env.pw["kim"], "") == "login"
    assert env.auth.login("kim", fresh, "")[1]["must_change"] is True


def test_stopped_while_checking(env, monkeypatch):
    real = A.hashlib.scrypt

    def slow(*a, **k):
        env.auth.update_user(env.boss, env.kim["id"], None, None, False)
        return real(*a, **k)
    monkeypatch.setattr(A.hashlib, "scrypt", slow)
    assert code(env.auth.login, "kim", env.pw["kim"], "") == "login"
    assert env.db.q("SELECT * FROM sessions") == [] and env.audit("login") == []


# ---------------------------------------------------------------- 세션
def test_session_unknown(env):
    for t in (None, "", "x", 3, "\ud800", secrets.token_urlsafe(32)):
        assert env.auth.session(t) is None and env.auth.is_unlocked(t) is False
        env.auth.logout(t)
    assert env.audit("logout") == []


def test_session_expires_without_use(env, clock):
    t, idle = env.login("kim"), env.login("kim")
    for _ in range(5):
        clock.go(hours=5)
        assert env.auth.session(t)
    assert env.auth.session(idle) is None
    clock.go(hours=12)
    assert env.auth.session(t) is None
    env.login("boss")                                               # 로그인할 때 지난 것을 치움
    assert [r["user_id"] for r in env.db.q("SELECT user_id FROM sessions")] == [env.boss["id"]]


def test_idle_requests_do_not_extend_the_login(env, clock):
    """프로그램이 저절로 묻는 것 (idle) 은 로그인을 늘리지 않음 — 살아 있는 로그인이어야 함은 같음."""
    t = env.login("kim")
    row = lambda: env.db.q1("SELECT last_seen, expires_at FROM sessions")  # noqa: E731
    first = dict(row())
    clock.go(hours=11)
    assert env.auth.session(t, idle=True)["id"] == env.kim["id"] and dict(row()) == first
    assert env.auth.session(t) and dict(row()) != first             # 사람이 하면 다시 12시간
    clock.go(hours=11, minutes=59)
    assert env.auth.session(t, idle=True)
    clock.go(minutes=1)
    assert env.auth.session(t, idle=True) is None and env.auth.session(t) is None and env.auth.session("x", idle=True) is None


def test_last_seen_moves_at_most_every_five_minutes(env, clock):
    t = env.login("kim")
    seen = lambda: env.db.q1("SELECT last_seen s FROM sessions")["s"]  # noqa: E731
    first = seen()
    clock.go(minutes=4, seconds=59)
    env.auth.session(t)
    assert seen() == first
    clock.go(seconds=1)
    env.auth.session(t)
    assert seen() > first


@pytest.mark.parametrize("sql", ["SELECT 1", "UPDATE users SET name=name", "DELETE FROM sessions", "UPDATE sessions SET admin_until=NULL"])
def test_session_does_not_wait_for_a_save(env, clock, sql):
    t = env.login("kim")
    clock.go(minutes=6)
    with env.db.tx() as c, ThreadPoolExecutor(1) as ex:             # 저장 중 (그 세션의 줄까지 쥐고 있어도)
        c.execute(sql)
        assert ex.submit(env.auth.session, t).result(timeout=5)["id"] == env.kim["id"]


def test_login_does_not_wait_for_a_save(env, clock, monkeypatch):
    """긴 저장이 저장 잠금을 쥐고 있어도 로그인 · 거부가 바로 끝남 (지난 세션 치우기 · 새 세기의 해시까지)."""
    env.login("kim")
    clock.go(hours=13)
    with env.db.tx() as c, ThreadPoolExecutor(1) as ex:
        c.execute("DELETE FROM sessions")                           # 저장이 그 세션의 줄을 쥐고 있어도
        monkeypatch.setattr(A, "COST", (2 ** 5, 8, 1))
        token = ex.submit(env.login, "kim").result(timeout=5)
        ex.submit(env.wrong).result(timeout=5)
        assert ex.submit(code, env.auth.login, "nobody", new_pw(), "").result(timeout=5) == "login"
        assert ex.submit(env.auth.session, token).result(timeout=5)["id"] == env.kim["id"]
    assert env.row(env.kim)["pw_hash"].startswith("scrypt$32$") and env.row(env.kim)["fail_count"] == 1


@pytest.mark.parametrize("what", ["stop", "reset", "role"])
@pytest.mark.parametrize("first", ["login", "admin"])
def test_login_crossing_an_admin_change(env, monkeypatch, first, what):
    """로그인과 중지 · 초기화 · 권한 변경이 DB 묶음 안에서 겹침 — 뒤의 것이 앞의 것을 기다렸다가 그 결과를 봄."""
    uid, fresh, real = env.kim["id"], new_pw(), Auth._audit
    change = {"stop": lambda: env.auth.update_user(env.boss, uid, None, None, False), "reset": lambda: env.auth.reset_password(env.boss, uid, fresh),
              "role": lambda: env.auth.update_user(env.boss, uid, None, "viewer", None)}[what]
    held, go = threading.Event(), threading.Event()

    def audit(self, c, user, action, *a, **k):
        real(self, c, user, action, *a, **k)
        if (action == "login") == (first == "login") and not held.is_set():      # 먼저 온 쪽을 COMMIT 바로 앞에서 세움
            held.set()
            assert go.wait(10)

    def login():
        try:
            return env.auth.login("kim", env.pw["kim"], "")
        except AuthError as e:
            return e
    monkeypatch.setattr(Auth, "_audit", audit)
    with ThreadPoolExecutor(2) as ex:
        a = ex.submit(login if first == "login" else change)
        assert held.wait(10)
        b = ex.submit(change if first == "login" else login)
        time.sleep(0.3)
        assert not b.done()
        go.set()
        got = (a if first == "login" else b).result(10)
        (b if first == "login" else a).result(10)
    if first == "admin" and what != "role":
        assert isinstance(got, AuthError) and got.code == "login"
        assert env.db.q("SELECT * FROM sessions") == [] and len(env.audit("login.fail")) == 1 and env.audit("login") == []
        return
    token, user = got
    assert user["role"] == ("viewer" if (first, what) == ("admin", "role") else "editor") and len(env.audit("login")) == 1
    now = env.auth.session(token)
    assert now["role"] == "viewer" if what == "role" else now is None            # 먼저 만든 세션도 중지 · 초기화가 끝냄


def test_login_and_unlock_failures_at_once_are_all_counted(env, monkeypatch):
    """저장 잠금 밖의 로그인과 잠금 안의 관리자 화면이 겹쳐도 틀린 횟수가 빠지지 않음."""
    token, real = env.login("boss"), Auth._judge

    def slow(self, *a, **k):
        time.sleep(0.05)
        return real(self, *a, **k)
    monkeypatch.setattr(Auth, "_judge", slow)
    together(*[lambda: env.auth.login("boss", new_pw(), ""), lambda: env.auth.unlock(token, new_pw())] * 2)
    assert env.row(env.boss)["fail_count"] == 4


def test_logout_does_not_wait_for_a_save(env):
    token = env.login("kim")
    with env.db.tx(), ThreadPoolExecutor(1) as ex:
        ex.submit(env.auth.logout, token).result(timeout=5)
        assert ex.submit(env.auth.session, token).result(timeout=5) is None


def test_logout_twice_at_once_is_recorded_once(env, monkeypatch):
    token, real = env.login("kim"), Auth._open

    def slow(self, t):                                              # 모두 세션을 본 뒤에 지우게
        r = real(self, t)
        time.sleep(0.2)
        return r
    monkeypatch.setattr(Auth, "_open", slow)
    together(*[lambda: env.auth.logout(token)] * 6)
    assert len(env.audit("logout")) == 1 and env.db.q("SELECT * FROM sessions") == []


def test_logout(env):
    t, other = env.login("kim"), env.login("kim")
    env.auth.logout(t)
    env.auth.logout(t)
    assert env.auth.session(t) is None and env.auth.session(other)
    assert [a["user_id"] for a in env.audit("logout")] == [env.kim["id"]]


# ---------------------------------------------------------------- 내 비밀번호
def test_change_password(env):
    t, other, fresh = env.login("kim"), env.login("kim"), new_pw()
    env.auth.reset_password(env.boss, env.boss["id"], new_pw())     # 남의 일은 상관없음
    env.auth.change_password(env.kim, env.pw["kim"], fresh, t)
    assert env.auth.session(t) and env.auth.session(other) is None
    env.wrong()
    assert code(env.auth.login, "kim", env.pw["kim"], "") == "login"
    assert env.auth.login("kim", fresh, "")
    assert [a["user_id"] for a in env.audit("user.change_password")] == [env.kim["id"]]


def test_change_password_refused(env):
    t, boss = env.login("kim"), env.login("boss")
    pw = env.pw["kim"]
    for new in ("short", "x" * 201, "kim", pw):
        assert code(env.auth.change_password, env.kim, pw, new, t) == "invalid"
    for bad in (None, "nope", boss):                                # 로그인이 끝났거나 남의 것
        assert code(env.auth.change_password, env.kim, pw, new_pw(), bad) == "login"
    assert env.login("kim") and env.audit("login.fail") == []


def test_reset_password(env):
    env.wrong(n=5)
    t = env.login("boss")
    fresh = new_pw()
    env.auth.reset_password(env.boss, env.kim["id"], fresh)
    kim, user = env.auth.login("kim", fresh, "")                    # 잠긴 것도 풀림
    assert user["must_change"] is True and env.auth.session(kim)["must_change"] is True
    env.auth.change_password(user, fresh, new_pw(), kim)
    assert env.auth.session(kim)["must_change"] is False
    env.auth.reset_password(env.boss, env.kim["id"], new_pw())
    assert env.auth.session(kim) is None and env.auth.session(t)
    a = env.audit("user.reset_password")[0]
    assert (a["user_id"], a["coll"], a["rec_id"], a["label"]) == (env.boss["id"], "users", str(env.kim["id"]), "김작성 (kim)")


# ---------------------------------------------------------------- 관리자 화면
def test_unlock(env, clock):
    t, other = env.login("boss"), env.login("boss")
    assert env.auth.is_unlocked(t) is False
    env.auth.unlock(t, env.pw["boss"])
    assert env.auth.is_unlocked(t) is True and env.auth.is_unlocked(other) is False
    clock.go(minutes=9, seconds=59)
    env.auth.session(t)
    assert env.auth.is_unlocked(t) is True
    clock.go(seconds=1)
    assert env.auth.is_unlocked(t) is False
    assert env.audit("login")[-1]["label"] == "관리자 화면"


def test_unlock_is_for_admins(env):
    kim, two = env.login("kim"), env.add("two", "둘", "admin", env.boss)
    assert code(env.auth.unlock, kim, env.pw["kim"]) == "forbidden"
    assert code(env.auth.unlock, "nope", env.pw["boss"]) == "login"
    t = env.login("two")
    env.auth.unlock(t, env.pw["two"])
    env.auth.update_user(env.boss, two["id"], None, "editor", None)
    assert env.auth.is_unlocked(t) is False and env.auth.session(t)["role"] == "editor"      # 다음 요청부터


def test_role_change_closes_the_admin_screen(env):
    """관리자에서 뺐다가 10분 안에 다시 넣어도 닫혀 있음."""
    two = env.add("two", "둘", "admin", env.boss)
    ts, boss = [env.login("two") for _ in range(2)], env.login("boss")
    for t in ts:
        env.auth.unlock(t, env.pw["two"])
    env.auth.unlock(boss, env.pw["boss"])
    env.auth.update_user(env.boss, two["id"], "새이름", None, None)
    assert env.auth.is_unlocked(ts[0])                              # 이름만 바꾼 것은 상관없음
    for role in ("editor", "admin"):
        env.auth.update_user(env.boss, two["id"], None, role, None)
    assert [env.auth.is_unlocked(t) for t in ts] == [False] * 2 and env.auth.session(ts[0])["role"] == "admin"
    assert env.auth.is_unlocked(boss)


def test_every_password_check_counts_to_one_lock(env):
    t = env.login("boss")
    env.wrong("boss", 2)
    said = {str(fails(env.auth.unlock, t, new_pw())), str(fails(env.auth.change_password, env.boss, new_pw(), new_pw(), t))}
    assert env.row(env.boss)["fail_count"] == 4
    e = fails(env.auth.unlock, t, new_pw())
    assert e.code == "invalid" and env.row(env.boss)["locked_until"]
    said |= {str(e), str(fails(env.auth.unlock, t, env.pw["boss"])),
             str(fails(env.auth.change_password, env.boss, env.pw["boss"], new_pw(), t))}
    assert len(said) == 1
    assert code(env.auth.login, "boss", env.pw["boss"], "") == "login"
    assert env.auth.session(t) and not env.auth.is_unlocked(t)


# ---------------------------------------------------------------- 사용자
def test_create_and_list(env):
    pw = new_pw()
    u = env.auth.create_user(env.boss, " 이.순신_1-a ", "  이순신 ", "viewer", pw)
    assert u == {"id": u["id"], "username": "이.순신_1-a", "name": "이순신", "role": "viewer", "state": "on", "must_change": True}
    assert env.auth.login("이.순신_1-A", pw, "")[1] == u
    assert u in env.auth.list_users() and len(env.auth.list_users()) == 3
    assert all(set(x) == set(u) for x in env.auth.list_users())
    first, *_, last = env.audit("user.create")
    assert (first["user_id"], first["name"]) == (None, "서버")
    assert (last["user_id"], last["label"], last["detail"]) == (env.boss["id"], "이순신 (이.순신_1-a)", {"role": "viewer"})


@pytest.mark.parametrize("bad", [
    {"username": "a"}, {"username": "a" * 41}, {"username": "a b"}, {"username": "a\nb"}, {"username": "ab\n@"}, {"username": "Ünal"},
    {"username": "\u212aim"}, {"username": None}, {"username": "KIM"}, {"name": " "}, {"name": None}, {"name": "가" * 101}, {"name": "a\0b"},
    {"name": "\ud800"}, {"role": "owner"}, {"role": None}, {"role": ["admin"]}])
def test_create_refused(env, bad):
    a = {"username": "new", "name": "새", "role": "viewer", "password": new_pw(), **bad}
    assert code(env.auth.create_user, env.boss, a["username"], a["name"], a["role"], a["password"]) == "invalid"
    assert len(env.auth.list_users()) == 2


def test_same_name_created_at_once(env):
    got = together(*[lambda n=n: env.auth.create_user(env.boss, n, "새", "viewer", new_pw()) for n in ("new", "NEW", "New")])
    assert sorted(getattr(g, "code", "") for g in got) == ["", "invalid", "invalid"]


def test_update(env):
    t = env.login("kim")
    uid = env.kim["id"]
    assert env.auth.update_user(env.boss, uid, " 김새이름 ", "viewer", True) == {**env.kim, "name": "김새이름", "role": "viewer"}
    assert env.auth.session(t)["role"] == "viewer"
    env.auth.update_user(env.boss, uid, "김새이름", None, None)      # 바뀐 것이 없으면 이력도 없음
    [a] = env.audit("user.update")
    assert a["detail"] == {"name": ["김작성", "김새이름"], "role": ["editor", "viewer"]} and a["user_id"] == env.boss["id"]
    for bad in ((" ", None, None), (None, "owner", None), (None, None, "false")):
        assert code(env.auth.update_user, env.boss, uid, *bad) == "invalid"
    assert code(env.auth.update_user, env.boss, 999, "x", None, None) == "invalid"
    assert code(env.auth.reset_password, env.boss, 999, new_pw()) == "invalid"


def test_stop_ends_every_session(env):
    ts = [env.login("kim") for _ in range(3)]
    env.auth.update_user(env.boss, env.kim["id"], None, None, False)
    assert [env.auth.session(t) for t in ts] == [None] * 3 and env.db.q("SELECT * FROM sessions") == []
    env.auth.update_user(env.boss, env.kim["id"], None, None, True)
    assert env.auth.session(ts[0]) is None and env.login("kim")


def test_session_of_a_stopped_user(env):
    """세션 줄이 남아 있어도 중지된 사용자는 들어올 수 없음."""
    t = env.login("boss")
    env.auth.unlock(t, env.pw["boss"])
    with env.db.tx() as c:
        c.execute("UPDATE users SET state='off' WHERE id=?", (env.boss["id"],))
    assert env.auth.session(t) is None and not env.auth.is_unlocked(t)
    assert code(env.auth.unlock, t, env.pw["boss"]) == "login"


def test_only_active_admins(env):
    two = env.add("two", "둘", "admin", env.boss)
    off = env.add("off", "셋", "admin", env.boss)
    env.auth.update_user(env.boss, two["id"], None, "editor", None)
    env.auth.update_user(env.boss, off["id"], None, None, False)
    uid = env.kim["id"]
    forged = ({"id": None, "username": "", "name": "서버", "role": "admin", "state": "on"}, None, {}, "SYSTEM", repr(SYSTEM))
    for by in (env.kim, two, off, *forged):                         # two · off 는 관리자이던 때의 값
        assert code(env.auth.create_user, by, "new", "새", "admin", new_pw()) == "forbidden"
        assert code(env.auth.update_user, by, uid, None, "admin", None) == "forbidden"
        assert code(env.auth.reset_password, by, uid, new_pw()) == "forbidden"
    assert env.auth.session(env.login("kim"))["role"] == "editor"


@pytest.mark.parametrize("what", ["create", "reset"])
def test_admin_demoted_while_hashing(env, monkeypatch, what):
    """해시하는 사이 관리자가 아니게 되면 저장 묶음 안에서 거부."""
    two, real = env.add("two", "둘", "admin", env.boss), A.hashlib.scrypt

    def slow(*a, **k):
        env.auth.update_user(env.boss, two["id"], None, "viewer", None)
        return real(*a, **k)
    monkeypatch.setattr(A.hashlib, "scrypt", slow)
    if what == "create":
        assert code(env.auth.create_user, two, "new", "새", "admin", new_pw()) == "forbidden"
        assert len(env.auth.list_users()) == 3
    else:
        old = env.row(env.kim)["pw_hash"]
        assert code(env.auth.reset_password, two, env.kim["id"], new_pw()) == "forbidden"
        assert env.row(env.kim)["pw_hash"] == old


def test_last_admin_stays(env):
    uid = env.boss["id"]
    for by in (env.boss, SYSTEM):
        assert code(env.auth.update_user, by, uid, None, "editor", None) == "invalid"
        assert code(env.auth.update_user, by, uid, None, None, False) == "invalid"
    two = env.add("two", "둘", "admin", env.boss)
    env.auth.update_user(env.boss, two["id"], None, None, False)
    assert code(env.auth.update_user, env.boss, uid, None, "viewer", None) == "invalid"      # 중지된 관리자는 세지 않음
    env.auth.update_user(env.boss, uid, "이름만", None, None)
    assert env.row(env.boss)["role"] == "admin" and env.row(env.boss)["state"] == "on"


@pytest.mark.parametrize("change", [("editor", None), (None, False)])
def test_two_admins_remove_each_other(env, change):
    two = env.add("two", "둘", "admin", env.boss)
    for _ in range(5):
        got = together(lambda: env.auth.update_user(env.boss, two["id"], None, *change),
                       lambda: env.auth.update_user(two, env.boss["id"], None, *change))
        assert sorted(getattr(g, "code", "") for g in got) == ["", "forbidden"]
        assert env.db.q1("SELECT COUNT(*) n FROM users WHERE role='admin' AND state='on'")["n"] == 1
        for u in (env.boss, two):
            env.auth.update_user(SYSTEM, u["id"], None, "admin", True)


# ---------------------------------------------------------------- 저장
def test_writer_uses_the_user_of_now(env, tmp_path):
    uid = env.kim["id"]
    w = server(env.db, tmp_path, lambda c: env.auth.load_user(c, uid))
    save = lambda n, **kw: w.sync([put("issues", f"i{n}", 0, title="t")], **kw)["results"][0]  # noqa: E731
    assert save(1)["ok"] and env.db.q1("SELECT updated_by u FROM records")["u"] == "김작성"
    env.auth.update_user(env.boss, uid, None, "viewer", None)
    assert save(2)["error"] == "forbidden"
    env.auth.update_user(env.boss, uid, None, "editor", False)
    assert (save(3)["error"], save(3)["message"]) == ("forbidden", STOPPED)
    with pytest.raises(AttachRefused, match="중지"):
        w.sync([], files=FileOps(put=[att("f1")]))
    with env.db.tx() as c:
        got = env.auth.load_user(c, 999)
    assert got["state"] != "on" and set(got) >= {"id", "username", "name", "role", "state"}
    w = server(env.db, tmp_path, lambda c: env.auth.load_user(c, 999))
    assert save(4)["error"] == "forbidden" and env.db.q1("SELECT COUNT(*) n FROM records")["n"] == 1


def test_stop_reaches_a_save_already_waiting(env, pg_url, tmp_path):
    """요청은 중지되기 전에 왔지만 저장 차례는 뒤 — 거부됨."""
    t, uid, other = env.login("kim"), env.kim["id"], PostgresDB(pg_url)
    waiting = threading.Event()
    w = server(other, tmp_path, lambda c: env.auth.load_user(c, uid))

    def save():
        assert env.auth.session(t)
        waiting.set()
        return w.sync([put("issues", "i1", 0, title="t")])["results"][0]
    try:
        with ThreadPoolExecutor(1) as ex:
            with env.db.tx() as c:
                got = ex.submit(save)
                assert waiting.wait(5)
                time.sleep(0.2)                                     # 저장 잠금을 기다리게
                c.execute("UPDATE users SET state='off' WHERE id=?", (uid,))
            assert got.result(10)["message"] == STOPPED
    finally:
        other.close()


# ---------------------------------------------------------------- 비밀
def test_nothing_secret_is_kept_or_said(env, clock, caplog):
    caplog.set_level("DEBUG")
    used, said, tokens = [new_pw() for _ in range(6)], [], []

    def bad(fn, *a):
        e = fails(fn, *a)
        while e is not None:
            said.extend([str(e), repr(e), repr(vars(e))])
            e = e.__cause__ or e.__context__
    boss, kim = env.login("boss"), env.login("kim")
    bad(env.auth.login, "kim", used[0], "")
    bad(env.auth.login, used[0], used[1], "")                       # 아이디 칸에 비밀번호
    bad(env.auth.unlock, boss, used[1])
    bad(env.auth.change_password, env.kim, used[2], used[3], kim)
    bad(env.auth.create_user, env.boss, used[3], "새", "nope", used[3])
    env.auth.unlock(boss, env.pw["boss"])
    env.auth.change_password(env.kim, env.pw["kim"], used[4], kim)
    env.auth.reset_password(env.boss, env.kim["id"], used[5])
    tokens += [boss, kim, env.auth.login("kim", used[5], "")[0]]
    env.auth.logout(boss)
    names = [r["t"] for r in env.db.q("SELECT tablename t FROM pg_tables WHERE schemaname=current_schema()")]
    assert {"users", "sessions", "audit"} <= set(names)
    dump = {t: str(env.db.q(f"SELECT * FROM {t}")) for t in names}
    said += [caplog.text, repr(env.auth), repr(SYSTEM), *dump.values()]
    text = "\n".join(said)
    assert [s for s in (*used, *env.pw.values(), *tokens) if s in text] == []
    hashes = [r["pw_hash"] for r in env.db.q("SELECT pw_hash FROM users")] + [r["token_hash"] for r in env.db.q("SELECT token_hash FROM sessions")]
    rest = "\n".join(s for s in said if s not in (dump["users"], dump["sessions"]))
    assert hashes and [h for h in hashes if h in rest] == []


def test_short_tx(pg):
    """저장 잠금 없이 쓰는 짧은 묶음."""
    def write(v):
        with pg.short_tx() as c:
            c.execute("INSERT INTO meta(k,v) VALUES('t',?)", (v,))
    with pg.tx(), ThreadPoolExecutor(1) as ex:
        ex.submit(write, "1").result(timeout=5)
        with pytest.raises(RuntimeError), pg.short_tx():
            pass
    with pytest.raises(psycopg.IntegrityError):
        write("2")
    assert pg.get_meta("t") == "1"
