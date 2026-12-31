"""서버의 명령.

  python -m qis_server serve [--host 127.0.0.1] [--port 8000]                서버를 켬 (Ctrl+C · SIGTERM 으로 멈춤)
  python -m qis_server useradd <아이디> <이름> [--role admin] [--stdin]      사용자를 만듦 — 비밀번호는 물어봄 (--stdin 이면 한 줄을 읽음)
  python -m qis_server import <qis.db>     쓰던 데이터를 빈 서버 DB 로 옮김 (첨부는 qis.db 옆의 files 폴더)

환경변수: QIS_SERVER_DB_URL (PostgreSQL 주소) · QIS_SERVER_DATA (데이터 폴더, 기본 /data) ·
QIS_SERVER_PROXIES (믿는 프록시의 주소, 쉼표로 나눔 — 그 프록시가 알려 준 클라이언트의 주소를 씀) ·
QIS_SERVER_RULES (저장할 때의 규칙 확인: warn 알리고 저장 · enforce 거부 · off 보지 않음, 기본 warn)
끝나면 0, 거부 · 실패는 1 (까닭은 stderr), 명령을 잘못 쓰면 2.
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import signal
import socket
import sys
from pathlib import Path

from qis.shared import ROLES

NAMES = {"records": "기록", "record_versions": "이전 판", "audit": "변경 이력", "files": "첨부 목록", "copied": "첨부 파일 (보관본 포함)"}


STOP_WAIT = 300                 # 멈출 때 하던 요청을 기다리는 시간 (초) — 가장 오래 걸리는 저장보다 길게


def _url() -> str:
    url = os.environ.get("QIS_SERVER_DB_URL", "")
    if not url:
        print("환경변수 QIS_SERVER_DB_URL 에 PostgreSQL 주소를 적으세요", file=sys.stderr)
    return url


def _data() -> Path:
    return Path(os.environ.get("QIS_SERVER_DATA") or "/data")


def _serve(host: str, port: int) -> int:
    import psycopg
    import uvicorn

    from qis.write.relational import Relational
    from qis.write.writer import MODES

    from .app import SafeFormatter, create_app, where
    from .pg import DBError, PostgresDB

    def fail(why) -> int:
        print(f"서버를 켜지 못했습니다: {why}", file=sys.stderr)
        return 1
    if not (url := _url()):
        return 1
    if not _data().is_dir():
        return fail(f"데이터 폴더가 없습니다: {_data()} (환경변수 QIS_SERVER_DATA)")
    rules = os.environ.get("QIS_SERVER_RULES") or "warn"
    if rules not in MODES:                                  # 잘못 적은 것을 조용히 warn 으로 쓰지 않게
        return fail(f"환경변수 QIS_SERVER_RULES 는 {' · '.join(MODES)} 중 하나여야 합니다 (지금 값: {rules})")
    h = logging.StreamHandler()
    h.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[h])
    try:
        db = PostgresDB(url)
    except DBError as e:
        return fail(e)
    try:
        try:
            Relational(db).ensure()                         # 옛 판이 만든 관계형 표면 다시 만듦
        except (DBError, psycopg.Error) as e:
            return fail(f"관계형 표를 맞추지 못함 — {where(e)}")
        try:
            app = create_app(db, _data(), {"rules_mode": rules, "trusted_proxies": [
                x.strip() for x in os.environ.get("QIS_SERVER_PROXIES", "").split(",") if x.strip()]})
        except ValueError as e:
            return fail(f"{e} (환경변수 QIS_SERVER_PROXIES)")
        try:                                                # 직접 엶: 열 수 없는 까닭을 알리고, 연 뒤에 켜졌다고 적게
            sock = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET, backlog=2048)
        except (OSError, OverflowError):
            return fail(f"주소 · 포트를 열 수 없습니다 ({host}:{port}) — 다른 프로그램이 쓰고 있는지 확인하세요")
        server = uvicorn.Server(uvicorn.Config(app, http="h11", ws="none", log_config=None, access_log=False, proxy_headers=False,
                                               server_header=False, timeout_graceful_shutdown=STOP_WAIT))
        for sig in (signal.SIGINT, signal.SIGTERM):         # uvicorn 은 멈춘 뒤 신호를 다시 냄 — 그때 죽지 않고 아래까지 마치게
            signal.signal(sig, lambda *_: setattr(server, "should_exit", True))
        print(f"QIS 서버를 켰습니다 — http://{f'[{host}]' if ':' in host else host}:{sock.getsockname()[1]}", flush=True)
        server.run(sockets=[sock])
        print("QIS 서버를 멈췄습니다", flush=True)
        return 0
    finally:
        db.close()


def _useradd(username: str, name: str, role: str, stdin: bool) -> int:
    from .auth import SYSTEM, Auth, AuthError
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            if stdin:
                pw = sys.stdin.readline().rstrip("\r\n")
            else:
                pw = getpass.getpass("비밀번호: ")
                if getpass.getpass("비밀번호 다시: ") != pw:
                    print("만들지 않았습니다: 두 번 넣은 비밀번호가 다릅니다", file=sys.stderr)
                    return 1
            u = Auth(db).create_user(SYSTEM, username, name, role, pw)
        finally:
            db.close()
    except (DBError, AuthError) as e:
        print(f"만들지 않았습니다: {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {u['name']} ({u['username']}, {ROLES[u['role']]}) — 처음 로그인할 때 비밀번호를 바꿉니다")
    return 0


def _import(src: str) -> int:
    from .importdb import ImportError_, import_db
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            r = import_db(Path(src), None, db, _data())
        finally:
            db.close()
    except (DBError, ImportError_) as e:
        print(f"옮기지 않았습니다: {e}", file=sys.stderr)
        return 1
    print("옮겼습니다")
    for k, name in NAMES.items():
        print(f"  {name}: {r[k]}")
    if r["members"]:
        print(f"옮기지 않은 함께 쓰기 사용자: {r['members']}명 — 서버에서 새로 만드세요")
    if r["nul"]:
        print(f"이름에서 보이지 않는 글자 (NUL) 를 뺀 곳: {r['nul']}")
    for k, name in (("skipped", "복사하지 않은 바로가기 등"), ("missing", "파일이 없는 첨부")):
        if r[k]:
            print(f"{name}: {len(r[k])}개")
            for x in r[k]:
                print(f"  {x}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(errors="backslashreplace")            # 쓸 수 없는 글자 때문에 끝난 일이 실패로 보이지 않게
    ap = argparse.ArgumentParser(prog="python -m qis_server", description="QIS 서버")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="서버를 켬")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("useradd", help="사용자를 만듦 (비밀번호는 물어봄)")
    p.add_argument("username", help="아이디")
    p.add_argument("name", help="이름")
    p.add_argument("--role", choices=list(ROLES), default="editor")
    p.add_argument("--stdin", action="store_true", help="비밀번호를 표준 입력의 한 줄로 받음")
    sub.add_parser("import", help="쓰던 qis.db 를 빈 서버 DB 로 옮김").add_argument("src", help="qis.db 의 위치")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return _serve(a.host, a.port)
    if a.cmd == "useradd":
        return _useradd(a.username, a.name, a.role, a.stdin)
    return _import(a.src)


if __name__ == "__main__":
    sys.exit(main())
