"""함께 쓰기 (qis/shared.py) — 공유 폴더 하나를 두 PC 의 계정이 쓰는 경우. 실제 qis.db 에서."""
from __future__ import annotations

import json
import sqlite3
import threading

import ncr_links as NL
import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from test_write_golden import base_db

from qis import __main__ as M
from qis import backup as B
from qis import shared as S
from qis.db import Store
from qis.domain import Db
from qis.ui import firstrun_dlg as FD
from qis.ui.main_window import MainWindow
from qis.ui.pages import shared_tab as ST
from qis.ui.pages.defect_form import save_changes
from qis.write import Writer

ADMIN, KIM, LEE, VIEW = "CORP\\boss", "CORP\\kim", "CORP\\lee", "CORP\\view"


class PC:
    """한 PC 의 저장소 · 저장 · 메모리."""

    def __init__(self, share, acc):
        self.store = Store(share / "qis.db", shared=True)
        self.w = Writer(share, account=acc)
        self.db = Db.from_store(self.store)

    def save(self, coll, rec, **kw):
        return save_changes(self.db, self.w, [(coll, rec["id"], rec)], main=(coll, rec["id"]), **kw)

    def close(self):
        self.w.close()
        self.store.close()


def rows(share, sql, args=()):
    c = sqlite3.connect(share / "qis.db")
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def rec(share, coll, rid):
    return json.loads(rows(share, "SELECT data FROM records WHERE coll=? AND id=?", (coll, rid))[0]["data"])


@pytest.fixture()
def share(tmp_path):
    local, d = tmp_path / "pc1", tmp_path / "share"
    base_db(local)
    (local / "files" / "ab").mkdir(parents=True)
    (local / "files" / "ab" / "ab1.json").write_text("{}", encoding="utf-8")
    d.mkdir()
    before = (local / "qis.db").read_bytes()
    S.create(local, d, ADMIN, "관리자")
    assert (local / "qis.db").read_bytes() == before
    c = S.open_rw(d / "qis.db")
    for acc, name, role in ((KIM, "김", "editor"), (LEE, "이", "editor"), (VIEW, "박", "viewer")):
        c.execute("INSERT INTO members(account,name,role,state,created_at) VALUES(?,?,?,'on','')", (acc, name, role))
    c.close()
    return d


@pytest.fixture()
def pcs(share):
    a, b = PC(share, KIM), PC(share, LEE)
    yield a, b
    a.close()
    b.close()


def issue(i="new1", **kw):
    return {"id": i, "no": f"ISS-{i}", "title": "처음", "memo": "", "date": "2026-12-20", **kw}


# ---------------------------------------------------------------- 옮기기 · 연결
def test_create_copies_everything(share, tmp_path):
    a = {(r["coll"], r["id"]): r["data"] for r in rows(tmp_path / "pc1", "SELECT * FROM records")}
    b = {(r["coll"], r["id"]): r["data"] for r in rows(share, "SELECT * FROM records")}
    assert a == b and a
    assert (share / "files" / "ab" / "ab1.json").exists()
    assert rows(share, "PRAGMA journal_mode")[0]["journal_mode"] == "delete"
    assert sorted(p.name for p in share.iterdir()) == ["files", "qis.db"]


def test_create_refuses_folder_with_data(share, tmp_path):
    before = (share / "qis.db").read_bytes()
    with pytest.raises(S.SharedError, match="이미 QIS 데이터"):
        S.create(tmp_path / "pc1", share, ADMIN, "x")
    assert (share / "qis.db").read_bytes() == before


def test_create_failure_leaves_no_db(tmp_path, monkeypatch):
    base_db(tmp_path / "pc1")
    (tmp_path / "s").mkdir()
    monkeypatch.setattr(S, "MEMBERS", "CREATE nonsense")
    with pytest.raises(S.SharedError):
        S.create(tmp_path / "pc1", tmp_path / "s", ADMIN, "x")
    assert not (tmp_path / "s" / "qis.db").exists()


