"""클라이언트의 서버 연결 (qis/remote) — 진짜 uvicorn 을 스레드로 띄우고 Db · save_changes 로 저장함."""
from __future__ import annotations

import copy
import gzip
import json
import logging
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time

import pytest
import test_shared as TS
import uvicorn
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox
from test_shared import issue
from test_write_golden import base_db
from test_writer_server import att

import qis.remote.client as RC
import qis.remote.files as RF
import qis.remote.writer as RW
import qis_server.app as AP
import qis_server.auth as A
import qis_server.routes as R
from qis.db import Store
from qis.domain import Db
from qis.remote import Client, NeedLogin, Offline, Outdated, Refused, RemoteError, RemoteFiles, RemoteStore, RemoteWriter, Unconfirmed
from qis.ui.pages.defect_form import save_changes
from qis.write.attach import FileOps
from qis_server.auth import SYSTEM

from .test_pg import load

NCR = {"title": "t", "issueDate": "2026-12-20", "defectIds": []}
DOWN = "서버에 연결할 수 없습니다"


# ---------------------------------------------------------------- 서버 · 그 앞의 문
def _listen(port=0):
    return socket.create_server(("127.0.0.1", port), backlog=50)


class Gate:
    """클라이언트와 서버 사이. 지나간 요청을 적고 (seen), 시킨 요청 (plan: [(주소의 앞, 할 일)]) 의 답을 없애거나 바꿈.
    할 일(forward) → 클라이언트에 줄 바이트, None 이면 답 없이 끊음."""

    def __init__(self, to: int = 0, tls=None):
        self.to, self.tls, self.seen, self.plan, self.port = to, tls, [], [], 0
        self.open()

    def open(self):
        self.sock = _listen(self.port)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, args=(self.sock,), daemon=True).start()

    def close(self):
        """그다음 연결은 거절됨."""
        self.sock.close()
        try:                                                    # accept 를 깨움
            socket.create_connection(("127.0.0.1", self.port), 0.2).close()
        except OSError:
            pass

    def _loop(self, ls):
        while True:
            try:
                s, _ = ls.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(s,), daemon=True).start()

    def _one(self, s):
        try:
            if self.tls:
                s = self.tls.wrap_socket(s, server_side=True)
            with s:
                f = s.makefile("rb")
                head = b""
                while not head.endswith(b"\r\n\r\n"):
                    line = f.readline()
                    if not line:
                        return
                    head += line
                n = next((int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.lower().startswith(b"content-length:")), 0)
                body = f.read(n)
                method, path = head.split(b" ")[:2]
                path = path.decode()
                self.seen.append((method.decode(), path, head.decode(), body))
                act = next((p for p in self.plan if path.startswith(p[0])), None)
                if act:
                    self.plan.remove(act)

                def forward():
                    with socket.create_connection(("127.0.0.1", self.to)) as up:
                        up.sendall(head + body)
                        return b"".join(iter(lambda: up.recv(65536), b""))
                out = act[1](forward) if act else forward()
                if out:
                    s.sendall(out)
        except OSError:
            pass

    def paths(self, start="/api/sync") -> list:
        return [x for x in self.seen if x[1].startswith(start)]


def lose(then=lambda: None):
    """서버는 다 했는데 답만 잃음. then: 그 뒤에 할 일."""
    def act(forward):
        forward()
        then()
    return act


def say(status, body=b"", *heads):
    raw = "".join(f"{h}\r\n" for h in (f"HTTP/1.1 {status} X", f"Content-Length: {len(body)}", "Connection: close", *heads)) + "\r\n"
    return lambda forward: raw.encode() + body


class Srv:
    """서버와 문. 사용자: boss (관리자) · kim (김) · lee (이) · view (조회)."""

    def __init__(self, pg, d):
        self.pg, self.dir, self.pw = pg, d, {}
        self.start()
        self.gate = Gate(self.port)
        for name, ko, role in (("boss", "관리자", "admin"), ("kim", "김", "editor"), ("lee", "이", "editor"), ("view", "박", "viewer")):
            self.pw[name] = "Pw-" + secrets.token_urlsafe(12)
            self.auth.create_user(SYSTEM, name, ko, role, self.pw[name])
        with pg.tx() as c:
            c.execute("UPDATE users SET must_change=0")

    def start(self):
        app = AP.create_app(self.pg, self.dir, {})
        self.auth, sock = app.state.server.auth, _listen()
        self.port = sock.getsockname()[1]
        self.uv = uvicorn.Server(uvicorn.Config(app, http="h11", ws="none", log_config=None, access_log=False))
        self.thread = threading.Thread(target=self.uv.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        while not self.uv.started:
            time.sleep(0.01)

    def stop(self):
        self.uv.should_exit = True
        self.thread.join(20)

    def restart(self):
        """기억하던 답이 없어짐."""
        self.stop()
        self.start()
        self.gate.to = self.port

    def client(self, who, **kw) -> Client:
        c = Client(f"http://127.0.0.1:{self.gate.port}", **kw)
        c.login(who, self.pw[who])
        return c

    def rows(self, sql, args=()):
        return [dict(r) for r in self.pg.q(sql, args)]

    def rec(self, coll, rid):
        return json.loads(self.rows("SELECT data FROM records WHERE coll=? AND id=?", (coll, rid))[0]["data"])


class PC:
    def __init__(self, srv, who):
        self.srv, self.client = srv, srv.client(who)
        self.store = RemoteStore(self.client)
        self.w = RemoteWriter(self.client, self.client.user)
        self.db = Db.from_store(self.store)

    def save(self, coll, rec, **kw):
        return save_changes(self.db, self.w, [(coll, rec["id"], rec)], main=(coll, rec["id"]), **kw)

    def pull(self):
        self.db.adopt(Db.from_store(self.store))

    def close(self):
        self.w.close()
        self.store.close()


@pytest.fixture()
def srv(pg, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))
    base_db(tmp_path / "seed")
    load(pg, tmp_path / "seed" / "qis.db")
    (tmp_path / "data").mkdir()
    s = Srv(pg, tmp_path / "data")
    yield s
    s.gate.close()
    s.stop()


