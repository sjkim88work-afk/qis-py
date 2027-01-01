"""PostgreSQL 저장소 — qis.write.Writer.for_server 가 쓰는 DB. 서버에 하나를 만들어 여러 스레드가 함께 씀.

· tx(): 저장 묶음. DB 잠금 (advisory lock) 을 쥐어 여러 스레드 · 여러 서버의 저장이 한 번에 하나씩 됨
· read_tx(): 한 시점의 내용을 읽는 묶음. 저장을 기다리지도 막지도 않음
· short_tx(): 로그인 · 로그아웃과 세션 시각만 적는 짧은 묶음. 저장 잠금과 상관없음
· 묶음은 연 스레드의 것: 그 안에서 부른 q · q1 · get_meta · seq 는 그 묶음의 연결로 읽음 (저장 전의 내용도 보임).
  다른 스레드는 다른 연결로 저장된 내용만 읽음
· 저장 잠금은 정한 시간까지만 기다림. 말없이 끊기거나 멈춘 저장은 DB 서버가 끝내고 잠금을 놓음.
  이 서버가 알아챈 끊긴 저장은 다음 저장이 잠금을 기다리기 전에 바로 끝냄
· 쉬는 사이 끊긴 연결은 다음에 쓸 때 새로 엶. 묶음 안에서 실패한 문장은 다시 하지 않음
· SQL 은 SQLite 처럼 ? 로 적은 것을 여기서 바꿔 보냄
· 이 DB 의 번호 (db_id): 되살리기 · 옮기기로 바뀜 — 클라이언트가 옛 DB 에서 읽은 기록을 버리게
· DB 주소 · 비밀번호는 오류 글 · 로그 · repr 에 나오지 않음
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.pq import Conninfo, TransactionStatus
from psycopg.rows import dict_row

from qis.write.relational import REL_VERSION
from qis.write.writer import _Conn, now

from .schema import DB_ID, NOT_IN_BACKUP, SCHEMA, VERSION

log = logging.getLogger("qis.server.pg")
LOCK_KEY = 0x514953            # 'QIS' — 저장 묶음의 DB 잠금 번호 (스키마마다 따로)
BACKUP_KEY = LOCK_KEY + 1      # 백업의 잠금 번호 — 백업은 한 번에 하나 (명령과 서버가 함께 해도)
KEEP_IDLE = 8                  # 쉬는 연결을 이만큼까지 남겨 둠
# 주소에 따로 적지 않았으면: 말없이 끊긴 연결을 몇 시간씩 기다리지 않게
CONNECT = {"connect_timeout": 10, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3, "tcp_user_timeout": 30000}
# 같은 것을 DB 서버 쪽에도: 클라이언트가 사라진 저장이 잠금을 쥔 채 남지 않게
SERVER_SIDE = "-c tcp_keepalives_idle=30 -c tcp_keepalives_interval=10 -c tcp_keepalives_count=3 -c idle_in_transaction_session_timeout={}"


class DBError(Exception):
    """DB 를 쓸 수 없음 — 글을 그대로 보여도 됨 (주소 · 비밀번호 없음)."""


class Unreachable(DBError):
    """DB 서버가 아직 켜지지 않았을 수 있음 — 기다렸다 다시 해 볼 만함."""


class Stopped(Exception):
    """하던 백업을 그만둠 (서버를 멈추는 중)."""


BUSY = "다른 저장이 너무 오래 걸려 저장하지 않았습니다 — 잠시 뒤 다시 하세요"

# ---------------------------------------------------------------- SQL 옮기기
_LIKE = re.compile(r"\bLIKE\s+(?:'(?:[^']|'')*'|lower\(\?\)|\?)(?!'|\s*ESCAPE\b)", re.I)
_MARK = re.compile(r"'(?:[^']|'')*'|\?|%")


def _pg(sql: str) -> str:
    """SQLite 식 SQL → psycopg 식. ? 는 값 자리로, % 는 글자 그대로 (따옴표 안의 ? 는 글자).
    LIKE 의 \\ 는 SQLite 처럼 그냥 글자 (PostgreSQL 은 다음 글자를 감싸는 표시로 봄)."""
    sql = _LIKE.sub(lambda m: m[0] + " ESCAPE ''", sql)
    return _MARK.sub(lambda m: "%s" if m[0] == "?" else m[0].replace("%", "%%"), sql)


def _arg(v):
    return v.replace("\0", "") if isinstance(v, str) else v       # PostgreSQL 의 글자에는 NUL 을 둘 수 없음 (기록 원본에는 \u0000 으로 남음)


class _Tx:
    """묶음이 넘겨주는 c — c.execute(sql, args).fetchone() · .fetchall(), 줄은 r["열이름"]. 묶음이 끝나면 쓸 수 없음."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql: str, args=()):
        if self._conn is None:
            raise RuntimeError("이미 끝난 묶음입니다")
        return self._conn.execute(_pg(sql), tuple(_arg(v) for v in args))


