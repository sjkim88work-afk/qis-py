"""서버 방식의 화면 — 기다리기 (qis/ui/waiting.py) · 로그인 · 주 창 · 관리자 · 설정 · 조회 API. 진짜 uvicorn 서버로."""
from __future__ import annotations

import gc
import json
import threading
import time

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget
from shiboken6 import isValid
from test_shared import issue

import qis.remote.client as RC
from qis.remote import Client, NeedLogin, Offline, Refused
from qis_server.auth import SYSTEM

from . import qtinput as QI
from .test_remote import PC, at, end_sessions, gate, lose, pcs, restored, say, srv, turn  # noqa: F401 (pytest 준비물)
from .test_remote import a, b  # noqa: F401


SLOT: list[BaseException] = []           # 창이 떠 있는 사이의 일에서 난 오류 — Qt 는 적기만 하고 넘어감


class During:
    """창이 뜨면 (find) 그 창으로 할 일 (work). 무슨 일이 있어도 창을 닫아 시험이 멈추지 않게 하고, 난 오류는
    with 가 끝날 때 — with 없이 쓰면 시험이 끝날 때 — 냄."""

    def __init__(self, find, work, sec=8):
        self.find, self.work, self.end, self.left, self.ran = find, work, time.monotonic() + sec, False, False
        soon(0, lambda: self._step())          # PySide 는 묶인 메서드를 붙잡아 두지 않음

    def _step(self):
        d = self.find()
        if d is None:
            if self.left:
                return
            if time.monotonic() > self.end:
                SLOT.append(AssertionError("창이 뜨지 않음"))
                return
            soon(10, lambda: self._step())
            return
        self.ran = True
        try:
            self.work(d)
        except BaseException as e:  # noqa: BLE001 — 부른 쪽에서 냄
            SLOT.append(e)
        finally:
            if isValid(d) and d.isVisible():
                d.reject()

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        self.left = True
        if kind is None:
            if SLOT:
                raise SLOT.pop(0)
            assert self.ran, "창이 뜨지 않음"


def login_win():
    return next(iter(logins()), None)


@pytest.fixture(autouse=True)
def calm(qapp):
    """앞 시험의 창 · 걸어 둔 것이 새지 않게."""
    from qis.ui import waiting as W
    SLOT.clear()
    W.WATCH.clear()                                                 # 다른 파일의 시험이 주 창을 만들고 지웠을 수 있음
    yield
    W.WATCH.clear()
    gc.collect()                                                    # waiting.install 이 끈 것을 되돌림
    gc.enable()
    assert not W.busy()
    if SLOT:
        raise SLOT[0]


def soon(ms, fn):
    QTimer.singleShot(ms, fn)


def until(ok, sec=8):
    """ok() 가 참이 될 때까지 사건을 돌림."""
    end = time.monotonic() + sec
    while not ok():
        assert time.monotonic() < end, "오지 않음"
        QApplication.processEvents()
        time.sleep(0.002)


def has(srv, rid, coll="issues"):  # noqa: F811
    return len(srv.rows("SELECT 1 FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)))


def slow(sec):
    def act(forward):
        time.sleep(sec)
        return forward()
    return act


@pytest.fixture()
def ui(a, qapp):  # noqa: F811
    from qis.ui import waiting as W
    W.install(a.client)
    return W


def wait_win():
    from qis.ui.waiting import WaitWindow
    return next((w for w in QApplication.topLevelWidgets() if isinstance(w, WaitWindow) and w.isVisible()), None)


def logins():
    from qis.ui.login_dlg import LoginDialog
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, LoginDialog) and w.isVisible()]


def answer(who, pw):
    """로그인 창이 뜨면 채우고 누름. pw None: 취소."""
    said = []

    def work(d):
        said.append((d.name.text(), d.name.isEnabled()))
        if pw is None:
            return
        if d.name.isEnabled():
            d.name.setText(who)
        d.pw.setText(pw)
        d.ok.click()
        if d.isVisible():
            said.append(d.msg.text())
    During(login_win, work)
    return said


# ---------------------------------------------------------------- 기다리기
class Paints(QObject):
    n = 0

    def eventFilter(self, o, e):
        self.n += e.type() == QEvent.Paint
        return False


def test_window_paints_and_takes_no_input_while_saving(srv, a, ui, qapp):  # noqa: F811
    w = QWidget()
    w.resize(300, 200)
    b1, box = QPushButton("저장", w), QLineEdit(w)
    box.move(0, 60)
    clicks, seen, tick = [], [], []
    b1.clicked.connect(lambda: clicks.append(1))
    w.show()
    paints = Paints()
    w.installEventFilter(paints)
    t = QTimer(interval=20)
    t.timeout.connect(lambda: (tick.append(1), w.update()))
    t.start()

    def poke():
        seen.append((ui.busy(), wait_win() is not None, threading.active_count()))
        QTest.mouseClick(w.windowHandle(), Qt.LeftButton, Qt.NoModifier, b1.geometry().center())
        w.close()
        seen.append(w.isVisible())
    soon(200, poke)
    soon(900, poke)
    srv.gate.plan = [("/api/sync", slow(1.3))]
    texts = []
    soon(800, lambda: texts.extend(x.text() for x in wait_win().labels()))
    assert a.save("issues", issue())[0]
    t.stop()
    assert paints.n > 10 and len(tick) > 20
    assert [s[1] for s in seen if isinstance(s, tuple)] == [False, True] and seen[1] and seen[3]
    assert not clicks and wait_win() is None and not ui.busy()
    assert "서버에 저장하는 중…" in texts and any("입력한 내용은 그대로" in x for x in texts)
    turn(qapp, 0.1)
    assert not clicks                                               # 기다리는 동안 누른 것이 뒤늦게 눌리지 않음
    QTest.mouseClick(w.windowHandle(), Qt.LeftButton, Qt.NoModifier, b1.geometry().center())
    assert clicks == [1]
    w.close()
    w.deleteLater()


def test_close_during_a_wait_says_why(srv, a, ui, qapp):  # noqa: F811
    w = QWidget()
    w.show()
    said = []
    soon(100, w.close)
    soon(250, lambda: said.extend(x.text() for x in wait_win().labels()))
    srv.gate.plan = [("/api/sync", slow(0.6))]
    assert a.save("issues", issue())[0]
    assert w.isVisible() and any("지금은 닫을 수 없습니다" in x for x in said)
    w.close()
    assert not w.isVisible()
    w.deleteLater()


def test_reading_says_reading(srv, a, ui, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ui, "SHOW_MS", 50)
    srv.gate.plan = [("/api/changes", slow(0.4))]
    texts = []
    soon(200, lambda: texts.extend(x.text() for x in wait_win().labels()))
    a.pull()
    assert "서버에서 읽는 중…" in texts


def test_nothing_else_starts_during_a_wait(srv, a, ui):  # noqa: F811
    got = []

    def second():
        got.append(a.save("issues", issue("i2")))
    soon(100, second)
    srv.gate.plan = [("/api/sync", slow(0.4))]
    assert a.save("issues", issue("i1"))[0]
    ok, err, _ = got[0]
    assert not ok and "끝난 뒤 다시" in err and len(srv.gate.paths()) == 1
    assert a.save("issues", issue("i2"))[0]


def test_errors_cross_the_thread(srv, a, ui):  # noqa: F811
    srv.gate.close()
    with pytest.raises(Offline):
        a.store.seq()
    ok, err, _ = a.save("issues", issue())
    assert not ok and "저장하지 않았습니다" in err
    srv.gate.open()
    assert a.save("issues", issue())[0]


def test_unknown_outcome_keeps_the_same_bytes(srv, a, ui):  # noqa: F811
    srv.gate.plan = [("/api/sync", lose()), ("/api/sync", lambda f: None)]
    assert "확인하지 못했습니다" in a.save("issues", issue())[1]
    assert a.save("issues", {**issue(), "updatedAt": "z"})[0]
    one, two, three = srv.gate.paths()
    assert one[3] == two[3] == three[3] and has(srv, "new1") == 1


# ---------------------------------------------------------------- 로그인이 끝남
def test_login_again_and_the_save_goes_on(srv, a, ui):  # noqa: F811
    end_sessions(srv)
    said = answer("kim", srv.pw["kim"])
    assert a.save("issues", issue()) == (True, "", [])
    assert said == [("kim", False)] and has(srv, "new1") == 1
    assert len(srv.gate.paths()) == 2 and srv.gate.paths()[0][3] == srv.gate.paths()[1][3]


def test_login_again_cancelled(srv, a, ui):  # noqa: F811
    end_sessions(srv)
    answer("", None)
    ok, err, _ = a.save("issues", issue())
    assert not ok and "다시 로그인" in err and has(srv, "new1") == 0
    answer("", srv.pw["kim"])
    assert a.save("issues", issue())[0]


def test_other_user_cannot_go_on(srv, a, ui, monkeypatch):  # noqa: F811
    """이름은 잠겨 있지만, 어떻게든 다른 아이디로 로그인해도 그 이름으로 저장하지 않음."""
    from qis.ui import login_dlg as L
    monkeypatch.setattr(L, "AGAIN", [lambda c: bool(c.login("lee", srv.pw["lee"]))])
    end_sessions(srv)
    ok, err, _ = a.save("issues", issue())
    assert not ok and "다른 아이디" in err and has(srv, "new1") == 0
    assert a.client.user["username"] == "kim"