@pytest.fixture()
def pcs(srv):
    a, b = PC(srv, "kim"), PC(srv, "lee")
    srv.gate.seen.clear()
    return a, b


@pytest.fixture()
def a(pcs):
    return pcs[0]


@pytest.fixture()
def b(pcs):
    return pcs[1]


@pytest.fixture()
def gate():
    """서버 없이 정한 답만 주는 문."""
    g = Gate()
    yield g
    g.close()


def at(g, **kw) -> Client:
    return Client(f"http://127.0.0.1:{g.port}", **kw)


def snap(db) -> tuple:
    return copy.deepcopy((db.c, db.stored, db.revs, db.seq, db.settings))


def later(d: dict) -> dict:
    """창에서 '저장' 을 다시 누른 것 — 시각만 새로움."""
    return {**d, "updatedAt": str(time.time())}


# ---------------------------------------------------------------- 함께 쓰기의 저장 시험을 서버 연결로
SAME = [TS.test_audit_has_real_names, TS.test_later_save_does_not_overwrite, TS.test_own_saves_in_a_row, TS.test_seq_stays_behind_when_others_saved,
        TS.test_delete_conflicts_and_undo, TS.test_conflict_cancels_whole_bundle_but_side_records_do_not, TS.test_same_number_gets_a_new_one,
        TS.test_refused_save_keeps_no_attachment, TS.test_roles]


@pytest.mark.parametrize("case", SAME, ids=lambda f: f.__name__)
def test_same_as_shared_folder(srv, pcs, monkeypatch, case):
    monkeypatch.setattr(TS, "rows", lambda _share, sql, args=(): srv.rows(sql, args))
    monkeypatch.setattr(TS, "PC", lambda _share, who: PC(srv, who))
    for k, v in (("ADMIN", "boss"), ("KIM", "kim"), ("LEE", "lee")):
        monkeypatch.setattr(TS, k, v)
    case(srv.dir, pcs)


def test_stopped_while_open(srv, a):
    boss = srv.auth.login("boss", srv.pw["boss"], "")[1]
    srv.auth.update_user(boss, a.client.user["id"], None, "viewer", None)
    before = snap(a.db)
    ok, err, _ = a.save("issues", issue())
    assert not ok and "조회 권한" in err and snap(a.db) == before
    srv.auth.update_user(boss, a.client.user["id"], None, "editor", False)
    ok, err, _ = a.save("issues", issue())
    assert not ok and "다시 로그인" in err and snap(a.db) == before


# ---------------------------------------------------------------- 답을 잃음
def test_lost_response_is_retried(srv, a):
    srv.gate.plan = [("/api/sync", lose())]
    assert a.save("issues", issue()) == (True, "", [])
    one, two = srv.gate.paths()
    assert one[3] == two[3] and one[2] == two[2]
    assert srv.rec("issues", "new1")["title"] == "처음" and a.db.revs[("issues", "new1")] == 1
    assert len(srv.rows("SELECT 1 FROM audit WHERE rec_id='new1'")) == 1


def test_unavailable_is_retried(srv, a):
    srv.gate.plan = [("/api/sync", say(503, json.dumps({"error": "unavailable", "message": "잠시 뒤"}).encode()))]
    assert a.save("issues", issue())[0] and len(srv.gate.paths()) == 2


def test_busy_is_not_saved(srv, a):
    srv.gate.plan = [("/api/sync", say(503, json.dumps({"error": "busy", "message": "몰림"}).encode()))]
    ok, err, _ = a.save("issues", issue())
    assert not ok and "저장하지 않았습니다" in err and DOWN not in err and len(srv.gate.paths()) == 1
    assert a.save("issues", issue())[0]


def test_read_timeout_is_retried(srv, a, monkeypatch):
    monkeypatch.setattr(RC, "READ_SAVE", 0.5)
    go = threading.Event()
    srv.gate.plan = [("/api/sync", lose(lambda: go.wait(5)))]
    assert a.save("issues", issue())[0]
    go.set()


def renumbered(srv, a, b, then):
    """김이 쓴 번호를 이가 또 씀 + 고친 이슈 + 지운 이슈 + 바뀐 것이 없는 기록 + 첨부. 답을 잃음."""
    assert a.save("ncrs", {"id": "nx1", "no": "NCR-2612-901", **NCR})[0]
    for i in ("i1", "i2", "i3"):
        assert a.save("issues", issue(i))[0]
    b.pull()
    n = {"id": "nx2", "no": "NCR-2612-901", **NCR, "noticeDocs": ["fz1"]}
    changes = [("ncrs", "nx2", n), ("issues", "i1", issue("i1", title="고침")), ("issues", "i2", None), ("issues", "i3", issue("i3"))]
    srv.gate.plan = [("/api/sync", lose(then))]
    return changes, save_changes(b.db, b.w, changes, main=[c[:2] for c in changes], files=FileOps(put=[att("fz1")]))


def test_lost_answer_of_a_new_number(srv, a, b):
    """서버가 다시 켜져 앞의 답도 잊음 — 새 번호로 저장된 것을 알아봄."""
    _, (ok, err, notes) = renumbered(srv, a, b, srv.restart)
    no = srv.rec("ncrs", "nx2")["no"]
    assert (ok, err) == (True, "") and no != "NCR-2612-901" and any(no in x for x in notes)
    assert b.db.by_id("ncrs", "nx2")["no"] == no and b.db.by_id("issues", "i1")["title"] == "고침" and b.db.by_id("issues", "i2") is None
    assert [b.db.revs[k] for k in (("ncrs", "nx2"), ("issues", "i1"), ("issues", "i2"), ("issues", "i3"))] == [1, 2, 2, 1]
    assert [x["id"] for x in b.db.files.get_many(["fz1"])] == ["fz1"]
    assert len(srv.rows("SELECT 1 FROM records WHERE coll='ncrs' AND id LIKE 'nx%'")) == 2
    assert b.save("ncrs", {**b.db.by_id("ncrs", "nx2"), "title": "이어서"})[0]


