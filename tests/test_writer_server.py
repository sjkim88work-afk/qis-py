"""Writer.for_server — 서버가 이미 연 DB 로 저장해도 함께 쓰기 (account=) 와 결과가 같은지. 실제 qis.db 에서."""
from __future__ import annotations

import re
import shutil
import sqlite3

import pytest
from test_shared import ADMIN, KIM, LEE, VIEW, issue, rec, rows, share  # noqa: F401
from write_dump import TODAY

from qis.shared import member
from qis.write import WriteError, Writer, attach
from qis.write.attach import AttachRefused, FileOps, Staged, body_of, path_of
from qis.write.writer import CFG_DEFAULTS, _Conn, load_cfg

TIMES = {"ts", "saved_at", "updated_at", "created_at", "deleted_at"}


# ---------------------------------------------------------------- 허용한 것만 있는 DB (PostgreSQL 저장소와 같은 모양)
class Row:
    """이름으로만 읽는 줄."""

    def __init__(self, r):
        self._d = dict(r)

    def __getitem__(self, k):
        assert isinstance(k, str), f"자리 번호로 읽음: {k}"
        return self._d[k]

    def keys(self):
        return self._d.keys()


class Cursor:
    def __init__(self, cur):
        self._cur = cur

    def fetchone(self):
        r = self._cur.fetchone()
        return Row(r) if r is not None else None

    def fetchall(self):
        return [Row(r) for r in self._cur.fetchall()]


class Tx:
    def __init__(self, c):
        self._c = c

    def execute(self, sql, args=()):
        assert not re.search(r"PRAGMA|sqlite_|json_extract", sql), sql      # json_text 는 대문자로 돌려주므로 걸리지 않음
        return Cursor(self._c.execute(sql, args))


class OnlyAllowed:
    """tx · q · q1 · get_meta · has_table · next_seq · seq · audit · json_text · close 만 있음 (conn · path 없음)."""

    def __init__(self, path):
        real = _Conn(path)
        real_tx = real.tx

        class Bundle:
            def __init__(self, **kw):
                self._t = real_tx(**kw)

            def __enter__(self):
                return Tx(self._t.__enter__())

            def __exit__(self, *a):
                return self._t.__exit__(*a)

        self.tx = Bundle
        self.q = lambda sql, args=(): Tx(real.conn).execute(sql, args).fetchall()
        self.q1 = lambda sql, args=(): Tx(real.conn).execute(sql, args).fetchone()
        self.get_meta, self.has_table, self.seq = real.get_meta, real.has_table, real.seq
        self.next_seq, self.audit, self.close = real.next_seq, real.audit, real.close
        self.json_text = lambda col, key: f"JSON_EXTRACT({col},'$.{key}')"


# ---------------------------------------------------------------- 같은 변경 묶음
def put(coll, rid, rev, **data):
    return {"coll": coll, "id": rid, "rev": rev, "data": {"id": rid, **data}}


def drop(coll, rid, rev):
    return {"coll": coll, "id": rid, "rev": rev, "data": None}


def att(fid, text="YQ=="):
    return {"id": fid, "name": f"{fid}.txt", "mime": "text/plain", "data": f"data:text/plain;base64,{text}"}


D = {"date": "2026-11-20", "partNo": "QP-NEW", "supplierId": "sx1", "type": "치수", "qty": 5, "inspQty": 100}
N = {"no": "NCR-2612-901", "issueDate": "2026-12-01", "supplierId": "sx1", "title": "t"}
I1 = [("issues", "i1")]

# (계정, 변경, sync 의 다른 값, 결과별 기대: "" 는 저장됨)
STEPS = [
    (KIM, [put("defects", "dx1", 0, ncrId="nx1", **D)], {}, [""]),                      # 협력사 · NCR 보다 먼저 온 불량
    (KIM, [put("ncrs", "nx1", 0, defectIds=["dx1", "d999"], **N), put("suppliers", "sx1", 0, name="새협력사", code="NX"),
           put("parts", "px1", 0, partNo="QP-NEW", supplierId="sx1")], {}, ["", "", ""]),
    (LEE, [put("defects", "dx1", 1, ncrId="nx1", **{**D, "qty": 8})], {}, [""]),        # 고침
    (KIM, [put("defects", "dx1", 1, memo="낡은 판", **D)], {}, ["conflict"]),
    (KIM, [put("defects", "dx1", 1, memo="낡은 판", **D), put("issues", "i0", 0, title="함께")], {}, ["conflict", "linked"]),
    (KIM, [put("defects", "dx1", 1, memo="낡은 판", **D), put("issues", "i0", 0, title="따로")], {"guard": [("issues", "i0")]}, ["conflict", ""]),
    (VIEW, [put("issues", "i9", 0, title="조회 권한")], {}, ["forbidden"]),
    (KIM, [drop("suppliers", "sx1", 1)], {}, ["forbidden"]),                            # 기준정보 삭제는 관리자만
    (LEE, [put("ncrs", "nx2", 0, defectIds=["dx1"], **N)], {}, [""]),                   # 번호 겹침 → 새 번호
    (ADMIN, [put("parts", "px2", 0, partNo="QP-NEW")], {}, [""]),                       # 품번 겹침 → 알림
    (KIM, [drop("defects", "dx1", 2)], {}, [""]),                                       # 지움
    (KIM, [drop("defects", "dx1", 3)], {}, [""]),                                       # 이미 지움
    (LEE, [put("defects", "dx1", 3, ncrId="nx2", **D)], {}, [""]),                      # 되살림
    (ADMIN, [drop("parts", "px1", 1)], {}, [""]),                                       # 품번 연결을 다시 고름
    (KIM, [put("issues", "i1", 0, title="첨부", files=["fa1", "fa2"])], {"files": lambda: FileOps(put=[att("fa1"), att("fa2")]), "owners": I1}, [""]),
    (KIM, [put("issues", "i1", 1, title="첨부 바꿈", files=["fa1"])],
     {"files": lambda: FileOps(put=[att("fa1", "Yg==")], drop=["fa2"], replace={"fa1"}), "owners": I1}, [""]),
    (LEE, [put("issues", "i1", 1, title="낡은 판")], {"files": lambda: FileOps(put=[att("fa3")]), "owners": I1, "guard": I1}, ["conflict"]),
    (LEE, [put("issues", "i1", 2, title="x", files=["fa4"]), {"coll": "issues", "id": "i2", "rev": 0, "data": {"id": "다름"}}],
     {"files": lambda: FileOps(put=[att("fa4")])}, ["linked", "invalid"]),               # 저장하다 거부 → 첨부도 되돌림
]


