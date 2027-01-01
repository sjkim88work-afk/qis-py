"""서버 API (qis_server/app.py · routes.py · __main__.py) — 주소마다 확인하는 순서, 저장 · 읽기의 답, 한도, 오류 글."""
from __future__ import annotations

import asyncio
import gc
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_api_v1 import G, base_db
from test_writer_server import att, drop, fail_commit, live, put, tree

import qis_server.app as AP
import qis_server.auth as A
import qis_server.pg as PG
import qis_server.routes as R
from qis import __version__
from qis.api_v1 import NotFound, Query, route
from qis.domain import audit as AU
from qis_server import API
from qis_server.__main__ import main
from qis_server.auth import SYSTEM
from qis_server.pg import PostgresDB

from .test_pg import dump, load, ro

SECRET = "s3cr3t-Pw"
N1 = {"no": "NCR-2612-901", "issueDate": "2026-12-01", "title": "t"}
OPEN = {("GET", "/api/health"), ("POST", "/api/login")}


def new_pw() -> str:
    return "Pw-" + secrets.token_urlsafe(12)


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))


class Env:
    """boss (관리자) · kim · lee (작성자) · view (조회) 가 로그인해 있는 서버."""

    def __init__(self, db, d, client, app):
        self.db, self.dir, self.c, self.app, self.auth = db, d, client, app, app.state.server.auth
        self.pw, self.id, self.token = {}, {}, {}
        for name, role in (("boss", "admin"), ("kim", "editor"), ("lee", "editor"), ("view", "viewer")):
            self.add(name, role)

    def add(self, name, role, must_change=0):
        self.pw[name] = new_pw()
        self.id[name] = self.auth.create_user(SYSTEM, name, name.upper(), role, self.pw[name])["id"]
        with self.db.tx() as c:
            c.execute("UPDATE users SET must_change=? WHERE id=?", (must_change, self.id[name]))
        self.token[name] = self.auth.login(name, self.pw[name], "")[0]

    def head(self, who=None, **extra) -> dict:
        return {"X-QIS-Api": str(API), **({"Authorization": f"Bearer {self.token[who]}"} if who else {}), **extra}

    def ask(self, who, method, path, body=None, **kw):
        if body is not None:
            kw["content"] = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.c.request(method, path, headers=self.head(who, **kw.pop("headers", {})), **kw)

    def get(self, who, path):
        r = self.ask(who, "GET", path)
        assert r.status_code == 200, r.text
        return r.json()

    def sync(self, who, *changes, **kw):
        return self.ask(who, "POST", "/api/sync", {"request_id": secrets.token_hex(8), "changes": list(changes), **kw})

    def saved(self, who, *changes, **kw) -> dict:
        r = self.sync(who, *changes, **kw)
        assert r.status_code == 200 and all(x["ok"] for x in r.json()["results"]), r.text
        return r.json()

    def unlock(self, who="boss"):
        assert self.ask(who, "POST", "/api/admin/unlock", {"password": self.pw[who]}).status_code == 200


def serve_app(pg, d, **cfg):
    d.mkdir(exist_ok=True)
    return AP.create_app(pg, d, cfg)


@pytest.fixture()
def env(pg, tmp_path):
    app = serve_app(pg, tmp_path / "data")
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        yield Env(pg, tmp_path / "data", c, app)


def refused(r, status, code) -> str:
    """오류 답의 모양: 정해진 두 항목, 한국어 문장."""
    assert (r.status_code, r.json().get("error")) == (status, code), r.text
    assert set(r.json()) == {"error", "message"} and re.search("[가-힣]", r.json()["message"])
    return r.json()["message"]


def addresses(app) -> list:
    return sorted((m, r.path) for r in app.routes for m in r.methods)


def real(path) -> str:
    return path.replace("{uid}", "1").replace("{path:path}", "defects")


def asgi(app, method, path, headers, receive):
    """앱을 바로 부름 — 본문을 언제 읽는지 보려고. 돌려줌: (상태, 답)."""
    out = []

    async def send(m):
        out.append(m)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
             "raw_path": path.encode(), "query_string": b"", "root_path": "", "client": ("10.0.0.5", 1), "server": ("s", 80),
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    asyncio.run(app(scope, receive, send))
    return out[0]["status"], json.loads(b"".join(m.get("body", b"") for m in out[1:]))


# ---------------------------------------------------------------- 확인하는 순서
def test_addresses(env):
    assert addresses(env.app) == sorted([
        ("GET", "/api/health"), ("POST", "/api/login"), ("POST", "/api/logout"), ("POST", "/api/password"), ("GET", "/api/seq"),
        ("GET", "/api/changes"), ("POST", "/api/sync"), ("POST", "/api/files/get"), ("GET", "/api/audit"), ("GET", "/api/v1"),
        ("GET", "/api/v1/{path:path}"), ("POST", "/api/admin/unlock"), ("GET", "/api/admin/users"), ("POST", "/api/admin/users"),
        ("GET", "/api/admin/backup"), ("POST", "/api/admin/backup"),
        ("PATCH", "/api/admin/users/{uid}"), ("POST", "/api/admin/users/{uid}/password")])


def test_everything_needs_login(env):
    checked = 0
    for m, p in addresses(env.app):
        if (m, p) in OPEN:
            continue
        checked += 1
        for auth in ({}, {"Authorization": "Bearer x"}, {"Authorization": env.token["boss"]}, {"Authorization": f"Basic {env.token['boss']}"}):
            refused(env.ask(None, m, real(p), headers=auth), 401, "login")
    assert checked == 16


def test_order_of_checks(env):
    """판 → 로그인 → 비밀번호를 바꿔야 함 → 권한 → 관리자 화면 → 그다음에야 본문."""
    async def never():
        raise AssertionError("본문을 먼저 읽음")
    env.add("fresh", "admin", must_change=1)
    old = {"X-QIS-Api": str(API + 1), "Content-Length": str(10 ** 12)}
    for m, p in addresses(env.app):
        if (m, p) == ("GET", "/api/health"):
            continue
        at = lambda who, **h: asgi(env.app, m, real(p), {**env.head(who), "Content-Length": str(10 ** 12), **h}, never)  # noqa: B023, E731
        for h in (old, {"X-QIS-Api": ""}):
            st, b = asgi(env.app, m, real(p), h, never)
            assert (st, b["error"]) == (426, "old_client"), p
        if (m, p) in OPEN:
            continue
        st, b = at(None)
        assert (st, b["error"]) == (401, "login"), p
        if p not in ("/api/password", "/api/logout"):
            st, b = at("fresh")
            assert (st, b["error"]) == (403, "must_change"), p
        if p == "/api/sync" or p.startswith("/api/admin/"):
            st, b = at("view")
            assert (st, b["error"]) == (403, "forbidden"), p
        if p.startswith("/api/admin/"):
            assert at("kim")[1]["error"] == "forbidden", p
        if p.startswith("/api/admin/users"):
            st, b = at("boss")
            assert (st, b["error"]) == (403, "locked"), p


def test_old_client(env):
    for h in ({}, {"X-QIS-Api": "0"}, {"X-QIS-Api": "x"}):
        for m, p in (("GET", "/api/seq"), ("POST", "/api/login"), ("GET", "/api/none")):
            assert "업데이트" in refused(env.c.request(m, p, headers=h), 426, "old_client")
    assert env.c.get("/api/health").status_code == 200


def test_unknown_address_and_method(env):
    for p in ("/", "/docs", "/redoc", "/openapi.json", "/api", "/api/none", "/api/seq/", "/api/v1/none", "/api/admin/users/1/x"):
        refused(env.ask("boss", "GET", p), 404, "not_found")
    for m, p in (("DELETE", "/api/v1/defects"), ("GET", "/api/sync"), ("PUT", "/api/seq")):
        refused(env.ask("boss", m, p), 405, "method_not_allowed")


def test_head_is_checked_like_get(env):
    """HEAD 는 GET 주소로 감 — 같은 확인을 거치고, 본문 없이 같은 머리글."""
    for p in [real(p) for m, p in addresses(env.app) if m == "GET" and p != "/api/health"]:
        assert env.c.head(p).status_code == 426 and env.ask(None, "HEAD", p).status_code == 401, p
    assert env.ask("kim", "HEAD", "/api/admin/users").status_code == env.ask("boss", "HEAD", "/api/admin/users").status_code == 403
    assert env.ask("kim", "HEAD", "/api/audit").status_code == 403 and env.ask("kim", "HEAD", "/api/sync").status_code == 405
    h, g = (env.ask("kim", m, "/api/changes") for m in ("HEAD", "GET"))
    assert (h.status_code, h.content) == (200, b"") and h.headers["content-length"] == g.headers["content-length"]


def test_health(env, monkeypatch):
    with env.db.tx():
        r = env.c.get("/api/health")
    assert r.json() == {"ok": True, "version": __version__, "api": API}
    cut(env, monkeypatch)
    refused(env.c.get("/api/health"), 503, "unavailable")