@pytest.mark.parametrize("what", ["other", "mine"])
def test_lost_answer_then_someone_else(srv, a, b, what):
    """그사이 다른 사람이 고쳤으면 충돌 — 덮지도, 저장됐다고 하지도 않음."""
    def other():
        a.pull()
        rec = {**a.db.by_id("ncrs", "nx2"), "title": "김이 고침"} if what == "mine" else issue("i1", title="김이 고침")
        assert a.save("ncrs" if what == "mine" else "issues", rec)[0]
        srv.restart()
    before = []
    b.db.on_conflict = lambda: before.append(1)
    _, (ok, err, _) = renumbered(srv, a, b, other)
    assert not ok and "앞서 보낸 저장이" in err and "님이" not in err and before
    assert b.db.by_id("ncrs", "nx2") is None and b.db.by_id("issues", "i1")["title"] == "처음"
    assert "김이 고침" in (srv.rec("ncrs", "nx2")["title"], srv.rec("issues", "i1")["title"])


@pytest.mark.parametrize("coll", ["issues", "ncrs"])
def test_never_arrived_and_someone_else_saved(srv, a, b, coll):
    """처음 것이 서버에 닿지도 않았고 그사이 다른 사람이 저장함 — 판은 딱 하나 올랐지만 내용이 다름 → 저장됐다고 하지 않음."""
    mine = issue(title="이") if coll == "issues" else {"id": "new1", "no": "NCR-2612-901", **NCR}

    def act(forward):
        assert a.save(coll, {**mine, "title": "김"})[0]
    srv.gate.plan = [("/api/sync", act)]
    ok, err, _ = b.save(coll, mine)
    assert not ok and "저장하지 않았습니다" in err and b.db.by_id(coll, "new1") is None and srv.rec(coll, "new1")["title"] == "김"


def test_plain_conflict_is_not_taken_as_saved(srv, a, b):
    """답을 잃지 않은 거부에는 '저장됐을 수 있음' 을 쓰지 않음."""
    a.save("issues", issue())
    ok, err, _ = b.save("issues", issue(title="이"))
    assert not ok and "김 님이" in err and "앞서 보낸" not in err


def test_unknown_twice_then_again(srv, a):
    before = snap(a.db)
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    ok, err, _ = a.save("issues", later(issue()))
    assert not ok and err.startswith(DOWN) and "확인하지 못했습니다" in err and "저장하지 않았습니다" not in err
    assert snap(a.db) == before and len(srv.gate.paths()) == 2
    time.sleep(0.01)
    assert a.save("issues", later(issue()))[0]                      # 다시 누름 — 시각만 다름
    assert len({x[3] for x in srv.gate.paths()}) == 1               # 세 번 모두 같은 바이트
    assert a.db.revs[("issues", "new1")] == 1 and len(srv.rows("SELECT 1 FROM audit WHERE rec_id='new1'")) == 1
    assert a.save("issues", issue(title="이어서"))[0]


def test_unknown_then_restart_then_again(srv, a, b):
    """서버가 처음 보낸 것과 다시 보낸 것 사이에 다시 켜짐 · 그동안 꺼져 있음 → 나중에 다시 눌러도 한 건."""
    a.save("ncrs", {"id": "nx1", "no": "NCR-2612-901", **NCR})
    srv.gate.plan = [("/api/sync", lose(srv.gate.close))]
    n = {"id": "nx2", "no": "NCR-2612-901", **NCR}
    ok, err, _ = b.save("ncrs", n)
    assert not ok and "확인하지 못했습니다" in err
    assert "확인하지 못했습니다" in b.save("ncrs", n)[1]             # 아직 꺼져 있음 — 첫 결과는 여전히 모름
    srv.restart()
    srv.gate.open()
    assert b.save("ncrs", later(n))[0]
    assert len(srv.rows("SELECT 1 FROM records WHERE coll='ncrs' AND id='nx2'")) == 1 and b.db.by_id("ncrs", "nx2")["no"] != "NCR-2612-901"


def test_unknown_then_a_different_save(srv, a):
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    a.save("issues", issue())
    assert a.save("issues", issue("i7"))[0]                         # 다른 기록은 그대로 저장
    ok, err, _ = a.save("issues", issue(title="고쳐서 다시"))
    assert not ok and "앞서 보낸 저장이" in err and "님이" not in err
    assert srv.rec("issues", "new1")["title"] == "처음"
    a.pull()
    assert a.save("issues", issue(title="고쳐서 다시"))[0]
    a.srv.gate.plan = []
    b = PC(srv, "lee")
    assert b.save("issues", issue(title="이가 고침"))[0]             # 새로 읽은 뒤의 충돌은 다시 다른 사람의 것
    assert "이 님이" in a.save("issues", issue(title="x"))[1]


def test_someone_else_repeats_the_request(srv, a, b):
    """번호 · 바이트는 저장마다 새것."""
    a.save("issues", issue("i1"))
    a.save("issues", issue("i2"))
    ids = [json.loads(x[3])["request_id"] for x in srv.gate.paths()]
    assert len(set(ids)) == 2


# ---------------------------------------------------------------- 서버가 꺼짐 · 로그인
def test_server_down(srv, a):
    before = snap(a.db)
    srv.gate.close()
    t = time.time()
    ok, err, notes = a.save("issues", issue(), files=FileOps(put=[att("fz1")]))
    assert not ok and err.startswith(DOWN) and "저장하지 않았습니다" in err and notes == [] and snap(a.db) == before
    assert time.time() - t < 3
    srv.gate.open()
    assert a.save("issues", issue(), files=FileOps(put=[att("fz1")]))[0] and srv.rec("issues", "new1")