def test_connect_only_to_shared_data(share, tmp_path):
    pc2 = tmp_path / "pc2"
    assert S.folder(pc2) is None
    for bad in (tmp_path / "none", tmp_path / "pc1"):          # 없는 폴더 · 혼자 쓰는 데이터
        with pytest.raises(S.SharedError):
            S.connect(pc2, bad)
    assert S.folder(pc2) is None
    S.connect(pc2, share)
    assert S.folder(pc2) == share
    (pc2 / S.POINTER).write_text("{", encoding="utf-8")         # 깨진 설정 — 혼자 쓰기로 조용히 바뀌지 않음
    with pytest.raises(S.SharedError):
        S.folder(pc2)


# ---------------------------------------------------------------- 사용자
def test_new_account_waits_for_approval(share):
    p = share / "qis.db"
    with pytest.raises(S.SharedError, match="승인 요청을 남겼습니다"):
        S.enter(p, "CORP\\new", "새사람")
    with pytest.raises(S.SharedError, match="승인을 기다리고"):
        S.enter(p, "corp\\NEW", "새사람")
    assert len(rows(share, "SELECT * FROM members WHERE account LIKE '%new'")) == 1
    w = Writer(share, account=ADMIN)
    m = rows(share, "SELECT id FROM members WHERE account='CORP\\new'")[0]["id"]
    S.set_member(w, m, name="신입", role="editor", state="on")
    assert S.enter(p, "CORP\\new", "")["role"] == "editor"
    S.set_member(w, m, name="신입", role="editor", state="off")
    with pytest.raises(S.SharedError, match="중지"):
        S.enter(p, "CORP\\new", "")
    w.close()
    assert rows(share, "SELECT name, action FROM audit ORDER BY id")[-1] == {"name": "관리자", "action": "user.update"}


def test_only_admin_changes_members_and_last_admin_stays(share):
    ids = {r["account"]: r["id"] for r in rows(share, "SELECT id, account FROM members")}
    k, a = Writer(share, account=KIM), Writer(share, account=ADMIN)
    with pytest.raises(S.SharedError, match="관리자만"):
        S.set_member(k, ids[KIM], name="김", role="admin", state="on")
    for role, state in (("editor", "on"), ("admin", "off")):
        with pytest.raises(S.SharedError, match="한 명은"):
            S.set_member(a, ids[ADMIN], name="관리자", role=role, state=state)
    assert rows(share, "SELECT role, state FROM members WHERE account=?", (ADMIN,)) == [{"role": "admin", "state": "on"}]
    k.close()
    a.close()


def test_unregistered_account_cannot_write(share):
    from qis.write import WriteError
    with pytest.raises(WriteError):
        Writer(share, account="CORP\\nobody")


# ---------------------------------------------------------------- 저장
def test_audit_has_real_names(share, pcs):
    a, b = pcs
    assert a.save("issues", issue("i1"))[0] and b.save("issues", issue("i2"))[0]
    got = rows(share, "SELECT username, name, rec_id FROM audit WHERE coll='issues' ORDER BY id DESC LIMIT 2")
    assert [(r["username"], r["name"], r["rec_id"]) for r in got] == [(LEE, "이", "i2"), (KIM, "김", "i1")]


def test_later_save_does_not_overwrite(share, pcs):
    a, b = pcs
    called = []
    b.db.on_conflict = lambda: called.append(1)
    assert a.save("issues", issue())[0]
    b.db.adopt(Db.from_store(b.store))
    assert a.save("issues", issue(title="김이 고침"))[0]
    ok, err, _ = b.save("issues", issue(memo="이가 고침"))
    assert not ok and "김 님이 이 기록을 먼저 고쳤습니다" in err and called
    assert rec(share, "issues", "new1")["title"] == "김이 고침"
    assert b.db.by_id("issues", "new1")["title"] == "처음"        # 메모리도 저장된 척하지 않음
    b.db.adopt(Db.from_store(b.store))
    assert b.save("issues", issue(title="김이 고침", memo="이가 고침"))[0]
    assert rec(share, "issues", "new1")["memo"] == "이가 고침"