# ---------------------------------------------------------------- 로그인
def test_login_password_logout(env):
    r = env.ask(None, "POST", "/api/login", {"username": "KIM", "password": env.pw["kim"]})
    assert r.json()["user"] == {"id": env.id["kim"], "username": "kim", "name": "KIM", "role": "editor", "state": "on", "must_change": False}
    env.token["again"] = r.json()["token"]
    fresh = new_pw()
    refused(env.ask("again", "POST", "/api/password", {"old": new_pw(), "new": fresh}), 400, "invalid")
    assert env.ask("again", "POST", "/api/password", {"old": env.pw["kim"], "new": fresh}).json() == {"ok": True}
    refused(env.ask("kim", "GET", "/api/seq"), 401, "login")                # 다른 세션은 끝남
    assert env.ask("again", "POST", "/api/logout").json() == {"ok": True}
    refused(env.ask("again", "GET", "/api/seq"), 401, "login")
    refused(env.ask(None, "POST", "/api/login", {"username": "kim", "password": env.pw["kim"]}), 401, "login")
    assert env.db.q1("SELECT ip FROM audit WHERE action='login.fail' ORDER BY id DESC")["ip"] == "10.0.0.5"


def test_must_change_opens_only_password_and_logout(env):
    env.add("fresh", "editor", must_change=1)
    refused(env.sync("fresh", put("issues", "i1", 0)), 403, "must_change")
    fresh = new_pw()
    assert env.ask("fresh", "POST", "/api/password", {"old": env.pw["fresh"], "new": fresh}).status_code == 200
    assert env.get("fresh", "/api/seq") == {"seq": 0, "db": env.db.db_id()}


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b'"x"', b"\xff", b'{"username":"\\ud800","password":"x"}', b"[" * 5000 + b"]" * 5000])
def test_bad_body(env, body):
    refused(env.ask(None, "POST", "/api/login", body), 400, "invalid")


def count_logins(env, monkeypatch) -> list:
    calls, real_login = [], env.auth.login

    def login(u, p, ip):
        calls.append(ip)
        return real_login(u, p, ip)
    monkeypatch.setattr(env.auth, "login", login)
    return calls


def test_login_limit_per_address(env, monkeypatch):
    calls = count_logins(env, monkeypatch)
    now = [1000.0]
    monkeypatch.setattr(env.app.state.server.tries, "clock", lambda: now[0])

    def go(name, pw):
        return env.ask(None, "POST", "/api/login", {"username": name, "password": pw})
    for i in range(20):
        assert go("kim", env.pw["kim"]).status_code == 200                  # 성공은 세지 않음
        refused(go(f"no{i}", "x"), 401, "login")
    refused(go("kim", env.pw["kim"]), 429, "too_many")
    assert len(calls) == 40
    now[0] += 601
    assert go("kim", env.pw["kim"]).status_code == 200
    tries = env.app.state.server.tries
    for i in range(tries.keep + 50):
        tries.failed(f"a{i}")
    assert len(tries.at) == tries.keep


@pytest.mark.parametrize(("proxies", "sent", "want"), [
    ([], "1.2.3.4", "10.0.0.5"), (["10.0.0.9"], "1.2.3.4", "10.0.0.5"), (["10.0.0.5"], "6.6.6.6, 1.2.3.4", "1.2.3.4"),
    (["10.0.0.0/24"], "1.2.3.4", "1.2.3.4"), (["10.0.0.5"], "", "10.0.0.5"), (["10.0.0.5"], "1.2.3.4, <x>", "10.0.0.5"),
    (["10.0.0.5"], "::ffff:1.2.3.4", "1.2.3.4")])
def test_address_of_the_client(pg, tmp_path, monkeypatch, proxies, sent, want):
    app = serve_app(pg, tmp_path / "data", trusted_proxies=proxies)
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        env = Env(pg, tmp_path / "data", c, app)
        calls = count_logins(env, monkeypatch)
        env.ask(None, "POST", "/api/login", {"username": "a", "password": "b"}, headers={"X-Forwarded-For": sent})
    assert calls == [want]


# ---------------------------------------------------------------- 저장
def test_two_people_same_record(env):
    env.saved("boss", put("issues", "i1", 0, title="처음"))
    assert env.saved("kim", put("issues", "i1", 1, title="김"))["seq"] == 2
    r = env.sync("lee", put("issues", "i1", 1, title="이"))
    x = r.json()["results"][0]
    assert r.status_code == 200 and (x["ok"], x["error"], x["rev"], x["data"]["title"]) == (False, "conflict", 2, "김")
    assert [json.loads(r["data"])["title"] for r in env.db.q("SELECT data FROM records")] == ["김"]
    assert env.db.q1("SELECT username u FROM audit WHERE coll='issues' ORDER BY id DESC LIMIT 1")["u"] == "kim"


def count_saves(monkeypatch, before=lambda: None) -> list:
    calls, real_sync = [], R.Writer.sync

    def sync(self, *a, **k):
        calls.append(1)
        before()
        return real_sync(self, *a, **k)
    monkeypatch.setattr(R.Writer, "sync", sync)
    return calls


def ncrs(env) -> list:
    return [json.loads(r["data"])["no"] for r in env.db.q("SELECT data FROM records WHERE coll='ncrs' ORDER BY seq")]


def test_same_request_id_returns_same_answer(env, monkeypatch):
    env.saved("kim", put("ncrs", "n1", 0, **N1))
    calls = count_saves(monkeypatch)
    body = {"request_id": "12345678", "changes": [put("ncrs", "n2", 0, **N1)]}
    a, b = (env.ask("lee", "POST", "/api/sync", body) for _ in range(2))
    assert a.status_code == 200 and a.content == b.content and len(calls) == 1
    x = a.json()["results"][0]
    assert x["ok"] and x["data"]["no"] != N1["no"] and ncrs(env) == [N1["no"], x["data"]["no"]]
    other = {**body, "changes": [put("ncrs", "n3", 0, **N1)]}
    refused(env.ask("lee", "POST", "/api/sync", other), 400, "invalid")     # 같은 번호로 다른 내용
    assert env.ask("kim", "POST", "/api/sync", other).status_code == 200     # 번호는 사용자마다 따로
    assert len(ncrs(env)) == 3
    env.auth.update_user(SYSTEM, env.id["lee"], None, "viewer", None)
    refused(env.ask("lee", "POST", "/api/sync", body), 403, "forbidden")    # 기억한 답도 지금의 권한으로


def test_same_request_id_at_once_runs_once(env, monkeypatch):
    gate = threading.Event()
    calls = count_saves(monkeypatch, lambda: gate.wait(10))
    body = {"request_id": "12345678", "changes": [put("ncrs", "n1", 0, **N1)]}
    with ThreadPoolExecutor(3) as ex:
        a, b = (ex.submit(env.ask, "kim", "POST", "/api/sync", body) for _ in range(2))
        time.sleep(0.3)
        refused(ex.submit(env.ask, "kim", "POST", "/api/sync", {**body, "changes": []}).result(5), 400, "invalid")
        assert not a.done() and not b.done()
        gate.set()
        a, b = a.result(10), b.result(10)
    assert a.status_code == 200 and a.content == b.content and calls == [1] and env.db.seq() == 1


def test_only_finished_answers_are_kept(env, monkeypatch):
    broken = [True]

    def maybe():
        if broken:
            broken.clear()
            raise psycopg.OperationalError(SECRET)
    calls = count_saves(monkeypatch, maybe)
    body = {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}
    assert SECRET not in refused(env.ask("kim", "POST", "/api/sync", body), 503, "unavailable")
    assert env.ask("kim", "POST", "/api/sync", body).json()["results"][0]["ok"] and len(calls) == 2


def test_kept_answers_are_bounded(env, monkeypatch):
    kept = env.app.state.server.answers
    for i in range(kept.keep + 3):
        kept.put((1, str(i)), b"d", b"x")
    assert len(kept.done) == kept.keep and (1, "0") not in kept.done
    monkeypatch.setattr(kept, "max_bytes", 1000)
    kept.put((1, "big"), b"d", b"x" * 5000)
    assert list(kept.done) == [(1, "big")]                                  # 방금 것은 커도 남김


@pytest.mark.parametrize("renumbered", [False, True])
def test_commit_done_but_answer_lost(env, renumbered):
    """COMMIT 은 됐는데 답을 잃음: 503. 다시 보내면 이미 같은 내용이라 저장됨으로, 번호가 새로 매겨졌으면 저장된 내용과 함께 conflict."""
    if renumbered:
        env.saved("lee", put("ncrs", "n0", 0, **N1))
    body = {"request_id": "12345678", "changes": [put("ncrs", "n1", 0, files=["fo1"], **N1)], "files": {"put": [att("fo1")]},
            "owners": [["ncrs", "n1"]]}
    fail_commit_pg(env.db)
    refused(env.ask("kim", "POST", "/api/sync", body), 503, "unavailable")
    before = dump(env.db.q)
    r = env.ask("kim", "POST", "/api/sync", body)
    x = r.json()["results"][0]
    assert r.status_code == 200 and x["rev"] == 1 and dump(env.db.q) == before and live(env.dir, "fo1")
    assert len(ncrs(env)) == 1 + renumbered == len(set(ncrs(env)))
    if renumbered:
        assert x["error"] == "conflict" and x["data"]["no"] == ncrs(env)[1]
    else:
        assert x["ok"] and r.json()["files"]["saved"]


def fail_commit_pg(db) -> None:
    """다음 저장의 COMMIT 은 되고 응답만 잃음 (psycopg 의 오류로)."""
    fail_commit(db, really=True)
    bundle, tx = db.tx, type(db).tx

    def once(**kw):
        db.tx = lambda **k: tx(db, **k)
        t = bundle(**kw)

        class Lost:
            def __enter__(self):
                return t.__enter__()

            def __exit__(self, *a):
                try:
                    return t.__exit__(*a)
                except sqlite3.OperationalError:
                    raise psycopg.OperationalError(SECRET) from None
        return Lost()
    db.tx = once