def test_big_save_checks_the_server_first(srv, a):
    """큰 저장은 보내기 전에 물어봄 — 그 물음의 답을 잃은 것은 저장과 상관없음."""
    srv.gate.plan = [("/api/seq", lose())] * 2
    big = FileOps(put=[att("fz1", "YQ==" * 50000)])
    ok, err, _ = a.save("issues", issue(), files=big)
    assert not ok and err.startswith(DOWN) and "저장하지 않았습니다" in err and not srv.gate.paths()
    srv.gate.plan = []
    assert a.save("issues", issue(), files=big)[0]


def end_sessions(srv):
    with srv.pg.tx() as c:
        c.execute("DELETE FROM sessions")


@pytest.mark.parametrize("big", [False, True])
def test_login_again_and_continue(srv, a, big):
    end_sessions(srv)
    asked = []
    a.client.on_login = lambda: asked.append(1) or bool(a.client.login("kim", srv.pw["kim"]))
    files = FileOps(put=[{**att("fz1"), "data": "data:text/plain;base64," + "YQ==" * (2 ** 21)}]) if big else None      # 8MB
    ok, err, _ = a.save("issues", issue(), files=files)
    assert ok, err
    assert asked == [1] and srv.rows("SELECT username u FROM audit WHERE rec_id='new1'") == [{"u": "kim"}]


def test_another_user_does_not_continue(srv, a):
    end_sessions(srv)
    before = snap(a.db)
    a.client.on_login = lambda: bool(a.client.login("lee", srv.pw["lee"]))
    for _ in range(2):                                              # 다시 눌러도 이 이름으로 저장되지 않음
        ok, err, _ = a.save("issues", issue())
        assert not ok and "다른 아이디" in err and snap(a.db) == before
    assert not srv.rows("SELECT 1 FROM records WHERE id='new1'") and a.client.user["username"] == "kim"
    a.client.on_login = lambda: bool(a.client.login("kim", srv.pw["kim"]))
    assert a.save("issues", issue())[0]


def test_login_that_fails_is_not_repeated(srv, a):
    end_sessions(srv)
    n = []

    def wrong():
        n.append(1)
        with pytest.raises(Refused) as e:
            a.client.login("kim", "틀린-비밀번호-1")
        assert e.value.code == "login"
        with pytest.raises(NeedLogin):                              # 로그인 창이 떠 있는 사이의 다른 요청
            a.client.get("/api/seq")
        return False
    a.client.on_login = wrong
    with pytest.raises(NeedLogin):
        a.client.get("/api/seq")
    assert n == [1]
    a.client.on_login = None
    ok, err, _ = a.save("issues", issue())
    assert not ok and "로그인" in err


def test_writer_of_another_user(srv, a):
    a.client.login("lee", srv.pw["lee"])
    ok, err, _ = a.save("issues", issue())
    assert not ok and "다른 아이디" in err and not srv.gate.paths()


def test_lost_answer_then_login_ended(srv, a):
    """첫 결과를 모르는 채 로그인이 끝남 — 저장하지 않았다고 말하지 않음."""
    srv.gate.plan = [("/api/sync", lose(lambda: end_sessions(srv)))]
    ok, err, _ = a.save("issues", issue())
    assert not ok and "확인하지 못했습니다" in err and "로그인" in err
    a.client.login("kim", srv.pw["kim"])
    assert a.save("issues", issue())[0] and len(srv.rows("SELECT 1 FROM audit WHERE rec_id='new1'")) == 1


def test_old_client(srv, a, monkeypatch):
    monkeypatch.setattr(RC, "API", 2)
    before = snap(a.db)
    ok, err, _ = a.save("issues", issue())
    assert not ok and "업데이트" in err and snap(a.db) == before
    with pytest.raises(Outdated):
        a.client.get("/api/seq")


def test_refused_attachment(srv, a):
    a.save("issues", issue(), files=FileOps(put=[att("fz1")]))
    before = snap(a.db)
    ok, err, _ = a.save("issues", issue(title="x"), files=FileOps(put=[att("fz1", "Yg==")]))
    assert not ok and "같은 번호의 첨부가 이미 있어" in err and snap(a.db) == before


# ---------------------------------------------------------------- 보내기 전의 한도
def test_limits_before_sending(srv, a, monkeypatch):
    def refused(changes, files=None):
        with pytest.raises(Refused) as e:
            a.w.sync(changes, files=files)
        return str(e.value)
    one = {"coll": "issues", "id": "i1", "data": issue("i1"), "rev": 0}
    assert "1,000" in refused([{**one, "id": f"i{n}"} for n in range(1001)])
    assert "형식" in refused([one], FileOps(put=[att("../x")]))
    assert "글자" in refused([{**one, "data": {"id": "i1", "title": "\ud800"}}])
    assert "글자" in refused([{**one, "data": {"id": "i1", "qty": float("nan")}}])
    monkeypatch.setattr(RW, "BODY_MAX", 5000)
    assert "MB" in refused([one], FileOps(put=[att("fz1", "YQ==" * 2000)]))
    assert not srv.gate.seen
    assert a.save("issues", issue(), files=FileOps(drop=["../x", None, "fz9"]))[0]           # 틀린 id 는 전처럼 없는 것으로


def test_server_limits_are_the_same():
    assert (RW.BODY_MAX, RW.CHANGES_MAX) == (R.LARGE, R.LIST_MAX) and RF.AT_ONCE == R.FILES_AT_ONCE and RC.API == AP.API


def test_headers(srv, a):
    a.save("issues", issue("i1", title="한글"))
    head, body = srv.gate.paths()[0][2:]
    h = {k.lower(): v for k, v in (x.split(": ", 1) for x in head.split("\r\n")[1:] if x)}
    assert int(h["content-length"]) == len(body) and "transfer-encoding" not in h
    assert h["user-agent"] == "QIS" and h["accept-encoding"] == "gzip" and h["x-qis-api"] == "1"
    a.client.post("/api/logout")
    assert "Content-Length: 0" in srv.gate.paths("/api/logout")[0][2]


