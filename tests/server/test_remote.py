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

import ncr_links as NL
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
from qis.remote import Client, NeedLogin, Offline, Outdated, Refused, RemoteError, RemoteFiles, RemoteStore, RemoteWriter, Unconfirmed, Unreadable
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
        self.rule = lambda path: None           # 계획이 없을 때: 주소 → 할 일 (늘)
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
                rule = self.rule(path)
                out = act[1](forward) if act else rule(forward) if rule else forward()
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
        self.app, self.auth, sock = app, app.state.server.auth, _listen()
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


def test_save_lock_timeout_is_not_saved(srv, a, monkeypatch):
    """다른 저장이 잠금을 오래 쥠 — 한 번만 보내고, 저장하지 않았다고만 말함."""
    monkeypatch.setattr(srv.pg, "_lock_wait", 0.3)
    with srv.pg.tx():
        ok, err, _ = a.save("issues", issue())
    assert not ok and "저장하지 않았습니다" in err and "확인하지 못했습니다" not in err and len(srv.gate.paths()) == 1
    assert a.save("issues", issue())[0]


def test_busy_after_a_lost_answer(srv, a):
    """앞의 것은 모르고 다시 보낸 것은 하지 않음 — '저장하지 않았다' 고 하지 않음."""
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", say(503, json.dumps({"error": "busy", "message": "저장하지 않았습니다"}).encode()))]
    ok, err, _ = a.save("issues", issue())
    assert not ok and "저장됐는지 확인하지 못했습니다" in err and "저장하지 않았습니다" not in err
    assert a.save("issues", issue())[0] and len(srv.rows("SELECT 1 FROM audit WHERE rec_id='new1'")) == 1


def test_same_numbers_on_both_sides():
    import qis.files
    import qis.write.attach
    import qis_server
    assert RC.API == qis_server.API
    assert qis.write.attach.FILE_ID_RE is qis.files.FILE_ID_RE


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


def restored(srv, seq: int, *gone) -> None:
    """서버의 DB 를 백업에서 되살린 것으로: 순번은 seq, gone 은 그 백업에 없던 기록."""
    with srv.pg.tx() as c:
        for i in gone:
            c.execute("DELETE FROM records WHERE id=?", (i,))
        c.execute("UPDATE meta SET v=? WHERE k='seq'", (str(seq),))
        srv.pg.new_id(c)


@pytest.mark.parametrize("more", [-1, 0, 5])
def test_restored_db_is_read_from_the_start(srv, a, b, more):
    """되살린 서버의 순번이 낮든 같든 높든 — 백업에 없던 기록이 남지 않음."""
    a.save("issues", issue("i1"))
    a.save("issues", issue("i2"))
    b.pull()
    was = b.db.db_id
    assert was == srv.pg.db_id() and b.store.mark() == (was, b.db.seq)
    seq = b.db.seq + more
    restored(srv, seq, "i2")
    assert b.store.mark() == (srv.pg.db_id(), seq)
    b.pull()
    assert b.db.by_id("issues", "i1") and b.db.by_id("issues", "i2") is None and ("issues", "i2") not in b.db.revs
    assert (b.db.seq, b.db.db_id) == (seq, srv.pg.db_id()) and b.db.db_id != was


def test_restored_between_two_pages(srv, a, monkeypatch):
    """나눠 받는 도중에 바뀌어도 두 DB 의 기록이 섞이지 않음."""
    for i in range(6):
        a.save("issues", issue(f"i{i}"))
    monkeypatch.setattr(R, "CHANGES_MAX", 1500)
    c = PC(srv, "kim")
    seen = []

    def act(forward):
        out = forward()
        if not seen:
            seen.append(1)
            restored(srv, srv.pg.seq() + 3, "i5")
        return out
    srv.gate.plan = [("/api/changes", act)]
    d = Db.from_store(RemoteStore(c.client))
    assert seen and d.by_id("issues", "i5") is None and d.by_id("issues", "i4") and d.db_id == srv.pg.db_id()


def test_save_built_on_the_old_db_is_not_done(srv, a):
    """되살린 뒤 새로 읽기 전에 저장 — 거부되고 아무것도 바뀌지 않음. 새로 읽으면 됨."""
    a.save("issues", issue())
    restored(srv, srv.pg.seq())
    asked, before = [], snap(a.db)
    a.db.on_conflict = lambda: asked.append(1)
    ok, err, _ = a.save("issues", issue(title="고침"), files=FileOps(put=[att("fa1")]))
    assert not ok and "다른 것으로 바뀌어 저장하지 않았습니다" in err and "확인하지 못했습니다" not in err
    assert snap(a.db) == before and asked and srv.rec("issues", "new1")["title"] == "처음" and not (srv.dir / "files" / "fa").exists()
    a.pull()
    assert a.save("issues", issue(title="고침"))[0]


@pytest.mark.parametrize("read", [False, True])
def test_unknown_save_is_forgotten_after_a_restore(srv, a, read):
    """저장됐는지 모르던 것은 옛 DB 의 일 — 새 DB 에서 '이미 들어갔을 수 있음' 으로 보지 않음."""
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    assert "확인하지 못했습니다" in a.save("issues", issue())[1]
    restored(srv, srv.pg.seq() - 1, "new1")
    srv.restart()
    if not read:
        ok, err, _ = a.save("issues", issue())
        assert not ok and "저장하지 않았습니다" in err and "확인하지 못했습니다" not in err
    a.pull()
    a.w.seen(a.db.revs, a.db.db_id)
    assert a.w._kept is None and not a.w._doubt
    srv.gate.seen.clear()
    assert a.save("issues", issue())[0]
    assert json.loads(srv.gate.paths()[0][3])["db"] == srv.pg.db_id() and a.db.revs["issues", "new1"] == 1


def test_attempt_of_the_old_db_is_not_repeated(srv, a):
    """적어 둔 번호 (again) 도 버림."""
    from qis.domain import again
    from qis.domain.defect_form import uid

    def make():
        i = uid()
        return [("issues", i, issue(i))]
    one = again.build(a.db, a.db, "k", make)
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    assert "확인하지 못했습니다" in save_changes(a.db, a.w, one)[1]
    assert again.build(a.db, a.db, "k", make)[0][1] == one[0][1]
    restored(srv, srv.pg.seq() - 1, one[0][1])
    a.pull()
    assert again.build(a.db, a.db, "k", make)[0][1] != one[0][1]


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


def test_unchanged_photo_is_not_sent_again(srv, a):
    """사진은 볼 때마다 물어보지만, 그대로면 내용은 다시 받지 않음."""
    pic = {**att("ph1", secrets.token_hex(10000)), "kind": "photo"}
    a.save("issues", issue(photos=["ph1"]), files=FileOps(put=[pic, att("ph2")]))
    sizes = []
    srv.gate.rule = lambda path: (lambda forward: (sizes.append(len(out := forward())), out)[1])
    one = a.db.files.get("ph1")
    one["name"] = "바꿈"
    assert a.db.files.get("ph1") == {**one, "name": "ph1.txt"} and a.db.files.get_many(["ph2", "ph1"])[1]["data"] == pic["data"]
    assert len(sizes) == 3 and max(sizes[1:]) < 1000
    with srv.pg.tx() as c:                                          # 지운 사진은 들고 있어도 없는 것
        c.execute("UPDATE files SET deleted=1 WHERE id='ph1'")
    assert a.db.files.get("ph1") is None


def test_photos_do_not_fill_the_memory(srv, a, monkeypatch):
    a.save("issues", issue(), files=FileOps(put=[att(f"p{i}", "YQ==" * 250) for i in range(5)]))
    monkeypatch.setattr(RF, "CACHE_MAX", 3500)
    f = RemoteFiles(a.client)
    assert len(f.get_many([f"p{i}" for i in range(5)])) == 5 and f._size <= 3500 and 0 < len(f._cache) < 5
    assert len(f.get_many([f"p{i}" for i in range(5)])) == 5