def test_role_change_applies_at_once(env, monkeypatch):
    env.saved("kim", put("issues", "i1", 0, title="x"))
    done = []

    def demote():
        if not done:
            done.append(1)
            env.auth.update_user(SYSTEM, env.id["kim"], None, "viewer", None)
    count_saves(monkeypatch, demote)
    r = env.sync("kim", put("issues", "i1", 1, title="y"))                  # 확인을 지난 뒤 바뀜
    assert r.status_code == 200 and r.json()["results"][0]["error"] == "forbidden"
    refused(env.sync("kim", put("issues", "i1", 1, title="y")), 403, "forbidden")
    assert env.db.seq() == 1


def test_stopped_user(env, monkeypatch):
    done = []

    def stop():
        if not done:
            done.append(1)
            env.auth.update_user(SYSTEM, env.id["kim"], None, None, False)
    count_saves(monkeypatch, stop)
    assert env.sync("kim", put("issues", "i1", 0, title="x")).json()["results"][0]["error"] == "forbidden"
    for m, p in (("GET", "/api/seq"), ("GET", "/api/changes"), ("POST", "/api/sync")):
        refused(env.ask("kim", m, p), 401, "login")
    assert env.db.seq() == 0


def upload(env, who, method, path, body, during):
    """본문의 앞부분을 보내고, during() 뒤에 나머지를 보냄."""
    raw = json.dumps(body).encode()
    parts = [raw[:5], raw[5:]]

    async def receive():
        if len(parts) == 1:
            during()
        return {"type": "http.request", "body": parts.pop(0), "more_body": bool(parts)}
    return asgi(env.app, method, path, {**env.head(who), "Content-Length": str(len(raw))}, receive)


ENDS = {"초기화": lambda e, who: e.auth.reset_password(SYSTEM, e.id[who], new_pw()), "로그아웃": lambda e, who: e.auth.logout(e.token[who]),
        "중지": lambda e, who: e.auth.update_user(SYSTEM, e.id[who], None, None, False)}


@pytest.mark.parametrize("end", ENDS)
def test_session_ending_during_the_upload(env, end):
    env.add("root", "admin")
    env.unlock()
    body = {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}
    st, b = upload(env, "kim", "POST", "/api/sync", body, lambda: ENDS[end](env, "kim"))
    assert (st, b["error"]) == (401, "login") and env.db.seq() == 0
    new = {"username": "park", "name": "박", "role": "admin", "password": new_pw()}
    st, b = upload(env, "boss", "POST", "/api/admin/users", new, lambda: ENDS[end](env, "boss"))
    assert (st, b["error"]) == (401, "login") and not env.db.q1("SELECT 1 x FROM users WHERE username='park'")


def test_kept_answer_is_not_for_an_ended_session(env):
    body = {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}
    assert env.ask("kim", "POST", "/api/sync", body).status_code == 200
    assert upload(env, "kim", "POST", "/api/sync", body, lambda: env.auth.logout(env.token["kim"]))[0] == 401


def test_rights_changing_during_the_upload(env):
    env.unlock()

    def sql(s):
        with env.db.tx() as c:
            c.execute(s)
    new = {"username": "park", "name": "박", "role": "admin", "password": new_pw()}
    st, b = upload(env, "boss", "POST", "/api/admin/users", new, lambda: sql("UPDATE sessions SET admin_until='2026-01-01T00:00:00.000Z'"))
    assert (st, b["error"]) == (403, "locked") and not env.db.q1("SELECT 1 x FROM users WHERE username='park'")
    body = {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}
    st, b = upload(env, "kim", "POST", "/api/sync", body, lambda: sql("UPDATE users SET must_change=1"))
    assert (st, b["error"]) == (403, "must_change") and env.db.seq() == 0


def test_viewer_cannot_send_files(env):
    before = dump(env.db.q)
    refused(env.sync("view", files={"put": [att("fo1")]}), 403, "forbidden")
    assert dump(env.db.q) == before and not (env.dir / "files").exists()


def test_attachment_refused_saves_nothing(env):
    env.saved("kim", put("issues", "i0", 0, title="x"))
    before = dump(env.db.q)
    r = env.sync("kim", put("issues", "i1", 0, title="x", files=["fo1", "fo2"]), owners=[["issues", "i1"]],
                 files={"put": [att("fo2"), att("fo1", "A" * (30 * 2 ** 20))]})
    assert "30MB" in refused(r, 400, "attach_refused")
    assert dump(env.db.q) == before and tree(env.dir) == []


def test_owners_and_guard_reach_the_writer(env):
    """[coll, id] 목록을 저장 코드가 비교하는 튜플로."""
    env.saved("lee", put("issues", "i1", 0, title="x"))
    old, new = put("issues", "i1", 0, title="낡음"), put("issues", "i2", 0, title="새것")
    r = env.sync("kim", old, new, files={"put": [att("fo1")], "drop": [], "replace": []}, owners=[["issues", "i1"]], guard=[]).json()
    assert [x.get("error", "") for x in r["results"]] == ["conflict", ""] and r["files"] == {"saved": False, "trash_failed": []}
    r = env.sync("kim", old, put("issues", "i3", 0, title="z"), guard=[["issues", "i1"]]).json()
    assert [x["error"] for x in r["results"]] == ["conflict", "linked"]
    r = env.saved("kim", put("issues", "i2", 1, title="새것", files=["fo1"]), files={"put": [att("fo1")]}, owners=[["issues", "i2"]])
    assert r["files"]["saved"] and live(env.dir, "fo1")


OK = put("issues", "i1", 0, title="x")
F = att("fo1")


def but(d, **kw) -> dict:
    return {**d, **kw}


def without(d, k) -> dict:
    return {a: b for a, b in d.items() if a != k}


BAD = {
    "번호 없음": {"request_id": None}, "번호가 글자 아님": {"request_id": 12345678}, "번호 짧음": {"request_id": "1234567"}, "번호 김": {"request_id": "1" * 101},
    "changes 없음": {"changes": None}, "changes 가 객체": {"changes": {}}, "changes 많음": {"changes": [OK] * 1001}, "줄이 글자": {"changes": ["x"]},
    "모르는 종류": {"changes": [but(OK, coll="users")]}, "종류가 목록": {"changes": [but(OK, coll=["issues"])]}, "종류 없음": {"changes": [without(OK, "coll")]},
    "id 가 숫자": {"changes": [but(OK, id=1)]}, "id 빔": {"changes": [but(OK, id="")]}, "id 김": {"changes": [but(OK, id="a" * 201)]},
    "id 에 NUL": {"changes": [but(OK, id="a\0")]}, "id 끝에 줄바꿈": {"changes": [but(OK, id="i1\n")]},
    "owners 끝에 줄바꿈": {"owners": [["issues", "i1\n"]]}, "첨부 id 끝에 줄바꿈": {"files": {"put": [but(F, id="fo1\n")]}},
    "drop 끝에 줄바꿈": {"files": {"drop": ["fo1\n"]}}, "replace 끝에 줄바꿈": {"files": {"put": [F], "replace": ["fo1\n"]}}, "내용이 목록": {"changes": [but(OK, data=[])]}, "내용이 글자": {"changes": [but(OK, data="{}")]},
    "내용 없음 (삭제로 보면 안 됨)": {"changes": [without(OK, "data")]}, "판 없음": {"changes": [without(OK, "rev")]},
    "판 음수": {"changes": [but(OK, rev=-1)]}, "판 소수": {"changes": [but(OK, rev=0.0)]}, "판 참거짓": {"changes": [but(OK, rev=False)]},
    "둘째 줄이 틀림": {"changes": [OK, but(OK, id="i2", rev="0")]},
    "files 가 목록": {"files": []}, "put 이 객체": {"files": {"put": {}}}, "put 에 글자": {"files": {"put": ["fo1"]}}, "drop 에 숫자": {"files": {"drop": [1]}},
    "replace 가 글자": {"files": {"put": [F], "replace": "fo1"}}, "첨부 id 숫자": {"files": {"put": [but(F, id=1)]}},
    "첨부 이름이 객체": {"files": {"put": [but(F, name={})]}}, "첨부 크기가 글자": {"files": {"put": [but(F, size="3")]}},
    "첨부 내용이 목록": {"files": {"put": [but(F, data=[])]}}, "files 의 모르는 항목": {"files": {"puts": [F]}},
    "owners 가 글자": {"owners": "issues"}, "owners 줄이 셋": {"owners": [["issues", "i1", "x"]]}, "owners 에 숫자": {"owners": [["issues", 1]]},
    "guard 줄이 글자": {"guard": ["ab"]}, "guard 가 객체": {"guard": {}},
}


@pytest.mark.parametrize("name", BAD)
def test_bad_shape_changes_nothing(env, name):
    before = dump(env.db.q)
    body = {"request_id": "12345678", "changes": [OK], **BAD[name]}
    refused(env.ask("kim", "POST", "/api/sync", body), 400, "invalid")
    assert dump(env.db.q) == before and tree(env.dir) == []


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999", '"\\ud800"', "[" * 200 + "]" * 200, "9" * 5000, "9" * 400, "-1" + "0" * 400])
def test_values_json_cannot_keep(env, raw):
    for body in ('{"request_id":"12345678","changes":[{"coll":"issues","id":"i1","rev":0,"data":{"id":"i1","a":[%s]}}]}',
                 '{"request_id":"12345678","changes":[],"files":{"put":[{"id":"fo1","x":%s}]}}'):
        refused(env.ask("kim", "POST", "/api/sync", (body % raw).encode()), 400, "invalid")
    assert env.db.seq() == 0 and tree(env.dir) == []