# ---------------------------------------------------------------- 연결
def _why(e: Exception) -> tuple[str, bool]:
    """연결하지 못한 까닭 — libpq 의 글에는 주소가 들어 있어 (틀리게 적은 주소면 비밀번호 조각까지) 그대로 쓰지 않음.
    → (까닭, 기다리면 될 수 있는지)."""
    s = str(e)
    for part, why, later in (("authentication failed", "사용자 이름이나 비밀번호가 맞지 않음", False), ("does not exist", "그런 DB 나 사용자가 없음", False),
                             ("starting up", "DB 서버가 켜지는 중", True), ("shutting down", "DB 서버가 꺼지는 중", True),
                             ("too many", "DB 의 연결 수가 가득 참", False), ("refused", "DB 서버가 꺼져 있거나 주소 · 포트가 다름", True),
                             ("timeout", "DB 서버가 답하지 않음", True), ("resolve", "DB 서버의 이름을 찾을 수 없음", True)):
        if part in s:
            return why, later
    return "주소를 확인하세요", False


def _open(url: str, idle_limit: float):
    why, later = "", False
    try:
        opt = {**CONNECT, **conninfo_to_dict(url), "client_encoding": "utf8"}
        given = opt.get("options") or os.environ.get("PGOPTIONS", "")         # 주소의 것을 뒤에 — 같은 항목이면 주소가 이김
        opt["options"] = f"{SERVER_SIDE.format(int(idle_limit * 1000))} {given}"
        conn = psycopg.connect(**opt, autocommit=True, row_factory=dict_row)
        r = conn.execute("SELECT pid, backend_start::text t FROM pg_stat_activity WHERE pid=pg_backend_pid()").fetchone()
        conn.qis_session = (r["pid"], r["t"])                     # 끊긴 뒤에 DB 서버 쪽 연결을 가려낼 값 (번호는 다시 쓰이므로 시작 시각까지)
        return conn
    except Exception as e:
        why, later = _why(e)
    raise (Unreachable if later else DBError)(f"PostgreSQL 에 연결할 수 없습니다 — {why}")        # except 밖에서: 원래 오류 (주소가 든 글) 를 달고 가지 않게


NO_WRITE = "백업 파일에 쓰지 못함 (디스크 공간 · 폴더 권한을 확인하세요)"


def _dump_why(said: str, code: int) -> str:
    """pg_dump 가 실패한 까닭 — 그 글에는 주소 · 사용자 · DB 이름이 들어 있어 옮기지 않음."""
    for parts, why in ((("version mismatch",), "pg_dump 와 DB 서버의 판이 다름 (DB 서버와 같거나 더 새 판의 pg_dump 가 필요)"),
                       (("connection to server", "could not connect", "could not translate"), "DB 서버에 접속하지 못함"),
                       (("No space left", "could not open output file", "could not write", "could not close", "could not fsync"), NO_WRITE)):
        if any(p in said for p in parts):
            return why
    return f"pg_dump 가 실패함 (종료 코드 {code})"


def pg_program(name: str) -> str:
    """PostgreSQL 프로그램 (pg_dump 등) 의 위치 — 환경변수 QIS_PG_BIN 의 폴더, 없으면 PATH."""
    exe = shutil.which(name, path=os.environ.get("QIS_PG_BIN") or None)
    if not exe:
        raise DBError(f"{name} 를 찾을 수 없습니다 — PostgreSQL 클라이언트 도구를 설치하거나, 그 폴더를 환경변수 QIS_PG_BIN 에 적으세요")
    return exe