def test_login_again_with_a_reset_password(srv, a, ui):  # noqa: F811
    """관리자가 초기화한 비밀번호 — 새로 정해야 이어짐."""
    srv.auth.reset_password(SYSTEM, a.client.user["id"], "first-pass-1")
    new = "second-pass-2"

    def fill(d):
        d.pw.setText("first-pass-1")
        d.ok.click()
        assert d.new.isVisible() and not d.pw.isVisible()
        d.new.setText(new)
        d.new2.setText(new)
        d.ok.click()
    with During(login_win, fill):
        assert a.save("issues", issue())[0]
    assert srv.auth.login("kim", new, "")[1]["must_change"] is False


def test_background_check_opens_no_window(srv, a, ui, qapp):  # noqa: F811
    end_sessions(srv)
    got = []
    ui.background(a.client, a.store.seq, lambda r, e: got.append((r, e)))
    until(lambda: got)
    assert isinstance(got[0][1], NeedLogin) and not logins()


def test_background_work_does_not_wait_for_the_login_window(srv, a, ui, qapp):  # noqa: F811
    """로그인 창이 떠 있는 동안에도 뒤의 일은 곧 끝남 — 잠금을 기다리지 않음."""
    end_sessions(srv)
    got = []

    def during(d):
        ui.background(a.client, a.store.seq, lambda r, e: got.append(e))
        until(lambda: got, 3)
    with During(login_win, during):
        assert not a.save("issues", issue())[0]
    assert isinstance(got[0], NeedLogin)


def test_background_uses_the_new_login(srv, a):  # noqa: F811
    """그사이 다시 로그인했으면 새 열쇠로 한 번 더."""
    end_sessions(srv)
    real = a.client._once

    def once(method, path, parts, token):
        if path == "/api/seq" and a.client._who[0] == token and not srv.gate.paths("/api/login"):
            a.client.login("kim", srv.pw["kim"])
        return real(method, path, parts, token)
    a.client._once = once
    with a.client.quiet():
        assert a.store.seq() > 0


def test_logout(srv, a):  # noqa: F811
    assert srv.rows("SELECT COUNT(*) n FROM sessions WHERE user_id=?", (a.client.user["id"],))[0]["n"] == 1
    a.client.logout()
    assert srv.rows("SELECT COUNT(*) n FROM sessions WHERE user_id=?", (a.client.user["id"] if a.client.user else 0,))[0]["n"] == 0
    srv.gate.close()
    a.client.logout()                                               # 열쇠가 없음 · 서버가 없음 — 조용히


# ---------------------------------------------------------------- server.json
def test_config_file(tmp_path):
    from qis.remote import config as C
    assert C.load(tmp_path) is None
    C.save(tmp_path, "https://qis.example:8443")
    assert json.loads((tmp_path / "server.json").read_text("utf-8")) == {"url": "https://qis.example:8443", "ca": ""}
    ca = tmp_path / "사내.pem"
    ca.write_text("x")
    C.save(tmp_path / "pc", "https://qis.example", str(ca))
    got = json.loads((tmp_path / "pc" / "server.json").read_text("utf-8"))
    assert got["ca"] == C.CA_NAME and (tmp_path / "pc" / got["ca"]).read_text() == "x"       # 원본을 지워도 됨
    assert C.load(tmp_path / "pc")["ca"] == str(tmp_path / "pc" / C.CA_NAME)                  # 데이터 폴더부터
    C.remove(tmp_path / "pc")
    assert C.load(tmp_path / "pc") is None and not list((tmp_path / "pc").iterdir())


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"url": 1}', '{"url": ""}', '{"url": "https://a", "ca": 3}', "\xff"])
def test_bad_config_is_an_error(tmp_path, text):
    from qis.remote import config as C
    (tmp_path / "server.json").write_bytes(text.encode("latin-1"))
    with pytest.raises(C.ConfigError, match="server.json"):
        C.load(tmp_path)


# ---------------------------------------------------------------- 켜기
@pytest.fixture()
def start(srv, tmp_path, qapp, monkeypatch):  # noqa: F811
    """main() 을 임시 데이터 폴더로. 돌려줌: 부르는 함수 (주 창이 뜨면 할 일) → 본 것."""
    from PySide6.QtWidgets import QMessageBox

    from qis import __main__ as M
    from qis.remote import config as C
    from qis.ui.main_window import MainWindow
    pc = tmp_path / "pc"
    pc.mkdir()
    C.save(pc, f"http://127.0.0.1:{srv.gate.port}")
    monkeypatch.setenv("QIS_DATA_DIR", str(pc))
    monkeypatch.setattr(M, "open_store", lambda *x: pytest.fail("이 PC 의 데이터를 열면 안 됨"))
    seen = {"boxes": [], "pc": pc, "press": []}

    def box(self):
        seen["boxes"].append(self.text())
        want = seen["press"].pop(0) if seen["press"] else "끝내기"
        got = next((x for x in self.buttons() if x.text() == want), None)
        monkeypatch.setattr(self, "clickedButton", lambda: got, raising=False)
        return 0
    monkeypatch.setattr(QMessageBox, "exec", box)
    for k in ("critical", "warning", "information"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda p, t, text, *x: seen["boxes"].append(text)))

    def run(during=lambda m: None):
        def fake():
            m = next(w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow) and w.isVisible())
            seen["title"] = m.windowTitle()
            during(m)
            m.pull_timer.stop()
            m.close()
            return 0
        monkeypatch.setattr(type(qapp), "exec", staticmethod(fake))
        seen["code"] = M.main([])
        return seen
    return run


def test_start_asks_for_login_first(srv, start):
    before = []

    def look():
        from qis.ui.main_window import MainWindow
        before.append([w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow) and w.isVisible()])
    soon(0, look)
    said = answer("kim", srv.pw["kim"])
    got_db = []
    got = start(
        lambda m: got_db.append((len(m.db.defects), m.writer is not None, m.auto_timer)))
    assert said == [("", True)] and before == [[]] and "김 (작성자)" in got["title"] and not got["boxes"]
    assert got_db[0][0] > 0 and got_db[0][1] and got_db[0][2] is None
    assert not (got["pc"] / "qis.db").exists()
    assert not srv.rows("SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id WHERE u.username='kim'")        # 끝낼 때 로그아웃


def test_start_viewer_is_read_only(srv, start):
    answer("view", srv.pw["view"])
    got = []
    out = start(lambda m: got.append((m.writer, m.readonly_reason)))
    assert "박 (조회)" in out["title"] and got[0][0] is None and "조회 권한" in got[0][1]


def test_start_login_cancelled(srv, start):
    answer("", None)
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert out["code"] == 0 and "title" not in out


def test_start_wrong_password(srv, start):
    said = answer("kim", "wrong-password")
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert "맞지 않거나" in said[-1] and "wrong-password" not in str(out["boxes"])


def test_start_must_change(srv, start):
    srv.auth.create_user(SYSTEM, "new1", "새사람", "editor", "first-pass-1")
    seen = []

    def go(d):
        d.name.setText("new1")
        d.pw.setText("first-pass-1")
        d.ok.click()
        for one, two in (("abc", "abd"), ("abc", "abc"), ("first-pass-1", "first-pass-1"), ("second-pass-2", "second-pass-2")):
            d.new.setText(one)
            d.new2.setText(two)
            d.ok.click()
            seen.append(d.msg.text())
    with During(login_win, go):
        out = start()
    assert "새사람 (작성자)" in out["title"]
    assert seen[0] == "두 비밀번호가 다릅니다." and "8~200자" in seen[1] and "지금과 다른" in seen[2]


def test_start_server_down(srv, start):
    srv.gate.close()
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert RC.T_DOWN in out["boxes"][0] and (out["pc"] / "server.json").exists()


def test_start_retry(srv, start, monkeypatch):
    srv.gate.plan = [("/api/health", lambda f: None)]
    answer("kim", srv.pw["kim"])
    from qis import __main__ as M
    n, real = [], M.open_server

    def again(*x):
        n.append(1)
        return real(*x)
    monkeypatch.setattr(M, "open_server", again)
    monkeypatch.setattr(M, "SERVER_ASK", [lambda text: said.append(text) or "retry"])
    said = []
    out = start()
    assert "김 (작성자)" in out["title"] and RC.T_DOWN in said[0]


def test_start_disconnect(srv, start, monkeypatch):
    from qis import __main__ as M
    monkeypatch.setattr(M, "SERVER_ASK", [lambda text: "leave"])
    srv.gate.close()
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert not (out["pc"] / "server.json").exists() and out["code"] == 0


def test_start_outdated(srv, start, monkeypatch):
    monkeypatch.setattr(RC, "API", 2)
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert "업데이트하세요" in out["boxes"][0]


def test_start_bad_config(start, srv, tmp_path):
    (tmp_path / "pc" / "server.json").write_text("{")
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert out["code"] == 1 and "server.json" in out["boxes"][0]
    (tmp_path / "pc" / "server.json").write_text('{"url": "http://qis.example", "ca": ""}')
    out["boxes"].clear()
    assert "https://" in start(lambda m: pytest.fail("열리면 안 됨"))["boxes"][0]


def test_start_both_files(start, srv, tmp_path):
    (tmp_path / "pc" / "shared.json").write_text('{"folder": "x"}')
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert out["code"] == 1 and "shared.json" in out["boxes"][0] and "server.json" in out["boxes"][0]


def test_logout_does_not_hold_the_end(srv, start, monkeypatch):
    answer("kim", srv.pw["kim"])
    srv.gate.plan = [("/api/logout", slow(6))]
    t = []
    start(lambda m: t.append(time.monotonic()))
    assert time.monotonic() - t[0] < 4