def test_every_collection_is_known(env):
    from qis.write.writer import COLLS
    env.saved("boss", *[put(c, "x1", 0) for c in COLLS], {"coll": "doc", "id": "settings", "rev": 0, "data": {}})


# ---------------------------------------------------------------- 바뀐 것
def test_changes_since(env):
    env.saved("kim", put("issues", "i1", 0, title="가"), put("issues", "i2", 0, title="나"))
    all_, me = env.get("view", "/api/changes?since=0"), {"db": env.db.db_id()}
    assert all_ == {"seq": 2, **me, "records": [
        {"coll": "issues", "id": "i1", "rev": 1, "seq": 1, "data": {"id": "i1", "title": "가"}, "deleted": False},
        {"coll": "issues", "id": "i2", "rev": 1, "seq": 2, "data": {"id": "i2", "title": "나"}, "deleted": False}]}
    env.saved("kim", drop("issues", "i1", 1))
    assert env.get("view", "/api/changes?since=2") == {"seq": 3, **me, "records": [
        {"coll": "issues", "id": "i1", "rev": 2, "seq": 3, "data": None, "deleted": True}]}
    assert env.get("view", "/api/changes?since=3") == {"seq": 3, **me, "records": []} and env.get("view", "/api/seq") == {"seq": 3, **me}
    for bad in ("-1", "x", "1.0", "", "9" * 30, "%EF%BC%91"):
        refused(env.ask("view", "GET", f"/api/changes?since={bad}"), 400, "invalid")


def pages(env, between=lambda: None) -> tuple[list, int, int]:
    got, since, n = [], 0, 0
    while True:
        r = env.get("view", f"/api/changes?since={since}")
        n += 1
        got += r["records"]
        assert r["seq"] >= since
        since = r["seq"]
        if "more" not in r:
            return got, since, n
        assert r["more"] is True and r["seq"] == r["records"][-1]["seq"]
        between()


def test_paging_gives_the_same_records(env, monkeypatch):
    env.saved("kim", *[put("issues", f"i{n}", 0, title="가" * (n * 37 % 400)) for n in range(40)])
    with env.db.tx() as c:                                                  # 순번이 같은 줄은 나뉘지 않게
        c.execute("UPDATE records SET seq=20 WHERE seq IN (21, 22)")
    one = env.get("view", "/api/changes")
    monkeypatch.setattr(R, "CHANGES_MAX", 3000)
    many, seq, n = pages(env)
    assert (many, seq) == (one["records"], one["seq"]) and 5 < n < 30
    monkeypatch.setattr(R, "CHANGES_MAX", 1)                                # 하나가 한도보다 커도 나아감
    assert pages(env)[:2] == (many, seq)


def test_paging_while_another_save_lands(env, monkeypatch):
    env.saved("kim", *[put("issues", f"i{n}", 0, title="가" * 100) for n in range(10)])
    monkeypatch.setattr(R, "CHANGES_MAX", 2000)
    todo = [lambda: env.saved("lee", put("issues", "i1", 1, title="고침"), put("issues", "new", 0, title="새것"), put("issues", "i9", 1, title="뒤"))]
    got, seq, _ = pages(env, lambda: todo and todo.pop()())
    end = {(r["coll"], r["id"]): r for r in got}                            # 받은 차례대로 덮으면 지금의 내용
    monkeypatch.undo()
    now = env.get("view", "/api/changes")
    assert seq == now["seq"] == 13 and sorted(end) == sorted((r["coll"], r["id"]) for r in now["records"])
    assert all(end[r["coll"], r["id"]] == r for r in now["records"])


# ---------------------------------------------------------------- 첨부
def test_files_get(env, monkeypatch):
    env.saved("kim", files={"put": [att(f"fo{i}", str(i) * 400) for i in range(4)]})
    env.saved("kim", files={"drop": ["fo3"]})
    p = env.dir / "files" / "fo" / "fo3.json"
    p.write_text(json.dumps(att("fo3")), encoding="utf-8")                  # _trash 로 옮기지 못한 파일
    (p.parent / "fo8.json").write_text("{", encoding="utf-8")
    ask = lambda *ids, **kw: env.ask("view", "POST", "/api/files/get", {"ids": list(ids), **kw})  # noqa: E731
    r = ask("fo1", "fo3", "none", "fo0", "fo1", "fo8").json()
    assert r == {"files": [att("fo1", "1" * 400), att("fo0", "0" * 400)], "rest": [], "missing": ["fo3", "none"], "unreadable": ["fo8"],
                 "same": [], "tags": {i: tag_of(env, i) for i in ("fo1", "fo0")}}
    monkeypatch.setattr(R, "FILES_MAX", 1100)
    r = ask("fo2", "fo1", "fo0").json()
    assert [f["id"] for f in r["files"]] == ["fo2", "fo1"] and r["rest"] == ["fo0"]
    monkeypatch.setattr(R, "FILES_MAX", 1)
    r = ask("fo2", "fo1").json()
    assert [f["id"] for f in r["files"]] == ["fo2"] and r["rest"] == ["fo1"]                # 하나는 늘 줌


def tag_of(env, i) -> str:
    return hashlib.sha256((env.dir / "files" / i[:2] / f"{i}.json").read_bytes()).hexdigest()[:32]


def test_files_get_skips_what_the_client_has(env):
    """가진 것과 같으면 내용 없이 — 바뀐 것만 보냄."""
    env.saved("kim", files={"put": [att("fo1"), att("fo2")]})
    ask = lambda have, *ids: env.ask("view", "POST", "/api/files/get", {"ids": list(ids), "have": have}).json()  # noqa: E731
    tags = ask({}, "fo1", "fo2")["tags"]
    r = ask(tags, "fo1", "fo2", "none")
    assert (r["files"], r["same"], r["tags"], r["missing"]) == ([], ["fo1", "fo2"], {}, ["none"])
    env.saved("kim", files={"put": [att("fo1", "Yg==")], "replace": ["fo1"]})
    r = ask(tags, "fo1", "fo2")
    assert (r["files"], r["same"], list(r["tags"])) == ([att("fo1", "Yg==")], ["fo2"], ["fo1"]) and r["tags"]["fo1"] != tags["fo1"]
    for bad in ([], "x", {"fo1": 1}, {f"f{i}": "x" for i in range(21)}):
        refused(env.ask("view", "POST", "/api/files/get", {"ids": ["fo1"], "have": bad}), 400, "invalid")


# ---------------------------------------------------------------- 다른 DB
def test_save_for_another_db_is_refused(env):
    """되살린 DB 에 옛 DB 의 기록을 보고 만든 저장이 들어가지 않음."""
    me = env.db.db_id()
    env.saved("kim", put("issues", "i1", 0, title="가"), db=me)
    with env.db.tx() as c:
        env.db.new_id(c)
    refused(env.sync("kim", put("issues", "i1", 1, title="나"), files={"put": [att("fo1")]}, db=me), 409, "other_db")
    assert env.db.seq() == 1 and not (env.dir / "files" / "fo").exists()
    env.saved("kim", put("issues", "i1", 1, title="나"), db=env.db.db_id())
    env.saved("kim", put("issues", "i1", 2, title="다"))                        # 적지 않으면 보지 않음
    for bad in (1, "", "x" * 101):
        refused(env.sync("kim", put("issues", "i1", 3), db=bad), 400, "invalid")


# ---------------------------------------------------------------- 백업
def test_backup_from_the_admin_page(pg, tmp_path):
    (tmp_path / "backup").mkdir()
    app = serve_app(pg, tmp_path / "data", server_backup=tmp_path / "backup")
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        env = Env(pg, tmp_path / "data", c, app)
        for who, code in (("kim", "forbidden"), ("boss", "locked")):
            for m in ("GET", "POST"):
                refused(env.ask(who, m, "/api/admin/backup"), 403, code)
        env.unlock()
        s = env.get("boss", "/api/admin/backup")
        assert (s["last"], s["error"], s["stale"], s["keep"], s["hour"]) == (None, None, True, 30, 2)
        assert env.ask("boss", "POST", "/api/admin/backup").json()["running"]
        end = time.monotonic() + 20
        while (s := env.get("boss", "/api/admin/backup"))["running"]:
            assert time.monotonic() < end
            time.sleep(0.02)
        assert s["last"]["reason"] == "manual" and s["error"] is None and not s["stale"]
        assert [p.name for p in (tmp_path / "backup").iterdir()] == [s["last"]["name"]]
        x = env.get("boss", "/api/audit")["items"][0]
        assert (x["action"], x["username"]) == ("backup", "boss")
        (tmp_path / "backup").rename(tmp_path / "gone")
        env.ask("boss", "POST", "/api/admin/backup")
        while (s := env.get("boss", "/api/admin/backup"))["running"]:
            assert time.monotonic() < end
            time.sleep(0.02)
        assert s["last"] and s["error"]["why"] == "백업 폴더가 없습니다" and str(tmp_path) not in json.dumps(s)


def test_backup_without_a_folder(env):
    env.unlock()
    for m in ("GET", "POST"):
        refused(env.ask("boss", m, "/api/admin/backup"), 404, "not_found")


