"""서버에 요청 하나를 보내고 답 (JSON) 을 받음.

· 요청마다 새 연결 하나 — 여러 스레드가 함께 써도 섞이지 않음. 다른 주소로 보내는 답 (redirect) 을 따라가지 않고, PC · 환경변수의 프록시도 쓰지 않음
· 로그인 열쇠는 메모리에만. 열쇠 · 비밀번호는 예외 · 로그 · repr 에 넣지 않음
· 기다리는 시간 (초): 연결 CONNECT (주소마다, 인증서 확인 포함) · 보내기 WRITE (한 조각 CHUNK 마다) · 답 READ, 저장은 READ_SAVE
  (답이 오기 시작할 때까지, 그 뒤로는 조각마다). 서버 이름을 찾는 시간 (DNS) 은 표준 라이브러리로 정할 수 없음
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import ssl
import threading
import zlib
from contextlib import contextmanager
from typing import Callable
from urllib.parse import quote, urlencode, urlsplit

log = logging.getLogger("qis.remote")
API = 1                                 # 서버의 qis_server.API 와 같아야 함
CONNECT, WRITE, READ, READ_SAVE = 10, 60, 60, 300
CHUNK = 256 * 1024
ANSWER_MAX = 200 * 2 ** 20              # 답 하나를 푼 크기의 상한 — 가장 큰 답 (첨부 60MB + 하나) 보다 크게
LOCAL = ("127.0.0.1", "localhost")
T_DOWN = "서버에 연결할 수 없습니다 — 네트워크와 서버를 확인하고 다시 하세요"
T_CERT = "서버에 연결할 수 없습니다 — 서버의 인증서를 믿을 수 없습니다. 서버 주소와 인증서 파일을 확인하세요"
T_BAD = "서버의 답을 읽을 수 없습니다 — 서버 주소를 확인하세요"
T_LOGIN = "로그인이 끝났습니다 — 다시 로그인하세요"
T_OTHER = "다른 아이디로 로그인했습니다 — 처음 로그인한 아이디로 다시 로그인하세요"
T_OLD = "프로그램과 서버의 판이 다릅니다 — 프로그램을 업데이트하세요"
T_VALUE = "보낼 수 없는 글자나 숫자가 들어 있습니다"


class RemoteError(OSError):
    """서버에 맡긴 일을 하지 못함 — 글을 그대로 보여도 됨. unsure: 서버가 이미 했을 수도 있음 (보낸 뒤 답을 받지 못함)."""

    def __init__(self, message: str, unsure: bool = False):
        super().__init__(message)
        self.unsure = unsure


class Offline(RemoteError):
    """연결할 수 없음 · 답이 오지 않음."""


class NeedLogin(RemoteError):
    """로그인이 끝남 · 다시 로그인하지 않음 · 다른 아이디로 로그인함."""


class Outdated(RemoteError):
    """프로그램과 서버의 판이 다름."""


class Refused(RemoteError):
    """서버가 거부함 (code: 서버의 오류 코드 · 'bad_answer': 답을 읽을 수 없음) 또는 보내기 전에 거부함."""

    def __init__(self, code: str, message: str, unsure: bool = False):
        super().__init__(message, unsure)
        self.code = code


class _Bad(Exception):
    """읽을 수 없는 답."""


def encode(v) -> bytes:
    """값 → 보낼 JSON."""
    try:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    except ValueError:                  # NaN · 무한대 · 짝이 없는 글자
        pass
    raise Refused("invalid", T_VALUE)


def _parse_url(url: str) -> tuple[bool, str, int | None, str]:
    """주소 → (https 인지, 이름, 포트, 앞 경로). 글에 주소를 넣지 않음 (비밀번호가 들어 있을 수 있음)."""
    why = "서버 주소가 올바르지 않습니다 — https://이름 또는 https://이름:포트 로 적으세요"
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        host, port = None, None
    if not host or "@" in u.netloc or "?" in url or "#" in url or re.search(r"[\s\x00-\x1f]", url):
        raise ValueError(why) from None
    if u.scheme != "https" and not (u.scheme == "http" and host in LOCAL):
        raise ValueError("서버 주소는 https:// 로 시작해야 합니다") from None
    return u.scheme == "https", host, port, u.path.rstrip("/")


def _trust(tls: ssl.SSLContext, ca) -> None:
    """인증서 파일을 믿음 — 글자로 된 것 (PEM) 이나 윈도우가 내보낸 .cer (DER)."""
    try:
        tls.load_verify_locations(ca)
    except ssl.SSLError:
        with open(ca, "rb") as f:
            tls.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(f.read()))


class Client:
    def __init__(self, url: str, ca=None):
        """url: https://… (http:// 는 이 PC 안에서만). ca: 함께 믿을 인증서 파일 (사내 인증서). 주소가 틀리면 ValueError."""
        self.url = url
        tls, self._host, self._port, self._base = _parse_url(url)
        self._tls = ssl.create_default_context() if tls else None
        if tls and ca:
            try:
                _trust(self._tls, ca)
            except (OSError, ValueError):
                raise ValueError(f"인증서 파일을 읽을 수 없습니다: {ca}") from None
        self._who: tuple[str, dict | None] = ("", None)         # (열쇠, 사용자) — 함께 바뀜
        self._login_mu, self._asking = threading.RLock(), False
        self._held: tuple[int, tuple] | None = None             # on_login 이 한 로그인 (그 스레드, (열쇠, 사용자)) — 같은 사용자인지 보기 전
        # 로그인이 끝났을 때 다시 로그인하는 함수 — login() 을 부르고 됐는지 돌려줌.
        # 요청한 스레드에서, 다른 요청의 로그인을 막은 채 부름: 화면을 띄운다면 다른 스레드에서 묻는 일이 없게 할 것.
        # 그 안에서 한 로그인은 같은 사용자인지 본 뒤에야 다른 요청이 씀 (login() 을 부른 스레드가 이어서 하는 요청은 바로)
        self.on_login: Callable[[], bool] | None = None
        # 요청을 어디서 할지 — 화면이 걸어 둠 (qis/ui/waiting.py). (할 일, 종류) → 할 일의 결과. 없으면 부른 스레드에서 바로.
        # 종류: 'read' · 'save' (기록의 저장) · 'work' (그 밖에 바꾸는 일) · 'login'
        self.runner: Callable | None = None
        self._here = threading.local()

    def __repr__(self) -> str:
        return f"<Client {self.url}>"

    @property
    def user(self) -> dict | None:
        """로그인한 사용자 {id, username, name, role, state, must_change}."""
        return self._who[1]

    def run(self, work: Callable, what: str = "read"):
        """요청이 들어 있는 일을 함 — 화면이 기다리는 자리. 여러 번 물어야 하는 일은 통째로 넘겨 한 번만 기다리게."""
        return self.runner(work, what) if self.runner else work()

    @contextmanager
    def quiet(self, person: bool = False):
        """이 스레드의 요청은 다시 로그인하지 않음 (on_login 을 부르지도, 다른 스레드의 로그인을 기다리지도 않음) — 뒤에서 도는 일.
        person: 사람이 한 일 (쓴 글의 저장). 아니면 서버가 로그인을 늘리지 않음 — 켜 두기만 한 프로그램의 로그인은 끝나야 함."""
        old, self._here.quiet = getattr(self._here, "quiet", ""), "person" if person else "idle"
        try:
            yield self
        finally:
            self._here.quiet = old

    def role_now(self, role: str) -> None:
        """로그인한 뒤 권한이 바뀐 것을 알게 됨."""
        token, user = self._who
        self._who = token, {**(user or {}), "role": role}

    # ---- 부르는 것 ----
    def check(self) -> None:
        """QIS 서버에 닿는지, 판이 맞는지 (로그인 없이)."""
        api = self.get("/api/health").get("api")
        if type(api) is not int:
            raise Refused("bad_answer", T_BAD)
        if api != API:
            raise Outdated(T_OLD)

    def get(self, path: str, **q) -> dict:
        return self.ask("GET", path + (f"?{urlencode(q)}" if q else ""))

    def post(self, path: str, body=None) -> dict:
        return self.ask("POST", path, [encode(body)] if body is not None else [])

    def login(self, username: str, password: str) -> dict:
        """돌려줌: 사용자. 틀리면 Refused (code 'login')."""
        out = self.run(lambda: self._once("POST", "/api/login", [encode({"username": username, "password": password})], ""), "login")
        token, user = out.get("token"), out.get("user")
        if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]+", token) or not isinstance(user, dict) or "id" not in user:
            raise Refused("bad_answer", T_BAD)
        self._keep((token, user))
        return dict(user)

    def _keep(self, who: tuple) -> None:
        if self._asking:
            self._held = threading.get_ident(), who
        else:
            self._who = who

    def change_password(self, old: str, new: str) -> None:
        """내 비밀번호. on_login 안에서 부르면 방금 한 로그인으로 (다른 요청의 잠금을 기다리지 않음)."""
        parts = [encode({"old": old, "new": new})]
        if self._asking and self._held:
            who = self._held[1]
            self.run(lambda: self._once("POST", "/api/password", parts, who[0]), "work")
        else:
            self.ask("POST", "/api/password", parts)
            who = self._who
        self._keep((who[0], {**(who[1] or {}), "must_change": False}))

    def logout(self) -> None:
        """로그인을 끝냄. 되지 않아도 조용히 — 서버의 로그인은 오래 쓰지 않으면 저절로 끝남."""
        (token, user), self._who = self._who, ("", self.user)
        if token:
            try:
                self._once("POST", "/api/logout", [], token)
            except RemoteError:
                pass

    def fetch(self, path: str, params: dict) -> tuple[int, dict]:
        """조회 API (qis/api_v1.py) 의 요청을 서버에 대신 물음 → (상태, 답). 부른 스레드에서, 로그인을 묻지 않고."""
        try:
            with self.quiet():
                return 200, self._ask("GET", path + (f"?{urlencode(params)}" if params else ""), None)
        except Refused as e:
            status = {"not_found": 404, "invalid": 400}.get(e.code, 503)
            return status, {"error": e.code if status != 503 else "unavailable", "message": str(e)}
        except RemoteError as e:
            return 503, {"error": "unavailable", "message": str(e)}

    def ask(self, method: str, path: str, parts: list[bytes] | None = None) -> dict:
        """요청 하나. parts: 본문의 조각들 (GET 은 None). 로그인이 끝났으면 on_login 을 한 번 부르고 같은 요청을 한 번 더 보냄."""
        return self.run(lambda: self._ask(method, path, parts), "read" if method == "GET" or path == "/api/files/get" else "work")

    def _ask(self, method: str, path: str, parts: list[bytes] | None) -> dict:
        quiet, held, who = getattr(self._here, "quiet", ""), self._held, self._who
        if held and held[0] == threading.get_ident() and not quiet:
            who = held[1]
        try:
            return self._once(method, path, parts, who[0])
        except Refused as e:
            if e.code != "login":
                raise
        if quiet:
            new = self._who                                     # 그사이 화면에서 다시 로그인했으면 그것으로
            if new[0] == who[0] or (who[1] or {}).get("id") != (new[1] or {}).get("id"):
                raise NeedLogin(T_LOGIN)
        else:
            self._login_again(who)
        try:
            return self._once(method, path, parts, self._who[0])
        except Refused as e:
            if e.code != "login":
                raise
        raise NeedLogin(T_LOGIN)

    # ---- 다시 로그인 ----
    def _login_again(self, who: tuple) -> None:
        """who: 거부된 요청이 쓴 (열쇠, 사용자). 되지 않으면 NeedLogin. 다른 아이디면 그 로그인을 버림 — 다음 요청이 그 이름으로 가지 않게."""
        with self._login_mu:
            if self._who[0] == who[0]:                          # 아니면 기다리는 사이 다른 스레드가 로그인함
                if self._asking or self.on_login is None:       # 로그인 창이 떠 있는 사이의 다른 요청
                    raise NeedLogin(T_LOGIN)
                self._asking, self._held = True, None
                try:
                    ok = self.on_login()
                    new = self._held and self._held[1]
                finally:
                    self._asking, self._held = False, None
                if not ok or not new:
                    raise NeedLogin(T_LOGIN)
                if who[1] is not None and new[1]["id"] != who[1]["id"]:
                    raise NeedLogin(T_OTHER)
                self._who = new
            elif who[1] is not None and self._who[1]["id"] != who[1]["id"]:
                raise NeedLogin(T_OTHER)

    # ---- 보내고 받기 ----
    def _once(self, method: str, path: str, parts: list[bytes] | None, token: str) -> dict:
        try:
            status, data = self._exchange(method, quote(self._base + path, safe="/%?&=+:-_.~"), parts, token)
        except _Bad as e:
            status, data = e.args[0], None
        if status == 200 and isinstance(data, dict):
            return data
        code, message = (data.get("error"), data.get("message")) if isinstance(data, dict) else (None, None)
        if status != 200 and isinstance(code, str) and isinstance(message, str):
            if status == 426:
                raise Outdated(message)
            raise Refused(code, message, unsure=status >= 500 and code != "busy")       # busy 만 '하지 않았음' 이 분명함
        log.warning("서버의 답을 읽을 수 없음: %s %s → %s", method, path.partition("?")[0], status)
        if status in (502, 503, 504):                           # 앞의 프록시가 서버에 닿지 못함
            raise Offline(T_DOWN, unsure=True)
        raise Refused("bad_answer", T_BAD, unsure=status == 200 or status >= 500)

    def _exchange(self, method: str, target: str, parts: list[bytes] | None, token: str) -> tuple[int, object]:
        """돌려줌: (상태, 답의 JSON). 연결 · 보내기 · 받기의 실패는 Offline, JSON 이 아니면 _Bad(상태)."""
        conn, sent, why = None, False, T_DOWN
        try:
            conn = (http.client.HTTPSConnection(self._host, self._port, timeout=CONNECT, context=self._tls) if self._tls
                    else http.client.HTTPConnection(self._host, self._port, timeout=CONNECT))
            conn.connect()
            sock, broken = conn.sock, None
            sock.settimeout(WRITE)
            left = sum(map(len, parts or ()))
            conn.putrequest(method, target, skip_accept_encoding=True)
            for k, v in (("User-Agent", "QIS"), ("Accept-Encoding", "gzip"), ("Connection", "close"), ("X-QIS-Api", str(API))):
                conn.putheader(k, v)
            if getattr(self._here, "quiet", "") == "idle":
                conn.putheader("X-QIS-Idle", "1")
            if token:
                conn.putheader("Authorization", f"Bearer {token}")
            if parts is not None:
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(left))
            sent = not left                                     # 마지막 조각을 보내기 시작하면 서버가 다 받았을 수 있음
            try:
                conn.endheaders()
                for p in parts or ():
                    view = memoryview(p)
                    for i in range(0, len(p), CHUNK):
                        left -= len(view[i:i + CHUNK])
                        sent = not left
                        conn.send(view[i:i + CHUNK])
            except OSError as e:                                # 다 받기 전에 답하고 끊었을 수 있음 — 그 답을 읽어 봄
                broken = e
            sock.settimeout(CONNECT if broken else READ_SAVE if target.endswith("/api/sync") else READ)
            res = conn.getresponse()
            return res.status, self._json(res)
        except ssl.SSLCertVerificationError as e:
            why, name = T_CERT, type(e).__name__
        except (OSError, http.client.HTTPException, ValueError) as e:               # ValueError: 이름으로 쓸 수 없는 주소
            name = type(e).__name__
        finally:
            if conn is not None:
                conn.close()
        log.warning("서버에 연결하지 못함: %s %s (%s%s)", method, target.partition("?")[0], name, " · 다 보낸 뒤" if sent else "")
        raise Offline(why, unsure=sent)

    @staticmethod
    def _json(res):
        """답을 끝까지 받아 풂. 도중에 끊기면 HTTPException."""
        packed = (res.getheader("Content-Encoding") or "").strip().lower()
        z = zlib.decompressobj(16 + zlib.MAX_WBITS) if packed == "gzip" else None
        out, bad = bytearray(), packed not in ("", "identity", "gzip")
        try:
            while not bad and (part := res.read(CHUNK)):
                out += z.decompress(part, ANSWER_MAX + 1 - len(out)) if z else part
                bad = len(out) > ANSWER_MAX
            if not bad and res.length:                          # 알린 길이보다 적게 옴
                raise http.client.IncompleteRead(b"")
            if not bad and not (z and not z.eof):
                return json.loads(out)
        except (zlib.error, ValueError, RecursionError):
            pass
        raise _Bad(res.status)