# ---------------------------------------------------------------- 주 창
@pytest.fixture()
def win(srv, qapp, tmp_path):  # noqa: F811
    from qis.ui.main_window import MainWindow
    made = []

    def make(who="kim"):
        p = PC(srv, who)
        viewer = p.client.user["role"] == "viewer"
        m = MainWindow(p.store, None if viewer else p.w, "조회 권한입니다" if viewer else "", user=p.client.user, local_dir=tmp_path / "pc")
        m.pull_timer.stop()
        made.append(m)
        return m
    yield make
    for m in made:
        rep = m.built("report")
        if hasattr(rep, "_rev_timer"):
            rep._rev_timer.stop()
            rep._rev_pending.clear()
        srv.gate.plan.clear()
        m.close()
        m.deleteLater()


def test_title_follows_the_server(srv, win, b):  # noqa: F811
    m = win()
    assert m.windowTitle().endswith("김 (작성자)")
    assert b.save("issues", issue("ix9", title="이의 이슈"))[0]
    assert m.pull() and m.db.by_id("issues", "ix9")["title"] == "이의 이슈"
    srv.gate.close()
    assert not m.pull() and m.windowTitle().endswith(" · 서버에 연결할 수 없음") and "공유 폴더" not in m.windowTitle()
    srv.gate.open()
    m.pull()
    assert m.windowTitle().endswith("김 (작성자)")
    end_sessions(srv)
    m.check()
    until(lambda: not m._pulling)
    assert m.windowTitle().endswith(" · 다시 로그인 필요") and not logins()
    answer("", srv.pw["kim"])
    m.go("issue")                                                   # 다음에 누른 것에서 물음
    assert m.windowTitle().endswith("김 (작성자)")


def test_title_outdated(srv, win, monkeypatch):  # noqa: F811
    m = win()
    monkeypatch.setattr(RC, "API", 2)
    m.pull()
    assert m.windowTitle().endswith(" · 업데이트 필요")
    from qis.ui.pages.defect_form import save_changes
    ok, err, _ = save_changes(m.db, m.writer, [("issues", "i1", issue("i1"))])
    assert not ok and "업데이트하세요" in err and not has(srv, "i1")


def test_check_applies_in_the_background(srv, win, b, qapp):  # noqa: F811
    m = win()
    assert b.save("issues", issue("ix9"))[0]
    m.check()
    assert m.db.by_id("issues", "ix9") is None
    until(lambda: m.db.by_id("issues", "ix9"))
    # 창이 열려 있으면 적용하지 않음 (읽는 사이에 연 것도)
    assert b.save("issues", {**b.db.by_id("issues", "ix9"), "title": "둘째"})[0]
    d = QDialog(m)
    m.check()
    d.show()
    until(lambda: not m._pulling)
    assert m.db.by_id("issues", "ix9")["title"] == "처음"
    d.close()
    m.check()
    until(lambda: m.db.by_id("issues", "ix9")["title"] == "둘째")


@pytest.mark.parametrize("behind", [False, True])
def test_restored_server_replaces_the_screen(srv, win, behind):  # noqa: F811
    """순번이 같아도 (번호가 다르면) 새로 읽고, 옛 DB 의 되돌리기는 치움."""
    from qis.ui import undo
    from qis.ui.pages.defect_form import save_changes
    m = win()
    assert save_changes(m.db, m.writer, [("issues", "ix9", issue("ix9"))])[0]
    undo.LAST[:] = [object()]
    m.undo_bar.show()
    restored(srv, m.db.seq, "ix9")
    m.check() if behind else m.pull()
    until(lambda: not m._pulling)
    assert m.db.by_id("issues", "ix9") is None and m.db.db_id == srv.pg.db_id() and not undo.LAST and m.undo_bar.isHidden()
    assert save_changes(m.db, m.writer, [("issues", "ix9", issue("ix9"))])[0]


def test_form_open_during_a_restore(srv, win, monkeypatch):  # noqa: F811
    """창에 쓰는 사이 서버를 되살림: 저장은 거부되고 쓰던 글은 남음. 창을 닫으면 새로 읽음."""
    from PySide6.QtWidgets import QMessageBox

    from qis.ui.pages.defect_form import DefectForm
    said = []
    for k in ("critical", "warning", "information"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda p, t, text, *x: said.append(text)))
    m = win()
    m.go("defect")
    rid, old = m.db.defects[0]["id"], srv.rec("defects", m.db.defects[0]["id"])
    f = DefectForm(m.db, m.writer, rid, m.page("defect"))
    f.show()
    f.w["qty"].setText("77")
    f._set("qty", "77")
    restored(srv, m.db.seq + 4)
    f.save_btn.click()
    until(lambda: not m._pulling)
    assert f.isVisible() and f.w["qty"].text() == "77" and "다른 것으로 바뀌어" in said[-1] and srv.rec("defects", rid) == old
    assert m.db.db_id != srv.pg.db_id()
    f.hide()
    f.deleteLater()
    m.check()
    until(lambda: m.db.db_id == srv.pg.db_id())


def test_check_does_not_undo_a_save_made_meanwhile(srv, win, b):  # noqa: F811
    m = win()
    from qis.ui.pages.defect_form import save_changes
    assert b.save("issues", issue("ix9"))[0]
    read = threading.Event()

    def late(forward):                                              # 저장 전의 내용이 저장보다 늦게 옴
        out = forward()
        read.set()
        time.sleep(0.4)
        return out
    srv.gate.plan = [("/api/changes", late)]
    m.check()
    assert read.wait(5)
    assert save_changes(m.db, m.writer, [("issues", "mine", issue("mine"))])[0]
    until(lambda: not m._pulling)
    assert m.db.by_id("issues", "mine")
    m.check()
    until(lambda: m.db.by_id("issues", "ix9"))
    assert m.db.by_id("issues", "mine")


def test_check_saves_the_review_first(srv, win, qapp):  # noqa: F811
    m = win()
    m.go("report")
    rep = m.built("report")
    rep._rev_pending[rep._rev_shown] = {"issues": "쓰던 글"}
    m.check()
    until(lambda: not rep.rev_unsaved() and not m._pulling)
    assert len(srv.gate.paths()) == 1


def test_waits_block_timers_and_closing(srv, win, qapp):  # noqa: F811
    from qis.ui.pages.defect_form import save_changes
    m = win()
    m.go("report")
    m.show()
    rep = m.built("report")
    rep._rev_pending[rep._rev_shown] = {"issues": "쓰던 글"}
    srv.gate.seen.clear()
    srv.gate.plan = [("/api/sync", slow(1.0))]
    got = []

    def poke():
        got.append((rep.rev_flush(), m.pull(), m.check(), m._pulling))
        m.close()
        got.append(m.isVisible())
    soon(200, poke)
    assert save_changes(m.db, m.writer, [("issues", "i1", issue("i1"))])[0]
    assert got == [(False, False, None, False), True] and len(srv.gate.paths()) == 1
    until(lambda: not rep.rev_unsaved())                            # 미룬 저장은 끝난 뒤에
    m.close()
    assert not m.isVisible()


def test_role_lowered_while_running(srv, win):  # noqa: F811
    from qis.ui.pages.defect_form import save_changes
    m = win()
    m.go("report")
    rep = m.built("report")
    srv.auth.update_user(SYSTEM, m.user["id"], None, "viewer", None)
    d = QDialog(m)
    d.show()
    ok, err, _ = save_changes(m.db, m.writer, [("issues", "i1", issue("i1"))])
    assert not ok and "조회 권한은 저장할 수 없습니다" in err and "김 (조회)" in m.windowTitle()
    QApplication.processEvents()
    assert m.writer is not None                                     # 창이 열려 있는 동안은 그대로
    d.close()
    rep._rev_pending[rep._rev_shown] = {"issues": "쓰던 글"}
    m.check()
    assert m.writer is None and "조회 권한" in m.readonly_reason
    assert m.built("report") is rep and rep.ro and rep.rev_issues.isReadOnly() and rep.rev_issues.toPlainText() == "쓰던 글"
    m.go("issue")
    assert m.page("issue").writer is None


def test_admin_menu_only_for_admins(win):
    assert "admin" in win("boss").buttons and "admin" not in win("kim").buttons and "admin" not in win("view").buttons


def test_no_local_path_on_any_screen(srv, win, tmp_path):  # noqa: F811
    from PySide6.QtWidgets import QLabel
    for who in ("boss", "kim", "view"):
        m = win(who)
        for k in m.buttons:
            m.go(k)
            text = "\n".join(x.text() for x in m.page(k).findChildren(QLabel))
            assert "그리지 못했습니다" not in text and str(tmp_path) not in text, k


# ---------------------------------------------------------------- 관리자 화면
def labels(w) -> str:
    from PySide6.QtWidgets import QLabel
    return "\n".join(x.text() for x in w.findChildren(QLabel) if not x.isHidden())


@pytest.fixture()
def boss(srv, win):  # noqa: F811
    m = win("boss")
    m.go("admin")
    p = m.page("admin")
    return m, p


def opened(srv, p):  # noqa: F811
    p.pw.setText(srv.pw["boss"])
    p.btn["open"].click()
    return p


def lock_again(srv):  # noqa: F811
    with srv.pg.tx() as c:
        c.execute("UPDATE sessions SET admin_until=NULL")


def test_admin_screen_asks_for_the_password(srv, boss):  # noqa: F811
    m, p = boss
    assert set(p.btn) == {"open"} and not p.rows
    p.pw.setText("wrong-password")
    p.btn["open"].click()
    assert "맞지 않거나" in p.msg.text() and not p.pw.text() and not p.rows
    opened(srv, p)
    assert {u["username"] for u in p.users} == {"boss", "kim", "lee", "view"} and len(p.rows) == 4


def uid(srv, name):  # noqa: F811
    return srv.rows("SELECT id FROM users WHERE username=?", (name,))[0]["id"]