def test_own_saves_in_a_row(share, pcs):
    a, _ = pcs
    for i in range(3):
        assert a.save("issues", issue(title=str(i)))[0]
    assert a.db.seq == a.store.seq()                              # 내 저장만 있었으면 새로 읽을 것이 없음


def test_seq_stays_behind_when_others_saved(share, pcs):
    a, b = pcs
    a.save("issues", issue("i1"))
    b.save("issues", issue("i2"))
    assert b.db.seq != b.store.seq()                              # i1 을 아직 못 읽음 → 새로 읽어야 함


def test_delete_conflicts_and_undo(share, pcs):
    a, b = pcs
    a.save("issues", issue())
    b.db.adopt(Db.from_store(b.store))
    a.save("issues", issue(title="고침"))
    assert not save_changes(b.db, b.w, [("issues", "new1", None)], main=("issues", "new1"))[0]
    assert save_changes(a.db, a.w, [("issues", "new1", None)], main=("issues", "new1"))[0]
    assert a.save("issues", issue(title="고침"))[0]                # 되돌리기
    b.db.adopt(Db.from_store(b.store))
    assert b.db.by_id("issues", "new1")["title"] == "고침"


def test_conflict_cancels_whole_bundle_but_side_records_do_not(share, pcs):
    a, b = pcs
    a.save("issues", issue("i1"))
    b.db.adopt(Db.from_store(b.store))
    a.save("issues", issue("i1", title="고침"))
    two = [("issues", "i1", issue("i1", memo="x")), ("issues", "i9", issue("i9"))]
    assert not save_changes(b.db, b.w, two, main=[("issues", "i1"), ("issues", "i9")])[0]
    assert not rows(share, "SELECT 1 FROM records WHERE id='i9'")
    ok, err, notes = save_changes(b.db, b.w, two, main=("issues", "i9"))       # i1 은 함께 맞추려던 기록
    assert (ok, err, notes) == (True, "", [])
    assert rec(share, "issues", "i1")["title"] == "고침"