@pytest.mark.parametrize("wrong", [{"same": ["ph1"]}, {"same": "x"}, {"tags": []}, {"tags": {"ph1": 3}, "files": [{}]}])
def test_wrong_answer_about_photos(srv, a, wrong):
    body = {"files": [], "rest": [], "missing": [], "unreadable": [], "same": [], "tags": {}, **wrong}
    srv.gate.plan = [("/api/files/get", say(200, json.dumps(body).encode()))]
    with pytest.raises(Refused, match="읽을 수 없습니다"):
        a.db.files.get("ph1")


def test_files_are_forgotten_after_a_restore(srv, a):
    """되살린 DB 의 같은 번호에 다른 문서 — 들고 있던 것을 보이지 않음."""
    a.save("issues", issue(), files=FileOps(put=[{**att("d1"), "kind": "doc"}]))
    a.pull()
    assert a.db.files.get("d1")["name"] == "d1.txt"
    p = srv.dir / "files" / "d1" / "d1.json"
    p.write_text(json.dumps({**att("d1"), "kind": "doc", "name": "다른 것"}), encoding="utf-8")
    restored(srv, srv.pg.seq() + 1)
    held = threading.Event()

    def late(forward):                                              # 옛 DB 의 답이 새로 읽은 뒤에 옴
        out = forward()
        held.wait(10)
        return out
    a.store.files.forget()
    srv.gate.plan = [("/api/files/get", late)]
    t = threading.Thread(target=lambda: a.db.files.get("d1"))
    t.start()
    while srv.gate.plan:
        time.sleep(0.01)
    a.pull()
    held.set()
    t.join()
    assert not a.store.files._cache and a.db.files.get("d1")["name"] == "다른 것"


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
    (tmp_path / "empty.cer").write_bytes(b"")
    (tmp_path / "cut.cer").write_bytes(ssl.PEM_cert_to_DER_cert((cert / "c.pem").read_text())[:-9])
    for bad in ("bad.pem", "none.pem", "empty.cer", "cut.cer"):
        with pytest.raises(ValueError, match="인증서"):
            Client(url, ca=tmp_path / bad)


def test_certificate_in_der(cert, srv, tmp_path):
    """윈도우가 내보낸 .cer (DER) — 고른 파일도, 데이터 폴더에 둔 사본도."""
    from qis.remote import config
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert / "c.pem", cert / "k.pem")
    g = Gate(srv.port, tls)
    url, ca = f"https://127.0.0.1:{g.port}", tmp_path / "회사.cer"
    ca.write_bytes(ssl.PEM_cert_to_DER_cert((cert / "c.pem").read_text()))
    config.save(tmp_path / "pc", url, str(ca))
    for f in (ca, config.load(tmp_path / "pc")["ca"]):
        Client(url, ca=f).check()
    g.close()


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
    (srv.dir / "files" / "ph" / "ph1.json").unlink()                # 목록에는 있는데 파일이 없음
    assert go() == "" and len(made) == 1 and "읽지 못했습니다" in boxes[-1]
    with srv.pg.tx() as c:
        c.execute("UPDATE files SET deleted=1 WHERE id='ph1'")      # 지운 첨부 — 전처럼 빼고 만듦
    assert go() == "x.pdf" and PNG not in made[-1]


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


def unsure(srv, start="/api/sync"):
    """저장은 되지만 답을 두 번 다 잃음."""
    srv.gate.plan = [(start, lose()), (start, lose())]


def count(srv, coll) -> int:
    return srv.rows("SELECT COUNT(*) n FROM records WHERE coll=? AND deleted=0", (coll,))[0]["n"]


def same_bytes(srv) -> bool:
    return len({x[3] for x in srv.gate.paths()}) == 1


def _issue(a):
    from qis.ui.pages.issue_form import IssueFormDialog
    w = IssueFormDialog(a.db, a.w)
    w.w["title"].setText("두 번 누름")
    w.contain.setChecked(True)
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
    w.add_contact() if hasattr(w, "add_contact") else None
    return w


def _part(a):
    from qis.ui.pages.master import PartDialog
    w = PartDialog(a.db, a.w)
    w.ed["partNo"].setText("두 번 누름")
    return w


def _qrqc(a):
    from qis.ui.pages.qrqc_form import QrqcFormDialog
    w = QrqcFormDialog(a.db, a.w)
    w.w["part"].setText("래치")
    w.w["line"].setEditText("1라인")
    w.w["issue"].setPlainText("두 번 누름")
    return w


def _case(a):
    from qis.ui.pages import rca_new
    w = rca_new.NewCaseDialog(a.db, a.w)
    w.w["Title"].setText("두 번 누름")
    w.save = w.register
    return w


def _defect(a):
    """이슈에서 등록한 불량 — 이슈의 '분류' 기록이 함께 생김."""
    from qis.ui.pages.defect_form import DefectForm
    assert a.save("issues", issue("i9"))[0]
    a.srv.gate.seen.clear()
    w = DefectForm(a.db, a.w, issue_id="i9")
    w.lack = None
    return w


WINDOWS = [("issues", _issue), ("ncrs", _ncr), ("suppliers", _sup), ("parts", _part), ("qrqcs", _qrqc), ("cases", _case), ("defects", _defect)]


@pytest.mark.parametrize(("coll", "make"), WINDOWS)
def test_pressing_save_again_in_a_window_makes_one(srv, a, boxes, monkeypatch, coll, make):
    """저장됐는지 모르는 채 창에서 다시 누름 — 저장됐다고 답하고, 같은 바이트이고, 기록은 하나."""
    from qis.domain import defect_form as DF
    monkeypatch.setattr(DF, "missing", lambda *x: [])
    n = count(srv, coll)
    w = make(a)
    unsure(srv)
    assert not w.save() and "확인하지 못했습니다" in boxes[-1]
    time.sleep(0.01)
    assert w.save() is True, boxes[-1]
    assert len(srv.gate.paths()) == 3 and same_bytes(srv) and count(srv, coll) == n + 1
    w.deleteLater()


@pytest.mark.parametrize("arrived", [True, False])
def test_changed_input_after_an_unknown_save(srv, a, boxes, arrived):
    """모르는 채 내용을 고쳐 다시 누름 — 새로 만들어 보냄. 처음 것이 들어가 있으면 막고 알리고, 아니면 고친 내용으로 하나."""
    w = _issue(a)
    n = count(srv, "issues")
    act = lose() if arrived else (lambda forward: None)
    srv.gate.plan = [("/api/sync", act)] * 2
    assert not w.save()
    first = json.loads(srv.gate.paths()[0][3])["changes"][-1]["data"]
    time.sleep(0.01)
    w.w["title"].setText("고침")
    assert w.save() is not arrived
    again = json.loads(srv.gate.paths()[-1][3])["changes"][-1]["data"]
    assert again["title"] == "고침" and again["id"] == first["id"] and again["updatedAt"] != first["updatedAt"]
    assert count(srv, "issues") == n + 1 and (not arrived or "앞서 보낸 저장이" in boxes[-1])
    w.deleteLater()


@pytest.fixture()
def rca(monkeypatch, boxes):
    from qis.ui.pages import rca_new
    opened = []
    monkeypatch.setattr(rca_new, "ask", lambda *x, **k: True)
    monkeypatch.setattr(rca_new, "_open", lambda parent, db, writer, cid, *x, **k: opened.append(cid))
    return opened


