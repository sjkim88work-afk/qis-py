"""서버의 주소마다 하는 일. 여기 함수는 모두 작업 스레드에서 돎 — 확인 순서 · 본문 읽기 · 오류 답은 app.py.

· 함수는 Req 하나를 받아 답 (dict) 을 돌려줌. 거부는 Refuse · AuthError · AttachRefused, DB 오류는 그대로 올림
· 저장 (sync) 은 저장 코드 (qis.write) 에 넘기기 전에 모양을 모두 확인 — 하나라도 틀리면 아무것도 하지 않음
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import parse_qsl

import psycopg

from qis import __version__
from qis.api_v1 import NotFound, Query, route
from qis.domain import audit
from qis.files import FILE_ID_RE
from qis.write.attach import FileOps, path_of
from qis.write.writer import COLLS, ID_RE, Writer

from . import API
from .auth import AuthError

log = logging.getLogger("qis.server")
MB = 2 ** 20
SMALL, LARGE = 1 * MB, 100 * MB         # 본문의 상한: 보통 · 저장
CHANGES_MAX = 20 * MB                   # 바뀐 것 한 번에 보내는 기록의 크기
FILES_MAX, FILES_AT_ONCE = 60 * MB, 20  # 첨부 한 번에 보내는 크기 · 개수
LIST_MAX = 1000                         # 저장 한 번의 기록 수
DEPTH = 100                             # JSON 의 깊이 — 더 깊은 기록은 다른 곳 (DB · 클라이언트) 이 읽지 못할 수 있음
# 본문 하나의 괄호 수 · 쉼표 수. 값 하나가 메모리를 수십 바이트씩 써서, 짧은 값만 가득하면 본문의 20배가 됨 (60MB BOM 도 여기에 한참 못 미침)
BOXES_MAX, VALUES_MAX = 2_000_000, 10_000_000
KNOWN = {*COLLS, "doc"}
RANK = {"viewer": 0, "editor": 1, "admin": 2}


class Refuse(Exception):
    """정해진 거부 — 글을 그대로 보여도 됨."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


def _bad(what: str) -> Refuse:
    return Refuse(400, "invalid", f"요청의 형식이 올바르지 않습니다 ({what})")


@dataclass
class Req:
    """확인을 마친 요청. srv: app.Server · idle: 사람이 아니라 프로그램이 저절로 물음 · user: 로그인한 사용자 · at: 주소 안의 값 · body: 본문의 JSON."""
    srv: object
    ip: str = ""
    token: str = ""
    idle: bool = False
    user: dict | None = None
    path: str = ""
    query: str = ""
    at: dict | None = None
    body: object = None

    @property
    def args(self) -> dict:
        return dict(parse_qsl(self.query, keep_blank_values=True))

    def field(self, k: str):
        """본문 (객체) 의 항목. 없으면 None."""
        if not isinstance(self.body, dict):
            raise _bad("본문")
        return self.body.get(k)


# ---------------------------------------------------------------- 모양
def parse(raw: bytearray):
    """본문 → 값. NaN · 무한대 · 그만큼 큰 숫자 · 짝이 없는 글자 (UTF-8 로 쓸 수 없음) · 너무 깊은 것은 받지 않음.
    raw 는 글자로 바꾼 뒤 비움 — 큰 본문을 두 벌 들고 있지 않게."""
    def no(_):
        raise ValueError

    def num(s):
        v = float(s)
        return no(s) if v in (float("inf"), float("-inf")) else v

    def whole(s):
        v = int(s)
        if len(s) > 300:
            num(s)
        return v
    if raw.count(b"[") + raw.count(b"{") > BOXES_MAX or raw.count(b",") > VALUES_MAX:
        raise _bad("값이 너무 많음")
    try:
        text = raw.decode("utf-8")
        raw.clear()
        odd = "\\ud" in text or "\\uD" in text
        out = json.loads(text, parse_constant=no, parse_float=num, parse_int=whole)
        del text
        level, n = [[out]], 0
        while level:
            level = [x for o in level for x in (o.values() if type(o) is dict else o) if type(x) in (dict, list)]
            n += 1
            if n > DEPTH:
                raise ValueError
        if odd:
            json.dumps(out, ensure_ascii=False).encode()
        return out
    except (ValueError, RecursionError):
        pass
    raise _bad("JSON")                          # except 밖에서 — 읽던 예외가 본문을 쥔 채 딸려 가지 않게


def _int(args: dict, k: str, default: int, lo: int = 0, hi: int = 10 ** 18) -> int:
    s = args.get(k, str(default))
    if not re.fullmatch(r"[0-9]{1,18}", s) or not lo <= int(s) <= hi:
        raise _bad(k)
    return int(s)