def test_unreadable_file_does_not_stop_the_others(env, monkeypatch, caplog):
    env.saved("kim", files={"put": [att(f"fo{i}", SECRET) for i in range(3)]})
    real_read = Path.read_bytes

    def read(self):
        if self.name == "fo1.json":
            raise PermissionError(13, SECRET)
        return real_read(self)
    monkeypatch.setattr(Path, "read_bytes", read)
    r = env.ask("view", "POST", "/api/files/get", {"ids": ["fo0", "fo1", "fo2"]})
    assert {k: v for k, v in r.json().items() if k != "tags"} == {"files": [att("fo0", SECRET), att("fo2", SECRET)], "rest": [], "missing": [],
                                                                 "unreadable": ["fo1"], "same": []}
    assert "fo1" in caplog.text and "PermissionError" in caplog.text and SECRET not in caplog.text


def test_lost_file_and_lost_folder_are_unreadable(env):
    """목록에 있는데 파일이 없음 · 첨부 폴더에 닿지 못함 — '없는 첨부' 로 답하지 않음."""
    env.saved("kim", files={"put": [att(f"fo{i}") for i in range(3)]})
    env.saved("kim", files={"drop": ["fo2"]})
    ask = lambda *ids: {k: v for k, v in env.ask("view", "POST", "/api/files/get", {"ids": list(ids)}).json().items() if k in ("rest", "missing", "unreadable")}  # noqa: E731
    (env.dir / "files" / "fo" / "fo1.json").unlink()
    assert ask("fo0", "fo1", "fo2", "none") == {"rest": [], "missing": ["fo2", "none"], "unreadable": ["fo1"]}
    (env.dir / "files").rename(env.dir / "gone")
    assert ask("fo0", "fo2", "none") == {"rest": [], "missing": ["fo2"], "unreadable": ["fo0", "none"]}


def test_no_attachment_yet_is_only_missing(env):
    assert not (env.dir / "files").exists()
    assert env.ask("view", "POST", "/api/files/get", {"ids": ["none"]}).json() == {
        "files": [], "rest": [], "missing": ["none"], "unreadable": [], "same": [], "tags": {}}


@pytest.mark.parametrize("ids", [None, "fo1", [], ["a"] * 21, [1], ["../x"], ["a/b"], ["ab\n"], [""], ["_trash"], ["a\0"]])
def test_files_get_refuses_before_the_disk(env, monkeypatch, ids):
    monkeypatch.setattr(R, "path_of", lambda *a: pytest.fail("디스크를 봄"))
    refused(env.ask("view", "POST", "/api/files/get", {"ids": ids}), 400, "invalid")


# ---------------------------------------------------------------- 변경 이력 · 조회
def test_audit(env):
    env.saved("kim", put("issues", "i1", 0, title="가"), put("issues", "i2", 0, title="나"))
    env.saved("kim", put("issues", "i1", 1, title="다"))
    one = env.get("view", "/api/audit?coll=issues&id=i1")["items"]
    assert [x["action"] for x in one] == ["update", "create"] and one[0]["detail"]["changes"]["title"] == ["가", "다"]
    for q in ("", "?coll=issues", "?id=i1", "?coll=&id=i1", "?q=i1", f"?coll=users&id={env.id['kim']}"):
        refused(env.ask("kim", "GET", f"/api/audit{q}"), 403, "forbidden")
    assert env.get("boss", "/api/audit?coll=users&id=" + str(env.id["kim"]))["items"][0]["action"] == "user.create"
    page = env.get("boss", "/api/audit?limit=2")["items"]
    more = env.get("boss", f"/api/audit?limit=2&before_id={page[-1]['id']}")["items"]
    assert [x["id"] for x in page + more] == sorted((x["id"] for x in page + more), reverse=True) and len(page + more) == 4
    for q in ("limit=0", "limit=1001", "limit=x", "before_id=-1"):
        refused(env.ask("boss", "GET", f"/api/audit?{q}"), 400, "invalid")


def test_audit_rows_same_in_both(pg, tmp_path):
    p = base_db(tmp_path)
    con = sqlite3.connect(p)
    for i, (act, label, detail) in enumerate([("update", "불량 P_1%", '{"changes":{"qty":[1,2]}}'), ("delete", "NCR a\\b", None),
                                              ("backup", None, "글자 그대로"), ("create", "Ünï", '"x"')]):
        con.execute("INSERT INTO audit(ts,username,name,action,coll,rec_id,label,detail) VALUES(?,?,?,?,?,?,?,?)",
                    (f"2026-12-1{i}T01:00:00.000Z", "u", "김 Kim", act, "ncrs" if i % 2 else None, f"r{i}", label, detail))
    con.commit()
    con.close()
    load(pg, p)
    every = AU.query(p, {}, limit=1000)
    assert len(every) >= 4
    for f, kw in (({}, {}), ({}, {"limit": 2}), ({}, {"before_id": every[1]["id"]}), ({"coll": "ncrs"}, {}), ({"coll": "ncrs", "id": "r1"}, {}),
                  ({"action": "update"}, {}), ({"q": "p_1%"}, {}), ({"q": "A\\B"}, {}), ({"q": "KIM"}, {}), ({"q": "그대로"}, {}), ({"q": "없음"}, {}),
                  ({"from": "2026-12-11", "to": "2026-12-12"}, {})):
        assert AU.rows(pg.q, f, **kw) == AU.query(p, f, **kw), f


PATHS = ["", "/", "/suppliers", "/suppliers/ppm?from=2026-10&to=2026-10", "/parts?q=a", "/defects?q=hinge", "/defects?limit=2&offset=1", "/defects/d3",
         "/defects/" + quote("없음/것", safe=""), "/defects/d3/x", "/ncrs?req_type=" + quote("8D 보고서"), "/ncrs/n2", "/ncrs/zz", "/ncrs?no=&q=%", "/receipts",
         "/defects?from=2026-13-01", "/defects?limit=0", "/nothing"]


def test_v1_same_as_route(pg, tmp_path):
    p = base_db(tmp_path / "solo")
    load(pg, p)
    app = serve_app(pg, tmp_path / "data")
    env = Env(pg, tmp_path / "data", TestClient(app), app)
    con = ro(p)
    for path in PATHS:
        u = urlsplit("/api/v1" + path)
        try:
            want = (200, route(Query(con), u.path, dict(parse_qsl(u.query, keep_blank_values=True))))
            want = want if want[1] is not None else (404, {"error": "not_found", "message": "없는 주소입니다"})
        except NotFound as e:
            want = (404, {"error": "not_found", "message": str(e)})
        except ValueError as e:
            want = (400, {"error": "invalid", "message": str(e)})
        r = env.ask("view", "GET", "/api/v1" + path)
        assert (r.status_code, r.json()) == want, path
    con.close()
    assert env.get("view", "/api/v1/ncrs/n2") == G["ncr_n2"]["ok"]


@pytest.mark.parametrize("q", ["offset=" + "9" * 30, "offset=" + "9" * 400, "offset=9223372036854775808", "limit=" + "9" * 30, "offset=-" + "9" * 30])
def test_v1_number_out_of_range(env, q):
    refused(env.ask("view", "GET", f"/api/v1/defects?{q}"), 400, "invalid")


# ---------------------------------------------------------------- 관리자
def test_admin_needs_unlock(env):
    refused(env.ask("boss", "GET", "/api/admin/users"), 403, "locked")
    refused(env.ask("boss", "POST", "/api/admin/unlock", {"password": new_pw()}), 400, "invalid")
    refused(env.ask("boss", "GET", "/api/admin/users"), 403, "locked")
    env.unlock()
    assert {u["username"] for u in env.get("boss", "/api/admin/users")["users"]} == {"boss", "kim", "lee", "view"}
    with env.db.tx() as c:
        c.execute("UPDATE sessions SET admin_until='2026-01-01T00:00:00.000Z'")
    refused(env.ask("boss", "GET", "/api/admin/users"), 403, "locked")


def test_admin_changes_after_a_restore(env):
    """되살린 DB 에서는 같은 번호가 다른 사람일 수 있음 — 목록을 본 DB 와 다르면 고치지 않음."""
    env.unlock()
    got, kim = env.get("boss", "/api/admin/users"), env.id["kim"]
    assert got["db"] == env.db.db_id()
    ok, old = {"db": got["db"]}, env.db.q1("SELECT pw_hash, name FROM users WHERE id=?", (kim,))
    with env.db.tx() as c:
        env.db.new_id(c)
    refused(env.ask("boss", "PATCH", f"/api/admin/users/{kim}", {**ok, "name": "다른"}), 409, "other_db")
    refused(env.ask("boss", "POST", f"/api/admin/users/{kim}/password", {**ok, "password": new_pw()}), 409, "other_db")
    assert env.db.q1("SELECT pw_hash, name FROM users WHERE id=?", (kim,)) == old
    refused(env.ask("boss", "PATCH", f"/api/admin/users/{kim}", {"db": 3, "name": "다른"}), 400, "invalid")
    ok = {"db": env.db.db_id()}
    assert env.ask("boss", "PATCH", f"/api/admin/users/{kim}", {**ok, "name": "다른"}).json()["user"]["name"] == "다른"
    assert env.ask("boss", "POST", f"/api/admin/users/{kim}/password", {**ok, "password": new_pw()}).json() == {"ok": True}