def tables(d) -> dict:
    """모든 표의 모든 줄 — 시각만 뺌."""
    names = [r["name"] for r in rows(d, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t: [{k: v for k, v in r.items() if k not in TIMES} for r in rows(d, f'SELECT * FROM "{t}" ORDER BY rowid')] for t in names}


def tree(d) -> list:
    """첨부 폴더의 파일 이름 (보관본 이름의 시각은 뺌) · 내용."""
    root = d / "files"
    return sorted((re.sub(r"_\d{8}_\d{6}_\d{6}", "", p.relative_to(root).as_posix()), p.read_bytes()) for p in root.rglob("*") if p.is_file())


def as_member(acc):
    return lambda c: member(c, acc)


def server(db, d, load_user, **cfg) -> Writer:
    w = Writer.for_server(db, d, {**CFG_DEFAULTS, **cfg}, load_user)
    w.today = TODAY
    return w


def kwargs(kw) -> dict:
    return {k: v() if callable(v) else v for k, v in kw.items()}


@pytest.fixture()
def two(share, tmp_path):  # noqa: F811
    d = tmp_path / "server"
    shutil.copytree(share, d)
    return share, d


@pytest.fixture()
def db(share):  # noqa: F811
    c = _Conn(share / "qis.db")
    yield c
    c.close()


# ---------------------------------------------------------------- 함께 쓰기와 같은 결과
@pytest.mark.parametrize("mode", ["warn", "enforce", "off"])
@pytest.mark.parametrize("make", [_Conn, OnlyAllowed])
def test_same_result_as_shared(two, make, mode):
    a, b = two
    start = tables(a)
    pcs = {acc: Writer(a, rules_mode=mode, account=acc, backup=False, today=TODAY) for acc in (ADMIN, KIM, LEE, VIEW)}
    one = make(b / "qis.db")
    try:
        for i, (acc, changes, kw, want) in enumerate(STEPS):
            ra = pcs[acc].sync(changes, **kwargs(kw))
            rb = server(one, b, as_member(acc), rules_mode=mode).sync(changes, **kwargs(kw))    # 요청마다 새로 만듦
            assert ra == rb, f"단계 {i}"
            if mode == "warn":
                assert [r.get("error", "") for r in rb["results"]] == want, f"단계 {i}"
            assert tables(a) == tables(b), f"단계 {i}"
            assert tree(a) == tree(b), f"단계 {i}"
    finally:
        one.close()
        for w in pcs.values():
            w.close()
    end = tables(b)
    assert all(end[t] != start[t] for t in ("records", "record_versions", "audit", "files", "suppliers", "parts", "ncrs", "defects", "ncr_defects"))
    if mode == "warn":
        assert rec(b, "ncrs", "nx2")["no"] != N["no"]
        assert {r["defect_id"] for r in end["ncr_defects"] if r["ncr_id"] == "nx2"} == {"dx1"}


def test_conflict(share, db):  # noqa: F811
    server(db, share, as_member(KIM)).sync([put("issues", "i1", 0, title="처음")])
    server(db, share, as_member(KIM)).sync([put("issues", "i1", 1, title="김이 고침")])
    before = tables(share)
    r = server(db, share, as_member(LEE)).sync([put("issues", "i1", 1, title="이가 고침")])
    assert r["results"][0]["error"] == "conflict" and r["results"][0]["data"]["title"] == "김이 고침"
    assert r["seq"] == r["seq0"] == db.seq()
    assert tables(share) == before


@pytest.mark.parametrize("files", [False, True])
def test_record_missing_from_db_is_a_conflict(share, open_as, files):  # noqa: F811
    """읽어 둔 기록이 DB 에 없음 (예전 백업으로 복원한 뒤 등) — 새로 만들지 않고 알림."""
    w = open_as(KIM)
    before = everything(share)
    r = w.sync([put("issues", "gone", 7, title="x")], **({"files": new_drop_replace()} if files else {}))
    x = r["results"][0]
    assert (x["ok"], x["error"], x["rev"], x["data"]) == (False, "conflict", 0, None)
    assert "DB 에 없습니다" in x["message"] and "먼저 고쳤습니다" not in x["message"]
    assert r["seq"] == r["seq0"] == w.db.seq()
    assert everything(share) == before


@pytest.mark.parametrize("gone", [True, False])
def test_bundle_with_missing_record_acts_like_other_conflicts(share, open_as, gone):  # noqa: F811
    """gone=False 는 지금까지의 낡은 판 — 둘이 같게 움직임."""
    w = open_as(KIM)
    if not gone:
        assert w.sync([put("issues", "old", 0, title="처음")])["results"][0]["ok"]
    bad, good = put("issues", "gone" if gone else "old", 7, title="x"), put("issues", "i1", 0, title="새 기록")

    def errors(**kw):
        return [x.get("error", "") for x in w.sync([bad, good], **kw)["results"]]
    before = everything(share)
    assert errors() == ["conflict", "linked"]
    assert errors(guard=[("issues", bad["id"])]) == ["conflict", "linked"]
    assert errors(files=new_drop_replace(), owners=[("issues", bad["id"])], guard=[]) == ["conflict", ""]     # 주인이 아닌 기록만 저장
    after = everything(share)
    assert after[1] == before[1] and after[0]["files"] == before[0]["files"]
    assert len(after[0]["records"]) == len(before[0]["records"]) + 1 and rec(share, "issues", "i1")["title"] == "새 기록"
    good["rev"], good["data"] = 1, {"id": "i1", "title": "고침"}
    assert errors(guard=I1) == ["conflict", ""]


# ---------------------------------------------------------------- 사용자
def test_role_checked_inside_tx(share, db):  # noqa: F811
    seen = []

    def load_user(c):
        assert db.conn.in_transaction
        seen.append(c.execute("SELECT COUNT(*) n FROM members").fetchone()["n"])
        return {"id": 7, "username": "kim", "name": "김", "role": "editor", "state": "on" if len(seen) == 1 else "off"}
    w = server(db, share, load_user)
    assert seen == []                                             # 만들 때는 묻지 않음
    assert w.sync([put("issues", "i1", 0, title="처음")])["results"][0]["ok"]
    before = tables(share)
    assert w.sync([put("issues", "i1", 1, title="고침")])["results"][0]["error"] == "forbidden"
    assert len(seen) == 2 and tables(share) == before
    a = before["audit"][-1]
    assert (a["user_id"], a["username"], a["name"]) == (7, "kim", "김")


def test_missing_user_is_refused(share, db):  # noqa: F811
    before = tables(share)
    assert server(db, share, lambda c: None).sync([put("issues", "i1", 0, title="x")])["results"][0]["error"] == "forbidden"
    assert tables(share) == before


def test_vanished_account_is_refused_in_shared_mode(share):  # noqa: F811
    w = Writer(share, account=KIM, backup=False)
    try:
        w.db.conn.execute("DELETE FROM members WHERE account=?", (KIM,))
        r = w.sync([put("issues", "i1", 0, title="x")])["results"][0]
        assert r["error"] == "forbidden" and "중지" in r["message"]
        assert w.user["name"] == "김" and w.user["state"] == "off"
    finally:
        w.close()


def test_checked(share, tmp_path):  # noqa: F811
    solo, pc = Writer(tmp_path / "pc1", backup=False), Writer(share, account=KIM, backup=False)
    try:
        assert (solo.checked, pc.checked, server(object(), share, as_member(KIM)).checked) == (False, True, True)
        assert "seq0" not in solo.sync([put("issues", "i1", 5, title="판을 보지 않음")])
    finally:
        solo.close()
        pc.close()


# ---------------------------------------------------------------- 첨부의 권한
def everything(d) -> tuple:
    """모든 표 (시각까지) · 첨부 폴더의 모든 폴더 · 파일."""
    names = [r["name"] for r in rows(d, "SELECT name FROM sqlite_master WHERE type='table'")]
    root = d / "files"
    return ({t: rows(d, f'SELECT * FROM "{t}" ORDER BY rowid') for t in names},
            {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None for p in root.rglob("*")})


@pytest.fixture(params=["server", "shared"])
def open_as(request, share):  # noqa: F811
    """이 계정으로 저장할 Writer 를 만드는 함수. 첨부 fa1 (한 번 바꿈) · fa2 가 있는 데이터."""
    with_files = [FileOps(put=[att("fa1"), att("fa2")]), FileOps(put=[att("fa1", "Yg==")], replace={"fa1"})]
    w = Writer(share, account=KIM, backup=False)
    for f in with_files:
        assert w.sync([], files=f)["files"]["saved"]
    w.close()
    done = []

    def make(acc):
        if request.param == "shared":
            w = Writer(share, account=acc, backup=False)
            done.append(w)
            return w
        db = _Conn(share / "qis.db")
        done.append(db)
        return server(db, share, as_member(acc))
    yield make
    for x in done:
        x.close()


def new_drop_replace() -> FileOps:
    return FileOps(put=[att("fa3"), att("fa1", "Yw==")], drop=["fa2"], replace={"fa1"})


NOBODY = [(VIEW, "on", "조회 권한"), (KIM, "off", "중지")]


@pytest.mark.parametrize(("acc", "state", "why"), NOBODY)
@pytest.mark.parametrize(("changes", "kw"), [
    ([], {}),
    ([put("issues", "i1", 0, title="x")], {"owners": [], "guard": []}),
    ([put("issues", "i1", 0, title="x")], {"owners": [("issues", "없는 것")], "guard": []}),
])
def test_attachment_needs_permission(share, open_as, acc, state, why, changes, kw):  # noqa: F811
    w = open_as(acc)
    c = sqlite3.connect(share / "qis.db")
    with c:
        c.execute("UPDATE members SET state=? WHERE account=?", (state, acc))
    c.close()
    before = everything(share)
    with pytest.raises(AttachRefused, match=why):
        w.sync(changes, files=new_drop_replace(), **kw)
    assert everything(share) == before


@pytest.mark.parametrize("kw", [{}, {"owners": I1, "guard": I1}, {"owners": I1, "guard": []}, {"guard": []}])
def test_forbidden_record_with_attachment_keeps_its_result(share, open_as, kw):  # noqa: F811
    """주인 기록이 거부되면 첨부도 저장되지 않으므로 예전처럼 결과로 알림."""
    w = open_as(VIEW)
    before = everything(share)
    r = w.sync([put("issues", "i1", 0, title="x")], files=new_drop_replace(), **kw)
    assert [x["error"] for x in r["results"]] == ["forbidden"] and r["files"] == {"saved": False, "trash_failed": []}
    assert everything(share) == before


def test_missing_user_with_attachment(share, db):  # noqa: F811
    before = tables(share), tree(share)
    r = server(db, share, lambda c: None).sync([put("issues", "i1", 0, title="x")], files=FileOps(put=[att("fa1")]), guard=[])
    assert r["results"][0]["error"] == "forbidden" and not r["files"]["saved"]
    with pytest.raises(AttachRefused, match="중지"):
        server(db, share, lambda c: None).sync([], files=FileOps(put=[att("fa1")]))
    assert (tables(share), tree(share)) == before


# ---------------------------------------------------------------- 겹친 저장의 첨부
def before_tx(db, fn, nth=1) -> list:
    """db 의 nth 번째 묶음이 열리기 바로 전에 fn() 을 한 번 부름 (그 안의 묶음은 세지 않음). 돌려줌: 그 결과."""
    real, got, n = db.tx, [], [0]

    def tx(**kw):
        n[0] += 1
        if n[0] == nth and not got:
            got.append(None)
            n[0] = -99
            got[0] = fn()
        return real(**kw)
    db.tx = tx
    return got


def live(d, fid):
    p = path_of(d / "files", fid)
    return p.read_text(encoding="utf-8") if p.exists() else None


def content(fid, text) -> str:
    return body_of(att(fid, text))


def check_files(d, **want) -> None:
    """want: id=내용 (None 이면 지움). 지우지 않은 files 줄은 모두 그 파일이 있고, 쓰다 만 파일은 없음."""
    got = {r["id"]: r["deleted"] for r in rows(d, "SELECT id, deleted FROM files")}
    assert [f for f, deleted in got.items() if not deleted and live(d, f) is None] == []
    for fid, text in want.items():
        assert got[fid] == (text is None) and live(d, fid) == (content(fid, text) if text else None), fid
    assert not [p for p in (d / "files").rglob("*") if p.is_file() and p.suffix != ".json"]


def kept(d, fid) -> list:
    return sorted(p.read_text(encoding="utf-8") for p in (d / "files" / "_versions").glob(f"{fid}_*"))


@pytest.fixture(params=["server", "shared"])
def people(request, share):  # noqa: F811
    """(폴더, 계정 → Writer). 첨부 fo1 (T1) · fo2 (T2) 와 그것을 가리키는 이슈 i1 (rev 1) 이 있음."""
    done = []
    db = _Conn(share / "qis.db") if request.param == "server" else None

    def make(acc):
        if db:
            return server(db, share, as_member(acc))
        done.append(Writer(share, account=acc, backup=False))
        return done[-1]
    r = make(KIM).sync([put("issues", "i1", 0, title="처음", files=["fo1", "fo2"])],
                       files=FileOps(put=[att("fo1", "T1"), att("fo2", "T2")]), owners=I1)
    assert r["files"]["saved"]
    yield share, make
    for x in done:
        x.close()
    if db:
        db.close()


def change(title, rev=1):
    return [put("issues", "i1", rev, title=title, files=["fo1"])]


def swap(text) -> FileOps:
    return FileOps(put=[att("fo1", text)], replace={"fo1"})


def test_overlapping_replace_keeps_the_saved_one(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    got = before_tx(kim.db, lambda: lee.sync(change("이"), files=swap("LEE"), owners=I1))
    r = kim.sync(change("김"), files=swap("KIM"), owners=I1)
    assert got[0]["results"][0]["ok"] and got[0]["files"]["saved"]
    assert r["results"][0]["error"] == "conflict" and not r["files"]["saved"]
    check_files(d, fo1="LEE", fo2="T2")
    assert kept(d, "fo1") == [content("fo1", "T1")]


def test_overlapping_same_request_keeps_the_new_file(people):
    d, make = people
    a, b = make(KIM), make(KIM)

    def send(w, at):
        return w.sync([put("issues", "n1", 0, title="새 기록", at=at, files=["fn1"])], files=FileOps(put=[att("fn1", "N1")]), owners=[("issues", "n1")])
    got = before_tx(a.db, lambda: send(b, "10:00"))
    assert send(a, "10:01")["results"][0]["error"] == "conflict"
    assert got[0]["results"][0]["ok"] and got[0]["files"]["saved"]
    check_files(d, fn1="N1")


def test_overlapping_replaces_both_saved_keep_every_version(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    got = before_tx(kim.db, lambda: lee.sync([], files=swap("LEE")))
    assert kim.sync([], files=swap("KIM"))["files"]["saved"] and got[0]["files"]["saved"]
    check_files(d, fo1="KIM")
    assert kept(d, "fo1") == sorted([content("fo1", "T1"), content("fo1", "LEE")])


def test_new_id_taken_while_waiting_is_refused(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    before_tx(kim.db, lambda: lee.sync([], files=FileOps(put=[att("fn1", "LEE")])))
    with pytest.raises(AttachRefused, match="덮어쓰지 않음"):
        kim.sync([], files=FileOps(put=[att("fn1", "KIM")]))
    check_files(d, fn1="LEE")


def test_viewer_content_is_never_live(people):
    d, make = people
    w, seen = make(VIEW), []
    load = w._load_user
    w._load_user = lambda c: seen.append(live(d, "fo1")) or load(c)
    before_tx(w.db, lambda: seen.append(live(d, "fo1")))
    before = everything(d)
    with pytest.raises(AttachRefused):
        w.sync([], files=swap("VIEW"))
    assert seen == [content("fo1", "T1")] * 2 and everything(d) == before


def test_refused_files_are_undone_under_the_lock(people, monkeypatch):
    """주인 기록이 거부되거나 도중에 실패하면, 잠금을 놓기 전에 파일이 처음 그대로."""
    d, make = people
    w, seen = make(KIM), []
    assert w.sync([], files=swap("T1b"))["files"]["saved"]                 # _versions 가 이미 있음
    real = w.db.tx

    class Bundle:
        def __init__(self, **kw):
            self._t = real(**kw)

        def __enter__(self):
            return self._t.__enter__()

        def __exit__(self, *a):
            seen.append(live(d, "fo1"))
            return self._t.__exit__(*a)
    w.db.tx = Bundle
    before = everything(d)
    bad = [{"coll": "issues", "id": "i1", "rev": 1, "data": {"id": "다름"}}]
    assert w.sync(bad, files=swap("KIM"), owners=I1)["results"][0]["error"] == "invalid"
    assert seen == [content("fo1", "T1b")] and everything(d) == before
    monkeypatch.setattr(Staged, "apply_db", lambda *a: (_ for _ in ()).throw(ValueError("시험")))
    with pytest.raises(ValueError, match="시험"):
        w.sync(change("김"), files=FileOps(put=[att("fo3", "N"), att("fo1", "KIM")], drop=["fo2"], replace={"fo1"}), owners=I1)
    assert seen == [content("fo1", "T1b")] * 2 and everything(d) == before
    check_files(d, fo1="T1b", fo2="T2")


def test_dropped_file_restored_before_trash_stays(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    got = before_tx(kim.db, lambda: lee.sync([], files=FileOps(put=[att("fo2", "T2")])), nth=2)
    r = kim.sync(change("김"), files=FileOps(drop=["fo2"]), owners=I1)
    assert r["files"] == {"saved": True, "trash_failed": []} and got[0]["files"]["saved"]
    check_files(d, fo1="T1", fo2="T2")


def test_trash_step_failure_does_not_fail_the_save(people):
    d, make = people
    w = make(KIM)

    def locked():
        raise sqlite3.OperationalError("database is locked")
    before_tx(w.db, locked, nth=2)
    r = w.sync(change("김"), files=FileOps(drop=["fo2"]), owners=I1)
    assert r["results"][0]["ok"] and r["files"] == {"saved": True, "trash_failed": ["fo2"]}
    assert live(d, "fo2") == content("fo2", "T2") and rows(d, "SELECT deleted FROM files WHERE id='fo2'") == [{"deleted": 1}]


def test_no_second_bundle_without_drops(people):
    _, make = people
    w = make(KIM)
    before_tx(w.db, lambda: pytest.fail("뺄 것이 없으면 묶음을 더 열지 않음"), nth=2)
    assert w.sync(change("김"), files=swap("KIM"), owners=I1)["files"]["saved"]


def test_drop_of_file_without_row_is_still_trashed(people):
    """files 표에 없는 예전 파일도 지금까지처럼 휴지통으로."""
    d, make = people
    path_of(d / "files", "fo9").write_text("{}", encoding="utf-8")
    assert make(KIM).sync([], files=FileOps(drop=["fo9"]))["files"] == {"saved": True, "trash_failed": []}
    assert live(d, "fo9") is None and len(list((d / "files" / "_trash").glob("fo9_*"))) == 1


# COMMIT 실패: 묶음은 취소되고, 되돌리기는 새 묶음에서
def fail_commit(db, really=False) -> None:
    """다음 COMMIT 한 번이 실패. really: DB 에는 저장됐는데 응답만 잃음."""
    real, left = db.tx, [1]

    class Bundle:
        def __init__(self, **kw):
            self._t = real(**kw)

        def __enter__(self):
            return self._t.__enter__()

        def __exit__(self, et, e, tb):
            if et or not left:
                return self._t.__exit__(et, e, tb)
            left.clear()
            err = sqlite3.OperationalError("disk is full")
            self._t.__exit__(*((None,) * 3 if really else (type(err), err, None)))
            raise err
    db.tx = Bundle


ALL = {"put": [("fo3", "N"), ("fo1", "KIM")], "drop": ["fo2"], "replace": {"fo1"}}


def all_ops() -> FileOps:
    return FileOps(put=[att(*x) for x in ALL["put"]], drop=ALL["drop"], replace=ALL["replace"])


def test_failed_commit_undoes_files(people):
    d, make = people
    w = make(KIM)
    assert w.sync([], files=swap("T1b"))["files"]["saved"]                 # _versions 가 이미 있음
    before = everything(d)
    fail_commit(w.db)
    with pytest.raises(sqlite3.OperationalError):
        w.sync(change("김"), files=all_ops(), owners=I1)
    assert everything(d) == before
    check_files(d, fo1="T1b", fo2="T2")


def test_only_the_undo_waits_longer(people):
    """되돌리기 묶음만 recover — 저장 · _trash 묶음은 보통 때의 제한."""
    _, make = people
    w = make(KIM)
    real, seen = w.db.tx, []
    w.db.tx = lambda **kw: seen.append(bool(kw.get("recover"))) or real(**kw)
    assert w.sync([], files=FileOps(drop=["fo2"]))["files"]["saved"]
    assert seen == [False, False]
    fail_commit(w.db)
    with pytest.raises(sqlite3.OperationalError):
        w.sync(change("김"), files=swap("KIM"), owners=I1)
    assert seen == [False, False, False, True]


def test_failed_commit_leaves_what_others_saved_since(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    fail_commit(kim.db)
    before_tx(kim.db, lambda: lee.sync(change("이"), files=FileOps(put=[att("fo3", "N"), att("fo1", "LEE")], replace={"fo1"}), owners=I1), nth=2)
    with pytest.raises(sqlite3.OperationalError):
        kim.sync(change("김"), files=all_ops(), owners=I1)
    check_files(d, fo1="LEE", fo2="T2", fo3="N")                           # fo3 은 내용이 같아도 이제 LEE 가 저장한 것
    assert content("fo1", "T1") in kept(d, "fo1")                          # 처음 내용도 어딘가에는 남음


def test_failed_commit_without_lock_leaves_files(people, caplog):
    d, make = people
    w = make(KIM)
    fail_commit(w.db)

    def locked():
        raise sqlite3.OperationalError("database is locked")
    before_tx(w.db, locked, nth=2)
    with pytest.raises(sqlite3.OperationalError, match="disk is full"):    # 처음 까닭 그대로
        w.sync(change("김"), files=all_ops(), owners=I1)
    assert live(d, "fo1") == content("fo1", "KIM") and kept(d, "fo1") == [content("fo1", "T1")]
    assert "되돌리" in caplog.text


def test_commit_done_but_answer_lost_keeps_files(people):
    """COMMIT 은 됐는데 연결이 끊겨 실패로 보임 (PostgreSQL) — 저장된 첨부를 되돌리지 않음."""
    d, make = people
    w = make(KIM)
    fail_commit(w.db, really=True)
    with pytest.raises(sqlite3.OperationalError):
        w.sync(change("김"), files=all_ops(), owners=I1)
    check_files(d, fo1="KIM", fo3="N")


def test_put_back_missing_file_is_recorded(people):
    """files 줄은 살아 있는데 디스크에 없던 파일을 다시 넣음 — 이력이 남고, COMMIT 뒤 응답만 잃어도 파일이 남음."""
    d, make = people
    path_of(d / "files", "fo1").unlink()
    w = make(KIM)
    fail_commit(w.db, really=True)
    with pytest.raises(sqlite3.OperationalError):
        w.sync([], files=FileOps(put=[att("fo1", "T1")]))
    check_files(d, fo1="T1", fo2="T2")
    last = rows(d, "SELECT action, rec_id, name FROM audit ORDER BY id")[-1]
    assert last == {"action": "file.restore", "rec_id": "fo1", "name": "김"}


def test_put_back_missing_file_failed_commit(people):
    d, make = people
    path_of(d / "files", "fo1").unlink()
    before = everything(d)
    w = make(KIM)
    fail_commit(w.db)
    with pytest.raises(sqlite3.OperationalError):
        w.sync([], files=FileOps(put=[att("fo1", "T1")]))
    assert everything(d) == before


# DB 가 스스로 묶음을 끝냄 (디스크 가득 · 끊긴 연결): 잠금이 없으므로 새 묶음에서 확인하고 되돌림
def fill_db(w, gap=lambda: None) -> list:
    """w 의 DB 를 더 커질 수 없게 함 (진짜 'database or disk is full'). 실패한 바로 뒤, 되돌리기 전에 gap() 을 부름. 돌려줌: 그 결과."""
    conn, real, got = w.db.conn, w._run, []
    full = conn.execute("PRAGMA max_page_count").fetchone()[0]
    conn.execute(f"PRAGMA max_page_count={conn.execute('PRAGMA page_count').fetchone()[0]}")

    def run(c, changes):
        try:
            return real(c, changes)
        except sqlite3.OperationalError:
            assert not conn.in_transaction                                 # SQLite 가 이미 묶음을 끝냄
            conn.execute(f"PRAGMA max_page_count={full}")
            got.append(gap())
            raise
    w._run = run
    return got


BIG = "x" * 4_000_000


def test_db_full_undoes_files(people):
    d, make = people
    w = make(KIM)
    assert w.sync([], files=swap("T1b"))["files"]["saved"]                 # _versions 가 이미 있음
    before = everything(d)
    got = fill_db(w)
    with pytest.raises(sqlite3.OperationalError, match="full"):            # 'cannot rollback' 이 아니라 처음 까닭
        w.sync(change(BIG), files=all_ops(), owners=I1)
    assert got == [None] and everything(d) == before
    check_files(d, fo1="T1b", fo2="T2")


def test_db_full_keeps_what_another_saved_in_the_gap(people):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    got = fill_db(kim, lambda: lee.sync(change("이"), files=swap("LEE"), owners=I1))
    with pytest.raises(sqlite3.OperationalError, match="full"):
        kim.sync(change(BIG), files=swap("KIM"), owners=I1)
    assert got[0]["results"][0]["ok"] and got[0]["files"]["saved"]
    check_files(d, fo1="LEE", fo2="T2")
    assert content("fo1", "T1") in kept(d, "fo1")


def test_db_full_keeps_same_new_file_sent_again(people):
    d, make = people
    a, b = make(KIM), make(KIM)

    def send(w, title):
        return w.sync([put("issues", "n1", 0, title=title, files=["fn1"])], files=FileOps(put=[att("fn1", "N1")]), owners=[("issues", "n1")])
    got = fill_db(a, lambda: send(b, "다시 보냄"))
    with pytest.raises(sqlite3.OperationalError, match="full"):
        send(a, BIG)
    assert got[0]["results"][0]["ok"] and got[0]["files"]["saved"]
    check_files(d, fn1="N1")


@pytest.mark.parametrize("sql", ["SAVEPOINT att", "SELECT COALESCE(MAX(id),0) n FROM audit", "CREATE TABLE IF NOT EXISTS files"])
@pytest.mark.parametrize("gap", [False, True])
def test_connection_lost_around_the_file_write(people, sql, gap):
    d, make = people
    kim, lee = make(KIM), make(LEE)
    assert kim.sync([], files=swap("T1b"))["files"]["saved"]
    before, real, hit = everything(d), kim.db.tx, []

    class Lost:
        def __init__(self, c):
            self._c = c

        def execute(self, q, args=()):
            if q.startswith(sql) and not hit:
                self._c.execute("ROLLBACK")
                hit.append(None)                                           # lee 가 같은 db 를 써도 한 번만
                if gap:
                    hit[0] = lee.sync(change("이"), files=swap("LEE"), owners=I1)
                raise sqlite3.OperationalError("connection lost")
            return self._c.execute(q, args)

    class Bundle:
        def __init__(self, **kw):
            self._t = real(**kw)

        def __enter__(self):
            return Lost(self._t.__enter__())

        def __exit__(self, *a):
            return self._t.__exit__(*a)
    kim.db.tx = Bundle
    with pytest.raises(sqlite3.OperationalError, match="connection lost"):
        kim.sync(change("김"), files=all_ops(), owners=I1)
    assert len(hit) == 1
    if gap:
        assert hit[0]["files"]["saved"]
        check_files(d, fo1="LEE", fo2="T2")
        assert live(d, "fo3") is None                                      # 아무도 저장하지 않은 새 파일은 남지 않음
    else:
        assert everything(d) == before


def test_interrupt_while_writing_files(people, monkeypatch):
    d, make = people
    w = make(KIM)
    assert w.sync([], files=swap("T1b"))["files"]["saved"]
    before, real, n = everything(d), attach._write_atomic, []

    def stop(p, data, *a):
        n.append(p.stem)
        if len(n) == 2:
            raise KeyboardInterrupt
        return real(p, data, *a)
    monkeypatch.setattr(attach, "_write_atomic", stop)
    with pytest.raises(KeyboardInterrupt):
        w.sync(change("김"), files=all_ops(), owners=I1)
    assert n[:2] == ["fo3", "fo1"] and everything(d) == before


def watch(w, d, fid) -> list:
    """기록을 저장하는 동안 files/ 에 있는 fid 의 내용을 모음."""
    seen, real = [], w._run

    def run(c, changes):
        seen.append(live(d, fid))
        return real(c, changes)
    w._run = run
    return seen


@pytest.mark.parametrize(("acc", "rev", "error"), [(VIEW, 1, "forbidden"), (LEE, 0, "conflict")])
def test_refused_owner_files_are_never_live(people, acc, rev, error):
    d, make = people
    w = make(acc)
    seen, before = watch(w, d, "fo1"), everything(d)
    r = w.sync([*change("x", rev), put("issues", "n1", 0, title="다른 주인")], files=swap("BAD"), owners=[*I1, ("issues", "n1")], guard=[])
    assert [x["error"] for x in r["results"]] == [error, "forbidden" if acc == VIEW else "linked"]
    assert r["files"] == {"saved": False, "trash_failed": []}
    assert set(seen) == {content("fo1", "T1")} and everything(d) == before


def test_same_record_twice_in_one_bundle_still_saves_files(people):
    """둘째 변경은 미리 보면 낡은 판이지만 첫째가 저장되면 맞음 — 첨부도 저장."""
    d, make = people
    r = make(KIM).sync([*change("하나"), *change("둘", 2)], files=swap("KIM"), owners=I1, guard=[])
    assert [x["ok"] for x in r["results"]] == [True, True] and r["files"]["saved"]
    check_files(d, fo1="KIM")
    assert [x["action"] for x in rows(d, "SELECT action FROM audit ORDER BY id")][-3:] == ["file.replace", "update", "update"]


def test_temporary_names_differ(tmp_path, monkeypatch):
    names = []
    real = attach.os.replace
    monkeypatch.setattr(attach.os, "replace", lambda a, b: names.append(str(a)) or real(a, b))
    for _ in range(2):
        attach._write_atomic(tmp_path / "a.json", b"x")
    assert len(set(names)) == 2 and [p.name for p in tmp_path.iterdir()] == ["a.json"]


# ---------------------------------------------------------------- 순번 (seq)
def other_saves_after_commit(db, other) -> list:
    """db 의 다음 묶음이 COMMIT 된 바로 뒤에 other() 가 한 번 저장되게 함. 돌려줌: 그 결과."""
    real, got = db.tx, []

    class Bundle:
        def __init__(self, **kw):
            self._t = real(**kw)

        def __enter__(self):
            return self._t.__enter__()

        def __exit__(self, *a):
            r = self._t.__exit__(*a)
            if not got:
                got.append(None)                                  # other 가 같은 db 를 써도 한 번만
                got[0] = other()
            return r
    db.tx = Bundle
    return got


def solo_or_checked(mode, share, tmp_path):  # noqa: F811
    """(저장할 Writer, 다른 사람의 Writer 를 만드는 함수, 닫을 것, 폴더)"""
    if mode == "server":
        db = _Conn(share / "qis.db")
        return server(db, share, as_member(KIM)), lambda: server(db, share, as_member(LEE)), [db], share
    if mode == "shared":
        a, b = Writer(share, account=KIM, backup=False), Writer(share, account=LEE, backup=False)
        return a, lambda: b, [a, b], share
    a, b = Writer(tmp_path / "pc1", backup=False), Writer(tmp_path / "pc1", backup=False)
    return a, lambda: b, [a, b], tmp_path / "pc1"


@pytest.mark.parametrize("mode", ["server", "shared", "solo"])
def test_seq_is_of_this_save(share, tmp_path, mode):  # noqa: F811
    """COMMIT 바로 뒤 다른 사람이 저장해도 내 순번까지만 — 그 기록을 이미 읽은 것으로 치지 않게."""
    w, other, done, d = solo_or_checked(mode, share, tmp_path)
    try:
        got = other_saves_after_commit(w.db, lambda: other().sync([put("issues", "i9", 0, title="다른 사람")]))
        r = w.sync([put("issues", "i1", 0, title="나"), put("issues", "i2", 0, title="나")])
    finally:
        for x in done:
            x.close()
    seq = {x["id"]: x["seq"] for x in rows(d, "SELECT id, seq FROM records WHERE id IN ('i1','i2','i9')")}
    assert got[0]["results"][0]["ok"]
    assert r["seq"] == seq["i2"] < seq["i9"] == got[0]["seq"]
    if mode != "solo":
        assert r["seq0"] == seq["i1"] - 1


@pytest.mark.parametrize("mode", ["server", "shared"])
def test_seq_of_refused_bundle(share, tmp_path, mode):  # noqa: F811
    w, other, done, _ = solo_or_checked(mode, share, tmp_path)
    try:
        assert w.sync([put("issues", "i1", 0, title="처음")])["results"][0]["ok"]
        before = w.db.seq()
        got = other_saves_after_commit(w.db, lambda: other().sync([put("issues", "i9", 0, title="다른 사람")]))
        r = w.sync([put("issues", "i1", 7, title="낡은 판")])
    finally:
        for x in done:
            x.close()
    assert r["results"][0]["error"] == "conflict" and r["seq"] == r["seq0"] == before < got[0]["seq"]


# ---------------------------------------------------------------- DB 는 부른 쪽 것
def test_making_one_does_not_touch_db_or_folder(tmp_path):
    cfg = dict(CFG_DEFAULTS)
    w = Writer.for_server(object(), tmp_path / "data", cfg, lambda c: None)       # 아무 것도 없는 DB — 쓰거나 물으면 실패
    assert not list(tmp_path.iterdir()) and cfg == CFG_DEFAULTS and w.cfg is not cfg


def test_close_leaves_db_open(share, db):  # noqa: F811
    state = dict(vars(db))
    w = server(db, share, as_member(KIM))
    assert w.sync([{"coll": "issues", "id": "new1", "data": issue(), "rev": 0}])["results"][0]["ok"]
    w.close()
    with pytest.raises(WriteError):                               # 다시 열면 data_dir 의 qis.db 를 혼자 쓰기로 열게 됨
        w.reopen()
    assert db.seq() and vars(db) == state
    assert not (share / "backup").exists()                        # 안전 사본 없음


# ---------------------------------------------------------------- 설정
def test_limits_and_rules_come_from_cfg(share, db):  # noqa: F811
    before, files = tables(share), tree(share)
    big = [put("issues", "i1", 0, title="가" * 5000)]
    assert server(db, share, as_member(KIM), max_record_mb=0.01).sync(big)["results"][0]["error"] == "invalid"
    with pytest.raises(AttachRefused):
        server(db, share, as_member(KIM), max_file_mb=0.001).sync(big, files=FileOps(put=[att("fa1", "A" * 5000)]))
    assert tables(share) == before and tree(share) == files
    assert server(db, share, as_member(KIM), **load_cfg(share)).sync(big)["results"][0]["ok"]


@pytest.mark.parametrize("bad", ["a b", "a'", "a)--", ""])
def test_json_text_refuses_other_names(db, bad):
    assert db.json_text("data", "partNo") == "json_extract(data,'$.partNo')"
    with pytest.raises(ValueError):
        db.json_text("data", bad)
    with pytest.raises(ValueError):
        db.json_text(bad, "no")