def test_admin_changes_users(srv, boss, monkeypatch):  # noqa: F811
    from qis.ui.pages import admin as AD
    m, p = boss
    opened(srv, p)
    kim, lee = uid(srv, "kim"), uid(srv, "lee")
    p.rows[lee][0].setText("쓰던 이름")
    name, role = p.rows[kim]
    name.setText("김새")
    role.setCurrentIndex(role.findData("viewer"))
    p.btn["save:kim"].click()
    assert srv.rows("SELECT name, role FROM users WHERE id=?", (kim,)) == [{"name": "김새", "role": "viewer"}]
    assert p.rows[lee][0].text() == "쓰던 이름"                      # 다른 줄에 쓰던 것은 그대로
    monkeypatch.setattr(AD, "ASK", [lambda *x: True])
    p.btn["off:kim"].click()
    assert srv.rows("SELECT state FROM users WHERE id=?", (kim,))[0]["state"] == "off" and "on:kim" in p.btn
    p.btn["on:kim"].click()
    assert srv.rows("SELECT state FROM users WHERE id=?", (kim,))[0]["state"] == "on"
    p.btn["off:boss"].click()
    assert "관리자가 한 명은 있어야 합니다" in p.msg.text()


def test_admin_adds_and_resets(srv, boss):  # noqa: F811
    m, p = boss
    opened(srv, p)
    p.add_id.setText("new1")
    p.add_name.setText("새사람")
    p.add_pw.setText("short")
    p.btn["add"].click()
    assert "8~200자" in p.msg.text() and p.add_id.text() == "new1"
    p.add_pw.setText("first-pass-1")
    p.btn["add"].click()
    assert srv.auth.login("new1", "first-pass-1", "")[1]["must_change"] and not p.add_id.text() and "save:new1" in p.btn

    def fill(d):
        d.pw.setText("abc")
        d.ok.click()
        assert "8~200자" in d.msg.text()
        d.pw.setText("other-pass-1")
        d.ok.click()
    with During(lambda: p.dlg, fill):
        p.btn["reset:new1"].click()
    assert srv.auth.login("new1", "other-pass-1", "")[1]["must_change"]


@pytest.mark.parametrize("ok", [True, False])
def test_admin_locked_later_keeps_what_was_typed(srv, boss, ok):  # noqa: F811
    m, p = boss
    opened(srv, p)
    lock_again(srv)
    p.rows[uid(srv, "kim")][0].setText("김새")

    def fill(d):
        if ok:
            d.pw.setText(srv.pw["boss"])
            d.ok.click()
    with During(lambda: p.dlg, fill):
        p.btn["save:kim"].click()
    assert srv.rows("SELECT name FROM users WHERE username='kim'")[0]["name"] == ("김새" if ok else "김")
    assert p.rows[uid(srv, "kim")][0].text() == "김새"


def test_admin_screen_after_a_restore(srv, boss):  # noqa: F811
    """서버를 되살린 뒤의 옛 목록 — 번호가 다른 사람의 것일 수 있어 고치지 않고 목록을 새로 보임."""
    m, p = boss
    opened(srv, p)
    p.rows[uid(srv, "kim")][0].setText("김새")
    was = srv.rows("SELECT name, pw_hash, state FROM users ORDER BY id")
    with srv.pg.tx() as c:
        srv.pg.new_id(c)
        c.execute("UPDATE users SET name='되살린 이름' WHERE username='lee'")
    p.btn["save:kim"].click()
    assert "다른 것으로 바뀌어" in p.msg.text() and p.rows[uid(srv, "lee")][0].text() == "되살린 이름" and p.rows[uid(srv, "kim")][0].text() == "김"
    assert [x["name"] for x in srv.rows("SELECT name FROM users ORDER BY id") if x["name"] != "되살린 이름"] == [x["name"] for x in was if x["name"] != "이"]
    p.rows[uid(srv, "kim")][0].setText("김새")
    p.btn["save:kim"].click()
    assert srv.rows("SELECT name FROM users WHERE username='kim'")[0]["name"] == "김새"


def test_admin_screen_when_the_server_is_down(srv, boss):  # noqa: F811
    m, p = boss
    opened(srv, p)
    srv.gate.close()
    p.rows[uid(srv, "kim")][0].setText("김새")
    p.btn["save:kim"].click()
    assert RC.T_DOWN in p.msg.text() and p.rows[uid(srv, "kim")][0].text() == "김새"
    srv.gate.open()


# ---- 백업 ----
class Backups:
    """서버의 백업 자리 — 상태를 시험이 정함."""

    def __init__(self, **now):
        self.now = {"running": False, "last": None, "error": None, "stale": True, "keep": 30, "hour": 2, **now}
        self.asked = []

    def state(self):
        return dict(self.now)

    def stop(self):
        pass

    def ask(self, user):
        self.asked.append(user["username"])
        self.now["running"] = True


LAST = {"at": "2026-12-20T17:00:05.123Z", "name": "qis_20261221_020005", "reason": "auto", "records": 1234, "files": 56, "bytes": 3 * 2 ** 20, "missing": 0,
        "damaged": 0, "repaired": 0, "replaced": 0}


def test_admin_backup_now(srv, boss):  # noqa: F811
    m, p = boss
    srv.app.state.server.backups = bk = Backups()
    opened(srv, p)
    assert "아직 백업한 적이 없습니다" in p.backup_warn.text() and not p.backup_warn.isHidden() and "백업한 지 이틀이 넘었습니다" not in labels(p) and "새벽 2시" in labels(p) and "30개" in labels(p)
    p.rows[uid(srv, "kim")][0].setText("쓰던 이름")
    p.btn["backup"].click()
    assert bk.asked == ["boss"] and not p.btn["backup"].isEnabled() and "백업하는 중" in labels(p)
    bk.now |= {"running": False, "last": LAST, "stale": False}
    until(lambda: p.btn["backup"].isEnabled())
    text = labels(p)
    assert "1,234" in text and "56" in text and "3.0MB" in text and "2026-12-2" in text and "아직" not in text
    assert p.rows[uid(srv, "kim")][0].text() == "쓰던 이름" and p.backup_warn.isHidden()


def test_admin_backup_warnings(srv, boss):  # noqa: F811
    m, p = boss
    srv.app.state.server.backups = bk = Backups(last=LAST)
    opened(srv, p)
    assert "백업한 지 이틀이 넘었습니다" in p.backup_warn.text() and not p.backup_warn.isHidden()
    bk.now |= {"stale": False, "error": {"at": "2026-12-22T17:00:05Z", "why": "디스크가 가득 참"}, "last": {**LAST, "missing": 2}}
    p.refresh()
    assert "디스크가 가득 참" in p.backup_warn.text() and "이틀" not in p.backup_warn.text() and "파일이 없는 첨부가 2개" in p.backup_warn.text()
    bk.now |= {"error": None, "last": {**LAST, "damaged": 3, "repaired": 4, "replaced": 5}}
    p.refresh()
    assert "손상된 첨부가 3개" in p.backup_warn.text() and "첨부 4개" in p.backup_warn.text() and "5개" in p.backup_warn.text()
    bk.now |= {"running": True, "stale": True}                      # 멈춘 백업이 알림을 가리지 않게
    p.refresh()
    assert "이틀" in p.backup_warn.text() and "손상된" not in p.backup_warn.text() and not p.backup_warn.isHidden()


def test_admin_backup_when_the_server_stops(srv, boss):  # noqa: F811
    """기다리던 중 연결이 끊김 — 화면이 멈추지 않고, 다시 열면 이어서 보임. 닫힌 뒤에 온 답은 버림."""
    m, p = boss
    srv.app.state.server.backups = bk = Backups()
    opened(srv, p)
    p.btn["backup"].click()
    srv.gate.close()
    until(lambda: p.btn["backup"].isEnabled())
    assert RC.T_DOWN in p.msg.text()
    srv.gate.open()
    p.refresh()
    assert not p.btn["backup"].isEnabled()
    lock_again(srv)                                                 # 관리자 화면이 닫혀도 뒤에서는 비밀번호를 묻지 않음
    until(lambda: p.btn["backup"].isEnabled())
    assert p.dlg is None and "비밀번호를 다시" in p.msg.text() and bk.asked == ["boss"]


def test_admin_without_a_backup_folder(srv, boss):  # noqa: F811
    m, p = boss
    opened(srv, p)
    assert "backup" not in p.btn and "백업 폴더가 정해져 있지 않습니다" in labels(p) and len(p.rows) == 4


# ---------------------------------------------------------------- 변경 이력
def test_audit_from_the_server(srv, boss, monkeypatch):  # noqa: F811
    from qis.domain import audit as AU
    from qis.ui.pages.audit_dlg import AuditDialog
    m, p = boss
    monkeypatch.setattr(AU, "PAGE", 3)
    monkeypatch.setattr(AU, "query", lambda *x, **k: pytest.fail("이 PC 의 파일을 엶"))
    d = AuditDialog(m.client, m, m.db)
    assert len(d.items) == 3 and d.more
    d.load(more=True)
    ids = [x["id"] for x in d.items]
    assert len(ids) == 6 and ids == sorted(ids, reverse=True)
    d.deleteLater()


def test_audit_of_one_record_for_everybody(srv, win):  # noqa: F811
    from qis.ui.pages.audit_dlg import AuditDialog
    from qis.ui.pages.defect_form import save_changes
    k = win("kim")
    assert save_changes(k.db, k.writer, [("issues", "i9", issue("i9", title="찾을 이슈"))])[0]
    m = win("view")
    d = AuditDialog(m.client, m, m.db)
    assert not d.items and "불러오지 못했습니다" not in d.count.text()
    d.coll.setCurrentIndex(d.coll.findData("issues"))
    d.q.setText("찾을")
    d.search()
    assert d.pick.count() == 1 and [x["rec_id"] for x in d.items] == ["i9"]
    d.q.setText("없는 글")
    d.search()
    assert not d.items and d.pick.count() == 0
    assert d.coll.findData("users") < 0
    d.deleteLater()


