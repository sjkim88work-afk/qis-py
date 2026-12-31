"""로그인 · 세션 · 사용자. 서버에 하나를 만들어 여러 요청 스레드가 함께 씀.

· 비밀번호는 scrypt 해시로, 로그인 열쇠는 SHA-256 해시로만 DB 에 둠. 원문은 이력 · 로그 · 오류 글에도 없음
· 로그인 실패는 까닭 (없는 아이디 · 틀림 · 잠김 · 중지) 을 가리지 않고 같은 글 · 같은 계산. 까닭은 변경 이력에만
· 틀린 횟수는 로그인 · 관리자 화면 · 비밀번호 바꾸기를 합쳐 셈. 그 사용자의 줄을 쥐고 세어 한꺼번에 와도 정확함
· 비밀번호 계산은 오래 걸려 DB 묶음 밖에서 함. 그사이 바뀐 것 (비밀번호 · 권한 · 중지) 은 묶음 안에서 다시 확인
· 사용자를 바꾸는 일은 모두 저장 잠금 (db.tx) 안 — DB 가 바쁘면 DBError 가 그대로 나감.
  로그인 · 로그아웃만은 저장 잠금 없이 (db.short_tx) 그 사용자 · 그 세션의 줄만 쥠 — 긴 저장 중에도 할 수 있게
· 확인하는 비밀번호는 무엇이 와도 짧은 글자로 scrypt 한 번 — 계산 없이 빠르게 되풀이할 수 없음
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import unicodedata
from datetime import datetime, timedelta, timezone

from qis.shared import ROLES
from qis.write.writer import NOBODY

log = logging.getLogger("qis.server.auth")
COST = (2 ** 15, 8, 3)              # scrypt 의 n · r · p — 한 번에 32MB. 바꾸면 옛 해시는 그 사람이 다음에 로그인할 때 새로 만듦
MAXMEM = 128 * 2 ** 20              # DB 에 적힌 값이 무엇이든 한 번에 이보다 많이 쓰지 않음
HASHES_AT_ONCE = 4                  # 한꺼번에 계산하는 수 — 로그인이 몰려도 메모리 · CPU 를 다 쓰지 않게
SLOT_WAIT = 10                      # 그 차례를 기다리는 시간 (초)
PW_MIN, PW_MAX, NAME_MAX = 8, 200, 100
USERNAME = re.compile(r"[A-Za-z0-9가-힣._-]{2,40}")      # DB 의 lower() 가 대소문자를 아는 글자만 (영문)
TOUCH = timedelta(minutes=5)        # 마지막 사용 시각을 적는 간격
UNLOCK = timedelta(minutes=10)      # 관리자 화면을 열어 두는 시간
ROW_LOCK = " FOR UPDATE"            # 그 사용자의 줄을 묶음이 끝날 때까지 쥠

LOGIN_FAILED = "아이디 또는 비밀번호가 맞지 않거나, 여러 번 틀려 로그인이 잠시 잠겼습니다"
WRONG = "비밀번호가 맞지 않거나, 여러 번 틀려 잠시 잠겼습니다"
CROWDED = "한꺼번에 로그인하는 사람이 많습니다 — 잠시 뒤 다시 하세요"
NO_SESSION = "로그인이 끝났습니다 — 다시 로그인하세요"

_slots = threading.BoundedSemaphore(HASHES_AT_ONCE)


class AuthError(Exception):
    """거부. code: login (로그인이 필요함 · 실패) · forbidden (권한 없음) · invalid (값이 틀림) ·
    busy (계산이 몰려 하지 않음 — 틀린 횟수로 세지 않음) · other_db (목록을 본 DB 가 아님). 글을 그대로 보여도 됨."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _System:
    def __repr__(self) -> str:
        return "<서버>"


SYSTEM = _System()                  # 서버 명령이 쓰는 by. 이 객체 자체여야 함 — 요청의 값 (JSON) 으로는 만들 수 없음


# ---------------------------------------------------------------- 글자
def _nfc(v) -> str:
    """한글이 풀어쓴 꼴로 와도 같은 글자로. 글자가 아니거나 터무니없이 길면 ''."""
    return unicodedata.normalize("NFC", v) if isinstance(v, str) and len(v) <= 4 * PW_MAX else ""


def _username(v) -> str:
    """쓸 수 있는 아이디. 아니면 ''."""
    v = _nfc(v).strip()
    return v if USERNAME.fullmatch(v) else ""