# ---------------------------------------------------------------- 합친 협력사 지우기 (둘째 묶음)
def test_second_group_fails(srv, a):
    for i, name in (("sx1", "가나"), ("sx2", "가나 (옛)")):
        assert a.save("suppliers", {"id": i, "name": name, "code": "" if i == "sx2" else "Z9"})[0]
    boss = PC(srv, "boss")
    boss.db.read_drops = [("suppliers", "sx2")]
    told = []
    boss.db.listeners.append(told.append)

    def go(i):
        return save_changes(boss.db, boss.w, [("issues", i, issue(i)), ("suppliers", "sx2", None)], main=("issues", i))
    srv.gate.plan = [("/api/sync", lambda forward: (forward(), srv.gate.close())[0])]           # 첫 묶음만 됨
    ok, err, notes = go("i1")
    assert (ok, err) == (True, "") and any(DOWN in x for x in notes) and told == [{"issues"}]
    assert boss.db.by_id("issues", "i1") and "sx2" in boss.db.stored["suppliers"]
    srv.gate.open()
    assert go("i2") == (True, "", []) and "sx2" not in boss.db.stored["suppliers"]
    assert srv.rows("SELECT deleted FROM records WHERE id='sx2'") == [{"deleted": 1}]


def test_only_the_second_group_and_it_fails(srv, a):
    a.save("suppliers", {"id": "sx2", "name": "옛"})
    a.db.read_drops = [("suppliers", "sx2")]
    srv.gate.close()
    ok, err, _ = save_changes(a.db, a.w, [("suppliers", "sx2", None)])
    assert not ok and err.startswith(DOWN)


# ---------------------------------------------------------------- 읽기
def test_second_read_is_small(srv, a, b):
    a.save("issues", issue())
    srv.gate.seen.clear()
    b.pull()
    (x,) = srv.gate.seen
    assert x[1] == f"/api/changes?since={b.db.seq - 1}" and b.db.by_id("issues", "new1")
    assert b.store.seq() == b.db.seq


def test_reading_equality(srv, a, tmp_path):
    """같은 내용이면 qis.db 에서 읽은 것과 같음 — 차례 · 판 · 지운 기록까지."""
    a.save("issues", issue("i1"))
    a.save("issues", issue("i2"))
    a.save("issues", issue("i1", title="뒤로 감"))
    save_changes(a.db, a.w, [("issues", "i2", None)])
    p = tmp_path / "seed" / "qis.db"
    import sqlite3
    c = sqlite3.connect(p)
    c.execute("DELETE FROM records")
    rows = srv.rows("SELECT coll,id,rev,seq,data,deleted FROM records")
    c.executemany("INSERT INTO records(coll,id,rev,seq,data,deleted) VALUES(:coll,:id,:rev,:seq,:data,:deleted)", rows)
    c.execute("UPDATE meta SET v=? WHERE k='seq'", (str(srv.pg.seq()),))
    c.commit()
    c.close()
    s, r = Store(p, shared=True), RemoteStore(a.client)
    now = "2026-12-20T00:00:00.000Z"
    x, y = Db.from_store(s, today="2026-12-20", now=now), Db.from_store(r, today="2026-12-20", now=now)
    assert snap(x) == snap(y) and x.bom == y.bom and x.read_drops == y.read_drops
    for coll in x.c:
        assert [z["id"] for z in s.records(coll)] == [z["id"] for z in r.records(coll)]
        assert s.records(coll) == r.records(coll)
    assert (s.revs(), s.seq(), s.counts(), s.settings(), s.doc("bom")) == (r.revs(), r.seq(), r.counts(), r.settings(), r.doc("bom"))
    assert list(s.counts()) == list(r.counts()) and r.doc("none") is None
    assert r.revs()[("issues", "i2")] == 2 and r.shared
    r.records("issues")[0]["title"] = "바꿈"
    r.settings()["company"] = "바꿈"
    assert s.records("issues") == r.records("issues") and s.settings() == r.settings()
    s.close()


def test_solo_snapshot_is_plain(tmp_path):
    base_db(tmp_path)
    for shared in (False, True):
        s = Store(tmp_path / "qis.db", shared=shared)
        with s.snapshot():
            assert s.con.in_transaction == shared
        assert not s.con.in_transaction and (Db.from_store(s).revs is not None) == shared
        s.close()


def test_failure_on_page_two(srv, a, monkeypatch):
    b = PC(srv, "lee")
    for i in range(6):
        a.save("issues", issue(f"i{i}", memo="가" * 500))
    monkeypatch.setattr(R, "CHANGES_MAX", 4000)
    before = b.store.revs()
    srv.gate.seen.clear()
    srv.gate.plan = [("/api/changes", lambda f: f()), ("/api/changes", lambda f: None)]
    with pytest.raises(Offline):
        b.pull()
    assert len(srv.gate.seen) == 2 and b.store.revs() == before and b.db.by_id("issues", "i0") is None
    b.pull()
    assert [x["id"] for x in b.db.c["issues"][-6:]] == [f"i{i}" for i in range(6)] and b.db.seq == srv.pg.seq()


def test_restored_from_an_older_copy(srv, a, b):
    a.save("issues", issue("i1"))
    old = srv.pg.seq()
    a.save("issues", issue("i2"))
    b.pull()
    with srv.pg.tx() as c:
        c.execute("DELETE FROM records WHERE id='i2'")
        c.execute("UPDATE meta SET v=? WHERE k='seq'", (str(old),))
    b.pull()
    assert b.db.by_id("issues", "i1") and b.db.by_id("issues", "i2") is None and ("issues", "i2") not in b.db.revs and b.db.seq == old


def test_deleted_by_someone_then_restored(srv, a, b):
    a.save("issues", issue())
    b.pull()
    save_changes(a.db, a.w, [("issues", "new1", None)])
    b.pull()
    assert b.db.by_id("issues", "new1") is None and b.db.revs[("issues", "new1")] == 2
    assert b.save("issues", issue(title="되살림"))[0]
    a.pull()
    assert a.db.by_id("issues", "new1")["title"] == "되살림"