# ---------------------------------------------------------------- 설정
def test_backup_and_folders_are_off(srv, win):  # noqa: F811
    m = win("boss")
    m.go("data")
    p = m.page("data")
    p.go_tab("backup")
    b = p.pane.btn
    assert not any(b[k].isEnabled() for k in ("folder", "backup", "bfolder", "restore")) and b["sql"].isEnabled()
    assert "서버에서 합니다" in labels(p.pane) and "qis.db" not in labels(p.pane)
    assert p.nav_btns["shared"].isHidden() and not p.nav_btns["server"].isHidden()


def test_audit_button_in_settings(srv, win, monkeypatch):  # noqa: F811
    from qis.ui.pages.audit_dlg import AuditDialog
    shown = []
    monkeypatch.setattr(AuditDialog, "exec", lambda d: shown.append(len(d.items)))
    for who in ("boss", "view"):
        m = win(who)
        m.go("data")
        m.page("data").go_tab("backup")
        m.page("data").pane.btn["audit"].click()
    assert shown[0] > 0 and shown[1] == 0


@pytest.mark.parametrize("who", ["view", "kim"])
def test_own_password(srv, win, who):  # noqa: F811
    m = win(who)
    m.go("data")
    p = m.page("data")
    p.go_tab("server")
    pane = p.pane
    assert m.client.url in labels(pane) and who in labels(pane)
    for old, new, two, say_ in ((srv.pw[who], "second-pass-2", "x", "두 비밀번호가 다릅니다"), ("wrong", "second-pass-2", "second-pass-2", "맞지 않거나"),
                                (srv.pw[who], "abc", "abc", "8~200자"), (srv.pw[who], "second-pass-2", "second-pass-2", "바꿨습니다")):
        pane.old.setText(old)
        pane.new.setText(new)
        pane.new2.setText(two)
        pane.btn["pw"].click()
        assert say_ in pane.msg.text()
    assert not pane.old.text() and srv.auth.login(who, "second-pass-2", "")


@pytest.fixture()
def solo(tmp_path, qapp):
    from test_write_golden import base_db

    from qis.db import Store
    from qis.ui.main_window import MainWindow
    from qis.write import Writer
    d = tmp_path / "solo"
    base_db(d)
    s, w = Store(d / "qis.db"), Writer(d, backup=False)
    m = MainWindow(s, w, data_dir=d, local_dir=d)
    yield m
    m.close()
    w.close()
    s.close()
    m.deleteLater()


def test_connect_from_settings(srv, solo, tmp_path, monkeypatch):  # noqa: F811
    from qis.ui.pages import server_tab as SV
    told = []
    monkeypatch.setattr(SV, "TELL", [lambda parent, t, bad=False: told.append(t)])
    solo.go("data")
    p = solo.page("data")
    assert not p.nav_btns["shared"].isHidden()
    p.go_tab("server")
    d = solo.local_dir
    before = (d / "qis.db").read_bytes()

    def fill(g):
        for url, say_ in (("", "주소"), ("http://qis.example", "https://"), ("http://127.0.0.1:9", "연결할 수 없습니다")):
            g.url.setText(url)
            g.ok.click()
            assert say_ in g.msg.text() and not (d / "server.json").exists()
        g.url.setText(f"http://127.0.0.1:{srv.gate.port}/")
        g.ok.click()
    with During(lambda: p.pane.dlg, fill):
        p.pane.btn["connect"].click()
    assert json.loads((d / "server.json").read_text("utf-8")) == {"url": f"http://127.0.0.1:{srv.gate.port}", "ca": ""}
    assert "다시 켜면" in told[0] and (d / "qis.db").read_bytes() == before
    until(lambda: solo._closed)


def test_connect_refuses_what_is_not_qis(solo, gate, monkeypatch, srv):  # noqa: F811
    from qis.ui.pages.server_tab import ConnectDialog
    d = ConnectDialog(solo.local_dir)
    gate.rule = lambda path: say(200, b'{"hello": 1}')
    d.url.setText(f"http://127.0.0.1:{gate.port}")
    d.ok.click()
    assert RC.T_BAD in d.msg.text() and not (solo.local_dir / "server.json").exists()
    gate.rule = lambda path: say(200, b'{"ok": true, "api": 99}')
    d.ok.click()
    assert "업데이트하세요" in d.msg.text() and not (solo.local_dir / "server.json").exists()
    d.deleteLater()


def test_disconnect_from_settings(srv, win, monkeypatch, tmp_path):  # noqa: F811
    from qis.remote import config as C
    from qis.ui.pages import server_tab as SV
    monkeypatch.setattr(SV, "ASK", [lambda *x: True])
    monkeypatch.setattr(SV, "TELL", [lambda *x: None])
    C.save(tmp_path / "pc", "https://qis.example")
    m = win("view")
    m.go("data")
    m.page("data").go_tab("server")
    m.page("data").pane.btn["leave"].click()
    assert C.load(tmp_path / "pc") is None
    until(lambda: m._closed)


def test_shared_mode_has_no_server_tab(tmp_path, qapp, monkeypatch):
    from test_shared import ADMIN, base_db

    from qis import shared as S
    from qis.db import Store
    from qis.ui.main_window import MainWindow
    base_db(tmp_path / "one")
    d = tmp_path / "s"
    d.mkdir()
    S.create(tmp_path / "one", d, ADMIN, "관리자")
    st = Store(d / "qis.db", shared=True)
    m = MainWindow(st, None, "조회", data_dir=d, user=S.enter(d / "qis.db", ADMIN, ""), local_dir=tmp_path / "pc")
    m.pull_timer.stop()
    m.go("data")
    p = m.page("data")
    assert p.nav_btns["server"].isHidden() and not p.nav_btns["shared"].isHidden()
    m.close()
    st.close()
    m.deleteLater()


def test_first_run_connects(srv, tmp_path, qapp):  # noqa: F811
    from qis.remote import config as C
    from qis.ui.firstrun_dlg import FirstRunDialog
    d = FirstRunDialog(tmp_path / "new")

    def fill(g):
        g.url.setText(f"http://127.0.0.1:{srv.gate.port}")
        g.ok.click()
    with During(lambda: d.dlg, fill):
        d.server_btn.click()
    assert d.result() == QDialog.Accepted and C.load(tmp_path / "new")["url"].endswith(str(srv.gate.port))
    assert not (tmp_path / "new" / "qis.db").exists()


# ---------------------------------------------------------------- 조회 API
def ask(port, path, host="127.0.0.1", method="GET"):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, headers={"Host": host})
    r = c.getresponse()
    return r.status, r.read().decode()


def test_local_api_asks_the_server(srv, a, tmp_path):  # noqa: F811
    from qis.api_v1 import ApiServer
    s = ApiServer(tmp_path / "none.db", 0, fetch=a.client.fetch)
    assert s.start()
    try:
        for path in ("/api/v1", "/api/v1/defects", "/api/v1/defects?limit=2&offset=1", "/api/v1/suppliers/ppm?from=2026-01", "/api/v1/ncrs?path=x&self=y"):
            st, text = ask(s.port, path)
            assert st == 200 and json.loads(text) == a.client.get(path)
        assert ask(s.port, "/api/v1/defects/none")[0] == 404 and ask(s.port, "/api/v1/defects?limit=x")[0] == 400
        assert ask(s.port, "/api/v1/defects", method="POST")[0] == 405 and ask(s.port, "/api/v1/defects", host="evil")[0] == 403
        srv.gate.seen.clear()
        for path in ("/api/seq", "/", "/api/v1/../seq", "/api/v1/%2e%2e/seq", "/api/v10"):
            assert ask(s.port, path)[0] == 404
        assert not srv.gate.seen
        token = a.client._who[0]
        end_sessions(srv)
        a.client.on_login = lambda: pytest.fail("로그인을 물음")
        st, text = ask(s.port, "/api/v1/defects")
        assert st == 503 and "로그인" in json.loads(text)["message"] and token not in text
        srv.gate.close()
        st, text = ask(s.port, "/api/v1/defects")
        assert st == 503 and json.loads(text) == {"error": "unavailable", "message": RC.T_DOWN}
    finally:
        s.stop()


def test_local_api_during_the_login_window(srv, a, ui, tmp_path):  # noqa: F811
    from qis.api_v1 import ApiServer
    s = ApiServer(tmp_path / "none.db", 0, fetch=a.client.fetch)
    s.start()
    got = []

    def during(d):
        t = threading.Thread(target=lambda: got.append(ask(s.port, "/api/v1/defects")[0]))
        t.start()
        t.join(5)
    end_sessions(srv)
    with During(login_win, during):
        assert not a.save("issues", issue())[0]
    s.stop()
    assert got == [503]


# ---------------------------------------------------------------- 이 PC 의 파일이 있어야 하는 일
def test_import_says_the_limit_first(srv, win, solo):  # noqa: F811
    from qis.ui.pages.master_imp import BomImportDialog, MasterImportDialog
    from qis.ui.pages.rcv import RiImportDialog, RlImportDialog
    m = win()
    for make in (lambda x: MasterImportDialog(x.db, "sup", x.writer), lambda x: RlImportDialog(x.db, x.writer), lambda x: RiImportDialog(x.db, x.writer)):
        d, e = make(m), make(solo)
        assert "1,000건" in labels(d) and "1,000건까지" not in labels(e)
        d.deleteLater()
        e.deleteLater()
    d = BomImportDialog(m.db, m.writer)
    assert "1,000건까지" not in labels(d)
    d.deleteLater()