def _is_int(v) -> bool:
    return type(v) is int and v >= 0            # 참 · 거짓은 숫자가 아님


def _list(v, what: str, most: int = LIST_MAX) -> list:
    if not isinstance(v, list) or len(v) > most:
        raise _bad(what)
    return v


def _key(coll, rid, what: str) -> tuple:
    if not (isinstance(coll, str) and coll in KNOWN and isinstance(rid, str) and ID_RE.fullmatch(rid)):
        raise _bad(what)
    return coll, rid


def _keys(v, what: str) -> list | None:
    """[[coll, id]] → [(coll, id)] — 저장 코드는 튜플과 비교함. null 은 '모든 기록'."""
    if v is None:
        return None
    if any(not isinstance(k, list) or len(k) != 2 for k in _list(v, what)):
        raise _bad(what)
    return [_key(*k, what) for k in v]


def _change(ch) -> dict:
    # data 가 빠진 것을 null (지우기) 로 보면 안 됨
    if not isinstance(ch, dict) or "data" not in ch or not isinstance(ch["data"], (dict, type(None))) or not _is_int(ch.get("rev")):
        raise _bad("changes")
    coll, rid = _key(ch.get("coll"), ch.get("id"), "changes")
    return {"coll": coll, "id": rid, "data": ch["data"], "rev": ch["rev"]}


def _is_file_id(v) -> bool:
    return isinstance(v, str) and FILE_ID_RE.fullmatch(v) is not None


def _file_ops(v) -> FileOps | None:
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) - {"put", "drop", "replace"}:
        raise _bad("files")
    put, dropped, replace = (_list([] if v.get(k) is None else v[k], "files") for k in ("put", "drop", "replace"))
    for r in put:
        if not isinstance(r, dict) or not _is_file_id(r.get("id")) or not (r.get("size") is None or _is_int(r["size"]) and r["size"] < 2 ** 53) \
                or any(not isinstance(r.get(k), (str, type(None))) for k in ("name", "mime", "type", "kind", "data")):
            raise _bad("files.put")
    if not all(map(_is_file_id, (*dropped, *replace))):
        raise _bad("files")
    return FileOps(put=put, drop=dropped, replace=set(replace)) or None


def request_id(r: Req) -> str:
    v = r.field("request_id")
    if not isinstance(v, str) or not 8 <= len(v) <= 100:
        raise _bad("request_id")
    return v


def sync_args(r: Req) -> dict:
    """본문 → Writer.sync 의 인자."""
    return {"changes": [_change(ch) for ch in _list(r.field("changes"), "changes")], "files": _file_ops(r.field("files")),
            "owners": _keys(r.field("owners"), "owners"), "guard": _keys(r.field("guard"), "guard")}


def sync_db(r: Req) -> str | None:
    v = r.field("db")
    if v is not None and not (isinstance(v, str) and 1 <= len(v) <= 100):
        raise _bad("db")
    return v


# ---------------------------------------------------------------- 하는 일
def health(r: Req) -> dict:
    r.srv.db.q1("SELECT 1 x")
    return {"ok": True, "version": __version__, "api": API}


def login(r: Req) -> dict:
    name, pw = r.field("username"), r.field("password")
    r.srv.tries.check(r.ip)
    try:
        token, user = r.srv.auth.login(name, pw, r.ip)
    except AuthError as e:
        if e.code == "login":
            r.srv.tries.failed(r.ip)
        raise
    return {"token": token, "user": user}


def logout(r: Req) -> dict:
    r.srv.auth.logout(r.token)
    return {"ok": True}


def password(r: Req) -> dict:
    r.srv.auth.change_password(r.user, r.field("old"), r.field("new"), r.token)
    return {"ok": True}


def seq(r: Req) -> dict:
    """db: 이 DB 의 번호 — 되살리기 · 옮기기로 내용이 통째로 바뀌면 달라짐."""
    x = r.srv.db.q1("SELECT m.v, d.id FROM meta m, db_id d WHERE m.k='seq'")
    return {"seq": int(x["v"]), "db": x["id"]}