def test_snapshot_does_not_move(srv, a, b):
    """읽는 사이 다른 스레드가 새로 받아도 이 읽기의 내용은 그대로."""
    with b.store.snapshot():
        seq, n = b.store.seq(), len(b.store.records("issues"))
        a.save("issues", issue())

        def check():
            with b.store.snapshot():
                assert len(b.store.records("issues")) == n + 1
            done.append(1)
        done = []
        t = threading.Thread(target=check)
        t.start()
        t.join()
        assert done and (b.store.seq(), len(b.store.records("issues"))) == (seq, n) and ("issues", "new1") not in b.store.revs()
    assert b.store.seq() == seq + 1 and len(b.store.records("issues")) == n + 1


def test_late_answer_does_not_go_back(srv, a, b):
    """늦게 온 답이 그사이 다른 스레드가 받은 새 내용을 되돌리지 않음."""
    def act(forward):
        old = forward()
        assert a.save("issues", issue())[0]
        t = threading.Thread(target=lambda: Db.from_store(b.store))
        t.start()
        t.join()
        return old
    srv.gate.plan = [("/api/changes", act)]
    with b.store.snapshot():
        assert ("issues", "new1") not in b.store.revs()
    assert ("issues", "new1") in b.store.revs()


def test_reads_at_once(srv, a, b):
    """뒤의 확인과 화면이 함께 읽어도 저마다 한 시점의 내용 (저장 한 건에 순번 하나)."""
    start, errs = a.db.seq, []

    def read():
        try:
            for _ in range(10):
                db = Db.from_store(b.store)
                n = sum(1 for k in db.revs if k[1].startswith("p-"))
                assert n == db.seq - start == sum(1 for x in db.c["issues"] if x["id"].startswith("p-"))
        except Exception as e:  # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=read) for _ in range(4)]
    [t.start() for t in ts]
    for i in range(20):
        assert a.save("issues", issue(f"p-{i}"))[0]
    [t.join() for t in ts]
    b.pull()
    assert not errs and b.db.seq == start + 20


# ---------------------------------------------------------------- 첨부
def test_files(srv, a, monkeypatch):
    ids = [f"f{i}" for i in range(23)]
    a.save("issues", issue(), files=FileOps(put=[att(i) for i in ids]))
    monkeypatch.setattr(R, "FILES_MAX", 400)                        # 한 번에 몇 개만 — 나머지는 rest
    srv.gate.seen.clear()
    ask = ["f3", "../x", None, "none1", *reversed(ids), "f3"]
    assert [x["id"] for x in a.db.files.get_many(ask)] == ["f3", *reversed(ids), "f3"]
    assert all(len(json.loads(x[3])["ids"]) <= 20 for x in srv.gate.seen) and len(srv.gate.seen) > 2
    assert a.db.files.get("f1")["name"] == "f1.txt" and a.db.files.get("none1") is None and a.db.files.get_many(None) == []


def test_files_answered_by_order(srv, a):
    """기록 안의 id 가 파일 이름과 달라도 물은 id 의 것."""
    p = srv.dir / "files" / "zz" / "zz1.json"
    p.parent.mkdir(parents=True)
    p.write_text('{"name":"옛 첨부"}', encoding="utf-8")
    assert [x["name"] for x in a.db.files.get_many(["none1", "zz1"])] == ["옛 첨부"]


def test_replaced_attachment_is_not_from_the_cache(srv, a, b):
    photo = {"id": "ph1", "name": "a.png", "caption": "처음", "data": "data:image/png;base64,YQ=="}
    a.save("issues", issue(photos=["ph1"]), files=FileOps(put=[photo]))
    for pc in (a, b):
        assert pc.db.files.get("ph1")["caption"] == "처음"
    b.pull()
    seq = b.db.seq
    assert a.save("issues", issue(photos=["ph1"]), files=FileOps(put=[{**photo, "caption": "고침"}], replace={"ph1"}))[0]
    assert b.store.seq() == seq                                     # 기록은 그대로라 바뀐 것을 알 수 없음
    for pc in (a, b):
        assert pc.db.files.get("ph1")["caption"] == "고침"


def test_document_cache_is_bounded(srv, a, monkeypatch):
    docs = [{**att(f"d{i}", "YQ==" * 250), "kind": "doc"} for i in range(5)]
    a.save("issues", issue(), files=FileOps(put=docs))
    monkeypatch.setattr(RF, "CACHE_MAX", 3500)
    f = RemoteFiles(a.client)
    srv.gate.seen.clear()
    one = f.get("d0")
    one["name"] = "바꿈"
    assert f.get("d0")["name"] == "d0.txt" and len(srv.gate.seen) == 1
    f.get_many([f"d{i}" for i in range(5)])
    assert f._size <= 3500 and 0 < len(f._cache) < 5
    srv.gate.seen.clear()
    f.get("d4")
    assert not srv.gate.seen
    f.get("d0")
    assert len(srv.gate.seen) == 1


def test_files_while_down(srv, a):
    a.save("issues", issue(), files=FileOps(put=[att("fz1")]))
    srv.gate.close()
    for ask in (lambda: a.db.files.get("fz1"), lambda: a.db.files.get_many(["fz1"])):
        with pytest.raises(Offline):
            ask()
    assert a.db.files.get_many(["../x"]) == []


def test_files_without_data_folder():
    db = Db({}, {})
    assert db.files.get("x") is None and db.files.get_many(["x"]) == []


# ---------------------------------------------------------------- 주소 · 답 · 인증서
@pytest.mark.parametrize("url", ["http://nas", "http://10.0.0.2:8000", "ftp://127.0.0.1", "nas:8000", "https://", "https://kim:pw1@nas", "https://nas/?a=1",
                                 "https://nas/#x", "https://nas:pw2", "http://localhost.nas", "http://127.0.0.1@nas", ""])
def test_plain_http_refused(url):
    with pytest.raises(ValueError) as e:
        Client(url)
    assert "pw" not in str(e.value) and e.value.__cause__ is None


def test_accepted_urls():
    for url in ("https://nas", "https://nas:8443/", "http://127.0.0.1:8000", "http://localhost:8000"):
        Client(url)