def test_moving_ncrs_is_off(srv, win, monkeypatch):  # noqa: F811
    from qis.ui.pages import supaudit as SU
    monkeypatch.setattr(SU.NM, "targets", lambda db: [{"id": "x"}])
    monkeypatch.setattr(SU.NM, "why_not", lambda db, x: "")
    m = win()
    m.go("saudit")
    b = m.page("saudit").b_move
    assert not b.isHidden() and not b.isEnabled() and "서버" in b.toolTip()


def test_delete_dialog_does_not_promise_a_local_copy(srv, win, solo):  # noqa: F811
    from qis.ui.pages import defect_form as DF
    for m, there in ((win(), False), (solo, True)):
        d = DF.DeleteDialog(m.db, m.db.defects[0])
        assert ("backup/db" in labels(d)) is there
        d.deleteLater()


# ---------------------------------------------------------------- 진짜 입력 창
def test_form_stays_until_logged_in_again(srv, win, monkeypatch):  # noqa: F811
    """창을 띄운 채 (exec) 로그인이 끝남: 취소하면 창과 입력이 남고, 다시 로그인하면 저장되고 닫힘."""
    from PySide6.QtWidgets import QMessageBox

    from qis.ui.pages.defect_form import DefectForm
    said = []
    for k in ("critical", "warning", "information"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda p, t, text, *x: said.append(text)))
    m = win()
    m.show()
    m.go("defect")
    rid = m.db.defects[0]["id"]
    f = DefectForm(m.db, m.writer, rid, m.page("defect"))
    seen = []

    def go(_):
        f.w["qty"].setText("77")
        f._set("qty", "77")
        end_sessions(srv)
        answer("", None)
        f.save_btn.click()
        seen.append((f.isVisible(), f.w["qty"].text(), said[-1], m.windowTitle()))
        answer("", srv.pw["kim"])
        f.save_btn.click()
        seen.append(f.isVisible())
    with During(lambda: f if f.isVisible() else None, go):
        assert f.exec() == QDialog.Accepted
    assert seen[0][:2] == (True, "77") and "다시 로그인" in seen[0][2] and seen[0][3].endswith("다시 로그인 필요") and seen[1] is False
    assert str(srv.rec("defects", rid)["qty"]) == "77" and m.windowTitle().endswith("(작성자)")
    f.deleteLater()


def test_role_raised_needs_a_new_start(srv, win):  # noqa: F811
    m = win("view")
    srv.auth.update_user(SYSTEM, m.user["id"], None, "editor", None)
    m.pull()
    assert m.writer is None and "(조회)" in m.windowTitle()


def test_new_start_after_the_role_was_raised(srv, start):
    srv.auth.update_user(SYSTEM, uid(srv, "view"), None, "editor", None)
    answer("view", srv.pw["view"])
    got = []
    out = start(lambda m: got.append(m.writer))
    assert "박 (작성자)" in out["title"] and got[0] is not None


def test_nothing_secret_in_logs_or_texts(srv, win, caplog, monkeypatch):  # noqa: F811
    """틀린 로그인 · 맞는 로그인 · 비밀번호 바꾸기 · 관리자 화면 열기 · 초기화 — 비밀번호와 열쇠가 로그에도 화면의 글에도 없음."""
    from qis.ui.pages.defect_form import save_changes
    secret, seen = {srv.pw["boss"], "wrong-password", "second-pass-2", "other-pass-1", "short"}, []
    with caplog.at_level(0):
        m = win("boss")
        secret.add(m.client._who[0])

        def save(rid):
            seen.append(save_changes(m.db, m.writer, [("issues", rid, issue(rid))])[1])
            secret.add(m.client._who[0])
        end_sessions(srv)
        seen.append(answer("", "wrong-password"))
        save("i1")
        seen.append(answer("", srv.pw["boss"]))
        save("i1")
        assert has(srv, "i1") == 1
        m.go("data")
        m.page("data").go_tab("server")
        pane = m.page("data").pane
        for old, new in (("wrong-password", "second-pass-2"), (srv.pw["boss"], "short"), (srv.pw["boss"], "second-pass-2")):
            pane.old.setText(old)
            pane.new.setText(new)
            pane.new2.setText(new)
            pane.btn["pw"].click()
            seen.append(labels(pane))
        m.go("admin")
        p = m.page("admin")
        for pw in ("wrong-password", "second-pass-2"):
            p.pw.setText(pw)
            p.btn["open"].click()
            seen.append(labels(p))
        assert p.rows

        def fill(d):
            for pw in ("short", "other-pass-1"):
                d.pw.setText(pw)
                d.ok.click()
                seen.append(labels(d))
        with During(lambda: p.dlg, fill):
            p.btn["reset:kim"].click()
        seen.append(labels(p) + m.windowTitle())
        srv.gate.close()
        save("i2")
        srv.gate.open()
    assert caplog.text and srv.auth.login("kim", "other-pass-1", "")
    text = caplog.text + "".join(str(r.__dict__) for r in caplog.records) + str(seen)
    assert not [x for x in secret if x in text]


# ---------------------------------------------------------------- 기다리는 동안 친 글
class Held:
    """서버의 답 하나를 붙잡아 둠 (go 를 켤 때까지)."""

    def __init__(self, sec=10):
        self.here, self.go, self.sec = threading.Event(), threading.Event(), sec

    def __call__(self, forward):
        out = forward()
        self.here.set()
        self.go.wait(self.sec)
        return out


def when(ok, fn):
    """ok() 가 참이 되면 fn(). 기다리는 고리 안에서도 돎."""
    def step():
        if ok():
            try:
                fn()
            except BaseException as e:  # noqa: BLE001
                SLOT.append(e)
        else:
            soon(5, step)
    soon(0, step)


@pytest.fixture()
def report(srv, win):  # noqa: F811
    """보고서의 검토 의견 칸에 쓰는 중."""
    m = win()
    m.show()
    m.activateWindow()
    m.go("report")
    rep = m.built("report")
    rep.rev_issues.setFocus()
    until(lambda: QApplication.focusWidget() is rep.rev_issues and not m._pulling)
    srv.gate.seen.clear()
    return m, rep


def stored(srv, rep):  # noqa: F811
    got = [json.loads(r["data"]) for r in srv.rows("SELECT data FROM records WHERE coll='reviews' AND deleted=0")]
    return next((x["issues"] for x in got if x["month"] == rep._rev_shown), None)


def test_typing_goes_on_during_the_review_save(srv, report):  # noqa: F811
    """저절로 하는 저장이 오래 걸려도 창이 뜨지 않고, 치던 글이 칸에도 서버에도 빠짐없이."""
    m, rep = report
    held, seen = Held(3), []
    srv.gate.plan = [("/api/sync", held)]
    QI.keys(m.windowHandle(), "A")

    def more():
        QI.keys(m.windowHandle(), "BCDE")
        when(lambda: rep.rev_issues.toPlainText() == "ABCDE", last)

    def last():
        QI.keys(m.windowHandle(), "FGHIJ")
        soon(700, lambda: (seen.append((wait_win(), QApplication.focusWidget() is rep.rev_issues, rep.rev_unsaved(), rep.rev_issues.toPlainText())), held.go.set()))
    when(held.here.is_set, more)
    until(lambda: seen and not rep.rev_unsaved())
    assert seen == [(None, True, True, "ABCDEFGHIJ")]
    assert rep.rev_issues.toPlainText() == "ABCDEFGHIJ" == stored(srv, rep)
    assert [json.loads(x[3])["changes"][0]["data"]["issues"] for x in srv.gate.paths()] == ["A", "ABCDEFGHIJ"]


def test_review_save_in_flight_then_redraw_and_close(srv, report):  # noqa: F811
    """보내는 사이 다시 그려도 쓰던 글이 보이고, 닫으면 앞의 저장을 기다린 뒤 나머지까지 저장."""
    m, rep = report
    held = Held(5)
    srv.gate.plan = [("/api/sync", held)]
    QI.keys(m.windowHandle(), "A")
    until(held.here.is_set)
    rep._rev_fill()
    assert rep.rev_issues.toPlainText() == "A"
    rep.rev_issues.setFocus()
    rep.rev_issues.moveCursor(rep.rev_issues.textCursor().MoveOperation.End)
    QI.keys(m.windowHandle(), "B")
    until(lambda: rep.rev_issues.toPlainText() == "AB")
    soon(200, held.go.set)
    m.close()
    assert not m.isVisible() and stored(srv, rep) == "AB" and not rep.rev_unsaved()


def test_other_save_during_the_review_save(srv, report):  # noqa: F811
    from qis.ui.pages.defect_form import save_changes
    m, rep = report
    held = Held(5)
    srv.gate.plan = [("/api/sync", held)]
    QI.keys(m.windowHandle(), "A")
    until(held.here.is_set)
    soon(100, held.go.set)
    assert save_changes(m.db, m.writer, [("issues", "i1", issue("i1"))])[0]
    until(lambda: not rep.rev_unsaved())
    m.setFocus()
    m.check()
    until(lambda: not m._pulling)
    assert has(srv, "i1") and stored(srv, rep) == "A" == rep.rev_issues.toPlainText() and m.db.seq == m.store.seq()
    assert m.db.by_id("issues", "i1") and len(srv.gate.paths()) == 2