def _name(v) -> str:
    v = _nfc(v).strip()
    if not v or len(v) > NAME_MAX or not v.isprintable():
        raise AuthError("invalid", f"이름을 확인하세요 (1~{NAME_MAX}자)")
    return v


def _role(v) -> str:
    if v not in tuple(ROLES):
        raise AuthError("invalid", "권한을 확인하세요")
    return v


# ---------------------------------------------------------------- 비밀번호
def _scrypt(pw: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    if not _slots.acquire(timeout=SLOT_WAIT):
        raise AuthError("busy", CROWDED)
    try:
        return hashlib.scrypt(pw.encode("utf-8", "surrogatepass"), salt=salt, n=n, r=r, p=p, maxmem=MAXMEM, dklen=32)
    finally:
        _slots.release()


def _hash(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = _scrypt(pw, salt, *COST)
    return "$".join(("scrypt", *map(str, COST), base64.b64encode(salt).decode(), base64.b64encode(h).decode()))


def _parts(stored: str) -> tuple | None:
    """저장된 해시 → (n, r, p), salt, 해시. 읽을 수 없거나 계산할 수 없는 값이면 None."""
    try:
        kind, *cost, salt, h = stored.split("$")
        n, r, p = map(int, cost)
        salt, h = (base64.b64decode(x, validate=True) for x in (salt, h))
    except ValueError:
        return None
    ok = (kind == "scrypt" and 1 <= r <= 32 and 1 <= p <= 16 and 2 <= n < 2 ** (16 * r) and n & (n - 1) == 0
          and 128 * r * (n + p + 2) <= MAXMEM and len(h) == 32)
    return ((n, r, p), salt, h) if ok else None


def _new_hash(pw, username: str) -> str:
    """새로 정하는 비밀번호의 해시. 규칙에 맞지 않으면 계산하지 않고 거부."""
    pw = _nfc(pw)
    if not PW_MIN <= len(pw) <= PW_MAX:
        raise AuthError("invalid", f"비밀번호는 {PW_MIN}~{PW_MAX}자로 정하세요")
    if pw.lower() == username.lower():
        raise AuthError("invalid", "아이디와 같은 비밀번호는 쓸 수 없습니다")
    return _hash(pw)


# ---------------------------------------------------------------- 값
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ts(t: datetime) -> str:
    """DB 의 시각 — 길이가 같은 UTC 글자라 글자 그대로 앞뒤를 비교함."""
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _token_hash(token) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest() if isinstance(token, str) else ""


def _user(r) -> dict:
    """밖으로 주는 사용자 — 비밀번호 해시 · 틀린 횟수는 뺌."""
    return {**{k: r[k] for k in ("id", "username", "name", "role", "state")}, "must_change": bool(r["must_change"])}


def _label(r) -> str:
    return f"{r['name']} ({r['username']})"


class Auth:
    def __init__(self, db, *, idle_hours=12, max_fail=5, lock_minutes=10, clock=_utcnow):
        """db: PostgresDB · clock: 지금 시각 (시간대가 있는 datetime) 을 주는 함수."""
        self.db, self._clock = db, clock
        self._idle, self._max_fail, self._lock_minutes = timedelta(hours=idle_hours), max_fail, lock_minutes
        self._dummy = _hash(secrets.token_urlsafe(16))              # 없는 아이디도 같은 계산을 하게

    # ---- 읽기 (묶음 안에서 부르면 그 묶음으로 읽음) ----
    def _by_name(self, username: str, lock: str = ""):
        return self.db.q1(f"SELECT * FROM users WHERE lower(username)=lower(?){lock}", (username,)) if username else None

    def _same(self, pw, u) -> bool:
        """u 의 비밀번호인지. 어떤 값이 와도 (없는 아이디 · 너무 긴 글자 · 읽을 수 없는 해시) 짧은 글자로 scrypt 를 한 번 함."""
        stored = _parts(u["pw_hash"]) if u else None
        if u and stored is None:
            log.warning("사용자 %s 의 비밀번호 해시를 읽을 수 없음", u["id"])
        pw = _nfc(pw)
        fits = 0 < len(pw) <= PW_MAX
        cost, salt, h = stored or _parts(self._dummy)
        same = hmac.compare_digest(_scrypt(pw if fits else "-", salt, *cost), h)
        return same and fits and stored is not None

    def _rehash(self, u, pw: str) -> None:
        """맞은 비밀번호의 해시를 지금의 세기로 — 옛 세기가 남으면 걸린 시간으로 있는 아이디를 알 수 있음. 못 해도 로그인은 그대로."""
        if _parts(u["pw_hash"])[0] == COST:
            return
        try:
            new = _hash(_nfc(pw))
            with self.db.short_tx() as c:                           # 그사이 바뀐 비밀번호는 덮지 않음
                c.execute("UPDATE users SET pw_hash=? WHERE id=? AND pw_hash=?", (new, u["id"], u["pw_hash"]))
        except Exception as e:
            log.warning("사용자 %s 의 비밀번호 해시를 새로 만들지 못함 (%s)", u["id"], type(e).__name__)

    def _by_id(self, uid):
        r = self.db.q1("SELECT * FROM users WHERE id=?", (uid,))
        if r is None:
            raise AuthError("invalid", "사용자를 찾을 수 없습니다")
        return r

    def _open(self, token):
        """살아 있는 세션과 그 사용자의 줄. 모르는 열쇠 · 지난 것 · 중지된 사용자는 None."""
        return self.db.q1("SELECT u.*, s.last_seen, s.admin_until FROM sessions s JOIN users u ON u.id=s.user_id "
                          "WHERE s.token_hash=? AND s.expires_at>? AND u.state='on'", (_token_hash(token), _ts(self._clock())))

    def _admin(self, by) -> dict:
        """by 가 지금도 관리자인지. 돌려줌: 이력에 적을 사람."""
        if by is SYSTEM:
            return {"id": None, "username": "", "name": "서버"}
        r = self.db.q1("SELECT * FROM users WHERE id=? AND role='admin' AND state='on'", (by.get("id"),)) if isinstance(by, dict) else None
        if r is None:
            raise AuthError("forbidden", "관리자만 할 수 있습니다")
        return r

    # ---- 쓰기 (저장 묶음 안에서) ----
    def _audit(self, c, user, action: str, label: str, *, uid=None, detail=None, ip=None) -> None:
        """_Conn.audit 에 접속 주소를 더한 것. uid: 바뀐 사용자."""
        u = user or {"id": None, "username": None, "name": None}
        c.execute("INSERT INTO audit(ts,user_id,username,name,action,coll,rec_id,label,detail,ip) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (_ts(self._clock()), u["id"], u["username"], u["name"], action, "users" if uid else None, str(uid) if uid else None, label,
                   json.dumps(detail, ensure_ascii=False) if detail else None, ip))

    def _judge(self, c, u, same: bool, label: str, ip=None) -> bool:
        """비밀번호를 한 번 넣은 결과 — 틀린 횟수를 세고 이력에 남김. 거부여도 묶음은 저장해야 함 (부른 쪽이 묶음 밖에서 오류를 냄).
        잠긴 동안은 맞아도 거부하고, 잠긴 시간을 늘리지 않음."""
        now = self._clock()
        if u["locked_until"] and u["locked_until"] > _ts(now):
            why = "잠긴 동안의 시도"
        elif not same:
            n, until, why = u["fail_count"] + 1, None, "비밀번호가 틀림"
            if n >= self._max_fail:
                why = f"비밀번호를 {n}번 틀려 {self._lock_minutes}분 잠김"
                n, until = 0, _ts(now + timedelta(minutes=self._lock_minutes))
            c.execute("UPDATE users SET fail_count=?, locked_until=? WHERE id=?", (n, until, u["id"]))
        elif u["state"] != "on":
            why = "중지된 계정"
        else:
            c.execute("UPDATE users SET fail_count=0, locked_until=NULL WHERE id=?", (u["id"],))
            return True
        self._audit(c, u, "login.fail", label, detail=why, ip=ip)
        return False

    # ---- 로그인 ----
    def login(self, username: str, password: str, ip: str) -> tuple[str, dict]:
        """(로그인 열쇠, 사용자). 실패는 모두 같은 AuthError('login')."""
        username = _username(username)
        while True:
            token = None
            u = self._by_name(username)
            same = self._same(password, u)
            with self.db.short_tx() as c:
                now_u = self._by_name(username, ROW_LOCK)
                if now_u and (u is None or u["pw_hash"] != now_u["pw_hash"]):
                    continue                                        # 확인하는 사이 비밀번호가 바뀜 — 새 것으로 다시
                if now_u is None:                                   # 적은 글자는 남기지 않음 (아이디 칸에 비밀번호를 넣기도 함)
                    self._audit(c, None, "login.fail", "없는 아이디", ip=ip)
                elif self._judge(c, now_u, same, now_u["username"], ip):
                    token, now = secrets.token_urlsafe(32), self._clock()
                    c.execute("DELETE FROM sessions WHERE token_hash IN "      # 다른 묶음이 쥔 줄은 다음 로그인이 치움
                              "(SELECT token_hash FROM sessions WHERE expires_at<=? FOR UPDATE SKIP LOCKED)", (_ts(now),))
                    c.execute("INSERT INTO sessions(token_hash,user_id,created_at,last_seen,expires_at) VALUES(?,?,?,?,?)",
                              (_token_hash(token), now_u["id"], _ts(now), _ts(now), _ts(now + self._idle)))
                    self._audit(c, now_u, "login", now_u["username"], ip=ip)
            if token is None:
                raise AuthError("login", LOGIN_FAILED)
            self._rehash(now_u, password)
            return token, _user(now_u)

    def session(self, token: str, idle: bool = False) -> dict | None:
        """이 열쇠의 지금 사용자. 쓸 때마다 idle_hours 가 다시 시작됨 (idle: 사람이 한 것이 아님 — 늘리지 않음). 진행 중인 저장을 기다리지 않음."""
        r = self._open(token)
        if r is None:
            return None
        now = self._clock()
        if not idle and r["last_seen"] <= _ts(now - TOUCH):
            with self.db.short_tx() as c:                           # 저장이 그 줄을 쥐고 있으면 (중지 · 비밀번호 바꾸기) 건너뜀 — 다음 요청이 적음
                c.execute("UPDATE sessions SET last_seen=?, expires_at=? WHERE token_hash="
                          "(SELECT token_hash FROM sessions WHERE token_hash=? FOR UPDATE SKIP LOCKED)",
                          (_ts(now), _ts(now + self._idle), _token_hash(token)))
        return _user(r)

    def logout(self, token: str) -> None:
        with self.db.short_tx() as c:                               # 긴 저장 중에도 바로 끝나게
            u = self._open(token)
            gone = c.execute("DELETE FROM sessions WHERE token_hash=? RETURNING 1 x", (_token_hash(token),)).fetchone()
            if u and gone:                                          # 한꺼번에 와도 이력은 한 줄
                self._audit(c, u, "logout", u["username"])

    # ---- 로그인한 사용자가 비밀번호를 다시 넣는 일 ----
    def _confirm(self, token, password, who, label: str, done) -> None:
        """who(): 이 일을 할 수 있는 지금의 사용자 (아니면 AuthError) · done(c, u): 맞으면 같은 묶음에서 할 일."""
        while True:
            u = who()
            same = self._same(password, u)
            with self.db.tx() as c:
                c.execute(f"SELECT 1 FROM users WHERE id=?{ROW_LOCK}", (u["id"],))        # 로그인과 겹쳐도 틀린 횟수가 빠지지 않게
                now_u = who()
                if now_u["pw_hash"] != u["pw_hash"]:
                    continue
                if self._judge(c, now_u, same, label):
                    done(c, now_u)
                    return
            raise AuthError("invalid", WRONG)

    def change_password(self, user: dict, old: str, new: str, token: str) -> None:
        """내 비밀번호. 이 세션만 남기고 그 사람의 다른 세션은 끝냄."""
        def who():
            u = self._open(token)
            if u is None or u["id"] != user["id"]:
                raise AuthError("login", NO_SESSION)
            return u

        def done(c, u):
            c.execute("UPDATE users SET pw_hash=?, must_change=0, updated_at=? WHERE id=?", (new_hash, _ts(self._clock()), u["id"]))
            c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (u["id"], _token_hash(token)))
            self._audit(c, u, "user.change_password", _label(u), uid=u["id"])
        username = who()["username"]
        if _nfc(old) == _nfc(new):
            raise AuthError("invalid", "지금과 다른 비밀번호를 정하세요")
        new_hash = _new_hash(new, username)
        self._confirm(token, old, who, "비밀번호 바꾸기", done)

    def unlock(self, token: str, password: str) -> None:
        """관리자 화면을 이 세션에만 10분 열기."""
        def who():
            u = self._open(token)
            if u is None:
                raise AuthError("login", NO_SESSION)
            return self._admin(u)

        def done(c, u):
            c.execute("UPDATE sessions SET admin_until=? WHERE token_hash=?", (_ts(self._clock() + UNLOCK), _token_hash(token)))
            self._audit(c, u, "login", "관리자 화면")
        self._confirm(token, password, who, "관리자 화면", done)

    def is_unlocked(self, token: str) -> bool:
        r = self._open(token)
        return bool(r and r["role"] == "admin" and r["admin_until"] and r["admin_until"] > _ts(self._clock()))

    # ---- 사용자 (관리자) — by: session 이 준 사용자, 또는 SYSTEM ----
    def list_users(self) -> list[dict]:
        return [_user(r) for r in self.db.q("SELECT * FROM users ORDER BY state DESC, name, id")]      # 쓰는 사람 (on) 먼저

    def create_user(self, by, username: str, name: str, role: str, password: str) -> dict:
        """새 사용자. 첫 로그인 때 비밀번호를 바꿔야 함 (must_change)."""
        self._admin(by)
        username, name, role = _username(username), _name(name), _role(role)
        if not username:
            raise AuthError("invalid", "아이디는 한글 · 영문 · 숫자 · . _ - 로 2~40자")
        pw_hash = _new_hash(password, username)
        with self.db.tx() as c:
            me = self._admin(by)
            if self._by_name(username):
                raise AuthError("invalid", "이미 있는 아이디입니다")
            t = _ts(self._clock())
            r = c.execute("INSERT INTO users(username,name,role,pw_hash,created_at,updated_at) VALUES(?,?,?,?,?,?) RETURNING *",
                          (username, name, role, pw_hash, t, t)).fetchone()
            self._audit(c, me, "user.create", _label(r), uid=r["id"], detail={"role": role})
        return _user(r)

    def _same_db(self, db_id: str | None) -> None:
        """uid 를 읽은 DB 가 지금 DB 인지 — 되살린 DB 에서는 같은 번호가 다른 사람일 수 있음. 묶음 안에서. None: 보지 않음."""
        if db_id is not None and db_id != self.db.db_id():
            raise AuthError("other_db", "서버의 데이터가 다른 것으로 바뀌어 고치지 않았습니다 — 새로 읽은 사용자 목록에서 다시 하세요")

    def update_user(self, by, uid: int, name: str | None, role: str | None, active: bool | None, db_id: str | None = None) -> dict:
        """None 은 그대로 둠. 중지하면 그 사람의 세션이 모두 끝남. 쓸 수 있는 관리자가 한 명은 남아야 함."""
        if active is not None and not isinstance(active, bool):
            raise AuthError("invalid", "사용 여부를 확인하세요")
        want = {"name": None if name is None else _name(name), "role": None if role is None else _role(role),
                "state": None if active is None else "on" if active else "off"}
        with self.db.tx() as c:
            me = self._admin(by)
            self._same_db(db_id)
            old = self._by_id(uid)
            ch = {k: [old[k], v] for k, v in want.items() if v is not None and v != old[k]}
            if not ch:
                return _user(old)
            new = {**old, **{k: v for k, (_, v) in ch.items()}}
            c.execute("UPDATE users SET name=?, role=?, state=?, updated_at=? WHERE id=?",
                      (new["name"], new["role"], new["state"], _ts(self._clock()), uid))
            if (old["role"], old["state"]) == ("admin", "on") and not self.db.q1("SELECT 1 x FROM users WHERE role='admin' AND state='on'"):
                raise AuthError("invalid", "관리자가 한 명은 있어야 합니다")        # 묶음이 취소되어 원래대로
            if "role" in ch:                                        # 관리자에서 뺐다가 곧 다시 넣어도 비밀번호를 다시 묻게
                c.execute("UPDATE sessions SET admin_until=NULL WHERE user_id=?", (uid,))
            if new["state"] != "on":
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            self._audit(c, me, "user.update", _label(new), uid=uid, detail=ch)
        return _user(new)

    def reset_password(self, by, uid: int, password: str, db_id: str | None = None) -> None:
        """관리자가 정한 비밀번호 — 잠긴 것을 풀고, 그 사람의 세션을 모두 끝내고, 다음 로그인 때 바꾸게 함."""
        self._admin(by)
        self._same_db(db_id)
        pw_hash = _new_hash(password, self._by_id(uid)["username"])
        with self.db.tx() as c:
            me = self._admin(by)
            self._same_db(db_id)
            u = self._by_id(uid)
            c.execute("UPDATE users SET pw_hash=?, must_change=1, fail_count=0, locked_until=NULL, updated_at=? WHERE id=?",
                      (pw_hash, _ts(self._clock()), uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            self._audit(c, me, "user.reset_password", _label(u), uid=uid)

    # ---- 저장 ----
    def load_user(self, c, uid) -> dict:
        """Writer.for_server 의 load_user — 저장 묶음 c 안에서 지금의 사용자. 모르는 uid 는 저장이 거부되는 값."""
        r = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        return _user(r) if r else {**NOBODY, "state": "off", "must_change": False}