def test_redirect_is_not_followed(gate, a):
    other = Gate()
    gate.plan = [("/api/seq", say(302, b"", f"Location: http://127.0.0.1:{other.port}/api/seq"))]
    with pytest.raises(Refused, match="답을 읽을 수 없습니다"):
        at(gate).get("/api/seq")
    assert not other.seen and len(gate.seen) == 1
    other.close()


GOOD = gzip.compress(b'{"seq":1}')


@pytest.mark.parametrize("act", [
    say(200, b"<html>login</html>"), say(200, b"[1]"), say(200, b""), say(200, b"\xff\xfe"), say(200, b"[" * 100000), say(404, b"<html>none</html>"),
    say(200, GOOD[:-9], "Content-Encoding: gzip"), say(200, b"not gzip", "Content-Encoding: gzip"), say(200, b"x", "Content-Encoding: br"),
    say(200, gzip.compress(b" " * 5000 + b"{}"), "Content-Encoding: gzip"), say(200, b" " * 5000 + b"{}")])
def test_unreadable_answers(gate, monkeypatch, act):
    monkeypatch.setattr(RC, "ANSWER_MAX", 4000)
    gate.plan = [("/", act)]
    with pytest.raises(Refused, match="답을 읽을 수 없습니다") as e:
        at(gate).get("/api/seq")
    assert e.value.code == "bad_answer"


def test_good_gzip(gate):
    gate.plan = [("/", say(200, GOOD, "Content-Encoding: gzip"))]
    assert at(gate).get("/api/seq") == {"seq": 1}


@pytest.mark.parametrize("act", [lambda f: b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{}", lambda f: None, lambda f: b"SSH-2.0\r\n\r\n",
                                 say(502, b"<html>Bad Gateway</html>")])
def test_cut_answers(gate, act):
    gate.plan = [("/", act)]
    with pytest.raises(Offline, match=DOWN):
        at(gate).get("/api/seq")


def test_html_answer_to_a_save(srv, a):
    """앞의 프록시가 서버 대신 답함 — 저장됐는지 모름."""
    srv.gate.plan = [("/api/sync", say(200, b"<html></html>"))] * 2
    ok, err, _ = a.save("issues", issue())
    assert not ok and "확인하지 못했습니다" in err
    assert a.save("issues", issue())[0]


def test_proxy_settings_are_ignored(srv, monkeypatch):
    other = Gate()
    for k in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(k, f"http://127.0.0.1:{other.port}")
    monkeypatch.delenv("no_proxy", raising=False)
    assert srv.client("kim").get("/api/seq")["seq"] == srv.pg.seq() and not other.seen
    other.close()


@pytest.fixture(scope="session")
def cert(tmp_path_factory):
    """시험할 때만 만드는 인증서 (127.0.0.1)."""
    exe = shutil.which("openssl")
    if not exe:
        pytest.skip("openssl 이 없음")
    d = tmp_path_factory.mktemp("cert")
    (d / "c.cnf").write_text("[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=qis-test\n[v3]\nbasicConstraints=critical,CA:TRUE\n"
                             "keyUsage=critical,keyCertSign,digitalSignature\nsubjectKeyIdentifier=hash\nsubjectAltName=IP:127.0.0.1\n")
    subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", d / "c.cnf", "-keyout", d / "k.pem", "-out", d / "c.pem"],
                   check=True, capture_output=True)
    return d


def test_certificate(cert, srv, tmp_path):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert / "c.pem", cert / "k.pem")
    g = Gate(srv.port, tls)
    url = f"https://127.0.0.1:{g.port}"
    with pytest.raises(Offline, match="인증서") as e:
        Client(url).login("kim", srv.pw["kim"])
    assert str(e.value).startswith(DOWN) and not g.seen
    c = Client(url, ca=cert / "c.pem")
    c.login("kim", srv.pw["kim"])
    w = RemoteWriter(c, c.user)
    r = w.sync([{"coll": "issues", "id": "i1", "data": issue("i1"), "rev": 0}], files=FileOps(put=[att("big1", "YQ==" * 300000)]))
    assert r["results"][0]["ok"] and r["files"]["saved"] and RemoteFiles(c).get("big1")["name"] == "big1.txt"
    with pytest.raises(Offline, match="인증서"):                    # 이름이 다름
        Client(f"https://localhost:{g.port}", ca=cert / "c.pem").get("/api/health")
    g.close()
    (tmp_path / "bad.pem").write_text("x")
    for bad in ("bad.pem", "none.pem"):
        with pytest.raises(ValueError, match="인증서"):
            Client(url, ca=tmp_path / bad)


def test_secrets_are_never_shown(srv, a, gate, caplog):
    caplog.set_level(logging.DEBUG)
    c = at(gate)
    token, pw = "tok-SECRET-1", "pw-SECRET-1"
    login = json.dumps({"token": token, "user": a.client.user}).encode()
    gate.plan = [("/api/login", say(200, login))]
    out = c.login("kim", pw)
    said = [repr(out), repr(c), str(c), repr(RemoteWriter(c, c.user)), repr(RemoteStore(c)), repr(RemoteFiles(c))]
    bad = [say(401, b'{"error":"login","message":"x"}'), say(200, b"<html>"), say(500, b"x"), say(302), lambda f: None, lambda f: b"junk\r\n\r\n",
           say(403, b'{"error":"forbidden","message":"x"}'), say(426, b'{"error":"old_client","message":"x"}')]
    for act in bad:
        for go in (lambda: c.get("/api/seq"), lambda: c.login("kim", pw), lambda: c.post("/api/password", {"old": pw, "new": pw + "2"})):
            gate.plan = [("/", act)]
            with pytest.raises(RemoteError) as e:
                go()
            x = e.value
            while x is not None:
                said += [str(x), repr(x), repr(x.args), repr(vars(x))]
                x = x.__cause__ or x.__context__
    gate.plan = [("/api/login", say(200, json.dumps({"token": "tok-SECRET\r\nX: 1", "user": {"id": 1}}).encode()))]
    with pytest.raises(Refused) as e:
        c.login("kim", pw)
    said += [repr(e.value), caplog.text]
    assert "SECRET" not in "".join(said)


