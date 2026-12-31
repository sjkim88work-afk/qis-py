"""Writer.for_server — 서버가 이미 연 DB 로 저장해도 함께 쓰기 (account=) 와 결과가 같은지. 실제 qis.db 에서."""
from __future__ import annotations

import re
import shutil
import sqlite3

import pytest
from test_shared import ADMIN, KIM, LEE, VIEW, issue, rec, rows, share  # noqa: F401
from write_dump import TODAY

from qis.shared import member
from qis.write import WriteError, Writer
from qis.write.attach import AttachRefused, FileOps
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
            def __enter__(self):
                self._t = real_tx()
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


# ---------------------------------------------------------------- 순번 (seq)
def other_saves_after_commit(db, other) -> list:
    """db 의 다음 묶음이 COMMIT 된 바로 뒤에 other() 가 한 번 저장되게 함. 돌려줌: 그 결과."""
    real, got = db.tx, []

    class Bundle:
        def __enter__(self):
            self._t = real()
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