@pytest.mark.parametrize("src", ["defect", "ncr", "issue", "qrqc"])
def test_rca_request_makes_one_case(srv, a, boxes, rca, src):
    from qis.ui.pages import rca_new
    d = {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": [], "ncrId": "nx1" if src == "ncr" else ""}
    ch = [("defects", "dx1", d), ("ncrs", "nx1", {"id": "nx1", "no": "N-1", **NCR, "defectIds": ["dx1"] if src == "ncr" else []}), ("issues", "ix1", issue("ix1")),
          ("qrqcs", "qx1", {"id": "qx1", "no": "Q-1", "date": "2026-11-20", "part": "래치", "issue": "걸림", "crit": {}, "logs": []})]
    assert save_changes(a.db, a.w, ch)[0]
    n = count(srv, "cases")
    srv.gate.seen.clear()
    go, rid = {"defect": (rca_new.from_defect, "dx1"), "ncr": (rca_new.from_ncr, "nx1"), "issue": (rca_new.from_issue, "ix1"),
               "qrqc": (rca_new.from_qrqc, "qx1")}[src]
    unsure(srv)
    assert not go(None, a.db, a.w, rid) and "확인하지 못했습니다" in boxes[-1] and not rca
    time.sleep(0.01)
    assert go(None, a.db, a.w, rid) is True, boxes[-1]
    assert same_bytes(srv) and count(srv, "cases") == n + 1 and a.db.by_id("cases", rca[0])


def test_rca_request_after_a_refresh(srv, a, boxes, rca):
    """모르는 채 새로 읽음 — 이미 있는 RCA 를 엶. 연결을 풀고 다시 요청하면 새 RCA."""
    from qis.ui.pages import rca_new
    a.save("defects", {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": []})
    n = count(srv, "cases")
    unsure(srv)
    assert not rca_new.from_defect(None, a.db, a.w, "dx1")
    a.pull()
    rca_new.from_defect(None, a.db, a.w, "dx1")
    assert count(srv, "cases") == n + 1 and rca == [a.db.by_id("defects", "dx1")["caseId"]]
    assert a.save("defects", {**a.db.by_id("defects", "dx1"), "caseId": ""})[0]
    assert rca_new.from_defect(None, a.db, a.w, "dx1") is True and count(srv, "cases") == n + 2


def test_rca_request_after_the_first_was_deleted(srv, a, b, boxes, rca):
    """들어간 줄 모르던 RCA 를 다른 사람이 지움 — 같은 번호로 끝없이 거부되지 않음."""
    from qis.ui.pages import rca_new
    d = {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": []}
    a.save("defects", d)
    unsure(srv)
    assert not rca_new.from_defect(None, a.db, a.w, "dx1")
    b.pull()
    cid = b.db.by_id("defects", "dx1")["caseId"]
    assert save_changes(b.db, b.w, [("cases", cid, None), ("defects", "dx1", {**b.db.by_id("defects", "dx1"), "caseId": ""})])[0]
    n = count(srv, "cases")
    for _ in range(2):
        a.pull()
        if rca_new.from_defect(None, a.db, a.w, "dx1"):
            break
    assert count(srv, "cases") == n + 1 and rca and rca[0] != cid


@pytest.mark.parametrize("what", ["action", "analysis", "field", "delete"])
def test_pressing_again_in_the_rca_window(srv, a, boxes, monkeypatch, what):
    from qis.domain import rca_new as N
    from qis.ui.pages import rca_case
    monkeypatch.setattr(rca_case, "_confirm", lambda *x, **k: True)
    d = N.new_case(a.db, {"Title": "RCA"})
    assert save_changes(a.db, a.w, d.changes)[0]
    w = rca_case.CaseDialog(a.db, a.w, d.ret)
    srv.gate.seen.clear()
    n = count(srv, "actions")
    go = {"action": w.add_act, "analysis": lambda: w.ana_add("5why"), "field": lambda: w.set("Title", "고침"), "delete": w.delete_case}[what]
    unsure(srv)
    assert not go()
    time.sleep(0.01)
    assert go(), boxes[-1]
    assert same_bytes(srv) and count(srv, "actions") == n + (what == "action")
    w.deleteLater()


def test_pressing_again_in_the_logbook(srv, a, boxes):
    """진행 기록 추가 — 기록 번호 · 쓴 시각은 누를 때마다 생김."""
    from qis.ui.pages.ncr_actions import Actions
    assert a.save("ncrs", {"id": "nx1", "no": "N-1", **NCR, "notifyDate": "2026-11-20"})[0]
    srv.gate.seen.clear()
    act = Actions(None, a.db, a.w, boxes.append, lambda: None, ask=lambda *x, **k: True)
    unsure(srv)
    v = {"method": "전화", "party": "협력사", "text": "독촉"}
    assert not act.nudge("nx1", v)
    time.sleep(0.01)
    assert act.nudge("nx1", v), boxes[-1]
    assert same_bytes(srv) and len(srv.rec("ncrs", "nx1")["logs"]) == 1


def test_pressing_again_in_the_log_window(srv, a, boxes):
    """기록 창 — 기록 번호 · 쓴 시각. 두 번 만들어도 화면의 기록장에 두 줄이 되지 않음."""
    from qis.ui.pages.logbook import LogDialog
    assert a.save("issues", issue("ix1"))[0]
    srv.gate.seen.clear()
    w = LogDialog(a.db, a.w, "ix1", kind="issue")
    w._mode(("add",))
    w.e_text.setPlainText("전화함")
    unsure(srv)
    assert not w.commit() and "확인하지 못했습니다" in boxes[-1]
    time.sleep(0.01)
    assert w.commit(), boxes[-1]
    assert same_bytes(srv) and [x["text"] for x in srv.rec("issues", "ix1")["logs"]].count("전화함") == 1
    w.deleteLater()


def test_import_again_from_a_new_window(srv, a, boxes):
    """가져오기 창은 저장하지 못하면 닫힘 — 다시 열어 같은 것을 가져와도 두 번 등록되지 않음."""
    from qis.ui.pages.master_imp import MasterImportDialog
    n = count(srv, "suppliers")

    def go():
        w = MasterImportDialog(a.db, "sup", a.w)
        w.paste.setPlainText("업체명\t담당자\n새회사하나\t김\n새회사둘\t이")
        w._pasted()
        return w.apply()
    unsure(srv)
    assert not go()
    time.sleep(0.01)
    assert go(), boxes
    assert same_bytes(srv) and count(srv, "suppliers") == n + 2


# 모르는 저장 뒤의 다른 일 — 앞의 번호를 물려받지 않고, 앞의 것을 잊지도 않음
NO_ANSWER = [lose(), lambda forward: None]                           # 들어갔는데 답을 잃음 · 가지도 않음


@pytest.fixture(params=[(0, 0), (1, 0), (0, 1), (1, 1)], ids=["arrived", "lost", "arrived-tidied", "lost-tidied"])
def case(request, srv, a, boxes, monkeypatch):
    """RCA 창 · 방금 만든 RCA 하나. w.unsure(): 다음 저장의 결과를 모름. tidied: 읽을 때 정리된 기록이 다음 저장에 함께 감."""
    from qis.domain import rca_new as N
    from qis.ui.pages import rca_case
    monkeypatch.setattr(rca_case, "_confirm", lambda *x, **k: True)
    d = N.new_case(a.db, {"Title": "RCA"})
    assert save_changes(a.db, a.w, d.changes)[0]
    w = rca_case.CaseDialog(a.db, a.w, d.ret)
    if request.param[1]:
        x = next(x for x in a.db.c["defects"] if x["id"] == "d3")
        a.db.put("defects", {**x, "memo": "정리"})
        a.db.stored["defects"]["d3"]["memo"] = ""
    w.arrived = not request.param[0]
    w.unsure = lambda: setattr(srv.gate, "plan", [("/api/sync", NO_ANSWER[request.param[0]])] * 2)
    srv.gate.seen.clear()
    yield w
    w.deleteLater()


def acts(srv, w) -> list:
    return sorted(x["Title"] for x in (json.loads(r["data"]) for r in srv.rows("SELECT data FROM records WHERE coll='actions' AND deleted=0", ()))
                  if x.get("CaseId") == w.cid)


def test_another_action_after_an_unknown_one(srv, a, boxes, case):
    n = len(acts(srv, case))
    case.unsure()
    assert not case.add_act() and "확인하지 못했습니다" in boxes[-1]
    told = len(boxes)
    assert case.ghost("발생대책", "볼트 교체", "") is True and len(boxes) == told and "등록했습니다" in case.msg.text()
    assert "볼트 교체" in acts(srv, case) and len(acts(srv, case)) == n + 1 + case.arrived
    log = [x for x in srv.rec("cases", case.cid)["Log"] if "볼트 교체" in x["text"]]
    assert len(log) == 1 and srv.rec("actions", log[0]["actId"])["Title"] == "볼트 교체"


def test_two_ghosts_after_an_unknown_one(srv, a, boxes, case):
    case.unsure()
    assert not case.ghost("발생대책", "가", "")
    first = case.ghost("발생대책", "나", "")
    if case.arrived:                                                # 첫 저장이 RCA 기록도 고쳤으므로 거부되고 알림 → 새로 읽은 뒤에는 됨
        assert not first and "앞서 보낸 저장이" in boxes[-1] and acts(srv, case).count("나") == 0
        a.pull()
        assert case.ghost("발생대책", "나", "")
    else:
        assert first and case.ghost("발생대책", "가", "")
    assert acts(srv, case).count("가") == 1 and acts(srv, case).count("나") == 1


@pytest.mark.parametrize("between", ["field", "ghost", "analysis"])
def test_add_again_after_another_save_makes_one(srv, a, boxes, case, between):
    """모르는 '+ 조치 추가' → 다른 저장이 됨 → 다시 '+ 조치 추가' — 조치는 하나."""
    n = len(acts(srv, case))
    case.unsure()
    assert not case.add_act()
    assert {"field": lambda: case.set("Title", "고침"), "ghost": lambda: case.ghost("발생대책", "나", ""),
            "analysis": lambda: case.ana_add("5why")}[between]()
    assert case.add_act() is True, boxes[-1]
    assert len(acts(srv, case)) == n + 1 + (between == "ghost") and acts(srv, case).count("") == 1
    a.pull()
    assert case.add_act() and acts(srv, case).count("") == 2       # 결과를 본 뒤에는 새 조치


def test_action_list_remembers_each_edit(srv, a, boxes, case):
    """조치 목록 — 한 칸의 결과를 모르는 채 다른 조치를 고쳐도, 다시 고친 것이 거부되지 않음."""
    from qis.ui.pages.rca import RcaPage
    assert case.add_act() and case.add_act()
    x, y = [r["id"] for r in a.db.c["actions"] if r.get("CaseId") == case.cid]
    page = RcaPage(a.db, a.w)
    case.unsure()
    assert not page.act_set(x, "ActionStatus", "완료")
    assert page.act_set(y, "Owner", "이")
    done = page.act_set(y, "ActionStatus", "완료")                  # 첫 저장이 들어갔으면 RCA 기록이 달라져 거부되고 알림
    assert done != case.arrived and (done or "앞서 보낸 저장이" in boxes[-1])
    assert page.act_set(x, "ActionStatus", "완료"), boxes[-1]
    if not done:
        a.pull()
        assert page.act_set(y, "ActionStatus", "완료")
    logs = srv.rec("cases", case.cid)["Log"]
    assert [srv.rec("actions", i)["ActionStatus"] for i in (x, y)] == ["완료"] * 2 and {x, y} <= {g.get("actId") for g in logs}
    page.deleteLater()


@pytest.mark.parametrize("arrived", [True, False])
def test_two_log_entries_on_purpose(srv, a, boxes, arrived):
    from qis.ui.pages.logbook import LogDialog
    from qis.ui.pages.ncr_actions import Actions
    assert a.save("issues", issue("ix1"))[0] and a.save("ncrs", {"id": "nx1", "no": "N-1", **NCR, "notifyDate": "2026-11-20"})[0]
    w = LogDialog(a.db, a.w, "ix1", kind="issue")
    act = Actions(None, a.db, a.w, boxes.append, lambda: None, ask=lambda *x, **k: True)

    def write(text):
        w._mode(("add",))
        w.e_text.setPlainText(text)
        return w.commit()

    def nudge(text):
        return act.nudge("nx1", {"method": "전화", "party": "협력사", "text": text})
    for go, coll, rid in ((write, "issues", "ix1"), (nudge, "ncrs", "nx1")):
        srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
        assert not go("하나")
        if not go("둘"):
            assert arrived and "앞서 보낸 저장이" in "".join(boxes)
            a.pull()
            w._reload()
            assert go("둘")
        logs = [x for x in srv.rec(coll, rid)["logs"] if x["text"] in ("하나", "둘")]
        assert sorted(x["text"] for x in logs) == (["둘", "하나"] if arrived else ["둘"]) and len({x["id"] for x in logs}) == len(logs)
        if not arrived:
            assert go("하나") and len({x["id"] for x in srv.rec(coll, rid)["logs"]}) == len(srv.rec(coll, rid)["logs"])
    w.deleteLater()


# 다른 창 · 단추로도 다시 할 수 있는 일 — 앞의 것의 결과를 알기 전에는 고친 것을 보내지 않음
def names(srv, coll, key) -> list:
    return sorted(str(json.loads(r["data"]).get(key)) for r in srv.rows("SELECT data FROM records WHERE coll=? AND deleted=0", (coll,)))


def _master(kind, head):
    def go(a, rows, db=None):
        from qis.ui.pages.master_imp import MasterImportDialog
        w = MasterImportDialog(db or a.db, kind, a.w)
        w.paste.setPlainText("\n".join([head, *(f"{x}\t{x} 이름" for x in rows)]))
        w._pasted()
        return w.apply()
    return go


def _lines(a, rows, db=None):
    from qis.ui.pages.rcv import RlImportDialog
    w = RlImportDialog(db or a.db, a.w)
    sup = a.db.c["suppliers"][0]["name"]
    w.paste.setPlainText("\n".join(["입고일자\t협력사\t거래명세서-순번\t검사번호\t품번\t입고량\t판정", *(f"2026-11-20\t{sup}\t{x}\t{x}\tP-1\t10\t합격" for x in rows)]))
    w._pasted()
    return w.apply()


def _months(a, rows, db=None):
    from qis.ui.pages.rcv import RiImportDialog
    w = RiImportDialog(db or a.db, a.w)
    sup = a.db.c["suppliers"][0]["name"]
    w.paste.setPlainText("\n".join(["협력사\t월\t입고수량", *(f"{sup}\t{x}\t10" for x in rows)]))
    w.read_paste()
    return w.commit()


def _typed(a, rows, db=None):
    from qis.ui.pages.rcv import ReceiptsDialog
    w = ReceiptsDialog(db or a.db, a.w, "2031-05")
    for x, e in zip(rows, w.edits.values()):
        e.setText(x)
    return w.save()


IMPORTS = {"sup": (_master("sup", "업체명\t담당자"), "suppliers", "name", ["새하나", "새둘", "새셋"]),
           "part": (_master("part", "품번\t품명"), "parts", "partNo", ["NP-1", "NP-2", "NP-3"]),
           "lines": (_lines, "receipts", "inspNo", ["T-1", "T-2", "T-3"]),
           "months": (_months, "receipts", "month", ["2031-01", "2031-02", "2031-03"]),
           "typed": (_typed, "receipts", "qty", ["7771", "7772", "7773"])}


@pytest.mark.parametrize("arrived", [True, False], ids=["arrived", "lost"])
@pytest.mark.parametrize("kind", IMPORTS)
def test_corrected_import_waits_for_the_answer(srv, a, boxes, monkeypatch, kind, arrived):
    """모르는 채 한 줄 더해 다시 가져옴 → 보내지 않고 알림. 새로 읽은 뒤에는 되고, 줄마다 한 건."""
    from qis.ui.pages import rcv as UR
    monkeypatch.setattr(UR, "_confirm", lambda *x, **k: True)
    go, coll, key, rows = IMPORTS[kind]
    was = names(srv, coll, key)
    srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
    assert not go(a, rows[:1]) and "확인하지 못했습니다" in boxes[-1]
    sent = len(srv.gate.paths())
    before = names(srv, coll, key)
    assert not go(a, rows) and "앞서 보낸 가져오기" in boxes[-1] and "열린 창을 모두 닫고" in boxes[-1]
    assert len(srv.gate.paths()) == sent and names(srv, coll, key) == before
    a.pull()
    told = len(boxes)
    assert go(a, rows) and len(boxes) == told, boxes
    assert names(srv, coll, key) == sorted(was + rows)


@pytest.mark.parametrize("arrived", [True, False], ids=["arrived", "lost"])
def test_same_import_and_another_kind(srv, a, boxes, arrived):
    """같은 것은 그대로 다시 보냄 · 협력사를 만들 수 있는 다른 가져오기도 기다림."""
    n = count(srv, "suppliers")
    srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
    assert not IMPORTS["sup"][0](a, ["새하나"])
    assert not IMPORTS["part"][0](a, ["NP-1"]) and "앞서 보낸 가져오기" in boxes[-1]
    assert IMPORTS["sup"][0](a, ["새하나"]) and same_bytes(srv) and count(srv, "suppliers") == n + 1
    assert IMPORTS["part"][0](a, ["NP-1"])


# 고친 것: 뺀 줄 · 바꾼 순서 · 다른 줄 · 지운 칸 (칸은 직접 입력만)
EDITS = {"last": lambda r: r[:2], "middle": lambda r: [r[0], r[2]], "first": lambda r: r[1:], "swap": lambda r: [r[1], r[0], r[2]],
         "replace": lambda r: [*r[:2], r[2][:-1] + "9"], "empty": lambda r: [r[0], "", r[2]], "all": lambda r: [""] * 3}


@pytest.mark.parametrize("arrived", [True, False], ids=["arrived", "lost"])
@pytest.mark.parametrize(("kind", "edit"), [(k, e) for k in IMPORTS for e in EDITS if k == "typed" or e not in ("empty", "all")])
def test_import_with_a_row_taken_out_waits_too(srv, a, boxes, monkeypatch, kind, edit, arrived):
    """모르는 채 줄을 빼거나 바꿔 다시 가져옴 → 같은 것으로 보지 않음. 처음 그대로면 다시 보냄."""
    from qis.ui.pages import rcv as UR
    monkeypatch.setattr(UR, "_confirm", lambda *x, **k: True)
    go, coll, key, rows = IMPORTS[kind]
    was, new = names(srv, coll, key), EDITS[edit](rows)
    srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
    assert not go(a, rows) and "확인하지 못했습니다" in boxes[-1]
    sent, before = len(srv.gate.paths()), names(srv, coll, key)
    assert before == sorted(was + rows * arrived)
    if (kind, edit) == ("months", "swap"):                          # 달 순서로 만들어 줄의 순서는 뜻이 없음 — 처음 것과 같음
        assert go(a, new) and same_bytes(srv) and names(srv, coll, key) == sorted(was + rows)
        return
    assert not go(a, new) and "앞서 보낸 가져오기" in boxes[-1], boxes
    assert len(srv.gate.paths()) == sent and names(srv, coll, key) == before
    if edit == "last":                                              # 처음 그대로 다시 누름
        assert go(a, rows) and same_bytes(srv) and names(srv, coll, key) == sorted(was + rows)
        return
    a.pull()
    told = len(boxes)
    assert go(a, new) and len(boxes) == told, boxes
    if kind == "typed":                                             # 적지 않은 칸은 저장돼 있는 값 그대로
        want = [x for x in [*new, *rows[len(new):] * arrived] if x]
    else:
        want = {*rows, *new} if arrived else new
    assert names(srv, coll, key) == sorted([*was, *want])


@pytest.mark.parametrize("back", [1, 2], ids=["one", "all"])
def test_quantity_put_back_waits_too(srv, a, boxes, back):
    """있던 수량 둘을 고친 결과를 모르는 채 되돌려 놓고 다시 저장 — 저장했다고 하지 않음."""
    assert _typed(a, ["7771", "7772"])
    unsure(srv)
    assert not _typed(a, ["8881", "8882"])
    new = ["8881", "7772"] if back == 1 else ["7771", "7772"]
    assert not _typed(a, new) and "앞서 보낸 가져오기" in boxes[-1] and {"8881", "8882"} <= set(names(srv, "receipts", "qty"))
    a.pull()
    assert _typed(a, new) and set(new) <= set(names(srv, "receipts", "qty")) and "8882" not in names(srv, "receipts", "qty")


@pytest.mark.parametrize("which", ["sup", "part"])
def test_parts_with_new_suppliers(srv, a, boxes, which):
    """새 협력사 → 부품, 두 번에 나눠 저장. 어느 쪽의 답을 잃어도 줄을 빼면 기다리고, 그대로면 이어 감."""
    from qis.ui.pages.master_imp import MasterImportDialog
    n, m = count(srv, "suppliers"), count(srv, "parts")

    def go(rows):
        w = MasterImportDialog(a.db, "part", a.w)
        w.paste.setPlainText("\n".join(["품번\t품명\t협력사", *(f"NP-{x}\t이름\t새업체{x}" for x in rows)]))
        w._pasted()
        return w.apply()
    srv.gate.plan = [("/api/sync", lambda forward: forward())] * (which == "part") + [("/api/sync", lose())] * 2
    assert not go("12") and "확인하지 못했습니다" in boxes[-1]
    was = count(srv, "suppliers"), count(srv, "parts")
    assert not go("1") and "앞서 보낸 가져오기" in boxes[-1] and (count(srv, "suppliers"), count(srv, "parts")) == was
    assert go("12"), boxes[-1]
    assert (count(srv, "suppliers"), count(srv, "parts")) == (n + 2, m + 2)


def test_blocked_import_in_the_main_window(srv, main, a, boxes, qapp):
    """알림대로 창을 닫고 새로 고쳐지면 됨 (주 창의 확인)."""
    main.built("report")._rev_pending.clear()
    go, coll, key, rows = IMPORTS["sup"]
    unsure(srv)
    assert not go(a, rows[:1], main.db) and not go(a, rows, main.db) and "앞서 보낸 가져오기" in boxes[-1]
    assert main.pull()
    assert go(a, rows, main.db) and names(srv, coll, key).count(rows[0]) == 1 == names(srv, coll, key).count(rows[1])


@pytest.mark.parametrize("arrived", [True, False], ids=["arrived", "lost"])
@pytest.mark.parametrize("fewer", [False, True], ids=["more", "fewer"])
def test_corrected_plans_wait_for_the_answer(srv, a, boxes, monkeypatch, arrived, fewer):
    from qis.ui.pages import supcheck as V
    monkeypatch.setattr(V, "_confirm", lambda *x, **k: True)
    y = str(int(a.db.today[:4]) + 1)
    keys = ("rep", "chg", "new", "ppm", "act", "cap")
    sups = [x["id"] for x in a.db.c["suppliers"][:2]]

    def pick(i, **k):
        r = V.K.save(a.db, None, {**V.K.blank(y, sups[i]), "month": 5, "reason": "점검", **k}, new_id=f"pk{i}")
        assert not r.error, r.error
        rec = {**r.record, "pts": {p: 3 for p in r.record["pts"]} or dict.fromkeys(keys, 3), "site": ["real", "doc"], "safe": "N", "month": 5}
        assert a.save("sapicks", rec)[0]
    pick(0)
    if fewer:
        pick(1)
    c = V.CheckView(a.db, a.w)
    monkeypatch.setattr(c, "y", lambda: y)
    assert V.K.to_plan(a.db, y)[0], V.K.ranked(a.db, y)
    plan = [p for p, _ in V.K.to_plan(a.db, y)[0]]
    srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
    assert not c.make_plans() and "확인하지 못했습니다" in boxes[-1]
    if fewer:                                                       # 맨 끝의 계획을 뺌
        assert save_changes(a.db, a.w, [("sapicks", plan[-1]["id"], None)], main=("sapicks", plan[-1]["id"]))[0]
    else:
        pick(1)
    made = arrived * (1 + fewer)
    assert not c.make_plans() and "앞서 만든 심사 계획" in boxes[-1] and count(srv, "saudits") == made
    a.pull()
    if not (fewer and arrived):
        assert c.make_plans(), boxes[-1]
    assert names(srv, "saudits", "supplierId") == sorted(sups if arrived or not fewer else [plan[0]["supplierId"]])
    c.deleteLater()


@pytest.mark.parametrize("arrived", [True, False], ids=["arrived", "lost"])
@pytest.mark.parametrize("second", ["issue", "qrqc", "new"])
def test_rca_request_from_another_place(srv, a, boxes, rca, second, arrived):
    """불량에서 요청한 RCA 의 결과를 모르는 채 그 이슈 · 신속대응 · 새 RCA 창에서 다시 요청 — 두 건이 되지 않음."""
    from qis.ui.pages import rca_new
    ch = [("defects", "dx1", {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": [], "issueId": "ix1"}),
          ("issues", "ix1", issue("ix1", links=[{"coll": "defects", "id": "dx1"}], defectIds=["dx1"])),
          ("qrqcs", "qx1", {"id": "qx1", "no": "Q-1", "date": "2026-11-20", "part": "래치", "issue": "걸림", "crit": {}, "logs": [], "issueId": "ix1"})]
    assert save_changes(a.db, a.w, ch)[0]
    n = count(srv, "cases")
    srv.gate.plan = [("/api/sync", NO_ANSWER[not arrived])] * 2
    assert not rca_new.from_defect(None, a.db, a.w, "dx1")
    if second == "new":
        w = rca_new.NewCaseDialog(a.db, a.w)
        w.w["Title"].setText("같은 일")
        go = w.register
    else:
        go = {"issue": lambda: rca_new.from_issue(None, a.db, a.w, "ix1"), "qrqc": lambda: rca_new.from_qrqc(None, a.db, a.w, "qx1")}[second]
    assert not go() and "앞서 요청한 RCA" in boxes[-1] and count(srv, "cases") == n + arrived and not rca
    a.pull()
    told = len(boxes)
    rca_new.from_defect(None, a.db, a.w, "dx1")                     # 새로 읽은 뒤: 있으면 그 RCA 를 열고, 없으면 만듦
    assert len(boxes) == told and count(srv, "cases") == n + 1 and rca == [a.db.by_id("defects", "dx1")["caseId"]]


def test_new_case_window_can_be_corrected(srv, a, boxes):
    """새 RCA 창에서 가지 않은 것을 고쳐 다시 누름 — 그 창에서는 됨."""
    n = count(srv, "cases")
    w = _case(a)
    srv.gate.plan = [("/api/sync", NO_ANSWER[1])] * 2
    assert not w.save()
    w.w["Title"].setText("고침")
    assert w.save(), boxes[-1]
    assert count(srv, "cases") == n + 1 and "고침" in names(srv, "cases", "Title")
    w.deleteLater()


# 함께 고치는 기록을 남이 먼저 고침 — 한쪽만 저장되고 말없이 빠지지 않음
def test_action_list_tells_when_the_case_changed(srv, a, b, boxes, case):
    from qis.ui.pages.rca import RcaPage
    assert case.add_act()
    x = next(r["id"] for r in a.db.c["actions"] if r.get("CaseId") == case.cid)
    b.pull()
    assert b.save("cases", {**b.db.by_id("cases", case.cid), "Title": "이가 고침"})[0]
    page = RcaPage(a.db, a.w)
    old = srv.rec("actions", x)
    assert not page.act_set(x, "ActionStatus", "완료") and "이 기록을 먼저 고쳤습니다" in boxes[-1] and srv.rec("actions", x) == old
    a.pull()
    n = len(srv.rec("cases", case.cid)["Log"])
    assert page.act_set(x, "ActionStatus", "완료") and srv.rec("actions", x)["ActionStatus"] == "완료" and len(srv.rec("cases", case.cid)["Log"]) == n + 1
    b.pull()
    assert page.act_set(x, "Title", "볼트")
    b.pull()
    assert b.save("cases", {**b.db.by_id("cases", case.cid), "Title": "또 고침"})[0]
    assert not page.del_act(x) and srv.rec("actions", x)
    page.deleteLater()


@pytest.mark.parametrize("what", ["act_set", "del_act", "link_def", "verdict", "link_ncr", "delete"])
def test_rca_window_tells_when_the_other_record_changed(srv, a, b, boxes, case, what):
    assert case.add_act()
    x = next(r["id"] for r in a.db.c["actions"] if r.get("CaseId") == case.cid)
    a.save("defects", {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": []})
    a.save("ncrs", {"id": "nx1", "no": "N-1", **NCR})
    if what == "verdict":
        assert case.link_def("dx1"), boxes
    coll, rid = {"act_set": ("actions", x), "del_act": ("actions", x), "delete": ("actions", x), "link_ncr": ("ncrs", "nx1")}.get(what, ("defects", "dx1"))
    b.pull()
    assert b.save(coll, {**b.db.by_id(coll, rid), "memo": "이가 고침"})[0]
    old, case_ = srv.rec(coll, rid), srv.rec("cases", case.cid)
    go = {"act_set": lambda: case.act_set(x, "Owner", "김"), "del_act": lambda: case.del_act(x), "link_def": lambda: case.link_def("dx1"),
          "verdict": lambda: case.verdict("사내", ["dx1"], ""), "link_ncr": lambda: case.link_ncr("nx1"), "delete": case.delete_case}[what]
    assert not go() and "이 기록을 먼저 고쳤습니다" in boxes[-1]
    assert srv.rec(coll, rid) == old and srv.rec("cases", case.cid) == case_


@pytest.mark.parametrize("how", ["new", "add", "remove", "from_defect", "rca"])
def test_ncr_tells_when_its_defect_changed(srv, a, b, boxes, monkeypatch, how):
    """남이 먼저 고친 불량을 NCR 에 잇거나 품 — 한쪽만 이어진 채 저장됐다고 하지 않음. 새로 읽은 뒤에는 됨."""
    assert NL.link_case(a, how)
    b.pull()
    assert b.save("defects", {**b.db.by_id("defects", "dx1"), "memo": "이가 고침"})[0]
    old, n = [srv.rec("defects", i) for i in ("dx1", "dx2")], names(srv, "ncrs", "defectIds")
    w = NL.window(a, how)
    w.set("title", "쓰던 제목")
    assert not w.save() and "이 기록을 먼저 고쳤습니다" in boxes[-1]
    assert [srv.rec("defects", i) for i in ("dx1", "dx2")] == old and names(srv, "ncrs", "defectIds") == n
    a.pull()
    assert w.f.values["title"] == "쓰던 제목" and w.save(), boxes[-1]      # 창에 쓴 것은 그대로
    linked = {"new": ["dx1", "dx2"], "remove": ["dx2"], "add": ["dx2", "dx1"], "from_defect": ["dx2", "dx1"], "rca": ["dx1"]}[how]
    rec = srv.rec("ncrs", w.saved_id)
    assert rec["title"] == "쓰던 제목" and rec["defectIds"] == linked and names(srv, "ncrs", "defectIds").count(str(linked)) == 1
    assert [srv.rec("defects", i)["ncrId"] == w.saved_id for i in ("dx1", "dx2")] == [i in linked for i in ("dx1", "dx2")]
    assert srv.rec("defects", "dx1")["memo"] == "이가 고침"
    w.deleteLater()


@pytest.mark.parametrize("how", NL.BROKEN)
def test_changed_link_is_not_dropped(srv, a, b, boxes, monkeypatch, how):
    """연결을 풀거나 이을 다른 기록을 남이 먼저 고침 — 한쪽만 저장되지 않고, 어느 기록 때문인지 알림. 새로 읽은 뒤에는 됨."""
    def live():
        return {(r["coll"], r["id"]): json.loads(r["data"]) for r in srv.rows("SELECT coll,id,data FROM records WHERE deleted=0")}
    assert NL.mesh(a)
    (coll, rid), name = NL.BROKEN[how]
    b.pull()
    assert b.save(coll, {**b.db.by_id(coll, rid), "memo": "이가 고침"})[0]
    old = live()
    assert not NL.do(a, how, monkeypatch)
    assert "이 기록을 먼저 고쳤습니다" in boxes[-1] and name in boxes[-1] and live() == old
    a.pull()
    assert NL.do(a, how, monkeypatch), boxes
    got = live()
    assert got != old and not NL.dead_links(got) and got.get((coll, rid), {"memo": "이가 고침"})["memo"] == "이가 고침"


def test_no_settings_note_when_nothing_was_saved(srv, a, b, boxes):
    assert a.save("issues", issue("ix1"))[0]
    b.pull()
    assert b.save("issues", issue("ix1", title="이가 고침"))[0]
    st = {**a.db.settings, "owners": [*(a.db.settings.get("owners") or []), "새담당"]}
    ok, err, notes = save_changes(a.db, a.w, [("issues", "ix1", issue("ix1", title="고침")), ("doc", "settings", st)], main=("issues", "ix1"))
    assert not ok and "이 기록을 먼저 고쳤습니다" in err and notes == [] and "새담당" not in json.dumps(srv.rec("doc", "settings"), ensure_ascii=False)


def test_unlink_ncr_without_one_does_nothing(srv, a, boxes, case):
    old = srv.rec("cases", case.cid)
    assert not case.unlink_ncr() and not boxes and not srv.gate.paths() and srv.rec("cases", case.cid) == old


@pytest.mark.parametrize("has", [True, False], ids=["settings", "no-settings"])
def test_settings_changed_by_another_do_not_stop_the_issue(srv, a, b, boxes, has):
    """둘이 새 담당자로 이슈를 저장 — 나중 사람의 이슈도 저장되고, 설정에 더하지 못한 것은 알림."""
    if not has:
        with srv.pg.tx() as c:
            c.execute("DELETE FROM records WHERE coll='doc' AND id='settings'")
        a, b = PC(srv, "kim"), PC(srv, "lee")                        # 지운 것은 새로 받아야 보임
        assert ("doc", "settings") not in a.db.revs
    said = []
    for pc, who in ((a, "새담당하나"), (b, "새담당둘")):
        w = _issue(pc)
        w.notify = said.append
        w.w["title"].setText(who)
        w.w["owner"].setText(who)
        assert w.save(), boxes
        w.deleteLater()
    assert {"새담당하나", "새담당둘"} <= set(names(srv, "issues", "title"))
    owners = json.loads(srv.rows("SELECT data FROM records WHERE coll='doc' AND id='settings'", ())[0]["data"])["owners"]
    assert "새담당하나" in owners and "새담당둘" not in owners
    if not has:
        a.close()
        b.close()
    assert "설정에 더하려던 것" not in said[0] and "설정에 더하려던 것" in "".join([*said[1:], *boxes])


@pytest.mark.parametrize("how", ["read", "same", "later", "now"])
def test_created_time_of_a_late_second_press(srv, a, boxes, monkeypatch, how):
    """가지 않은 저장을 한참 뒤 다시 누름 — 만든 시각은 다시 누른 때. 바로 누르면 같은 바이트."""
    from qis.domain import again, defect_form as DF
    monkeypatch.setattr(DF, "_now_iso", lambda: "2026-11-20T00:00:00.000Z")
    w = _issue(a)
    srv.gate.plan = [("/api/sync", NO_ANSWER[1])] * 2
    assert not w.save()
    rid = json.loads(srv.gate.paths()[0][3])["changes"][-1]["id"]
    monkeypatch.setattr(DF, "_now_iso", lambda: "2026-11-20T09:00:00.000Z")
    if how == "read":
        a.pull()
    elif how == "same":
        a.db.read_no += 1                                           # 주 창이 물어봤더니 바뀐 것이 없음
    elif how == "later":
        real = again.time.time
        monkeypatch.setattr(again.time, "time", lambda: real() + 9 * 3600)
    assert w.save() is True
    assert srv.rec("issues", rid)["createdAt"][11:13] == ("00" if how == "now" else "09") and same_bytes(srv) == (how == "now")
    w.deleteLater()


def test_check_without_news_counts_as_a_read(srv, main, a):
    n = main.db.read_no
    main.built("report")._rev_pending.clear()
    assert not main.pull() and main.db.read_no == n + 1


@pytest.mark.parametrize("why", ["conflict", "forbidden"])
def test_refused_new_record_is_told(srv, a, b, boxes, why):
    """고친 기록과 함께 새로 만든 기록이 거부됨 — 조용히 빠지지 않고, 묶음 전체를 저장하지 않고 알림."""
    assert a.save("issues", issue("ix1"))[0]
    b.save("actions", {"id": "ac9", "Title": "남의 것"})
    if why == "forbidden":
        real = a.w.sync

        def sync(ch, **k):
            out = real([c for c in ch if c["coll"] != "actions"], **{**k, "guard": None})
            return {**out, "results": [*out["results"], {"coll": "actions", "id": "ac9", "ok": False, "error": "forbidden", "message": "권한 없음"}]}
        a.w.sync = sync
    ok, err, _ = save_changes(a.db, a.w, [("issues", "ix1", issue("ix1", title="고침")), ("actions", "ac9", {"id": "ac9", "Title": "내 것"})], main=("issues", "ix1"))
    assert not ok and err
    if why == "conflict":
        assert srv.rec("issues", "ix1")["title"] != "고침" and srv.rec("actions", "ac9")["Title"] == "남의 것"


def test_refused_tidied_record_stays_quiet(srv, a, b):
    """읽을 때 정리된 다른 기록이 거부된 것은 전과 같이 말하지 않음."""
    assert a.save("issues", issue("ix1"))[0] and a.save("issues", issue("ix2"))[0]
    b.pull()
    assert b.save("issues", issue("ix2", title="남이 고침"))[0]
    got = save_changes(a.db, a.w, [("issues", "ix1", issue("ix1", title="고침")), ("issues", "ix2", issue("ix2", title="정리"))], main=("issues", "ix1"))
    assert got == (True, "", []) and srv.rec("issues", "ix1")["title"] == "고침"


# ---------------------------------------------------------------- 주 창: 저장됐는지 모를 때 저절로 다시 보내지 않음
@pytest.fixture()
def main(srv, a, boxes, tmp_path):
    from qis.ui.main_window import MainWindow
    m = MainWindow(a.store, a.w, data_dir=tmp_path / "pc", user=a.client.user, local_dir=tmp_path / "pc")
    m.go("report")
    rep = m.built("report")
    rep._rev_pending[rep._rev_shown] = {"issues": "쓰던 글"}
    srv.gate.seen.clear()
    yield m
    m.pull_timer.stop()
    rep._rev_timer.stop()
    rep._rev_pending.clear()
    m.deleteLater()


def turn(qapp, sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.001)


def test_no_save_loop_while_the_db_is_down(srv, main, qapp):
    no_db = say(503, json.dumps({"error": "unavailable", "message": "DB"}).encode())
    srv.gate.rule = lambda path: no_db
    assert not main.built("report").rev_flush()
    turn(qapp, 1)
    assert len(srv.gate.seen) == 2 and main.built("report").rev_unsaved()
    for _ in range(5):                                              # 20초마다의 확인: 물어보기만 하고 저장은 다시 보내지 않음
        assert not main.pull()
    turn(qapp, 0.3)
    assert len(srv.gate.paths()) == 2 and len(srv.gate.seen) == 7
    srv.gate.rule = lambda path: None
    main.pull()
    assert not main.built("report").rev_unsaved() and count(srv, "reviews") == 1


def test_no_save_loop_when_the_server_is_gone(srv, main, a, qapp, monkeypatch):
    tries, real = [], a.client._exchange
    monkeypatch.setattr(a.client, "_exchange", lambda *x: tries.append(x[1]) or real(*x))
    srv.gate.plan = [("/api/sync", lose(srv.gate.close))]
    assert not main.built("report").rev_flush()
    turn(qapp, 1)
    assert tries == ["/api/sync"] * 2
    for _ in range(3):
        main.pull()
    assert tries == ["/api/sync"] * 2 + ["/api/seq"] * 3
    srv.gate.open()
    main.pull()
    assert not main.built("report").rev_unsaved() and count(srv, "reviews") == 1


def test_only_saves_fail(srv, main, qapp):
    """읽기는 되고 저장의 답만 늘 잃음 — 확인 한 번에 저장 한 번 (두 번 보냄) 까지."""
    srv.gate.rule = lambda path: (lambda f: None) if path == "/api/sync" else None
    for n in range(1, 4):
        main.pull()
        turn(qapp, 0.3)
        assert len(srv.gate.paths()) == 2 * n


def test_conflict_while_reads_fail(srv, main, b, qapp):
    """먼저 고친 사람이 있어 저장은 거부되는데 새로 읽을 수 없음 — 되풀이하지 않음."""
    rep = main.built("report")
    assert rep.rev_flush()
    b.pull()
    r = b.db.c["reviews"][-1]
    assert b.save("reviews", {**r, "issues": "이의 글"})[0]
    rep._rev_pending[rep._rev_shown] = {"issues": "내 글"}
    srv.gate.seen.clear()
    srv.gate.rule = lambda path: say(500, b"x") if path.startswith("/api/changes") else None
    main.pull()
    turn(qapp, 0.5)
    assert len(srv.gate.paths()) <= 2 and len(srv.gate.seen) < 12
    srv.gate.rule = lambda path: None
    main.pull()
    turn(qapp, 0.5)
    text = srv.rec("reviews", r["id"])["issues"]
    assert "이의 글" in text and "내 글" in text and not rep.rev_unsaved()


# ---------------------------------------------------------------- 검토에서 나온 것
def test_other_users_login_is_never_used(srv, a):
    """다시 로그인하는 사이 다른 스레드의 요청이 확인하지 않은 로그인으로 나가지 않음."""
    end_sessions(srv)
    srv.gate.seen.clear()
    heads = []

    def wrong():
        a.client.on_login = None                                    # 다른 스레드는 다시 묻지 않음
        a.client.login("lee", srv.pw["lee"])
        t = threading.Thread(target=lambda: heads.append(ask()))
        t.start()
        t.join(1)
        return True

    def ask():
        try:
            return a.client.get("/api/seq")
        except NeedLogin as e:
            return str(e)
    old = a.client._who
    a.client.on_login = wrong
    with pytest.raises(NeedLogin, match="다른 아이디"):
        a.client.get("/api/seq")
    turn_until(lambda: heads)
    assert a.client._who == old
    sent = {line for x in srv.gate.paths("/api/seq") for line in x[2].split("\r\n") if line.startswith("Authorization")}
    assert sent == {f"Authorization: Bearer {old[0]}"}


def turn_until(fn, sec=5):
    end = time.monotonic() + sec
    while not fn() and time.monotonic() < end:
        time.sleep(0.01)
    assert fn()


def test_requests_inside_the_login_use_the_new_login(srv, a):
    """로그인 창이 이어서 하는 요청 (비밀번호 바꾸기) 은 새 로그인으로."""
    end_sessions(srv)
    seen = []

    def go():
        a.client.login("kim", srv.pw["kim"])
        seen.append(a.client.get("/api/seq"))
        return True
    a.client.on_login = go
    assert a.client.get("/api/seq") == seen[0]


@pytest.mark.parametrize("status", [500, 504])
def test_server_error_after_saving_is_unknown(srv, a, status):
    err = say(status, json.dumps({"error": "error", "message": "오류"}).encode())
    srv.gate.plan = [("/api/sync", lambda f: (f(), err(f))[1])]
    assert a.save("issues", issue())[0] and len(srv.gate.paths()) == 2
    srv.gate.plan = [("/api/sync", lambda f: err(f))] * 2
    ok, why, _ = a.save("issues", issue("i2"))
    assert not ok and "확인하지 못했습니다" in why


@pytest.mark.parametrize("arrived", [True, False])
def test_kept_request_is_dropped_after_a_refresh(srv, a, arrived):
    act = lose() if arrived else (lambda forward: None)
    srv.gate.plan = [("/api/sync", act)] * 2
    big = FileOps(put=[att("fz1", "YQ==" * 20000)])
    assert not a.save("issues", issue(), files=big)[0]
    assert a.w._kept.request is not None
    fresh = Db.from_store(a.store)
    a.w.seen(fresh.revs, fresh.db_id)                                            # 창은 그대로인데 뒤에서 새로 읽음
    assert a.w._kept is None if arrived else a.w._kept.request is None
    n = len(srv.gate.paths())
    assert a.save("issues", later(issue()), files=big)[0]            # 같은 내용 → 저장됨으로
    assert len(srv.gate.paths()) == n + 1 and len(srv.rows("SELECT 1 FROM audit WHERE rec_id='new1'")) == 1


def test_main_window_drops_the_kept_request(srv, main, a):
    srv.gate.plan = [("/api/sync", lose())] * 2
    assert not a.save("issues", issue())[0]
    main.built("report")._rev_pending.clear()
    assert main.pull() and a.w._kept is None and main.db.by_id("issues", "new1")


# ---------------------------------------------------------------- 서버가 읽지 못한 첨부
def test_unreadable_attachments(srv, a, boxes):
    from qis.ui.attach_box import AttachBox, PhotoPicker
    pic = [{"id": f"ph{i}", "name": f"{i}.png", "data": PNG} for i in range(3)]
    ids = ["ph0", "ph1", "ph2"]
    a.save("issues", issue(photos=ids), files=FileOps(put=pic))
    (srv.dir / "files" / "ph" / "ph1.json").unlink()
    with pytest.raises(Unreadable, match="1개") as e:
        a.db.files.get_many(["none1", *ids])
    assert e.value.ids == ["ph1"] and [x["id"] for x in e.value.got] == ["ph0", "ph2"]
    with pytest.raises(Unreadable):
        a.db.files.get("ph1")
    box = AttachBox(a.db, [*ids, "none1"], mode="photo", notify=boxes.append)
    assert [x.get("name") for x in box.items] == ["0.png", None, "2.png", None] and "1개" in texts(box)
    assert box.items[1]["_unread"] and not box.items[3].get("_unread")
    box.open(1)
    assert "읽지 못했습니다" in boxes[-1]
    pick = PhotoPicker(a.db, ids, missing="사진 없음")
    assert set(pick.boxes) == {"ph0", "ph2"} and "읽지 못했습니다" in texts(pick)


def test_lost_attachment_can_be_removed(srv, a, boxes, monkeypatch):
    """서버에서 파일이 사라진 첨부는 기록에서 뺄 수 있음 — 아니면 보고서를 영영 만들지 못함."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from qis.ui.attach_box import UI, AttachBox
    monkeypatch.setitem(UI, "confirm", lambda *x: True)
    a.save("issues", issue(photos=["ph1"]), files=FileOps(put=[{"id": "ph1", "name": "a.png", "data": PNG}]))
    (srv.dir / "files" / "ph" / "ph1.json").unlink()
    box = AttachBox(a.db, ["ph1"], mode="photo", notify=boxes.append)
    assert box.remove(0) and box.ids() == []
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)      # 바뀐 줄이 창보다 먼저 지워지게


def test_month_review_is_one_record(srv, a, qapp):
    """저절로 다시 저장하는 검토 의견도 한 달에 하나."""
    from qis.ui.pages.report import ReportPage
    page = ReportPage(a.db, a.w)
    month = page._rev_shown
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lose())]
    page._rev_pending[month] = {"issues": "글"}
    assert not page.rev_flush()
    time.sleep(0.01)
    assert page.rev_flush() and same_bytes(srv)
    assert len(srv.rows("SELECT 1 FROM records WHERE coll='reviews' AND data LIKE ?", (f'%"{month}"%',))) == 1
    page._rev_timer.stop()