def test_everything_is_an_oserror():
    for e in (Offline("x"), NeedLogin("x"), Outdated("x"), Refused("c", "x"), Unconfirmed("x")):
        assert isinstance(e, OSError) and str(e) == "x"
    assert Refused("c", "x").code == "c" and isinstance(Unconfirmed("x"), Offline)


# ---------------------------------------------------------------- 화면
@pytest.fixture()
def boxes(monkeypatch, qapp):
    said = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a: said.append(text)))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    return said


PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def texts(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if not x.isHidden())


def test_attach_box_while_down(srv, a, boxes):
    from qis.ui.attach_box import AttachBox, PhotoPicker
    a.save("issues", issue(photos=["ph1"]), files=FileOps(put=[{"id": "ph1", "name": "a.png", "data": PNG}]))
    srv.gate.close()
    for mode in ("photo", "doc", "chip"):
        box = AttachBox(a.db, ["ph1"], mode=mode, notify=boxes.append)
        assert box.ids() == ["ph1"] and DOWN in texts(box) and "없는 첨부" not in texts(box)
        assert not box.remove(0) and box.ids() == ["ph1"] and not box.has_changes() and "불러오지 못한" in boxes[-1]
        box.open(0)
        assert DOWN in boxes[-1]
    assert DOWN in texts(PhotoPicker(a.db, ["ph1"], missing="사진 없음"))
    srv.gate.open()
    box = AttachBox(a.db, ["ph1", "none1"], mode="photo", notify=boxes.append)
    assert DOWN not in texts(box) and box.items[0]["name"] == "a.png" and box.items[1]["_missing"]
    assert "사진 없음" in texts(PhotoPicker(a.db, ["none1"], missing="사진 없음"))


@pytest.mark.parametrize("kind", ["notice", "8d", "far", "ica"])
def test_no_report_without_its_photos(srv, a, boxes, monkeypatch, kind):
    from qis.ui.pages import ncr_print as NP
    d = {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": ["ph1"], "ncrId": "nx1"}
    save_changes(a.db, a.w, [("defects", "dx1", d), ("ncrs", "nx1", {"id": "nx1", "no": "N-1", **NCR, "defectIds": ["dx1"]})],
                 files=FileOps(put=[{"id": "ph1", "name": "a.png", "data": PNG}]))
    made = []
    monkeypatch.setattr(NP, "_write", lambda parent, r, notify: made.append(r["html"]) or "x.pdf")

    def go():
        return NP.save_pdf(None, a.db, kind, "nx1") if kind in ("notice", "8d") else NP.save_defect_pdf(None, a.db, kind, "dx1")
    assert go() == "x.pdf" and PNG in made[0]
    srv.gate.close()
    assert go() == "" and len(made) == 1 and DOWN in boxes[-1] and not NP.busy()
    srv.gate.open()


def test_a3_and_inspection_while_down(srv, a, boxes, monkeypatch):
    from qis.ui.pages import insp as IP
    from qis.ui.pages import prog as PR
    srv.gate.close()

    class Page:
        lst = type("L", (), {"sel": {"kind": "defect", "id": "d1"}})()
        db, _a3, note = a.db, None, staticmethod(boxes.append)
    monkeypatch.setattr(PR.A, "a3_ready", lambda *x: "")
    monkeypatch.setattr(PR.PG, "prog_bundle", lambda *x: {})
    monkeypatch.setattr(PR.A, "a3_html", lambda db, k, i, photos: photos(["ph1"]))
    assert PR.ProgPage.a3_report(Page()) is None and DOWN in boxes[-1]
    files, why = IP._files_of(a.db, ["ph1"])
    assert files == {} and why.startswith(DOWN)
    srv.gate.open()
    assert IP._files_of(a.db, ["ph1"]) == ({}, "")


def _issue(a):
    from qis.ui.pages.issue_form import IssueFormDialog
    w = IssueFormDialog(a.db, a.w)
    w.w["title"].setText("두 번 누름")
    return w


def _ncr(a):
    from qis.ui.pages.ncr_form import NcrDialog
    w = NcrDialog(a.db, a.w)
    w.f.values.update(title="두 번 누름", supplierId=a.db.c["suppliers"][0]["id"], basis="기타")
    return w


def _sup(a):
    from qis.ui.pages.master import SupDialog
    w = SupDialog(a.db, a.w)
    w.ed["name"].setText("두 번 누름")
    return w


def _part(a):
    from qis.ui.pages.master import PartDialog
    w = PartDialog(a.db, a.w)
    w.ed["partNo"].setText("두 번 누름")
    return w


@pytest.mark.parametrize(("coll", "make"), [("issues", _issue), ("ncrs", _ncr), ("suppliers", _sup), ("parts", _part)])
def test_pressing_save_again_in_a_window_makes_one(srv, a, boxes, coll, make):
    """저장됐는지 모르는 채 창에서 다시 누름 — 새 기록이 둘이 되지 않음."""
    n = len(srv.rows("SELECT 1 FROM records WHERE coll=?", (coll,)))
    w = make(a)
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    assert not w.save() and "확인하지 못했습니다" in boxes[-1]
    time.sleep(0.01)
    w.save()
    assert len(srv.rows("SELECT 1 FROM records WHERE coll=?", (coll,))) == n + 1
    w.deleteLater()


def test_month_review_is_one_record(srv, a, qapp):
    """저절로 다시 저장하는 검토 의견도 한 달에 하나."""
    from qis.ui.pages.report import ReportPage
    page = ReportPage(a.db, a.w)
    month = page._rev_shown
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    page._rev_pending[month] = {"issues": "글"}
    assert not page.rev_flush()
    time.sleep(0.01)
    page.rev_flush()
    assert len(srv.rows("SELECT 1 FROM records WHERE coll='reviews' AND data LIKE ?", (f'%"{month}"%',))) == 1
    page._rev_timer.stop()