def changes(r: Req) -> dict:
    """since 뒤에 바뀐 기록 (지운 것은 내용 없이). 크면 앞에서부터 CHANGES_MAX 까지만 — more 가 있으면 받은 seq 부터 다시 물음."""
    since = _int(r.args, "since", 0)
    with r.srv.db.read_tx() as c:
        now, me = r.srv.db.seq(), r.srv.db.db_id()
        # 내용을 읽기 전에 크기로 끊을 자리를 정함. 순번이 같은 줄은 함께 셈 — 나뉘면 뒤의 것을 건너뛰게 됨
        cut = c.execute("SELECT COALESCE(MAX(CASE WHEN t<=? THEN seq END), MIN(seq)) cut, MAX(seq) last FROM (SELECT seq, SUM(200 + "
                        "CASE WHEN deleted=0 THEN COALESCE(octet_length(data),0) ELSE 0 END) OVER (ORDER BY seq) t FROM records WHERE seq>?) x",
                        (CHANGES_MAX, since)).fetchone()
        rows = c.execute("SELECT coll, id, rev, seq, CASE WHEN deleted=0 THEN data END AS data, deleted FROM records "
                         "WHERE seq>? AND seq<=? ORDER BY seq, coll, id", (since, cut["cut"])).fetchall() if cut["cut"] is not None else []
    records = [{**x, "data": json.loads(x["data"]) if x["data"] else None, "deleted": bool(x["deleted"])} for x in rows]
    if rows and cut["cut"] < cut["last"]:
        return {"seq": cut["cut"], "db": me, "records": records, "more": True}
    return {"seq": now, "db": me, "records": records}


def sync(srv, uid: int, args: dict, db_id: str | None = None) -> dict:
    """저장 — 요청마다 새 Writer (사용자가 섞이지 않게). db_id: 이 저장을 만들 때 본 DB — 지금 DB 와 다르면 저장하지 않음."""
    def user(c):                                # 저장의 묶음 안에서 부름
        if db_id is not None and db_id != srv.db.db_id():
            raise Refuse(409, "other_db", "서버의 데이터가 다른 것으로 바뀌어 저장하지 않았습니다 — 입력한 내용을 복사해 두고 창을 닫은 뒤 다시 여세요")
        return srv.auth.load_user(c, uid)
    return Writer.for_server(srv.db, srv.data_dir, srv.cfg, load_user=user).sync(**args)


