"""함께 쓰기 — 회사 네트워크 공유 폴더의 qis.db 하나를 여러 PC 가 함께 쓴다 (2026-12-26 사용자).

이 파일은 화면 없이 도는 일만 한다 (화면은 qis/ui/pages/shared_tab.py · admin.py).
  · 이 PC 의 데이터 폴더에 shared.json {"folder": 공유 폴더} 가 있으면 그 폴더의 qis.db 를 연다. 없으면 예전처럼 혼자 쓰기.
  · 사용자는 PC 에 로그인한 계정으로 확인한다. 이름 · 권한은 공유 DB 의 members 표. 비밀번호는 관리자 화면에 들어갈 때만 (Session).
  · 저장은 SQLite 의 잠금으로 한 명씩 차례로, 다른 사람이 먼저 고친 기록은 거부한다 (Writer.sync 의 rev 확인).
  · WAL 은 여러 컴퓨터가 함께 쓸 수 없는 방식이라 공유 DB 는 journal_mode=DELETE 로 쓴다.

권한은 실수를 막는 것이지 보안 장치가 아니다 — 폴더에 들어올 수 있는 사람은 qis.db 를 직접 열 수 있으므로, 지키는 일은 폴더 권한이 한다.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
from pathlib import Path

from .paths import DB_NAME

ROLES = {"viewer": "조회", "editor": "작성자", "admin": "관리자"}
STATES = {"pending": "승인 대기", "on": "사용", "off": "중지"}
RO_VIEWER = "조회 권한입니다 — 고치려면 관리자에게 작성자 권한을 요청하세요"
POINTER = "shared.json"
PW_MIN = 8
BUSY_S = 15                   # 다른 사람이 저장하는 동안 기다리는 시간

MEMBERS = """CREATE TABLE IF NOT EXISTS members (
  id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('viewer','editor','admin')),
  state TEXT NOT NULL CHECK (state IN ('pending','on','off')), created_at TEXT NOT NULL,
  pw TEXT NOT NULL DEFAULT '')"""


class SharedError(Exception):
    """공유 폴더를 쓸 수 없음 (연결 안 됨 · 함께 쓰는 데이터가 아님 · 권한 없음)."""


class WrongPassword(SharedError):
    pass


# ---- 이 PC 의 계정 ----
def _win_name(kind: int) -> str:
    import ctypes
    n = ctypes.c_ulong(256)
    buf = ctypes.create_unicode_buffer(n.value)
    return buf.value if ctypes.windll.secur32.GetUserNameExW(kind, buf, ctypes.byref(n)) else ""


def account() -> str:
    """PC 에 로그인한 계정 — 윈도우 '도메인\\아이디' (환경변수가 아니라 윈도우에 물음), 그 밖은 아이디."""
    if sys.platform == "win32":
        a = _win_name(2)                       # NameSamCompatible
        if a:
            return a
    return getpass.getuser()


def display_name() -> str:
    """계정의 이름 (회사 계정이면 표시 이름). 관리자가 나중에 고칠 수 있음."""
    if sys.platform == "win32":
        n = _win_name(3)                       # NameDisplay — 회사 (도메인) 계정에만 있음
        if n:
            return n
    return account().rsplit("\\", 1)[-1]


# ---- 이 PC 가 쓰는 공유 폴더 ----
def folder(local_dir: Path) -> Path | None:
    f = Path(local_dir) / POINTER
    if not f.exists():
        return None
    try:
        return Path(json.loads(f.read_text(encoding="utf-8"))["folder"])
    except (OSError, ValueError, KeyError, TypeError) as e:       # 혼자 쓰기로 조용히 바뀌지 않게 — 다른 DB 에 입력하게 됨
        raise SharedError(f"공유 폴더 설정을 읽을 수 없습니다: {f} ({e})") from e


def connect(local_dir: Path, target: Path) -> None:
    check(target)
    f = Path(local_dir) / POINTER
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps({"folder": str(target)}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def disconnect(local_dir: Path) -> None:
    (Path(local_dir) / POINTER).unlink(missing_ok=True)


# ---- 공유 DB ----
def open_rw(p: Path) -> sqlite3.Connection:
    """있는 파일만 엶 — 네트워크가 끊겼을 때 빈 파일을 만들지 않게 mode=rw."""
    con = sqlite3.connect(f"{Path(p).absolute().as_uri()}?mode=rw", uri=True, isolation_level=None, timeout=BUSY_S)
    con.row_factory = sqlite3.Row
    return con


def is_shared(con: sqlite3.Connection) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='members'").fetchone() is not None


def check(target: Path) -> Path:
    """함께 쓰는 데이터가 있는 폴더인지. 돌려줌: 그 qis.db."""
    p = Path(target) / DB_NAME
    try:
        if not p.is_file():
            raise SharedError(f"공유 폴더에서 QIS 데이터를 찾을 수 없습니다: {p}\n\n네트워크 연결과 폴더 권한을 확인하세요.")
        con = sqlite3.connect(f"{p.absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_S)
        try:
            if not is_shared(con):
                raise SharedError(f"함께 쓰는 QIS 데이터가 아닙니다: {p}\n\n쓰던 PC 의 설정 › 함께 쓰기에서 먼저 공유 폴더로 옮기세요.")
        finally:
            con.close()
    except (OSError, sqlite3.Error) as e:
        raise SharedError(f"공유 폴더의 데이터를 열 수 없습니다: {p} ({e})") from e
    return p


def create(local_dir: Path, target: Path, acc: str, name: str) -> dict:
    """이 PC 의 데이터 (qis.db · 첨부) 를 공유 폴더로 복사하고 acc 를 첫 관리자로. 원본은 그대로 둠."""
    from . import firstrun as F
    from .backup import now
    from .paths import db_path
    target = Path(target)
    if not target.is_dir():
        raise SharedError(f"폴더를 찾을 수 없습니다: {target}")
    if (target / DB_NAME).exists():
        raise SharedError(f"이 폴더에는 이미 QIS 데이터가 있습니다: {target}\n\n그 데이터를 쓰려면 '공유 폴더에 연결' 을 누르세요.")

    def prepare(tmp: Path) -> None:                # 이름을 바꿔 놓기 전에 — 반만 된 공유 DB 가 보이지 않게
        con = sqlite3.connect(str(tmp), isolation_level=None)
        try:
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("DROP TABLE IF EXISTS members")
            con.execute(MEMBERS)
            con.execute("INSERT INTO members(account,name,role,state,created_at) VALUES(?,?,'admin','on',?)", (acc, name, now()))
            con.execute("INSERT INTO audit(ts,username,name,action,label) VALUES(?,?,?,'shared.create',?)", (now(), acc, name, str(target)))
        finally:
            con.close()
    try:
        return F.import_from(target, db_path(local_dir), prepare=prepare, dest=target / DB_NAME)
    except F.FirstRunError as e:
        raise SharedError(str(e)) from e


# ---- 사용자 ----
def member(con: sqlite3.Connection, acc: str) -> dict | None:
    r = con.execute("SELECT * FROM members WHERE account=?", (acc,)).fetchone()
    return as_user(r) if r else None


def as_user(r) -> dict:
    """Writer · 변경 이력이 쓰는 모양 (id · username · name) + 권한."""
    return {"id": r["id"], "username": r["account"], "name": r["name"], "role": r["role"], "state": r["state"],
            "has_pw": bool(r["pw"])}


def members(con: sqlite3.Connection) -> list[dict]:
    return [as_user(r) for r in con.execute(
        "SELECT * FROM members ORDER BY CASE state WHEN 'pending' THEN 0 WHEN 'on' THEN 1 ELSE 2 END, name")]


def enter(p: Path, acc: str, name: str) -> dict:
    """프로그램을 켤 때: 이 계정의 사용자. 처음 온 계정은 승인 대기로 적고, 쓸 수 없으면 SharedError."""
    from .backup import now
    try:
        con = sqlite3.connect(f"{Path(p).absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_S)
        con.row_factory = sqlite3.Row
        try:
            u = member(con, acc)
        finally:
            con.close()
    except (OSError, sqlite3.Error) as e:
        raise SharedError(f"공유 폴더의 데이터를 열 수 없습니다: {p} ({e})") from e
    if u is None:
        try:
            con = open_rw(p)
            try:
                con.execute("INSERT INTO members(account,name,role,state,created_at) VALUES(?,?,'viewer','pending',?) "
                            "ON CONFLICT(account) DO NOTHING", (acc, name, now()))
            finally:
                con.close()
        except sqlite3.Error as e:
            raise SharedError(f"등록되지 않은 계정입니다: {acc}\n\n승인 요청을 남기지 못했습니다 ({e}). 폴더에 쓰기 권한이 있는지 관리자에게 확인하세요.") from e
        raise SharedError(f"관리자에게 승인 요청을 남겼습니다.\n\n계정: {acc}\n\n관리자가 '관리자' 메뉴에서 승인한 뒤 다시 켜세요.")
    if u["state"] == "pending":
        raise SharedError(f"관리자의 승인을 기다리고 있습니다.\n\n계정: {acc}")
    if u["state"] != "on":
        raise SharedError(f"사용이 중지된 계정입니다.\n\n계정: {acc}")
    return u


def _admin(c, writer) -> dict:
    """지금도 관리자인지 (로그인한 뒤에 권한이 바뀌었을 수 있음)."""
    me = member(c, writer.user["username"])
    if not me or me["state"] != "on" or me["role"] != "admin":
        raise SharedError("관리자만 바꿀 수 있습니다")
    return me


def set_member(writer, mid: int, *, name: str, role: str, state: str) -> None:
    """관리자가 이름 · 권한 · 상태를 바꿈 (writer: 관리자로 로그인한 Session). 마지막 관리자는 없앨 수 없음."""
    if role not in ROLES or state not in ("on", "off") or not name.strip():
        raise SharedError("이름과 권한을 확인하세요")
    with writer.db.tx() as c:
        me = _admin(c, writer)
        r = c.execute("SELECT * FROM members WHERE id=?", (mid,)).fetchone()
        if r is None:
            raise SharedError("사용자를 찾을 수 없습니다")
        old = as_user(r)
        new = {"name": name.strip(), "role": role, "state": state}
        ch = {k: [old[k], v] for k, v in new.items() if old[k] != v}
        if not ch:
            return
        c.execute("UPDATE members SET name=?, role=?, state=? WHERE id=?", (*new.values(), mid))
        if not c.execute("SELECT 1 FROM members WHERE role='admin' AND state='on'").fetchone():
            raise SharedError("관리자가 한 명은 있어야 합니다")        # 묶음이 취소되어 원래대로
        writer.db.audit(c, user=me, action="user.update", coll="users", rec_id=str(mid), label=f"{new['name']} ({old['username']})", detail=ch)


# ---- 관리자 로그인 ----
def _hash(pw: str, salt: str) -> str:
    return hashlib.scrypt(pw.encode("utf-8"), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def _make(pw: str) -> str:
    if len(pw) < PW_MIN:
        raise SharedError(f"비밀번호는 {PW_MIN}자 이상이어야 합니다")
    salt = secrets.token_hex(16)
    return f"{salt}${_hash(pw, salt)}"


def _same(pw: str, saved: str) -> bool:
    salt, _, h = saved.partition("$")
    return bool(h) and hmac.compare_digest(_hash(pw, salt), h)


class Session:
    """관리자로 로그인한 동안의 연결 (login 이 만듦). set_member 들이 쓰는 db · user 를 가짐."""

    def __init__(self, db, user: dict):
        self.db, self.user = db, user

    def close(self) -> None:
        try:
            with self.db.tx() as c:
                self.db.audit(c, user=self.user, action="logout")
        except sqlite3.Error:                  # 네트워크가 끊겨도 로그아웃은 됨
            pass
        self.db.close()


def login(p: Path, acc: str, pw: str) -> Session:
    """관리자 화면에 들어감. 성공 · 실패 모두 변경 이력에 남김."""
    from .write.writer import _Conn
    db = _Conn(p, shared=True)
    try:
        r = db.conn.execute("SELECT * FROM members WHERE account=?", (acc,)).fetchone()
        ok = r is not None and r["role"] == "admin" and r["state"] == "on" and _same(pw, r["pw"])
        with db.tx() as c:
            db.audit(c, user=as_user(r) if r else None, action="login" if ok else "login.fail", label="관리자 화면")
        if not ok:
            raise WrongPassword("비밀번호가 맞지 않습니다")
        return Session(db, as_user(r))
    except BaseException:
        db.close()
        raise


def _set_pw(db, c, me: dict, mid: int, pw: str, what: str) -> None:
    r = c.execute("SELECT * FROM members WHERE id=?", (mid,)).fetchone()
    c.execute("UPDATE members SET pw=? WHERE id=?", (pw, mid))
    db.audit(c, user=me, action="user.update", coll="users", rec_id=str(mid), label=f"{r['name']} ({r['account']}) {what}")


def first_password(p: Path, acc: str, pw: str) -> None:
    """acc: 이 PC 의 계정. 비밀번호가 아직 없는 관리자만."""
    from .write.writer import _Conn
    new = _make(pw)
    db = _Conn(p, shared=True)
    try:
        with db.tx() as c:
            me = member(c, acc)
            if not me or me["role"] != "admin" or me["state"] != "on" or me["has_pw"]:
                raise SharedError("비밀번호를 정할 수 없습니다. 화면을 다시 열어 주세요.")
            _set_pw(db, c, me, me["id"], new, "비밀번호 정함")
    finally:
        db.close()


def change_password(s: Session, old: str, pw: str) -> None:
    new = _make(pw)
    with s.db.tx() as c:
        me = _admin(c, s)
        if not _same(old, c.execute("SELECT pw FROM members WHERE id=?", (me["id"],)).fetchone()["pw"]):
            raise WrongPassword("지금 비밀번호가 맞지 않습니다")
        _set_pw(s.db, c, me, me["id"], new, "비밀번호 바꿈")


def reset_password(s: Session, mid: int) -> None:
    with s.db.tx() as c:
        _set_pw(s.db, c, _admin(c, s), mid, "", "비밀번호 초기화")


# ---- 권한 ----
EDITOR_SETTINGS = {"owners", "kpi"}      # 작성자도 바꾸는 설정: 불량 창에서 더하는 담당자 · KPI 입력값


def denied(user: dict, coll: str, rid: str, cur: dict | None, new: dict | None) -> str:
    """이 저장을 막을 까닭 (없으면 ''). 규칙은 qis-server 옛 여러 사람 판과 같음: 설정 · BOM · 기준정보 삭제는 관리자만."""
    if user["role"] == "admin":
        return ""
    if user["role"] != "editor":
        return "조회 권한은 저장할 수 없습니다"
    if coll == "doc":
        if rid == "bom":
            return "BOM 변경은 관리자만 할 수 있습니다"
        a, b = cur or {}, new or {}
        if any(k in a and a[k] != b.get(k) for k in set(a) | set(b) if k not in EDITOR_SETTINGS):   # a 에 없는 항목 = 새 버전이 채우는 기본값
            return "설정 변경은 관리자만 할 수 있습니다"
    if coll in ("suppliers", "parts") and new is None and cur is not None:
        return "기준정보(협력사 · 부품) 삭제는 관리자만 할 수 있습니다"
    return ""