@pytest.mark.parametrize("how", ["new", "add", "remove", "from_defect", "rca"])
def test_ncr_tells_when_its_defect_changed(share, pcs, qapp, monkeypatch, how):
    """남이 먼저 고친 불량을 NCR 에 잇거나 품 — NCR 만 저장되고 불량은 말없이 빠지지 않음."""
    said = []
    for kind in ("critical", "information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *x: said.append(text)))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    a, b = pcs
    assert NL.link_case(a, how)
    b.db.adopt(Db.from_store(b.store))
    assert b.save("defects", {**b.db.by_id("defects", "dx1"), "memo": "이가 고침"})[0]
    old, n = rec(share, "defects", "dx1"), len(rows(share, "SELECT 1 FROM records WHERE coll='ncrs'"))
    w = NL.window(a, how)
    w.set("title", "쓰던 제목")
    assert not w.save() and "이 기록을 먼저 고쳤습니다" in said[-1]
    assert rec(share, "defects", "dx1") == old and len(rows(share, "SELECT 1 FROM records WHERE coll='ncrs'")) == n
    a.db.adopt(Db.from_store(a.store))
    assert w.save(), said[-1]
    got = rec(share, "defects", "dx1")
    assert (got["ncrId"] == w.saved_id) == (how != "remove") == ("dx1" in rec(share, "ncrs", w.saved_id)["defectIds"]) and got["memo"] == "이가 고침"
    w.deleteLater()


def live(share) -> dict:
    return {(r["coll"], r["id"]): json.loads(r["data"]) for r in rows(share, "SELECT coll,id,data FROM records WHERE deleted=0")}


@pytest.mark.parametrize("how", NL.BROKEN)
def test_changed_link_is_not_dropped(share, pcs, qapp, monkeypatch, how):
    """연결을 풀거나 이을 다른 기록을 남이 먼저 고침 — 한쪽만 저장되지 않고, 어느 기록 때문인지 알림. 새로 읽은 뒤에는 됨."""
    said = []
    for kind in ("critical", "information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *x: said.append(text)))
    a, b = pcs
    assert NL.mesh(a)
    (coll, rid), name = NL.BROKEN[how]
    b.db.adopt(Db.from_store(b.store))
    assert b.save(coll, {**b.db.by_id(coll, rid), "memo": "이가 고침"})[0]
    old = live(share)
    assert not NL.do(a, how, monkeypatch)
    assert "이 기록을 먼저 고쳤습니다" in said[-1] and name in said[-1] and live(share) == old
    a.db.adopt(Db.from_store(a.store))
    n = len(said)
    assert NL.do(a, how, monkeypatch), said[n:]
    assert live(share) != old and not NL.dead_links(live(share))
    got = live(share).get((coll, rid))
    assert got is None or got["memo"] == "이가 고침"


def test_link_tidied_while_reading_stays_quiet(share, pcs):
    """읽을 때 협력사를 합쳐 바뀐 연결은 이 사람이 바꾼 것이 아님 — 남이 먼저 고쳤어도 거부 · 알림 없이 다음에 다시 맞춤."""
    a, b = pcs
    for s in ({"id": "sx1", "code": "Z9", "name": "가나"}, {"id": "sx2", "code": "", "name": "Z9: 가나"}):
        assert a.save("suppliers", s)[0]
    assert a.save("defects", {"id": "dx1", "date": "2026-11-20", "partNo": "P", "qty": 1, "type": "치수", "photos": [], "supplierId": "sx2"})[0]
    a.db.adopt(Db.from_store(a.store))
    b.db.adopt(Db.from_store(b.store))
    d = a.db.by_id("defects", "dx1")
    assert d["supplierId"] == "sx1" and a.db.stored["defects"]["dx1"]["supplierId"] == "sx2" and ("suppliers", "sx2") in a.db.read_drops
    with sqlite3.connect(share / "qis.db") as c:                  # 남의 저장 (rev 만 앞섬)
        c.execute("UPDATE records SET rev=rev+1 WHERE id='dx1'")
    ch = [("defects", "dx1", {**d, "memo": "정리"}), ("issues", "ix1", issue("ix1")), ("suppliers", "sx2", None)]
    assert save_changes(a.db, a.w, ch, main=("issues", "ix1")) == (True, "", [])
    assert rec(share, "issues", "ix1") and rec(share, "defects", "dx1")["supplierId"] == "sx2"


def test_links_list_is_complete():
    """기록에 다른 기록의 번호를 넣는 칸이 새로 생기면 relink.LINKS 에도 넣을 것."""
    import re
    from pathlib import Path
    from qis.domain import relink
    seen = set()
    for p in (Path(relink.__file__).parent).glob("*.py"):
        seen |= set(re.findall(r"""["']([A-Za-z]+(?:Id|Ids))["']""", p.read_text(encoding="utf-8")))
    # actId · evalId: 같은 기록 안의 조치 · 평가를 가리킴
    assert seen - {"actId", "evalId"} == set(relink.LINKS)


def test_same_number_gets_a_new_one(share, pcs):
    a, b = pcs
    n = {"title": "t", "issueDate": "2026-12-20", "defectIds": []}
    assert a.save("ncrs", {"id": "nx1", "no": "NCR-2612-901", **n})[0]
    ok, _, notes = b.save("ncrs", {"id": "nx2", "no": "NCR-2612-901", **n})
    nos = [rec(share, "ncrs", i)["no"] for i in ("nx1", "nx2")]
    assert ok and len(set(nos)) == 2 and nos[1] in " ".join(notes)
    assert b.db.by_id("ncrs", "nx2")["no"] == nos[1]


def test_refused_save_keeps_no_attachment(share, pcs):
    from qis.write.attach import FileOps
    a, b = pcs
    a.save("issues", issue())
    files = FileOps(put=[{"id": "zz9", "name": "a.txt", "mime": "text/plain", "data": "data:text/plain;base64,YQ=="}])
    assert not b.save("issues", issue(memo="x"), files=files)[0]
    assert not list(share.rglob("zz9*")) and not rows(share, "SELECT 1 FROM files WHERE id='zz9'")


def test_parallel_saves_lose_nothing(share):
    errs = []

    def run(acc, k):
        w = Writer(share, account=acc)
        try:
            for i in range(15):
                r = w.sync([{"coll": "issues", "id": f"{k}{i}", "data": issue(f"{k}{i}"), "rev": 0}])["results"][0]
                if not r["ok"]:
                    errs.append(r)
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            w.close()
    seq = int(rows(share, "SELECT v FROM meta WHERE k='seq'")[0]["v"])
    # 저장 연결은 그 스레드에서 만듦
    ts = [threading.Thread(target=run, args=x) for x in ((KIM, "a"), (LEE, "b"), (ADMIN, "c"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    assert int(rows(share, "SELECT v FROM meta WHERE k='seq'")[0]["v"]) == seq + 45
    assert B.check(share / "qis.db")["integrity"] == "ok"


# ---------------------------------------------------------------- 권한
def test_roles(share, pcs):
    a, _ = pcs
    adm = PC(share, ADMIN)
    assert save_changes(adm.db, adm.w, [("doc", "settings", {"company": "우리"})], main=("doc", "settings"))[0]
    a.db.adopt(Db.from_store(a.store))
    st = a.store.settings()
    sup = a.db.c["suppliers"][0]
    bom = {"rows": [], "updatedAt": "x"}

    def one(pc, coll, rid, data):
        return save_changes(pc.db, pc.w, [(coll, rid, data)], main=(coll, rid))
    new = {**st, "owners": [*(st.get("owners") or []), "새담당"]}
    assert one(a, "doc", "settings", new)[0]                       # 담당자 더하기는 작성자도
    k = next(k for k in st if k not in S.EDITOR_SETTINGS)
    for coll, rid, data in (("doc", "settings", {**new, k: "바꿈"}), ("doc", "bom", {**bom, "rows": [{"a": 1}]}), ("suppliers", sup["id"], None)):
        ok, err, _ = one(a, coll, rid, data)
        assert not ok and "관리자만" in err, coll
    adm.db.adopt(Db.from_store(adm.store))
    assert one(adm, "doc", "settings", {**new, k: "바꿈"})[0]
    adm.close()


def test_stopped_while_open(share, pcs):
    a, _ = pcs
    w = Writer(share, account=ADMIN)
    m = rows(share, "SELECT id FROM members WHERE account=?", (KIM,))[0]["id"]
    S.set_member(w, m, name="김", role="viewer", state="on")
    assert "조회 권한" in a.save("issues", issue())[1]
    S.set_member(w, m, name="김", role="editor", state="off")
    assert "중지" in a.save("issues", issue())[1]
    w.close()


def test_solo_mode_unchanged(tmp_path):
    base_db(tmp_path)
    s, w = Store(tmp_path / "qis.db"), Writer(tmp_path, backup=False)
    db = Db.from_store(s)
    assert db.revs is None
    assert save_changes(db, w, [("issues", "i", issue("i"))], main=("issues", "i"))[0]
    assert w.user["username"] == "local" and rows(tmp_path, "PRAGMA journal_mode")[0]["journal_mode"] == "wal"
    w.close()
    s.close()


# ---------------------------------------------------------------- 화면
@pytest.fixture()
def win(share, qapp, tmp_path):
    made = []

    def make(acc):
        st = Store(share / "qis.db", shared=True)
        u = S.enter(share / "qis.db", acc, "")
        w = Writer(share, account=acc) if u["role"] != "viewer" else None
        m = MainWindow(st, w, "" if w else "조회 권한입니다", data_dir=share, user=u, local_dir=tmp_path / "pc")
        made.append((m, w, st))
        return m
    yield make
    for m, w, st in made:
        m.pull_timer.stop()
        m.close()
        if w:
            w.close()
        st.close()


def test_window_reads_others_changes(share, win, pcs):
    a, _ = pcs
    m = win(LEE)
    assert "이 (작성자)" in m.windowTitle()
    m.go("issue")
    db = m.db
    a.save("issues", issue(title="다른 PC"))
    dlg = QDialog()
    dlg.show()
    assert not m.pull() and db.by_id("issues", "new1") is None     # 기록 창이 열려 있으면 읽지 않음
    dlg.close()
    assert m.pull() and m.db is db and db.by_id("issues", "new1")["title"] == "다른 PC"
    assert m.built("issue").db is db
    assert not m.pull()
    a.save("issues", issue("i2"))
    m.go("defect")                                                  # 메뉴를 옮길 때도
    assert db.by_id("issues", "i2")


def test_review_text_of_two_people_is_kept(share, win, pcs):
    a, _ = pcs
    m = win(LEE)
    page = m.page("report")
    month = page._rev_shown
    assert a.save("reviews", {"id": "rv1", "month": month, "issues": "김의 글", "opinion": "", "author": "김"})[0]
    page._rev_pending[month] = {"issues": "이의 글"}
    page._rev_shown = month
    # 이 달의 기록이 아직 없는 줄 알고 새로 만들면 같은 달이 둘이 됨 → 먼저 읽은 기록이 있는 경우로
    m.db.adopt(Db.from_store(m.store))
    assert a.save("reviews", {"id": "rv1", "month": month, "issues": "김이 고친 글", "opinion": "", "author": "김"})[0]
    m.pull()
    assert rec(share, "reviews", "rv1")["issues"] == "김이 고친 글"
    assert page.rev_flush()
    assert rec(share, "reviews", "rv1")["issues"] == "김이 고친 글\n\n이의 글"


def test_window_survives_lost_network(win, monkeypatch):
    m = win(KIM)

    def boom():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(m.store, "seq", boom)
    assert not m.pull() and "연결할 수 없음" in m.windowTitle()
    monkeypatch.undo()
    m.pull()
    assert "연결할 수 없음" not in m.windowTitle()


def test_viewer_window_is_read_only(win):
    m = win(VIEW)
    assert m.writer is None
    m.go("data")
    p = m.page("data")
    p.go_tab("shared")
    assert set(p.pane.btn) == {"leave"}


def test_no_restore_while_shared(share, win):
    m = win(ADMIN)
    p = m.page("data")
    p.go_tab("backup")
    assert not p.pane.btn["restore"].isEnabled() and p.pane.btn["backup"].isEnabled()
    with pytest.raises(B.RestoreError):
        m.swap_db(share / "qis.db")
    B.run(m.writer)
    assert B.last(m.writer)["reason"] == "manual"


PW = "비밀번호-1234"


def admin_in(m, pw=PW):
    m.go("admin")
    p = m.page("admin")
    p.pw.setText(pw)
    p.pw2.setText(pw)
    p.btn["login"].click()
    return p


def actions(share):
    return [(r["action"], r["username"]) for r in rows(share, "SELECT action, username FROM audit ORDER BY id")]


def test_admin_page_needs_login(share, win):
    with pytest.raises(S.SharedError):
        S.enter(share / "qis.db", "CORP\\new", "새사람")
    m = win(ADMIN)
    m.go("admin")
    p = m.page("admin")
    assert p.session is None and set(p.btn) == {"login"} and not p.rows and p.first
    p.pw.setText("짧음")
    p.pw2.setText("짧음")
    p.btn["login"].click()
    assert p.session is None and "8자" in p.msg.text()
    p.pw.setText(PW)
    p.btn["login"].click()
    assert p.session is None and "다릅니다" in p.msg.text()
    admin_in(m)
    mid = next(u["id"] for u in S.members(m.store.con) if u["username"] == "CORP\\new")
    name, role = p.rows[mid]
    name.setText("신입")
    role.setCurrentIndex(role.findData("editor"))
    p.btn["on:CORP\\new"].click()
    u = S.enter(share / "qis.db", "CORP\\new", "")
    assert (u["name"], u["role"]) == ("신입", "editor")
    p.btn["logout"].click()
    assert p.session is None and set(p.btn) == {"login"} and not p.rows and not p.first
    assert [a for a, _ in actions(share)][-4:] == ["user.update", "login", "user.update", "logout"]
    saved = rows(share, "SELECT pw FROM members WHERE account=?", (ADMIN,))[0]["pw"]
    assert PW not in saved and len(saved) > 100
    assert PW not in "".join(str(r) for r in rows(share, "SELECT * FROM audit"))


def test_admin_wrong_password(share, win):
    from qis.ui.pages import admin as A
    S.first_password(share / "qis.db", ADMIN, PW)
    m = win(ADMIN)
    p = None
    for _ in range(A.TRIES):
        p = admin_in(m, "틀린비밀번호")
        assert p.session is None and "맞지 않습니다" in p.msg.text()
    assert actions(share)[-1] == ("login.fail", ADMIN)
    p.pw.setText(PW)
    p.btn["login"].click()                                          # 맞아도 잠시 기다려야 함
    assert p.session is None and "초 뒤에" in p.msg.text()
    p.wait_till = 0
    p.btn["login"].click()
    assert p.session is not None


def test_admin_logs_in_on_viewers_pc(share, win):
    """조회 PC — 메뉴는 보이지만 관리자만 들어감. 한 일은 로그인한 관리자의 이름으로."""
    m = win(VIEW)
    m.go("admin")
    p = m.page("admin")
    assert not p.btn["login"].isEnabled() and "그 관리자의 PC" in p.hint.text()      # 남의 PC 에서 첫 비밀번호를 정하지 못함
    with pytest.raises(S.SharedError):
        S.first_password(share / "qis.db", VIEW, PW)
    S.first_password(share / "qis.db", ADMIN, PW)
    with pytest.raises(S.SharedError):
        S.first_password(share / "qis.db", ADMIN, PW)
    admin_in(m)
    kim = next(u["id"] for u in S.members(m.store.con) if u["username"] == KIM)
    p.btn[f"off:{KIM}"].click()
    assert rows(share, "SELECT state FROM members WHERE id=?", (kim,))[0]["state"] == "off"
    assert actions(share)[-1] == ("user.update", ADMIN)
    m.close()
    assert p.session is None and actions(share)[-1] == ("logout", ADMIN)
    with pytest.raises(S.WrongPassword):
        S.login(share / "qis.db", VIEW, PW)


def test_admin_password_change_and_reset(share, win):
    p1 = share / "qis.db"
    S.first_password(p1, ADMIN, PW)
    s = S.login(p1, ADMIN, PW)
    ids = {u["username"]: u["id"] for u in S.members(s.db.conn)}
    with pytest.raises(S.WrongPassword):
        S.change_password(s, "틀림", "새비밀번호-1234")
    S.change_password(s, PW, "새비밀번호-1234")
    with pytest.raises(S.WrongPassword):
        S.login(p1, ADMIN, PW)
    S.set_member(s, ids[KIM], name="김", role="admin", state="on")
    S.first_password(p1, KIM, PW)
    k = S.login(p1, KIM, PW)
    S.reset_password(k, ids[ADMIN])
    with pytest.raises(S.WrongPassword):
        S.login(p1, ADMIN, "")
    S.set_member(s, ids[KIM], name="김", role="editor", state="on")
    with pytest.raises(S.SharedError, match="관리자만"):              # 로그인한 사이에 권한이 없어짐
        S.reset_password(k, ids[ADMIN])
    s.close()
    k.close()


def test_admin_menu_only_when_shared(tmp_path, win, qapp):
    m = win(LEE)
    assert "admin" in m.buttons and "admin" in m.index
    m.resize(1200, 700)
    m.set_nav_top(True)
    m.set_nav_top(False)
    assert m.nav_v.indexOf(m.buttons["admin"]) == m.nav_v.indexOf(m.buttons["data"]) + 1
    d = m.page("data")
    d.go_tab("backup")
    d.pane.btn["audit"].click()                                     # 변경 이력은 관리자 화면에서만
    assert m.current == "admin" and m.page("admin").session is None
    base_db(tmp_path / "solo")
    s = Store(tmp_path / "solo" / "qis.db")
    one = MainWindow(s)
    assert "admin" not in one.buttons
    one.go("admin")
    assert one.current == "fu"
    one.close()
    s.close()


def test_move_and_join_from_settings(tmp_path, qapp, monkeypatch):
    local, d = tmp_path / "pc1", tmp_path / "s"
    base_db(local)
    d.mkdir()
    told = []
    monkeypatch.setattr(S, "account", lambda: ADMIN)
    monkeypatch.setattr(S, "display_name", lambda: "관리자")
    ST.PICK[0] = lambda *a: str(d)
    ST.ASK[0], ST.TELL[0] = (lambda *a: True), (lambda parent, t, bad=False: told.append((bad, t)))
    try:
        s, w = Store(local / "qis.db"), Writer(local, backup=False)
        m = MainWindow(s, w, data_dir=local, local_dir=local)
        p = m.page("data")
        p.go_tab("shared")
        p.pane.btn["move"].click()
        assert told[-1][0] is False and S.folder(local) == d
        assert S.enter(d / "qis.db", ADMIN, "")["role"] == "admin"
        S.disconnect(local)
        p.pane.btn["join"].click()
        assert S.folder(local) == d
        m.close()
        w.close()
        s.close()
    finally:
        ST.PICK[0], ST.ASK[0], ST.TELL[0] = ST._pick, ST._ask, ST._tell


def test_first_run_can_join(share, tmp_path, qapp):
    pc2 = tmp_path / "pc2"
    dlg = FD.FirstRunDialog(pc2)
    FD.PICK_DIR[0] = lambda parent: str(share)
    try:
        dlg.join_btn.click()
    finally:
        FD.PICK_DIR[0] = FD._pick_dir
    assert dlg.result() == QDialog.Accepted and S.folder(pc2) == share and not (pc2 / "qis.db").exists()


def test_start_opens_shared_folder(share, tmp_path, qapp, monkeypatch):
    """main() — 연결된 PC 는 공유 폴더를 이 PC 의 계정으로 엶. 이 PC 의 옛 데이터는 건드리지 않음."""
    pc2 = tmp_path / "pc2"
    base_db(pc2)
    before = (pc2 / "qis.db").read_bytes()
    S.connect(pc2, share)
    monkeypatch.setenv("QIS_DATA_DIR", str(pc2))
    monkeypatch.setattr(S, "account", lambda: KIM)
    monkeypatch.setattr(M, "start_api", lambda *a: None)
    seen = {}

    def fake_exec():
        from PySide6.QtWidgets import QApplication
        m = next(w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow) and w.isVisible())
        seen.update(user=m.user["username"], path=m.store.path, title=m.windowTitle())
        m.pull_timer.stop()
        m.close()
        return 0
    monkeypatch.setattr(type(qapp), "exec", staticmethod(fake_exec))
    assert M.main([]) == 0
    assert seen["user"] == KIM and seen["path"] == share / "qis.db" and "김 (작성자)" in seen["title"]
    assert (pc2 / "qis.db").read_bytes() == before


def test_start_when_share_is_gone(share, tmp_path, qapp, monkeypatch):
    """공유 폴더가 없으면 끝냄 — 이 PC 의 데이터를 대신 열지 않음."""
    pc2 = tmp_path / "pc2"
    base_db(pc2)
    S.connect(pc2, share)
    share.rename(tmp_path / "gone")
    monkeypatch.setenv("QIS_DATA_DIR", str(pc2))
    texts = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: texts.append(self.text()) or 0)
    monkeypatch.setattr(M, "open_store", lambda *a: pytest.fail("이 PC 의 데이터를 열면 안 됨"))
    assert M.main([]) == 0
    assert "찾을 수 없습니다" in texts[0]
