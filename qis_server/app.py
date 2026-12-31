"""서버 API 의 틀 — create_app(db, data_dir, cfg). 주소마다 하는 일은 routes.py.

· 확인 순서: 프로그램의 판 (X-QIS-Api) → 로그인 (X-QIS-Idle: 저절로 묻는 것이라 로그인을 늘리지 않음) → 비밀번호를 바꿔야 함 → 권한 → 관리자 화면. 모두 지난 뒤에야 본문을 읽고,
  받는 사이 끝난 로그인으로 일하지 않게 다 받은 뒤 한 번 더 확인
· 저장의 본문은 메모리의 자리 (Room) 를 잡은 뒤에야 받고, 저장이 끝나면 돌려줌
· 오래 걸리는 일 (DB · 파일 · 비밀번호 계산 · JSON · 압축) 은 모두 작업 스레드에서. 스레드 묶음이 일마다 따로라
  멈춘 저장이 아무리 많아도 확인 · 읽기 · 로그인은 답함
· 오류의 답은 늘 {error, message}. 예외의 글 · SQL · 주소는 답에도 로그에도 넣지 않음 (로그에는 종류와 난 자리만)
· 같은 저장 (request_id) 이 다시 오면 다시 하지 않고 앞의 답을 줌
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import math
import re
import threading
import time
import traceback
import zlib
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import psycopg
from fastapi import FastAPI, Request, Response
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from qis.write.attach import AttachRefused

from . import API
from . import routes as R
from .auth import NO_SESSION, Auth, AuthError
from .backup import Backups
from .pg import BUSY, DBError
from .routes import Refuse, Req

log = logging.getLogger("qis.server")
POOLS = {"health": 2, "read": 16, "bulk": 4, "login": 8, "account": 8, "save": 16, "answer": 2}      # 스레드 묶음 → 한꺼번에 도는 수. bulk: 큰 답 (메모리) · answer: 저장의 답을 압축
QUEUE_WAIT = 30                 # 차례를 이보다 오래 기다린 일은 하지 않음 (초)
SMALL_SAVE = 4 * R.MB           # 이보다 작은 저장은 자리를 따로 씀 — 큰 저장 뒤에서 기다리지 않게
SMALL_ROOM = 16 * R.MB          # 작은 저장들이 함께 쓰는 자리. 큰 저장들의 자리는 가장 큰 저장 하나만큼 (R.LARGE)
ROOM_WAIT = 30                  # 자리를 기다리는 시간 (초)
BODY_IDLE = 30                  # 본문이 이만큼 (초) 한 글자도 오지 않으면 그만 받음
BODY_TIME = {R.SMALL: 60, R.LARGE: 300}      # 본문의 상한 → 다 받는 데 주는 시간 (초). 100MB 를 3Mbps 로 보내도 됨
GZIP_MIN = 1024                 # 이보다 큰 답만 압축
GZIP_LEVEL = 1                  # 첨부 (base64) 가 대부분이라 더 올려도 거의 줄지 않고 느려지기만 함
CROWDED = "요청이 몰려 처리하지 못했습니다 — 잠시 뒤 다시 하세요"
NO_DB = "서버가 DB 를 쓸 수 없습니다 — 잠시 뒤 다시 하세요"


# ---------------------------------------------------------------- 오류
def where(e: BaseException | None) -> str:
    """예외의 종류와 난 자리 — 글 (값이 들어 있을 수 있음) 은 뺌."""
    out = []
    while e is not None and len(out) < 4:
        out.append(getattr(e, "_qis_where", None) or _where(e))
        e = e.__cause__ or e.__context__
    return " ← ".join(out)


def _where(e: BaseException) -> str:
    at = " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(traceback.extract_tb(e.__traceback__)[-8:]))
    return f"{type(e).__name__} ({at})"


def forget(e: BaseException) -> None:
    """예외에서 지나온 함수들을 떼어 냄 — 난 자리는 글로 남겨 로그에 씀. 예외는 Future 와 서로 물려 있어, 두면 그 함수들이 쥔
    저장의 본문이 gc 가 돌 때까지 메모리에 남음. (frame.clear() 로는 함수의 closure 가 남음)"""
    seen, todo = set(), [e]
    while todo:
        x = todo.pop()
        if x is not None and id(x) not in seen:
            seen.add(id(x))
            if not isinstance(x, (Refuse, AuthError, AttachRefused)):       # 로그에 적지 않는 것
                x._qis_where = _where(x)
            x.__traceback__ = None
            todo += x.__cause__, x.__context__


class SafeFormatter(logging.Formatter):
    """log.exception 이 적는 것도 종류와 자리만."""

    def format(self, record) -> str:
        record.exc_text = None                  # 다른 formatter 가 적어 둔 것을 쓰지 않게
        return super().format(record)

    def formatException(self, ei) -> str:
        return where(ei[1])


AUTH_STATUS = {"login": 401, "forbidden": 403, "invalid": 400, "busy": 503, "other_db": 409}


def refusal(e: Exception) -> tuple[int, str, str]:
    """예외 → (상태, 코드, 글)."""
    if isinstance(e, Refuse):
        return e.status, e.code, str(e)
    if isinstance(e, AuthError):
        return AUTH_STATUS[e.code], e.code, str(e)
    if isinstance(e, AttachRefused):
        return 400, "attach_refused", str(e)
    if isinstance(e, (DBError, psycopg.Error)):
        if isinstance(e, DBError) and str(e) == BUSY:             # 묶음을 시작하지 않음 — 하지 않은 것이 분명함
            return 503, "busy", BUSY
        log.warning("DB 오류: %s", where(e))
        return 503, "unavailable", NO_DB
    if isinstance(e, HTTPException) and e.status_code == 404:
        return refusal(R.not_found())
    if isinstance(e, HTTPException) and e.status_code == 405:
        return 405, "method_not_allowed", "이 주소에서 할 수 없는 요청입니다"
    log.error("처리하지 못한 오류: %s", where(e))
    return 500, "error", "서버에서 오류가 났습니다 — 관리자에게 말하세요"


# ---------------------------------------------------------------- 답
def dump(v) -> bytes:
    try:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()
    except UnicodeEncodeError:                  # 짝이 없는 글자가 든 옛 기록
        return json.dumps(v, separators=(",", ":")).encode()


def respond(status: int, parts, gz: bool) -> Response:
    """parts: JSON 의 조각들 (bytes). 압축은 조각이 오는 대로 — 큰 답을 통째로 두 벌 들고 있지 않게."""
    head = {"Cache-Control": "no-store", "Vary": "Accept-Encoding"}
    out, size, z = [], 0, None
    for p in parts:
        size += len(p)
        out.append(z.compress(p) if z else p)
        if gz and z is None and size > GZIP_MIN:
            z = zlib.compressobj(GZIP_LEVEL, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
            out = [z.compress(x) for x in out]
            head["Content-Encoding"] = "gzip"
        del p
    if z:
        out.append(z.flush())
    return Response(b"".join(out), status, head, "application/json")


def takes_gzip(request: Request) -> bool:
    return any(re.fullmatch(r"\s*gzip\s*(;\s*q=(1(\.0*)?|0?\.\d*[1-9]\d*)\s*)?", x) for x in request.headers.get("accept-encoding", "").split(","))


# ---------------------------------------------------------------- 기억하는 것
class Tries:
    """주소마다 최근 로그인 실패 — 많으면 비밀번호를 보기도 전에 거부. 성공은 세지 않음."""

    def __init__(self, limit: int = 20, within: float = 600, keep: int = 4096):
        self.limit, self.within, self.keep, self.clock = limit, within, keep, time.monotonic
        self.at: OrderedDict[str, deque] = OrderedDict()        # 주소 → 실패한 때. 오래 조용한 주소부터 버림
        self._mu = threading.Lock()

    def check(self, ip: str) -> None:
        with self._mu:
            q = self.at.get(ip) or ()
            while q and q[0] <= self.clock() - self.within:
                q.popleft()
            if len(q) >= self.limit:
                raise Refuse(429, "too_many", "이 PC 에서 로그인을 너무 많이 틀렸습니다 — 10분 뒤 다시 하세요")

    def failed(self, ip: str) -> None:
        with self._mu:
            self.at.setdefault(ip, deque(maxlen=self.limit)).append(self.clock())
            self.at.move_to_end(ip)
            while len(self.at) > self.keep:
                self.at.popitem(last=False)


class Room:
    """본문들이 함께 쓰는 메모리 (바이트). 하나가 쓸 만큼을 받기 전에 한 번에 잡으므로 서로 반씩 쥐고 기다리는 일이 없고,
    온 차례대로 들어가므로 큰 것이 작은 것에 계속 밀리지 않음."""

    def __init__(self, total: int):
        self.total, self.used = total, 0
        self._line: deque = deque()             # (바이트, Future) — 기다리는 차례
        self._mu = threading.Lock()

    def take(self, n: int) -> Future:
        """자리를 잡으면 끝나는 Future. n 은 total 까지."""
        fut = Future()
        with self._mu:
            self._line.append((n, fut))
        self.free(0)
        return fut

    def free(self, n: int) -> None:
        ready = []
        with self._mu:
            self.used -= n
            while self._line and self.used + self._line[0][0] <= self.total:
                n, fut = self._line.popleft()
                self.used += n
                ready.append(fut)
        for fut in ready:
            fut.set_result(None)

    def leave(self, n: int, fut: Future) -> None:
        """그만 기다림. 그사이 자리를 받았으면 돌려줌."""
        with self._mu:
            waiting = (n, fut) in self._line
            if waiting:
                self._line.remove((n, fut))
        self.free(0 if waiting else n)


class Hold:
    """저장 하나가 잡은 자리 — 여러 번 불러도 한 번만 돌려줌. job: 읽은 저장 (본문을 쥠) — 맡기기 전에 끝나면 자리와 함께 버림."""

    def __init__(self, room: Room, n: int):
        self.room, self.n, self.job = room, n, None

    def take_job(self):
        job, self.job = self.job, None
        return job

    def shrink(self, n: int) -> None:
        """길이를 모르고 크게 잡은 것을 받은 만큼으로."""
        self.n, extra = n, self.n - n
        self.room.free(extra)

    def free(self, _=None) -> None:
        self.n, n, self.job = 0, self.n, None
        self.room.free(n)


class Answers:
    """끝난 저장의 답 — 답을 받지 못한 클라이언트가 같은 request_id 로 다시 보내면 그대로 줌. 하는 중이면 그 답을 함께 기다림.
    오류로 끝난 것은 남기지 않음 (다시 하면 다시 돎). 서버를 다시 켜면 비워짐."""

    def __init__(self, keep: int = 256, max_bytes: int = 64 * R.MB):
        self.keep, self.max_bytes, self._bytes = keep, max_bytes, 0
        self.running: dict = {}                 # (사용자, 번호) → (본문의 해시, Future)
        self.done: OrderedDict = OrderedDict()  # (사용자, 번호) → (본문의 해시, 답)
        self._mu = threading.Lock()

    def put(self, key, digest: bytes, body: bytes) -> None:
        self.done[key] = (digest, body)
        self._bytes += len(body)
        while len(self.done) > self.keep or (self._bytes > self.max_bytes and len(self.done) > 1):
            self._bytes -= len(self.done.popitem(last=False)[1][1])

    def once(self, key, digest: bytes, submit, fn) -> Future:
        """fn() → 답 (bytes) 을 한 번만. submit(일): 스레드 묶음에 넣고 Future 를 줌."""
        def work():
            body = None
            try:
                body = fn()
                return body
            finally:
                with self._mu:
                    self.running.pop(key, None)
                    if body is not None:
                        self.put(key, digest, body)
        with self._mu:
            known = self.running.get(key) or self.done.get(key)
            if known is None:
                fut = submit(work)
                self.running[key] = (digest, fut)
        if known is None:                       # 잠금 밖에서 — 이미 끝났으면 여기서 바로 부름
            fut.add_done_callback(lambda f: self._drop(key, f))           # 차례가 오지 않아 work 가 돌지 않은 것
            return fut
        if known[0] != digest:
            raise Refuse(400, "invalid", "같은 요청 번호로 다른 내용이 왔습니다")
        if isinstance(known[1], Future):
            return known[1]
        fut = Future()
        fut.set_result(known[1])
        return fut

    def _drop(self, key, fut: Future) -> None:
        with self._mu:
            if key in self.running and self.running[key][1] is fut:
                del self.running[key]


# ---------------------------------------------------------------- 서버
class Server:
    """여러 요청이 함께 쓰는 것 — app.state.server."""

    def __init__(self, db, data_dir, cfg: dict):
        self.db, self.data_dir, self.cfg = db, Path(data_dir).resolve(), cfg
        self.proxies = []
        for x in cfg.get("trusted_proxies") or ():
            try:
                self.proxies.append(ipaddress.ip_network(x, strict=False))
            except ValueError:
                raise ValueError(f"프록시의 주소를 읽을 수 없습니다: {x}") from None
        self.auth, self.tries, self.answers = Auth(db), Tries(), Answers()
        self.backups = Backups(db, self.data_dir, cfg["server_backup"]) if cfg.get("server_backup") else None
        self.small, self.large = Room(SMALL_ROOM), Room(R.LARGE)
        self._pools = {k: ThreadPoolExecutor(n, f"qis-{k}") for k, n in POOLS.items()}

    def submit(self, pool: str, fn, *a) -> Future:
        until = time.monotonic() + QUEUE_WAIT if pool != "answer" else math.inf        # 저장한 뒤의 답 — '하지 않았다' 고 하면 안 됨

        def go():
            nonlocal fn, a
            try:
                if time.monotonic() > until:
                    raise Refuse(503, "busy", CROWDED)
                return fn(*a)
            except BaseException as e:
                forget(e)
                raise
            finally:
                fn = a = None                   # 끝난 일이 쥔 본문은 끝났다고 알리기 전에 놓음
        return self._pools[pool].submit(go)

    async def run(self, pool: str, fn, *a):
        return await done(self.submit(pool, fn, *a))

    def close(self) -> None:
        """하던 일이 끝날 때까지 기다림. 하던 백업은 그만둠 — 다시 켜면 이어서 함."""
        if self.backups:
            self.backups.stop()
        for p in self._pools.values():
            p.shutdown()

    def address(self, request: Request) -> str:
        """클라이언트의 주소. 프록시가 적은 것 (X-Forwarded-For 의 마지막) 은 믿는 프록시가 보냈을 때만."""
        peer = request.client.host if request.client else ""
        sent = ",".join(request.headers.getlist("x-forwarded-for")).rsplit(",", 1)[-1]
        ip, real = _ip(peer), _ip(sent.strip())
        return str(real if real and ip and any(ip in n for n in self.proxies) else ip or peer)

    # ---- 확인 (스레드에서) ----
    def allow(self, r: R.Route, token: str, idle: bool = False) -> dict:
        user = self.auth.session(token, idle) if token else None
        if user is None:
            raise Refuse(401, "login", NO_SESSION)
        if user["must_change"] and not r.any_time:
            raise Refuse(403, "must_change", "먼저 비밀번호를 바꾸세요")
        if R.RANK[user["role"]] < R.RANK[r.role]:
            raise Refuse(403, "forbidden", "관리자만 할 수 있습니다" if r.role == "admin" else "조회 권한은 저장할 수 없습니다")
        if r.unlock and not self.auth.is_unlocked(token):
            raise Refuse(403, "locked", "관리자 화면을 쓰려면 비밀번호를 다시 넣으세요")
        return user


def _ip(s: str):
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


async def done(fut: Future):
    """스레드의 일을 기다림. 기다리던 요청이 없어져도 일 (저장) 은 끝까지 함."""
    try:
        return await asyncio.shield(asyncio.wrap_future(fut))
    finally:
        del fut                                 # fut → 예외 → 이 함수 → fut 로 서로 물지 않게


def bearer(request: Request) -> str:
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if kind.lower() == "bearer" else ""


def too_large(limit: int) -> Refuse:
    return Refuse(413, "too_large", f"보낸 내용이 너무 큽니다 (최대 {limit // R.MB}MB)")


def said_length(request: Request, limit: int) -> int | None:
    """Content-Length. 적지 않았으면 None, 상한을 넘으면 거부. Transfer-Encoding 이 함께 있으면 h11 은 그것을 따르므로 믿지 않음."""
    said = request.headers.get("content-length", "")
    if "transfer-encoding" in request.headers or not re.fullmatch(r"[0-9]+", said):
        return None
    if len(said) > 15 or int(said) > limit:
        raise too_large(limit)
    return int(said)


async def read_body(request: Request, limit: int, room: int | None = None) -> bytearray:
    """room: 잡아 둔 자리 — 이보다 많이 오면 받지 않음."""
    said_length(request, limit)
    out, part, parts, until = bytearray(), None, request.stream(), time.monotonic() + BODY_TIME[limit]
    try:
        while True:
            async with asyncio.timeout(min(BODY_IDLE, until - time.monotonic())):
                part = await anext(parts, None)
            if part is None:
                return out
            if len(out) + len(part) > limit:
                raise too_large(limit)
            if room is not None and len(out) + len(part) > room:
                raise Refuse(400, "invalid", "알린 길이보다 긴 내용이 왔습니다")
            out += part
    except TimeoutError:
        raise Refuse(408, "timeout", "보낸 내용이 다 오지 않았습니다 — 네트워크를 확인하고 다시 하세요") from None
    finally:
        del out, part                           # 거부하면 예외가 이 함수를 물고 있음


async def hold(srv: Server, request: Request) -> Hold:
    """저장의 본문을 받을 자리. 길이를 알리지 않은 본문은 가장 큰 것으로 봄."""
    n = said_length(request, R.LARGE)
    n = R.LARGE if n is None else n
    room = srv.small if n <= SMALL_SAVE else srv.large
    fut = room.take(min(n, room.total))
    try:
        async with asyncio.timeout(ROOM_WAIT):
            await done(fut)
    except BaseException as e:
        room.leave(min(n, room.total), fut)
        if isinstance(e, TimeoutError):
            raise Refuse(503, "busy", CROWDED) from None
        raise
    return Hold(room, min(n, room.total))


def _read_sync(srv: Server, r: R.Route, req: Req, raw: bytearray, held: Hold):
    """받은 저장 → (번호, 본문의 해시). 할 일은 held.job 에. 스레드에서."""
    digest = hashlib.sha256(raw).digest()
    try:
        req.body = R.parse(raw)
        rid, args, db_id = R.request_id(req), R.sync_args(req), R.sync_db(req)
    finally:
        req.body = None
    uid = srv.allow(r, req.token, req.idle)["id"]                         # 받는 사이 로그인 · 권한이 끝났을 수 있음
    held.job = lambda: dump(R.sync(srv, uid, args, db_id))
    return rid, digest


async def _sync(srv: Server, r: R.Route, req: Req, request: Request, gz: bool) -> Response:
    """저장: 자리를 잡고 받아 모양을 확인하고, 같은 번호의 저장이 없을 때만 함.
    본문을 쥔 이름은 일을 맡기자마자 지움 — 자리를 돌려줄 때 본문이 남아 있지 않게."""
    held, last = await hold(srv, request), None
    try:
        raw = await read_body(request, r.body, held.n)
        held.shrink(len(raw))
        last = srv.submit("read", _read_sync, srv, r, req, raw, held)
        del raw
        rid, digest = await done(last)
        try:
            last = srv.answers.once((req.user["id"], rid), digest, lambda work: srv.submit("save", work), held.take_job())
        except Refuse as e:
            forget(e)
            raise
        body = await done(last)
    finally:                                                    # 요청이 끊겨도 맡긴 일은 이어지므로 그 일이 끝날 때
        last.add_done_callback(held.free) if last else held.free()
        del last
    return await srv.run("answer", respond, 200, [body], gz)


def _endpoint(srv: Server, r: R.Route):
    async def endpoint(request: Request) -> Response:
        req = Req(srv, srv.address(request), bearer(request), "x-qis-idle" in request.headers, at=request.path_params, query=request.scope["query_string"].decode("latin-1"),
                  path=(request.scope.get("raw_path") or quote(request.scope["path"]).encode()).decode("latin-1"))
        if r.login:
            req.user = await srv.run("read", srv.allow, r, req.token, req.idle)
        gz = takes_gzip(request)
        if r.run is R.sync:
            return await _sync(srv, r, req, request, gz)
        raw = await read_body(request, r.body) if r.body else None

        def work():
            if r.body:
                req.body = R.parse(raw)
                if r.login:                                     # 받는 사이 로그인 · 권한 · 관리자 화면이 끝났을 수 있음
                    req.user = srv.allow(r, req.token, req.idle)
            out = r.run(req)
            return respond(200, [dump(out)] if isinstance(out, dict) else out, gz)
        return await srv.run(r.pool, work)
    return endpoint


class Front:
    """모든 요청의 맨 앞: 판이 다른 클라이언트를 거부하고, 올라온 예외를 정해진 모양의 답으로 바꿈."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def watch(m) -> None:
            nonlocal started
            started = True
            await send(m)
        try:
            path = scope["path"]
            if (path == "/api" or path.startswith("/api/")) and path != "/api/health" \
                    and Request(scope).headers.get("x-qis-api", "").strip() != str(API):
                raise Refuse(426, "old_client", "프로그램과 서버의 판이 다릅니다 — 프로그램을 업데이트하세요")
            await self.app(scope, receive, watch)
        except ClientDisconnect:
            pass
        except Exception as e:
            status, code, message = refusal(e)
            if not started:
                await respond(status, [dump({"error": code, "message": message})], False)(scope, receive, send)


def create_app(db, data_dir: Path, cfg: dict) -> FastAPI:
    """db: 연 PostgresDB (닫는 것은 부른 쪽) · data_dir: 첨부가 있는 데이터 폴더 ·
    cfg: 저장의 설정 (qis.write.writer.CFG_DEFAULTS) 과 trusted_proxies (믿는 프록시의 주소 목록) · server_backup (백업 폴더 — 매일 백업함)."""
    srv = Server(db, data_dir, cfg)

    @asynccontextmanager
    async def lifespan(_app):
        if srv.backups:
            srv.backups.start()
        yield
        await asyncio.to_thread(srv.close)

    async def refused(_request, e: HTTPException):              # 없는 주소 · 방법
        status, code, message = refusal(e)
        res = respond(status, [dump({"error": code, "message": message})], False)
        res.headers.update({k: v for k, v in (e.headers or {}).items() if k.lower() == "allow"})
        return res
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False, lifespan=lifespan,
                  exception_handlers={HTTPException: refused})
    app.state.server = srv
    app.add_middleware(Front)
    for r in R.ROUTES:
        app.add_api_route(r.path, _endpoint(srv, r), methods=[r.method], response_model=None, name=r.run.__name__)
    return app