@pytest.mark.parametrize("why", ["down", "login"])
def test_review_save_that_fails_keeps_the_text(srv, report, why):  # noqa: F811
    m, rep = report
    if why == "down":
        srv.gate.close()
    else:
        end_sessions(srv)
    QI.keys(m.windowHandle(), "AB")
    until(lambda: "저장하지 못했습니다" in rep.status_msg.text())
    assert not logins() and wait_win() is None and QApplication.focusWidget() is rep.rev_issues
    assert rep.rev_unsaved() and rep.rev_issues.toPlainText() == "AB"
    assert m.windowTitle().endswith(" · 다시 로그인 필요" if why == "login" else " · 서버에 연결할 수 없음")
    if why == "down":
        srv.gate.open()
        QI.keys(m.windowHandle(), "C")
        until(lambda: not rep.rev_unsaved())
    else:
        answer("", srv.pw["kim"])
        m.go("report")                                              # 다음에 누른 것에서 묻고 이어서 저장
    assert stored(srv, rep).startswith("AB") and m.windowTitle().endswith("(작성자)")


def test_text_typed_during_a_wait_reaches_the_box(srv, a, ui, qapp):  # noqa: F811
    """기다리는 창이 뜨기 전 · 뜬 뒤, 창에 친 것 · 기다리는 창에 친 것이 모두 쓰던 칸에 차례대로."""
    d = QDialog()
    v = QVBoxLayout(d)
    one, two, ok = QPlainTextEdit(tabChangesFocus=True), QLineEdit(), QPushButton("저장", default=True)
    clicks = []
    ok.clicked.connect(lambda: clicks.append(1))
    for x in (one, two, ok):
        v.addWidget(x)
    d.show()
    d.activateWindow()
    one.setFocus()
    until(lambda: QApplication.focusWidget() is one)
    held, seen = Held(), []
    srv.gate.plan = [("/api/sync", held)]
    QI.keys(d.windowHandle(), "A")
    qapp.processEvents()

    def after():
        w = wait_win()
        seen.append((QApplication.focusWidget() is one, w.isActiveWindow()))
        QI.keys(d.windowHandle(), "D\x1b")
        QI.keys(w.windowHandle(), "E\bF\n")
        QI.keys(d.windowHandle(), "\tG\nH")
        QI.click(ok)
        held.go.set()
    when(held.here.is_set, lambda: (QI.keys(d.windowHandle(), "BC"), when(wait_win, after)))
    assert a.save("issues", issue())[0]
    qapp.processEvents()
    assert seen == [(True, False)]                                  # 한글을 만들던 칸이 포커스를 잃지 않음
    assert (one.toPlainText(), two.text()) == ("ABCDF\n", "GH") and not clicks and d.isVisible()
    d.close()
    d.deleteLater()


def test_text_typed_while_a_form_is_saved(srv, win, monkeypatch):  # noqa: F811
    """진짜 불량 창: 저장을 누르고 이어서 침. 저장이 거부돼 창이 남으면 친 글이 칸에 있음."""
    from PySide6.QtWidgets import QMessageBox

    from qis.ui.pages.defect_form import DefectForm
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *x: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *x: None))
    m = win()
    m.show()
    f = DefectForm(m.db, m.writer, m.db.defects[0]["id"], m.page("defect"))
    f.show()
    f.activateWindow()
    box = f.w["qty"]
    box.setFocus()
    box.setText("1")
    until(lambda: QApplication.focusWidget() is box)
    held = Held()

    def refuse(forward):
        held(lambda: b"")
        return say(503, b'{"error": "busy", "message": "x"}')(forward)
    srv.gate.plan = [("/api/sync", refuse)]
    when(held.here.is_set, lambda: (QI.keys(f.windowHandle(), "23"),
                                    when(wait_win, lambda: (QI.keys(f.windowHandle(), "4"), QI.keys(wait_win().windowHandle(), "5"), held.go.set()))))
    assert not f.save()
    assert box.text() == "12345" and f.isVisible()
    f.done(0)
    f.deleteLater()


def test_composed_text_during_a_wait(srv, a, ui, qapp):  # noqa: F811
    """한글은 글쇠가 아니라 따로 (QInputMethodEvent) 칸에 바로 옴 — 글쇠와 차례가 바뀌지 않음."""
    from PySide6.QtGui import QInputMethodEvent
    box = QLineEdit()
    box.show()
    box.activateWindow()
    box.setFocus()
    until(lambda: QApplication.focusWidget() is box)

    def made(t):
        e = QInputMethodEvent()
        e.setCommitString(t)
        QApplication.sendEvent(QApplication.focusObject(), e)
    held = Held()
    srv.gate.plan = [("/api/sync", held)]
    # offscreen 은 '포커스를 받지 않음' 표시를 따르지 않아 창이 뜨며 가져감 — 바로 돌려받는지까지 봄
    when(held.here.is_set, lambda: when(lambda: wait_win() and QApplication.focusObject() is box, lambda: (made("안녕"), held.go.set())))
    assert a.save("issues", issue())[0]
    QI.keys(box.windowHandle(), " ")
    qapp.processEvents()
    made("하")
    assert box.text() == "안녕 하"
    box.close()
    box.deleteLater()


def test_second_click_is_not_a_second_save(srv, a, ui, qapp):  # noqa: F811
    """기다리는 창이 뜨기도 전에 (0.3초) 한 번 더 누름."""
    w = QWidget()
    v = QVBoxLayout(w)
    b1, n = QPushButton("저장"), []
    v.addWidget(b1)

    def save():
        n.append(a.save("issues", issue(f"i{len(n)}"))[0])
    b1.clicked.connect(save)
    w.show()
    held = Held()
    srv.gate.plan = [("/api/sync", held)]
    when(held.here.is_set, lambda: (QI.click(b1), held.go.set()))
    QI.click(b1)
    qapp.processEvents()
    turn(qapp, 0.1)
    assert n == [True] and len(srv.gate.paths()) == 1
    QI.click(b1)
    qapp.processEvents()
    assert n == [True, True]
    w.close()
    w.deleteLater()


# ---------------------------------------------------------------- 화면 부품은 화면 스레드에서만 지움
def test_other_threads_do_not_collect_qt_objects(srv, a, ui, qapp):  # noqa: F811
    """파이썬의 쓰레기 모으기는 할당하던 스레드에서 돎 — 네트워크 스레드가 버려진 화면 부품을 지우면 Qt 가 죽음."""
    class Part:
        def __init__(self):
            self.me = self

        def __del__(self):
            where.append(threading.current_thread() is threading.main_thread())
    where = []

    def churn():
        keep = [Part() for _ in range(5000)]
        del keep
        return len([[i] for i in range(200_000)])
    a.client.run(churn)
    t = threading.Thread(target=churn)                              # 조회 API 의 스레드처럼 이 모듈이 모르는 것
    t.start()
    t.join()
    until(lambda: len(where) >= 5000)
    assert all(where)


def test_the_worker_is_gone_when_the_wait_ends(srv, a, ui, qapp):  # noqa: F811
    """기다림 (QObject) 의 마지막 참조를 일하는 스레드가 놓지 않게 — 결과를 돌려줄 때 그 스레드는 끝나 있음."""
    got = []
    names = lambda: [t.name for t in threading.enumerate() if t.name in ("qis-server", "qis-check", "qis-send")]  # noqa: E731
    for _ in range(30):
        a.client.run(lambda: None)
        assert not names()
    ui.background(a.client, lambda: 1, lambda r, e: got.append(names()))
    until(lambda: got)
    ui.send(a.client, lambda: 1, lambda r, e: got.append(names()), True)
    until(lambda: len(got) == 2)
    assert got == [[], []]


# ---------------------------------------------------------------- 뒤에서 읽은 것을 넣다가 난 오류
@pytest.mark.parametrize("where", ["read", "take", "show", "flush"])
def test_error_while_applying_does_not_stop_the_checks(srv, win, b, monkeypatch, caplog, where):  # noqa: F811
    from qis.ui import main_window as MW
    m = win()
    m.go("report" if where == "flush" else "issue")
    rep = m.built("report")
    assert b.save("issues", issue("ix9"))[0]

    def broken(*x, **k):
        raise ValueError("숨길 내용")
    with monkeypatch.context() as mp:
        if where == "read":
            mp.setattr(MW.Db, "from_store", broken)
        elif where == "flush":
            from qis.ui.pages import report as RP
            rep._rev_pending[rep._rev_shown] = {"issues": "쓰던 글"}
            mp.setattr(RP.DR, "review_change", broken)
        else:
            mp.setattr(m, "_" + where, broken)
        m.check()
        until(lambda: not m._pulling)
        assert m.windowTitle().endswith(" · 새 내용을 읽지 못함")
        assert "ValueError" in caplog.text and "숨길 내용" not in caplog.text
    shown = []
    real = m._show
    monkeypatch.setattr(m, "_show", lambda: (shown.append(1), real()))
    m.check()
    until(lambda: not m._pulling)
    assert m.db.by_id("issues", "ix9") and shown and m.windowTitle().endswith("(작성자)")
    if where == "flush":
        assert stored(srv, rep) == "쓰던 글"


# ---------------------------------------------------------------- 켜는 사이에 끊김
def test_start_asks_only_once(srv, start):
    """로그인하며 받은 기록으로 첫 화면을 만듦 — 한 번 더 묻지 않음."""
    answer("kim", srv.pw["kim"])
    got = []
    start(lambda m: got.extend(x[1].partition("?")[0] for x in srv.gate.seen))
    assert got.count("/api/changes") == 1 and "/api/seq" not in got