def test_admin_users(env):
    env.unlock()
    pw = new_pw()
    r = env.ask("boss", "POST", "/api/admin/users", {"username": "park", "name": "박", "role": "viewer", "password": pw})
    u = r.json()["user"]
    assert r.status_code == 200 and (u["username"], u["role"], u["must_change"]) == ("park", "viewer", True)
    r = env.ask("boss", "PATCH", f"/api/admin/users/{u['id']}", {"role": "editor"})
    assert r.json()["user"] == {**u, "role": "editor"}
    assert env.ask("boss", "PATCH", f"/api/admin/users/{u['id']}", {"name": "박씨", "active": False}).json()["user"]["state"] == "off"
    assert env.ask("boss", "POST", f"/api/admin/users/{env.id['kim']}/password", {"password": pw}).json() == {"ok": True}
    refused(env.ask("kim", "GET", "/api/seq"), 401, "login")
    me = env.id["boss"]
    for m, p, b in (("PATCH", f"/{me}", {"role": "viewer"}), ("PATCH", f"/{me}", {"active": 0}), ("PATCH", f"/{me}", []), ("PATCH", "/999", {"name": "x"}),
                    ("PATCH", "/x", {}), ("PATCH", "/" + "9" * 30, {"name": "x"}), ("POST", "/999/password", {"password": pw}),
                    ("POST", f"/{me}/password", {}), ("POST", "", {}), ("POST", "", {"username": "KIM", "name": "x", "role": "viewer", "password": pw})):
        refused(env.ask("boss", m, "/api/admin/users" + p, b), 400, "invalid")


# ---------------------------------------------------------------- 오류 글
def cut(env, monkeypatch) -> None:
    """DB 가 꺼진 것처럼: 쉬는 연결을 버리고 새 연결은 없는 곳으로."""
    for c in env.db._idle:
        c.close()
    monkeypatch.setattr(env.db, "_connect", lambda: PG._open(f"postgresql://qis_app:{SECRET}@127.0.0.1:1/none", 120))


def test_errors_hide_secrets(env, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    cut(env, monkeypatch)
    pw = new_pw()
    for r in (env.ask("kim", "GET", "/api/seq"), env.c.get("/api/health"), env.sync("kim", put("issues", "i1", 0, title=pw)),
              env.ask(None, "POST", "/api/login", {"username": "kim", "password": pw})):
        refused(r, 503, "unavailable")
        assert not [x for x in (SECRET, "qis_app", "127.0.0.1", "postgres") if x in r.text.lower()]
    assert not [x for x in (SECRET, pw, env.token["kim"]) if x in caplog.text]


def test_unknown_exception_hides_its_text(env, monkeypatch, caplog):
    def broken(self, *a, **k):
        raise RuntimeError(SECRET)
    for e in (broken, lambda *a, **k: json.loads(SECRET)):
        caplog.clear()
        monkeypatch.setattr(Query, "defects", e)
        assert SECRET not in refused(env.ask("kim", "GET", "/api/v1/defects"), 500, "error")
        assert SECRET not in caplog.text and "routes.py" in caplog.text
    assert "JSONDecodeError" in caplog.text


def test_busy(env, monkeypatch):
    def busy(*a):
        raise A.AuthError("busy", A.CROWDED)
    monkeypatch.setattr(env.auth, "login", busy)
    refused(env.ask(None, "POST", "/api/login", {"username": "kim", "password": "x"}), 503, "busy")
    monkeypatch.setattr(AP, "QUEUE_WAIT", -1)                               # 차례가 너무 늦게 온 저장은 하지 않고, 다시 보내면 함
    answers, saves, body = env.app.state.server.answers, count_saves(monkeypatch), lambda: b"x"
    for _ in range(2):
        with pytest.raises(R.Refuse, match="몰려"):
            answers.once((1, "a"), b"d", lambda work: env.app.state.server.submit("save", work), body).result(5)
    assert not answers.running and not answers.done and not saves
    refused(env.ask("kim", "GET", "/api/seq"), 503, "busy")


def test_saved_is_never_busy(env, monkeypatch):
    """저장한 뒤 답을 만들 차례가 아무리 늦어도 '몰려서 하지 못함' 이 아님 — busy 는 늘 저장하지 않은 것."""
    real = R.Writer.sync

    def sync(self, *a, **k):
        out = real(self, *a, **k)
        monkeypatch.setattr(AP, "QUEUE_WAIT", -1)
        return out
    monkeypatch.setattr(R.Writer, "sync", sync)
    body = {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}
    r = env.ask("kim", "POST", "/api/sync", body)
    assert r.status_code == 200 and r.json()["results"][0]["ok"], r.text


def test_log_formatter_hides_exception_text():
    out = io.StringIO()
    import logging
    h = logging.StreamHandler(out)
    h.setFormatter(AP.SafeFormatter("%(message)s"))
    log = logging.Logger("x")
    log.addHandler(h)
    try:
        raise ValueError(SECRET)
    except ValueError:
        log.exception("실패")
    assert "실패" in out.getvalue() and "ValueError" in out.getvalue() and SECRET not in out.getvalue()


# ---------------------------------------------------------------- 한도
def stream(size, chunk=2 ** 20):
    """본문을 조금씩. read: 읽은 만큼. 상한이 없으면 메모리를 다 쓰기 전에 실패."""
    read = [0]

    async def receive():
        read[0] += chunk
        assert read[0] <= 110 * 2 ** 20, "상한을 넘어 계속 읽음"
        return {"type": "http.request", "body": b" " * chunk, "more_body": read[0] < size}
    return receive, read


@pytest.mark.parametrize(("path", "mb"), [("/api/sync", 100), ("/api/files/get", 1), ("/api/password", 1), ("/api/login", 1)])
def test_body_limit(env, path, mb):
    head = env.head(None if path == "/api/login" else "kim")
    receive, read = stream(10 ** 12)
    st, b = asgi(env.app, "POST", path, head, receive)                      # Content-Length 없이
    assert (st, b["error"]) == (413, "too_large") and read[0] == (mb + 1) * 2 ** 20
    receive, read = stream(10 ** 12)
    st, b = asgi(env.app, "POST", path, {**head, "Content-Length": str(mb * 2 ** 20 + 1)}, receive)
    assert (st, b["error"], read[0]) == (413, "too_large", 0)
    receive, read = stream(mb * 2 ** 20)
    st, b = asgi(env.app, "POST", path, head, receive)                      # 한도까지는 읽음 (빈 글자라 형식 오류)
    assert (st, b["error"], read[0]) == (400, "invalid", mb * 2 ** 20)


def test_too_many_values(env, monkeypatch):
    """작은 글자라도 값이 아주 많으면 메모리를 몇십 배로 씀 — 읽기 전에 거부."""
    monkeypatch.setattr(R, "BOXES_MAX", 50)
    monkeypatch.setattr(R, "VALUES_MAX", 100)
    for v, status in (([[]] * 60, 400), ([{}] * 60, 400), ([1] * 120, 400), ([[]] * 30, 200)):
        r = env.sync("kim", put("issues", "i1", 0, a=v))
        assert r.status_code == status, r.text


def finish(env, who="kim", **kw):
    """한 번에 오는 저장 하나 (앱을 바로 부름)."""
    raw = json.dumps({"request_id": secrets.token_hex(8), "changes": [put("issues", secrets.token_hex(4), 0, title="x")], **kw}).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}
    return raw, receive


@pytest.mark.parametrize("path", ["/api/sync", "/api/login", "/api/files/get"])
@pytest.mark.parametrize("how", ["멈춤", "아주 느림"])
def test_body_that_never_ends(env, monkeypatch, path, how):
    monkeypatch.setattr(AP, "BODY_IDLE", 0.2 if how == "멈춤" else 5)
    monkeypatch.setattr(AP, "BODY_TIME", {R.SMALL: 0.5, R.LARGE: 0.5} if how != "멈춤" else AP.BODY_TIME)
    sent = []

    async def receive():
        await asyncio.sleep(0.05 if how != "멈춤" or not sent else 4)
        sent.append(1)
        assert time.monotonic() - t < 3, "본문을 끝없이 기다림"
        return {"type": "http.request", "body": b"{", "more_body": True}
    t = time.monotonic()
    st, b = asgi(env.app, "POST", path, {**env.head(None if path == "/api/login" else "kim"), "Content-Length": "1000"}, receive)
    assert (st, b["error"]) == (408, "timeout") and re.search("[가-힣]", b["message"]) and time.monotonic() - t < 3
    assert used(env) == [0, 0] and env.saved("kim", put("issues", "i1", 0))


def used(env) -> list:
    return [r.used for r in (env.app.state.server.small, env.app.state.server.large)]


@pytest.mark.parametrize("length", [True, False])
def test_room_is_given_back(env, monkeypatch, length):
    """저장의 메모리 자리는 어떻게 끝나도 돌려줌. 저장하는 동안에는 쥐고 있음."""
    seen, fail = [], []

    def look():
        seen.append(used(env))
        if fail:
            raise fail[0]
    count_saves(monkeypatch, look)

    def go(raw, receive):
        return asgi(env.app, "POST", "/api/sync", {**env.head("kim"), **({"Content-Length": str(len(raw))} if length else {})}, receive)
    raw, receive = finish(env)
    assert go(raw, receive)[0] == 200 and used(env) == [0, 0]
    assert seen == [[len(raw), 0]] if length else seen == [[0, len(raw)]]
    assert go(*finish(env, changes="x"))[0] == 400 and used(env) == [0, 0]
    fail.append(RuntimeError(SECRET))
    assert go(*finish(env))[0] == 500 and used(env) == [0, 0]
    fail[0] = psycopg.OperationalError(SECRET)
    assert go(*finish(env))[0] == 503 and used(env) == [0, 0]
    assert go(*finish(env, files={"put": [att("fo1", "A" * (31 * 2 ** 20))]}))[1]["error"] in ("error", "unavailable", "attach_refused")
    assert used(env) == [0, 0]
    parts = [{"type": "http.request", "body": b"{", "more_body": True}, {"type": "http.disconnect"}]

    async def gone():
        return parts.pop(0)
    with pytest.raises(IndexError):                                         # 끊긴 요청에는 답하지 않음
        go(raw, gone)
    assert used(env) == [0, 0]