def files_get(r: Req) -> Iterator[bytes]:
    """답의 JSON 을 조각으로. 파일은 하나씩 읽어 확인하고 글자 그대로 넘김 — 모두 풀어 들고 있으면 메모리를 몇 배로 씀.
    missing: 없거나 지운 첨부. unreadable: 있어야 하는데 읽지 못한 것 (목록에 있는데 파일이 없음 · 깨진 파일 · 폴더에 닿지 못함).
    tags: 보낸 첨부마다 내용의 표. 다음에 물을 때 have 에 {id: 표} 로 적으면 그대로인 것은 보내지 않고 same 에 id 만 적음."""
    ids = _list(r.field("ids"), "ids", FILES_AT_ONCE)
    if not ids or not all(map(_is_file_id, ids)):
        raise _bad("ids")
    ids, have = list(dict.fromkeys(ids)), r.field("have")
    have = {} if have is None else have
    if not isinstance(have, dict) or len(have) > FILES_AT_ONCE or any(not isinstance(v, str) for v in have.values()):
        raise _bad("have")
    known = {x["id"]: x["deleted"] for x in r.srv.db.q(f"SELECT id, deleted FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)}
    root = r.srv.data_dir / "files"
    if not root.is_dir() and (not r.srv.data_dir.is_dir() or r.srv.db.q("SELECT 1 FROM files WHERE deleted=0 LIMIT 1")):
        log.warning("첨부 폴더에 닿을 수 없음")
        known = {i: 0 for i in ids} | {i: 1 for i, gone in known.items() if gone}          # 목록에 없는 옛 첨부도 있는지 알 수 없음
    rest, missing, unreadable, same, tags, total = [], [], [], [], {}, 0
    yield b'{"files":['
    for i in ids:
        if known.get(i):
            missing.append(i)
            continue
        p = path_of(root, i)
        try:
            size = p.stat().st_size
            if total and total + size > FILES_MAX:
                rest.append(i)
                continue
            raw = p.read_bytes()
            tag = hashlib.sha256(raw).hexdigest()[:32]
            if have.get(i) == tag:
                same.append(i)
                continue
            if not isinstance(json.loads(raw.decode("utf-8")), dict):
                raise ValueError
        except (ValueError, RecursionError, OSError) as e:          # 하나를 읽지 못해도 나머지는 줌
            if isinstance(e, FileNotFoundError) and i not in known:
                missing.append(i)
                continue
            log.warning("첨부 파일을 읽을 수 없음: %s (%s)", i, type(e).__name__)
            unreadable.append(i)
        else:
            if total:
                yield b","
            total += size
            tags[i] = tag
            yield raw
            del raw
    yield b'],' + json.dumps({"rest": rest, "missing": missing, "unreadable": unreadable, "same": same, "tags": tags})[1:].encode()


def audit_list(r: Req) -> dict:
    a = r.args
    f = {k: a.get(k, "") for k in audit.empty_filter()}
    if r.user["role"] != "admin" and not (f["id"] and f["coll"] in {*KNOWN, "files"}):       # 사용자의 이력도 관리자만
        raise Refuse(403, "forbidden", "전체 변경 이력은 관리자만 볼 수 있습니다")
    return {"items": audit.rows(r.srv.db.q, f, _int(a, "before_id", 0), _int(a, "limit", audit.PAGE, 1, 1000))}


def v1(r: Req) -> dict:
    with r.srv.db.read_tx() as c:
        try:
            out = route(Query(c), r.path, r.args)
        except NotFound as e:
            raise Refuse(404, "not_found", str(e)) from None
        except ValueError as e:
            if type(e) is not ValueError:       # 조건이 틀린 것이 아니라 읽다가 난 오류
                raise
            raise Refuse(400, "invalid", str(e)) from None
        except psycopg.errors.NumericValueOutOfRange:       # 숫자를 받는 조건은 이 둘뿐
            raise Refuse(400, "invalid", "limit · offset 이 너무 큽니다") from None
    if out is None:
        raise not_found()
    return out


def not_found() -> Refuse:
    return Refuse(404, "not_found", "없는 주소입니다")


# ---- 관리자 ----
def unlock(r: Req) -> dict:
    r.srv.auth.unlock(r.token, r.field("password"))
    return {"ok": True}


def users(r: Req) -> dict:
    """db: 이 목록을 읽은 DB — 고칠 때 함께 보냄."""
    with r.srv.db.read_tx():
        return {"users": r.srv.auth.list_users(), "db": r.srv.db.db_id()}


def user_add(r: Req) -> dict:
    return {"user": r.srv.auth.create_user(r.user, *(r.field(k) for k in ("username", "name", "role", "password")))}


def _uid(r: Req) -> int:
    return _int(r.at, "uid", 0, 1, 2 ** 31 - 1)


def user_update(r: Req) -> dict:
    return {"user": r.srv.auth.update_user(r.user, _uid(r), r.field("name"), r.field("role"), r.field("active"), sync_db(r))}


def user_password(r: Req) -> dict:
    r.srv.auth.reset_password(r.user, _uid(r), r.field("password"), sync_db(r))
    return {"ok": True}


def _backups(r: Req):
    if r.srv.backups is None:
        raise Refuse(404, "not_found", "이 서버에는 백업 폴더가 정해져 있지 않습니다")
    return r.srv.backups


def backup_state(r: Req) -> dict:
    return _backups(r).state()


def backup_now(r: Req) -> dict:
    """백업을 시키고 바로 답함 — 끝났는지는 backup_state 로."""
    _backups(r).ask(r.user)
    return _backups(r).state()


@dataclass(frozen=True)
class Route:
    """login: 로그인해야 함 · role: 이 권한부터 · unlock: 관리자 화면을 열어야 함 · any_time: 비밀번호를 바꿔야 하는 사람도 ·
    body: 본문의 상한 (0 이면 읽지 않음) · pool: 도는 스레드 묶음 (app.POOLS)."""
    method: str
    path: str
    run: object
    pool: str = "read"
    body: int = 0
    login: bool = True
    role: str = "viewer"
    unlock: bool = False
    any_time: bool = False


ADMIN = {"role": "admin", "unlock": True}
ROUTES = (
    Route("GET", "/api/health", health, "health", login=False),
    Route("POST", "/api/login", login, "login", SMALL, login=False),
    Route("POST", "/api/logout", logout, "account", any_time=True),
    Route("POST", "/api/password", password, "account", SMALL, any_time=True),
    Route("GET", "/api/seq", seq),
    Route("GET", "/api/changes", changes, "bulk"),
    Route("POST", "/api/sync", sync, "save", LARGE, role="editor"),       # 부르는 방법이 다름 — app.py 의 _sync
    Route("POST", "/api/files/get", files_get, "bulk", SMALL),
    Route("GET", "/api/audit", audit_list),
    Route("GET", "/api/v1", v1),
    Route("GET", "/api/v1/{path:path}", v1),
    Route("POST", "/api/admin/unlock", unlock, "account", SMALL, role="admin"),
    Route("GET", "/api/admin/users", users, **ADMIN),
    Route("POST", "/api/admin/users", user_add, "account", SMALL, **ADMIN),
    Route("PATCH", "/api/admin/users/{uid}", user_update, "account", SMALL, **ADMIN),
    Route("POST", "/api/admin/users/{uid}/password", user_password, "account", SMALL, **ADMIN),
    Route("GET", "/api/admin/backup", backup_state, **ADMIN),
    Route("POST", "/api/admin/backup", backup_now, "account", **ADMIN),
)