def test_start_server_drops_after_login(srv, start, monkeypatch):
    from qis import __main__ as M
    from qis.domain import Db
    asked, n, real = [], [], Db.from_store

    def make(*x, **k):
        n.append(1)
        if len(n) == 1:
            raise Offline(RC.T_DOWN)
        return real(*x, **k)
    monkeypatch.setattr(Db, "from_store", make)
    monkeypatch.setattr(M, "SERVER_ASK", [lambda text: asked.append(text) or "retry"])
    said = answer("kim", srv.pw["kim"])
    out = start()
    assert "김 (작성자)" in out["title"] and len(asked) == 1 and RC.T_DOWN in asked[0]
    assert len(said) == 1 and len(srv.gate.paths("/api/login")) == 1                        # 다시 로그인하지 않음
    n.clear()
    monkeypatch.setattr(M, "SERVER_ASK", [lambda text: ""])
    answer("kim", srv.pw["kim"])
    out.pop("title")
    out = start(lambda m: pytest.fail("열리면 안 됨"))
    assert out["code"] == 0 and "title" not in out


# ---------------------------------------------------------------- 비밀번호 칸
def test_lost_answer_to_the_forced_change(srv, ui, qapp):  # noqa: F811
    """새 비밀번호는 들어갔는데 답을 잃음 — 로그인 칸으로 돌아가 새 비밀번호로."""
    from qis.ui.login_dlg import LoginDialog
    srv.auth.create_user(SYSTEM, "new1", "새사람", "editor", "first-pass-1")
    c = Client(f"http://127.0.0.1:{srv.gate.port}")
    ui.install(c)
    d = LoginDialog(c)
    d.show()
    d.name.setText("new1")
    d.pw.setText("first-pass-1")
    d.ok.click()
    srv.gate.plan = [("/api/password", lose())]
    d.new.setText("second-pass-2")
    d.new2.setText("second-pass-2")
    d.ok.click()
    assert "이미 바뀌었을 수 있습니다" in d.msg.text() and d.pw.isVisible() and not d.new.isVisible() and d.name.text() == "new1"
    assert d.ok.text() == "로그인" and not d.help.isVisible() and not d._old
    d.pw.setText("second-pass-2")
    d.ok.click()
    assert d.result() == QDialog.Accepted and c.user["must_change"] is False
    d.deleteLater()


def test_passwords_do_not_stay_in_the_fields(srv, win):  # noqa: F811
    m = win("boss")
    m.show()
    m.go("data")
    m.page("data").go_tab("server")
    pane = m.page("data").pane
    boxes = (pane.old, pane.new, pane.new2)

    def fill(*x):
        for e, t in zip(boxes, x):
            e.setText(t)
    for x in (("wrong", "second-pass-2", "second-pass-2"), ("wrong", "second-pass-2", "other")):
        fill(*x)
        pane.btn["pw"].click()
        assert not any(e.text() for e in boxes)
    srv.gate.plan = [("/api/password", lose())]
    fill(srv.pw["boss"], "second-pass-2", "second-pass-2")
    pane.btn["pw"].click()
    assert "이미 바뀌었을 수 있습니다" in pane.msg.text() and not any(e.text() for e in boxes)
    fill("a", "b", "c")
    m.go("admin")
    assert not any(e.text() for e in boxes)
    p = m.page("admin")
    p.pw.setText("쓰던 비밀번호")
    m.go("issue")
    m.go("admin")
    assert not p.pw.text()
    p.pw.setText("second-pass-2")
    p.btn["open"].click()
    p.add_id.setText("new1")
    p.add_name.setText("새사람")
    p.add_pw.setText("short")
    p.btn["add"].click()
    assert "8~200자" in p.msg.text() and not p.add_pw.text() and (p.add_id.text(), p.add_name.text()) == ("new1", "새사람")
    p.add_pw.setText("first-pass-1")
    m.go("issue")
    m.go("admin")
    assert not p.add_pw.text() and p.add_id.text() == "new1"


# ---------------------------------------------------------------- 변경 이력: 지금의 권한 · 사용자를 바꾼 내용
@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_audit_follows_the_role_of_now(srv, win, role):  # noqa: F811
    """켤 때는 관리자였지만 그사이 내려감 — 오류 대신 기록 하나씩 보는 화면으로."""
    from qis.ui.pages.audit_dlg import AuditDialog
    m = win("boss")
    srv.auth.update_user(SYSTEM, uid(srv, "lee"), None, "admin", None)
    srv.auth.update_user(SYSTEM, m.user["id"], None, role, None)
    d = AuditDialog(m.client, m, m.db)
    assert "불러오지 못했습니다" not in d.count.text() and not d.items and not d.pick.isHidden() and d.coll.findData("users") < 0
    d.coll.setCurrentIndex(d.coll.findData("defects"))
    d.search()
    assert d.pick.count() and d.items
    d.deleteLater()


def test_audit_role_after_a_refused_save(srv, win):  # noqa: F811
    from qis.ui.pages.audit_dlg import AuditDialog
    from qis.ui.pages.defect_form import save_changes
    m = win("boss")
    srv.auth.update_user(SYSTEM, uid(srv, "lee"), None, "admin", None)
    srv.auth.update_user(SYSTEM, m.user["id"], None, "viewer", None)
    assert not save_changes(m.db, m.writer, [("issues", "i1", issue("i1"))])[0]
    srv.gate.seen.clear()
    d = AuditDialog(m.client, m, m.db)
    assert not srv.gate.paths("/api/audit") and not d.pick.isHidden()
    d.deleteLater()


def test_audit_shows_user_changes_in_words(srv, boss, tmp_path, monkeypatch):  # noqa: F811
    from qis.ui.pages import audit_dlg as AD
    m, p = boss
    u = srv.auth.create_user(SYSTEM, "new1", "새사람", "editor", "first-pass-1")
    srv.auth.update_user(SYSTEM, u["id"], "헌사람", "viewer", None)
    srv.auth.update_user(SYSTEM, u["id"], None, None, False)
    srv.auth.update_user(SYSTEM, u["id"], None, "admin", True)
    srv.auth.reset_password(SYSTEM, u["id"], "first-pass-2")
    d = AD.AuditDialog(m.client, m, m.db)
    d.coll.setCurrentIndex(d.coll.findData("users"))
    d.q.setText("new1")
    d.search()
    want = ["", "권한: 조회 → 관리자 · 상태: 중지 → 사용", "상태: 사용 → 중지", "이름: 새사람 → 헌사람 · 권한: 작성자 → 조회", "권한: 작성자"]
    assert [AD.AU.changes(x) for x in d.items] == want
    f = tmp_path / "x.csv"
    monkeypatch.setattr(AD, "PICK_SAVE", [lambda *x: str(f)])
    d.save_csv()
    import csv
    with open(f, encoding="utf-8-sig", newline="") as fh:
        assert [x[5] for x in csv.reader(fh)][1:] == want
    d.deleteLater()


# ---------------------------------------------------------------- 12시간 쓰지 않으면 다시 로그인
@pytest.fixture()
def hours(srv, monkeypatch):  # noqa: F811
    """서버의 시계를 돌림."""
    from datetime import timedelta
    real, at = srv.auth._clock, [0.0]
    monkeypatch.setattr(srv.auth, "_clock", lambda: real() + timedelta(hours=at[0]))

    def go(n):
        at[0] += n
    return go


def test_idle_program_is_logged_out(srv, win, hours):  # noqa: F811
    """켜 두기만 하면 (20초마다의 확인 · 조회 API) 12시간 뒤 로그인이 끝남. 제목으로 알리고 다음에 누를 때 물음."""
    m = win()
    for _ in range(2):
        hours(5)
        m.check()
        until(lambda: not m._pulling)
        assert m.client.fetch("/api/v1/defects", {})[0] == 200
    hours(2.1)
    m.check()
    until(lambda: not m._pulling)
    assert m.windowTitle().endswith(" · 다시 로그인 필요") and not logins()
    assert m.client.fetch("/api/v1/defects", {}) == (503, {"error": "unavailable", "message": RC.T_LOGIN})
    said = answer("", srv.pw["kim"])
    m.go("issue")
    assert said == [("kim", False)] and m.windowTitle().endswith("(작성자)") and m.client.fetch("/api/v1/defects", {})[0] == 200


def test_what_a_person_does_extends_the_login(srv, report, hours):  # noqa: F811
    m, rep = report
    for t, act in enumerate((lambda: m.go("issue"), lambda: m.client.get("/api/audit", coll="issues", id="x"), lambda: m.go("report"))):
        hours(7)
        act()
        assert m.windowTitle().endswith("(작성자)"), t
    hours(7)
    rep.rev_issues.setFocus()
    QI.keys(m.windowHandle(), "A")                                  # 저절로 저장되지만 사람이 쓴 글
    until(lambda: stored(srv, rep) == "A" and not rep.rev_unsaved())
    hours(7)
    m.go("issue")
    assert m.windowTitle().endswith("(작성자)")


def test_idle_with_a_form_open(srv, win, hours):  # noqa: F811
    """쓰던 창을 열어 둔 채 12시간 — 창과 입력은 그대로, 저장을 누르면 묻고 이어서 저장."""
    from qis.ui.pages.defect_form import DefectForm
    m = win()
    m.show()
    rid = m.db.defects[0]["id"]
    f = DefectForm(m.db, m.writer, rid, m.page("defect"))
    f.show()
    f.w["qty"].setText("77")
    f._set("qty", "77")
    hours(13)
    m.check()
    assert f.isVisible() and not logins()
    said = answer("", srv.pw["kim"])
    assert f.save()
    assert said == [("kim", False)] and str(srv.rec("defects", rid)["qty"]) == "77"
    f.deleteLater()


def test_quiet_requests_say_so(srv, a):  # noqa: F811
    srv.gate.seen.clear()
    a.store.seq()
    with a.client.quiet():
        a.store.seq()
    with a.client.quiet(person=True):
        a.store.seq()
    assert ["x-qis-idle: 1" in x[2].lower() for x in srv.gate.seen] == [False, True, False]