BIG = 6 * R.MB
ENDINGS = {"모양": 400, "JSON": 400, "글자": 400, "첨부 거부": 400, "이미 있는 첨부": 400, "DB 오류": 503, "뜻밖의 오류": 500, "다른 내용": 400, "끝난 로그인": 401,
           "느린 본문": 408, "끊긴 본문": None, "읽는 중 끊김": None, "저장 중 끊김": None, "저장 중 끊기고 오류": None}


@pytest.mark.parametrize("how", ENDINGS)
def test_refused_save_leaves_nothing_in_memory(env, monkeypatch, how):
    """거부 · 실패한 저장의 본문은 gc 를 기다리지 않고, 자리를 돌려주기 전에 사라짐."""
    srv, gate, at_work, freed = env.app.state.server, threading.Event(), threading.Event(), []
    env.saved("kim", files={"put": [att("fo1")]})
    env.ask("kim", "POST", "/api/sync", {"request_id": "12345678", "changes": []})

    def look():
        if how.startswith("저장 중"):
            at_work.set()
            gate.wait(10)
        if how == "DB 오류":
            raise psycopg.OperationalError(SECRET)
        if how in ("뜻밖의 오류", "저장 중 끊기고 오류"):
            try:
                raise KeyError(SECRET)
            except KeyError as e:
                raise RuntimeError(SECRET) from e
    count_saves(monkeypatch, look)
    real_sync, real_args, real_free = R.Writer.sync, R.sync_args, AP.Room.free

    def sync(self, **k):                                                    # 저장 코드의 지역 변수에도 본문이 있음
        mine = [k]
        return real_sync(self, **mine[0])

    def sync_args(r):
        if how == "읽는 중 끊김":
            at_work.set()
            gate.wait(10)
        if how == "끝난 로그인":
            env.auth.logout(env.token["kim"])
        return real_args(r)

    def free(self, n):
        if n > R.MB:
            freed.append(tracemalloc.get_traced_memory()[0])
        real_free(self, n)
    monkeypatch.setattr(R.Writer, "sync", sync)
    monkeypatch.setattr(R, "sync_args", sync_args)
    monkeypatch.setattr(AP.Room, "free", free)
    if how == "느린 본문":
        monkeypatch.setattr(AP, "BODY_IDLE", 0.05)

    def once():
        big, f = "A" * BIG, att("fo2" if how != "이미 있는 첨부" else "fo1")
        f["data"] = big
        body = {"request_id": "12345678" if how == "다른 내용" else secrets.token_hex(8), "changes": [], "files": {"put": [f] * (2 if how == "첨부 거부" else 1)}}
        if how == "모양":
            body["changes"] = big
        raw = json.dumps(body).encode()
        raw = raw[:-1] if how == "JSON" else raw[:-9] + b"\xff" + raw[-9:] if how == "글자" else raw
        parts = [raw[i:i + 65536] for i in range(0, len(raw), 65536)]        # uvicorn 이 주는 크기

        async def receive():
            if len(parts) == 1 and how == "끊긴 본문":
                return {"type": "http.disconnect"}
            if len(parts) == 1 and how == "느린 본문":
                await asyncio.sleep(5)
            return {"type": "http.request", "body": parts.pop(0), "more_body": bool(parts)}
        head = {**env.head("kim"), "Content-Length": str(len(raw))}
        del big, f, body, raw
        if ENDINGS[how]:
            assert asgi(env.app, "POST", "/api/sync", head, receive)[0] == ENDINGS[how]
            return
        if how == "끊긴 본문":
            with pytest.raises(IndexError):
                asgi(env.app, "POST", "/api/sync", head, receive)
            return
        scope = {"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http", "path": "/api/sync", "raw_path": b"/api/sync", "query_string": b"",
                 "root_path": "", "client": ("10.0.0.5", 1), "server": ("s", 80), "headers": [(k.lower().encode(), v.encode()) for k, v in head.items()]}

        async def leave():
            async def send(_):
                raise AssertionError("답함")
            at_work.clear()
            gate.clear()
            t = asyncio.ensure_future(env.app(scope, receive, send))
            assert await asyncio.to_thread(at_work.wait, 10)
            t.cancel()
            with pytest.raises(asyncio.CancelledError):
                await t
            assert sum(used(env)) > BIG                                     # 스레드가 아직 본문을 쥐고 있음
            gate.set()
            until = time.monotonic() + 10
            while sum(used(env)) and time.monotonic() < until:
                await asyncio.sleep(0.01)
        asyncio.run(leave())
    who = env.token["kim"]
    gc.collect()
    gc.disable()
    tracemalloc.start()
    try:
        for _ in range(4):
            if how == "끝난 로그인":
                env.token["kim"] = env.auth.login("kim", env.pw["kim"], "")[0]
            once()
        left = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
        gc.enable()
        env.token["kim"] = who
    assert left < R.MB and len(freed) >= 4 and max(freed) < 2 * R.MB, (left / R.MB, [x / R.MB for x in freed])
    assert [r.used for r in (srv.small, srv.large)] == [0, 0]


def test_other_refused_bodies_leave_nothing_in_memory(env):
    raw = json.dumps({"ids": "A" * (R.SMALL - 100)}).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}
    gc.collect()
    gc.disable()
    tracemalloc.start()
    try:
        for _ in range(6):
            assert asgi(env.app, "POST", "/api/files/get", env.head("kim"), receive)[0] == 400
        left = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
        gc.enable()
    assert left < R.MB, left / R.MB


def test_length_with_chunked_is_not_believed(env, monkeypatch):
    """Transfer-Encoding 이 있으면 서버 (h11) 는 Content-Length 를 보지 않음."""
    seen = []
    count_saves(monkeypatch, lambda: seen.append(used(env)))
    real_parse = R.parse
    monkeypatch.setattr(R, "parse", lambda raw: seen.append(used(env)) or real_parse(raw))
    raw, receive = finish(env)
    monkeypatch.setattr(env.app.state.server.small, "take", lambda n: pytest.fail("작은 자리"))
    st, _ = asgi(env.app, "POST", "/api/sync", {**env.head("kim"), "Content-Length": "10", "Transfer-Encoding": "chunked"}, receive)
    assert st == 200 and seen == [[0, len(raw)]] * 2 and used(env) == [0, 0]


def test_body_longer_than_its_room(env):
    raw, receive = finish(env)
    st, b = asgi(env.app, "POST", "/api/sync", {**env.head("kim"), "Content-Length": "10"}, receive)
    assert (st, b["error"]) == (400, "invalid") and env.db.seq() == 0 and used(env) == [0, 0]


def test_two_partly_received_bodies_do_not_block_each_other(env, monkeypatch):
    """둘을 합치면 자리가 모자람: 자리는 받기 전에 한 번에 잡으므로 하나가 끝난 뒤 다른 하나가 들어감."""
    monkeypatch.setattr(AP, "SMALL_SAVE", 10)
    monkeypatch.setattr(env.app.state.server, "large", AP.Room(400))
    started = []

    def slow(i, length):
        raw, _ = finish(env)
        parts = [raw[k:k + 20] for k in range(0, len(raw), 20)]
        assert 100 < len(raw) < 400 < 4 * len(raw)

        async def receive():
            started.append(i)
            await asyncio.sleep(0.03)
            return {"type": "http.request", "body": parts.pop(0), "more_body": bool(parts)}
        return asgi(env.app, "POST", "/api/sync", {**env.head("kim"), **({"Content-Length": str(len(raw))} if length else {})}, receive)
    with ThreadPoolExecutor(6) as ex:
        out = list(ex.map(slow, range(6), [False, False, True, True, True, False]))
    assert [st for st, _ in out] == [200] * 6 and used(env) == [0, 0] and env.db.seq() == 6


def test_small_saves_pass_a_waiting_large_one(env, monkeypatch):
    monkeypatch.setattr(AP, "ROOM_WAIT", 0.5)
    srv, big = env.app.state.server, json.dumps({"x": "a" * (AP.SMALL_SAVE + 1)}).encode()
    srv.large.take(srv.large.total)                                         # 100MB 저장이 하는 중
    with ThreadPoolExecutor(1) as ex:
        wait = ex.submit(env.ask, "kim", "POST", "/api/sync", big)
        assert env.saved("lee", put("issues", "i1", 0)) and not wait.done()
        refused(wait.result(5), 503, "busy")
    srv.large.free(srv.large.total)
    refused(env.ask("kim", "POST", "/api/sync", big), 400, "invalid")       # 자리가 나면 받음
    assert used(env) == [0, 0]


def test_room_is_fair_and_survives_giving_up():
    room = AP.Room(100)
    first, big, small = room.take(60), room.take(100), room.take(10)
    assert first.done() and not big.done() and not small.done()             # 작은 것이 앞질러 큰 것을 굶기지 않음
    room.leave(10, small)
    small = room.take(10)
    room.leave(100, big)                                                    # 앞의 것이 그만두면 뒤가 들어감
    assert small.done() and room.used == 70
    room.leave(10, small)                                                   # 막 자리를 받았는데 그만둠
    room.free(60)
    assert room.used == 0 and room.take(100).done()