class PostgresDB:
    """_Conn (qis/write/writer.py) 과 같은 메서드 + read_tx · backup_to."""

    # 두 DB 에서 같은 SQL — 그대로 씀
    get_meta, seq, next_seq, audit = _Conn.get_meta, _Conn.seq, _Conn.next_seq, _Conn.audit

    def __init__(self, url: str, *, lock_wait: float = 30, idle_limit: float = 120, dump_limit: float = 1800):
        """lock_wait: 저장 잠금을 기다리는 시간 · idle_limit: 묶음을 연 채 아무 말이 없으면 DB 서버가 끝내는 시간 ·
        dump_limit: 백업 한 번의 시간 (모두 초)."""
        self._lock_wait, self._dump_limit = lock_wait, dump_limit
        self._recover_wait = idle_limit + 30                      # 끊긴 저장을 DB 서버가 끝낼 때까지보다 길게
        self._connect = lambda: _open(url, idle_limit)                  # 주소는 속성에 두지 않음 (vars · repr 에 보이지 않게)
        self._env = lambda: _libpq_env(url)
        self._local = threading.local()                           # .c: 이 스레드가 연 묶음
        self._save = threading.Lock()                             # 이 서버 안의 저장 차례 — 기다리는 스레드가 연결까지 차지하지 않게
        self._mu = threading.Lock()                               # _idle · _lost · _closed
        self._idle: list = []
        self._lost: list = []                                     # 저장하다 끊긴 연결의 qis_session — 잠금을 쥔 채 남아 있을 수 있음
        self._closed = False
        try:
            self._prepare()
        except BaseException:
            self.close()
            raise

    def __repr__(self) -> str:
        return "<PostgresDB>"

    def _prepare(self) -> None:
        """빈 DB 면 표를 만들고, 아니면 판을 확인. 저장 잠금 안이라 두 서버가 함께 켜져도 한 번만 만듦."""
        with self.tx() as c:
            if not self.has_table("meta"):
                c._conn.execute(SCHEMA)                           # 값 없이 보내야 여러 문장을 한 번에 실행
                for kv in (("schema", str(VERSION)), ("seq", "0"), ("rel", REL_VERSION), ("created", now())):
                    c.execute("INSERT INTO meta(k,v) VALUES(?,?)", kv)
            v = self.get_meta("schema")
            if v != str(VERSION):
                newer = (v or "").isdecimal() and int(v) > VERSION
                raise DBError(f"이 DB 는 더 새 판의 QIS 서버가 만든 것입니다 (스키마 {v}) — 서버를 새 판으로 바꾸세요" if newer
                              else f"알 수 없는 판의 DB 입니다 (스키마 {v}, 필요한 판 {VERSION})")
            if not self.has_table("db_id"):                       # 이 표가 없던 때의 DB
                c.execute(DB_ID)
            if self.q1("SELECT 1 x FROM db_id") is None:          # 새 DB · 백업에서 되살린 DB
                self.new_id(c)

    def db_id(self) -> str:
        """이 DB 의 번호. 묶음 안에서는 그 시점의 것."""
        return self.q1("SELECT id FROM db_id")["id"]

    @staticmethod
    def new_id(c) -> None:
        """내용이 통째로 바뀜 → 새 번호. 묶음 (c) 안에서."""
        c.execute("DELETE FROM db_id")
        c.execute("INSERT INTO db_id(one,id) VALUES(1,?)", (uuid.uuid4().hex,))

    # ---- 연결 돌려쓰기 ----
    def _take(self):
        """쉬는 연결 하나. 쉬는 사이 끊긴 것은 버리고, 없으면 새로 엶."""
        while True:
            with self._mu:
                if self._closed:
                    raise DBError("이미 닫은 DB 입니다")
                conn = self._idle.pop() if self._idle else None
            if conn is None:
                return self._connect()
            try:
                conn.execute("SELECT 1")
                return conn
            except psycopg.Error:
                conn.close()

    def _give(self, conn) -> None:
        with self._mu:
            if not self._closed and len(self._idle) < KEEP_IDLE and conn.info.transaction_status == TransactionStatus.IDLE:
                self._idle.append(conn)
                return
        conn.close()

    # ---- 묶음 ----
    @contextmanager
    def _bundle(self, begin: str, lock_until: float | None = None):
        conn = self._take()
        c = _Tx(conn)
        try:
            if lock_until is not None:
                self._end_lost(conn)
            conn.execute(begin)
            try:
                if lock_until is not None:
                    self._lock(conn, lock_until)
                self._local.c = c
                yield c
                if conn.info.transaction_status == TransactionStatus.INERROR:       # 이때의 COMMIT 은 오류 없이 취소됨
                    raise DBError("묶음 안의 문장이 실패해 저장하지 않았습니다")
                conn.execute("COMMIT")
            except BaseException:
                if not conn.closed:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:                             # 처음 까닭을 가리지 않게. 연결은 아래에서 버림
                        log.warning("ROLLBACK 실패 — 연결을 버림")
                raise
        finally:
            self._local.c = c._conn = None
            if lock_until is not None and conn.info.transaction_status != TransactionStatus.IDLE:
                with self._mu:
                    self._lost.append(conn.qis_session)
            self._give(conn)

    def _end_lost(self, conn) -> None:
        """저장하다 끊긴 우리 연결이 DB 서버에 남아 있으면 끝냄 — 잠금을 놓게. 못 해도 저장은 그대로 이어감 (잠금을 기다림)."""
        with self._mu:
            lost, self._lost = self._lost, []
        for pid, started in lost:
            try:
                conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid=%s AND backend_start=%s::timestamptz", (pid, started))
            except psycopg.Error as e:
                log.warning("끊긴 저장의 연결을 끝내지 못함 (%s)", type(e).__name__)

    @staticmethod
    def _lock(conn, until: float) -> None:
        """DB 의 저장 잠금 — until (time.monotonic) 까지만 기다림. 묶음 안의 다른 문장의 제한은 그대로."""
        conn.execute("SELECT set_config('lock_timeout', %s, true)", (f"{max(1, int((until - time.monotonic()) * 1000))}ms",))      # 0 은 '끝없이' 라 1 부터
        try:
            conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(COALESCE(current_schema(), '')))", (LOCK_KEY,))
        except psycopg.errors.LockNotAvailable:
            raise DBError(BUSY) from None
        conn.execute("SET LOCAL lock_timeout TO DEFAULT")         # 연결할 때의 값으로

    def _no_nesting(self) -> None:
        if getattr(self._local, "c", None) is not None:
            raise RuntimeError("묶음 안에서 다시 묶음을 열 수 없습니다")

    @contextmanager
    def tx(self, *, recover: bool = False):
        """저장 묶음: 모두 저장되거나 모두 취소. 저장 잠금은 묶음이 끝날 때까지 쥠.
        잠금을 lock_wait 안에 얻지 못하면 묶음을 시작하지 않고 DBError.
        recover: 실패한 저장을 되돌리는 묶음 — 끊긴 저장이 끝날 때까지 더 오래 기다림.
        나가다가 (COMMIT) 연결이 끊긴 오류면 저장됐을 수도 있음."""
        self._no_nesting()
        wait = self._recover_wait if recover else self._lock_wait
        until = time.monotonic() + wait                           # 두 잠금을 합친 시간
        if not self._save.acquire(timeout=wait):
            raise DBError(BUSY)
        try:
            # READ COMMITTED: 잠금을 기다린 뒤의 문장이 앞 저장을 보게 (DB 의 기본값이 달라도)
            with self._bundle("BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE", until) as c:
                yield c
        finally:
            self._save.release()

    @contextmanager
    def short_tx(self):
        """짧은 쓰기 묶음: 저장 잠금을 쥐지도 기다리지도 않음. 로그인 · 로그아웃 (세션 · 틀린 횟수 · 그 이력) 에만 씀 — 기록 · 첨부 · 사용자 관리는 tx 로."""
        self._no_nesting()
        with self._bundle("BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE") as c:
            yield c

    @contextmanager
    def read_tx(self):
        """읽기 묶음: 처음 읽은 때의 내용만 보임 (순번과 기록이 어긋나지 않게). 쓰기는 거부됨."""
        self._no_nesting()
        with self._bundle("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY") as c:
            yield c

    # ---- 읽기: 묶음 안이면 그 연결로, 밖이면 저장된 내용 ----
    def _read(self, sql: str, args, fetch: str):
        c = getattr(self._local, "c", None)
        if c is not None:
            return getattr(c.execute(sql, args), fetch)()
        conn = self._take()
        try:
            return getattr(_Tx(conn).execute(sql, args), fetch)()
        finally:
            self._give(conn)

    def q(self, sql: str, args=()) -> list:
        return self._read(sql, args, "fetchall")

    def q1(self, sql: str, args=()):
        return self._read(sql, args, "fetchone")

    def has_table(self, name: str) -> bool:
        return self.q1("SELECT 1 x FROM pg_tables WHERE schemaname=current_schema() AND tablename=?", (name,)) is not None

    def json_text(self, col: str, key: str) -> str:
        """JSON 열의 글자 항목 하나를 꺼내는 SQL."""
        for s in (col, key):
            if not re.fullmatch(r"[A-Za-z0-9_]+", s):
                raise ValueError("허용되지 않는 이름")
        return f"qis_json_text({col},'{key}')"

    # ---- 백업 ----
    @contextmanager
    def alone(self, *keys: int):
        """keys 의 잠금을 모두 쥔 연결 하나 (끝나면 닫음 — 잠금도 놓임). 하나라도 다른 곳이 쥐고 있으면 기다리지 않고 None.
        오래 아무 말이 없어도 DB 서버가 끊지 않음."""
        conn = self._connect()
        try:
            conn.execute("SELECT set_config('idle_in_transaction_session_timeout', '0', false)")
            ok = all(conn.execute("SELECT pg_try_advisory_lock(%s, hashtext(COALESCE(current_schema(), ''))) ok", (k,)).fetchone()["ok"] for k in keys)
            yield conn if ok else None
        finally:
            if conn.info.transaction_status != TransactionStatus.UNKNOWN:           # 닫기만 하면 DB 서버가 알아챌 때까지 잠금이 남음
                conn.rollback()
                conn.execute("SELECT pg_advisory_unlock_all()")
            conn.close()

    def backing_up(self) -> bool:
        """지금 어디선가 (이 서버 · 명령) 백업하는 중인지."""
        return self.q1("SELECT 1 x FROM pg_locks WHERE locktype='advisory' AND granted AND database=(SELECT oid FROM pg_database WHERE "
                       "datname=current_database()) AND CAST(classid AS bigint)=? AND CAST(objid AS bigint)="
                       "(CAST(hashtext(COALESCE(current_schema(), '')) AS bigint) & 4294967295)", (BACKUP_KEY,)) is not None

    def run_tool(self, cmd: list, stop=None) -> tuple[int | None, str]:
        """PostgreSQL 프로그램을 이 DB 로 돌림 → (종료 코드, 그 프로그램의 글). 시간을 넘기면 (None, ""). 주소 · 비밀번호는 환경변수로만 줌.
        stop (threading.Event) 이 켜지면 그 프로그램을 끝내고 Stopped."""
        until = time.monotonic() + self._dump_limit
        with subprocess.Popen(cmd, env={**os.environ, **self._env(), "LC_ALL": "C"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True, errors="replace") as p:
            try:
                while True:
                    try:
                        said = p.communicate(timeout=0.5)[1]
                        return p.returncode, said
                    except subprocess.TimeoutExpired:
                        if stop is not None and stop.is_set():
                            raise Stopped from None
                        if time.monotonic() > until:
                            return None, ""
            finally:
                p.kill()                                          # 이미 끝났으면 아무 일도 없음

    def backup_to(self, dest: Path, snapshot: str = "", stop=None) -> None:
        """쓰는 중에도 한 시점의 사본을 dest 에 (pg_dump 의 custom 형식 — 되살리기는 pg_restore). 다 만든 뒤에 이름을 바꿔 놓음.
        snapshot: 이 시점 (pg_export_snapshot) 의 내용으로. 실패하면 DBError — 예전 dest 는 그대로, 만들다 만 파일은 지움."""
        dest = Path(dest)
        exe = pg_program("pg_dump")
        schema = self.q1("SELECT current_schema() s")["s"]
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.tmp")
        cmd = [exe, "--format=custom", "--no-owner", "--no-privileges", "--no-password", "--file", str(tmp)]
        cmd += [f'--exclude-table-data="{schema}"."{t}"' for t in NOT_IN_BACKUP]
        if schema != "public":
            cmd += ["--schema", schema]
        if snapshot:
            cmd += ["--snapshot", snapshot]
        why = ""
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            code, said = self.run_tool(cmd, stop)
            if code is None:
                why = f"{self._dump_limit / 60:g}분 안에 끝나지 않음"
            elif code:
                log.warning("pg_dump 실패 (종료 코드 %s)", code)
                why = _dump_why(said, code)
            else:
                os.replace(tmp, dest)
        except OSError:
            why = NO_WRITE
        finally:
            if tmp.parent.is_dir():
                tmp.unlink(missing_ok=True)
        if why:                                                   # except 밖에서: 원래 오류를 달고 가지 않게
            raise DBError(f"백업하지 못했습니다 — {why}")

    def close(self) -> None:
        """쉬는 연결을 닫음. 쓰는 중인 연결은 그 일이 끝날 때 닫힘."""
        with self._mu:
            self._closed = True
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()


def _libpq_env(url: str) -> dict:
    """주소의 항목 → libpq 환경변수 (PGHOST · PGPASSWORD …) — 명령줄에는 아무것도 보이지 않게."""
    return {o.envvar.decode(): o.val.decode() for o in Conninfo.parse(url.encode()) if o.envvar and o.val}