def test_one_largest_save_fits():
    assert AP.Room(R.LARGE).take(R.LARGE).done() and AP.SMALL_SAVE <= AP.SMALL_ROOM


def test_gzip(env):
    env.saved("kim", put("issues", "i1", 0, title="가나다" * 1000))
    for enc, want in (("gzip", "gzip"), ("identity", None), ("deflate, gzip;q=0", None)):
        with env.c.stream("GET", "/api/changes", headers=env.head("kim", **{"Accept-Encoding": enc})) as r:
            raw = b"".join(r.iter_raw())
        assert r.headers.get("content-encoding") == want and r.headers["vary"] == "Accept-Encoding" and r.headers["cache-control"] == "no-store"
        assert int(r.headers["content-length"]) == len(raw)
        assert json.loads(gzip.decompress(raw) if want else raw)["records"][0]["data"]["title"].startswith("가나다")
    assert "content-encoding" not in env.ask("kim", "GET", "/api/seq", headers={"Accept-Encoding": "gzip"}).headers


# ---------------------------------------------------------------- 느린 저장
@pytest.mark.parametrize("where", ["before", "inside"])
def test_slow_saves_block_nothing_else(env, monkeypatch, where):
    """저장이 여러 개 멈춰 있어도 (저장 잠금을 쥔 채여도) 확인 · 읽기 · 로그인은 바로 답함."""
    go, held = threading.Event(), threading.Event()

    def hold(*a):
        held.set()
        go.wait(20)
    if where == "before":
        count_saves(monkeypatch, hold)
    else:
        real_load = env.auth.load_user
        monkeypatch.setattr(env.auth, "load_user", lambda c, uid: (hold(), real_load(c, uid))[1])
    n = AP.POOLS["save"] + 4
    with ThreadPoolExecutor(n + 1) as ex:
        saves = [ex.submit(env.sync, "kim", put("issues", f"i{i}", 0, title="x")) for i in range(n)]
        try:
            assert held.wait(10)
            t = time.monotonic()
            assert env.c.get("/api/health").status_code == 200
            assert env.get("lee", "/api/changes") == {"seq": 0, "db": env.db.db_id(), "records": []}
            r = ex.submit(env.ask, None, "POST", "/api/login", {"username": "view", "password": env.pw["view"]}).result(10)
            assert r.status_code == 200 and time.monotonic() - t < 5
        finally:
            go.set()
        assert all(s.result(20).json()["results"][0]["ok"] for s in saves)
    assert env.db.seq() == n


# ---------------------------------------------------------------- 명령
def test_useradd(pg_url, monkeypatch, capsys):
    monkeypatch.setenv("QIS_SERVER_DB_URL", pg_url)
    pw = new_pw()
    typed = [pw, pw]
    monkeypatch.setattr("getpass.getpass", lambda *a: typed.pop(0))
    assert main(["useradd", "boss", "김 관리", "--role", "admin"]) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO(pw + "\nx\n"))
    assert main(["useradd", "kim", "김", "--stdin"]) == 0
    typed[:] = [pw, pw + "x"]
    assert main(["useradd", "lee", "이"]) == 1 and "다릅니다" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", io.StringIO("short\n"))
    assert main(["useradd", "lee", "이", "--stdin"]) == 1 and "비밀번호는" in capsys.readouterr().err
    db = PostgresDB(pg_url)
    assert [(u["username"], u["role"]) for u in db.q("SELECT * FROM users ORDER BY id")] == [("boss", "admin"), ("kim", "editor")]
    assert {(a["name"], a["user_id"]) for a in db.q("SELECT * FROM audit")} == {("서버", None)}
    assert A.Auth(db).login("boss", pw, "")[1]["must_change"]
    db.close()
    with pytest.raises(SystemExit):
        main(["useradd", "lee", "이", "--password", pw])


@pytest.mark.parametrize(("value", "mode"), [(None, "warn"), ("", "warn"), ("enforce", "enforce"), ("off", "off")])
def test_serve_rules(monkeypatch, tmp_path, pg_url, value, mode):
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path))
    monkeypatch.setenv("QIS_SERVER_DB_URL", pg_url)
    monkeypatch.delenv("QIS_SERVER_RULES", raising=False)
    if value is not None:
        monkeypatch.setenv("QIS_SERVER_RULES", value)
    got = []
    monkeypatch.setattr(AP, "create_app", lambda db, d, cfg: got.append(cfg))
    monkeypatch.setattr("uvicorn.Server.run", lambda *a, **k: None)
    before = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)]
    try:
        assert main(["serve", "--port", "0"]) == 0
    finally:
        for s, h in zip((signal.SIGINT, signal.SIGTERM), before):
            signal.signal(s, h)
    assert got[0]["rules_mode"] == mode


def test_enforce_reaches_the_save(pg, tmp_path):
    app = serve_app(pg, tmp_path / "data", rules_mode="enforce")
    with TestClient(app) as c:
        env = Env(pg, tmp_path / "data", c, app)
        env.saved("kim", put("suppliers", "s1", 0, name="가"))
        x = env.sync("kim", put("suppliers", "s2", 0, name="가")).json()["results"][0]
        assert (x["ok"], x["error"]) == (False, "invalid")


def test_serve_fails_clearly(monkeypatch, tmp_path, capsys, pg_url):
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path))
    monkeypatch.delenv("QIS_SERVER_DB_URL", raising=False)

    def never(*a, **k):
        raise AssertionError("켜짐")
    monkeypatch.setattr("uvicorn.Server.run", never)

    def fails(*words):
        assert main(["serve", "--port", "0"]) == 1
        err = capsys.readouterr().err
        assert all(w in err for w in words) and SECRET not in err and "Traceback" not in err, err
    fails("QIS_SERVER_DB_URL")
    monkeypatch.setenv("QIS_SERVER_DB_URL", f"postgresql://qis_app:{SECRET}@127.0.0.1:1/none")
    fails("PostgreSQL 에 연결할 수 없습니다")
    monkeypatch.setenv("QIS_SERVER_DB_URL", pg_url)
    monkeypatch.setenv("QIS_SERVER_PROXIES", "10.0.0.5, caddy")
    fails("QIS_SERVER_PROXIES", "caddy")
    monkeypatch.delenv("QIS_SERVER_PROXIES")
    monkeypatch.setenv("QIS_SERVER_RULES", "Enforced")
    fails("QIS_SERVER_RULES", "enforce")
    monkeypatch.delenv("QIS_SERVER_RULES")
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path / "none"))
    fails("QIS_SERVER_DATA")
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path))
    with socket.create_server(("127.0.0.1", 0)) as s:
        assert main(["serve", "--port", str(s.getsockname()[1])]) == 1
    assert "포트" in capsys.readouterr().err


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_serve_as_a_process(pg_url, tmp_path, sig):
    """진짜 프로세스로: 로그인 · 저장 · 큰 본문의 거부 · 저장 중의 멈춤."""
    db = PostgresDB(pg_url)
    pw = new_pw()
    A.Auth(db).create_user(SYSTEM, "kim", "김", "editor", pw)
    with db.tx() as c:
        c.execute("UPDATE users SET must_change=0")
        c.execute("UPDATE meta SET v='0' WHERE k='rel'")                    # 켤 때 관계형 표를 맞춤
    p = subprocess.Popen([sys.executable, "-m", "qis_server", "serve", "--port", "0"], cwd=Path(__file__).parents[2], text=True, encoding="utf-8",
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env={**os.environ, "QIS_SERVER_DB_URL": pg_url, "QIS_SERVER_DATA": str(tmp_path), "PYTHONIOENCODING": "utf-8"})
    try:
        line = p.stdout.readline()
        port = int(re.search(r"http://127\.0\.0\.1:(\d+)", line)[1])

        def ask(method, path, body=None, token=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request(method, path, body if isinstance(body, bytes) else json.dumps(body) if body else None,
                      {"X-QIS-Api": "1", **({"Authorization": f"Bearer {token}"} if token else {})})
            r = c.getresponse()
            out = r.status, json.loads(r.read())
            c.close()
            return out
        assert ask("GET", "/api/health")[1]["version"] == __version__ and db.get_meta("rel") == "1"
        token = ask("POST", "/api/login", {"username": "kim", "password": pw})[1]["token"]
        st, r = ask("POST", "/api/sync", {"request_id": "12345678", "changes": [put("issues", "i1", 0, title="x")]}, token)
        assert st == 200 and r["results"][0]["ok"]
        assert ask("POST", "/api/sync", b" " * (30 * 2 ** 20))[1]["error"] == "login"        # 본문을 읽지 않은 답도 끝까지 전해짐
        with ThreadPoolExecutor(1) as ex:
            with db.tx():                                                   # 저장을 기다리는 요청이 있는 채로 멈춤
                slow = ex.submit(ask, "POST", "/api/sync", {"request_id": "22345678", "changes": [put("issues", "i2", 0, title="x")]}, token)
                time.sleep(0.5)
                p.send_signal(sig)
                time.sleep(0.5)
                assert p.poll() is None
            assert slow.result(20)[1]["results"][0]["ok"]
        out, err = p.communicate(timeout=20)
        assert p.returncode == 0 and err == "" and len(out.splitlines()) == 1 and "멈" in out
        assert db.seq() == 2 and pw not in line + out
    finally:
        p.kill()
        p.wait()
        db.close()
