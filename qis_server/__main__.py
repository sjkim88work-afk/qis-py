"""서버의 명령.

  python -m qis_server serve [--host 127.0.0.1] [--port 8000] [--wait-db 0]   서버를 켬 (Ctrl+C · SIGTERM 으로 멈춤)
  python -m qis_server useradd <아이디> <이름> [--role admin] [--stdin]      사용자를 만듦 — 비밀번호는 물어봄 (--stdin 이면 한 줄을 읽음)
  python -m qis_server import <qis.db> [--allow-missing]     쓰던 데이터를 빈 서버 DB 로 옮김 (첨부는 qis.db 옆의 files 폴더)
  python -m qis_server backup              지금 백업 (서버가 켜져 있어도 됨)
  python -m qis_server restore <백업 폴더>  백업을 빈 DB 와 빈 데이터 폴더로 되살림 (비어 있지 않으면 거부)
  python -m qis_server clearfiles          옮기다 멈춘 첨부 폴더를 옆으로 옮김 (DB 가 비어 있을 때만)
  python -m qis_server usedb <이름>         마지막으로 쓴 DB 가 아닌 것 (설정의 DB) 으로 켜는 것을 한 번 허락함
  python -m qis_server removeold <이름>     쓰지 않는 옛 DB 와 그 폴더를 지움 (이름을 한 번 더 물어봄)

환경변수: QIS_SERVER_DB_URL (PostgreSQL 주소) · QIS_SERVER_DATA (데이터 폴더, 기본 /data) ·
QIS_SERVER_BACKUP (백업 폴더, 기본 /backup — 서버가 매일 새벽 2시에 백업함) ·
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
import time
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


def _backup_dir() -> Path:
    return Path(os.environ.get("QIS_SERVER_BACKUP") or "/backup")


def _open_waiting(url: str, sec: float):
    """DB 를 엶. 아직 켜지지 않았으면 sec 초까지 다시 해 봄 (함께 켜지는 컨테이너)."""
    from . import pg
    until = time.monotonic() + sec
    while True:
        try:
            return pg.PostgresDB(url)
        except pg.Unreachable:
            if time.monotonic() >= until:
                raise
        time.sleep(2)


def _serve(host: str, port: int, wait_db: float = 0) -> int:
    import psycopg
    import uvicorn

    from qis.write.relational import Relational
    from qis.write.writer import MODES

    from . import place
    from .app import SafeFormatter, create_app, where
    from .pg import DBError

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
        db = _open_waiting(url, wait_db)
    except DBError as e:
        return fail(e)
    try:
        try:
            place.check(db, _data())
        except (place.PlaceError, DBError, psycopg.Error) as e:
            return fail(e if isinstance(e, (place.PlaceError, DBError)) else type(e).__name__)
        try:
            Relational(db).ensure()                         # 옛 판이 만든 관계형 표면 다시 만듦
        except (DBError, psycopg.Error) as e:
            return fail(f"관계형 표를 맞추지 못함 — {where(e)}")
        try:
            app = create_app(db, _data(), {"rules_mode": rules, "server_backup": _backup_dir(), "trusted_proxies": [
                x.strip() for x in os.environ.get("QIS_SERVER_PROXIES", "").split(",") if x.strip()]})
        except ValueError as e:
            return fail(f"{e} (환경변수 QIS_SERVER_PROXIES)")
        try:                                                # 직접 엶: 열 수 없는 까닭을 알리고, 연 뒤에 켜졌다고 적게
            sock = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET, backlog=2048)
        except (OSError, OverflowError):
            return fail(f"주소 · 포트를 열 수 없습니다 ({host}:{port}) — 다른 프로그램이 쓰고 있는지 확인하세요")

        class Server(uvicorn.Server):
            async def startup(self, sockets=None) -> None:
                await super().startup(sockets=sockets)
                try:
                    place.used(db, _data())                 # 정말로 켜진 뒤에만
                except (DBError, psycopg.Error) as e:
                    logging.getLogger("qis.server").warning("마지막으로 쓴 DB 를 적지 못함 (%s)", type(e).__name__)
        server = Server(uvicorn.Config(app, http="h11", ws="none", log_config=None, access_log=False, proxy_headers=False,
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


def _import(src: str, missing_ok: bool) -> int:
    from .importdb import ImportError_, MissingFiles, import_db
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            r = import_db(Path(src), None, db, _data(), missing_ok)
        finally:
            db.close()
    except MissingFiles as e:
        print(f"옮기지 않았습니다: {e}", file=sys.stderr)
        for i, who in e.items:
            print(f"  {i} ← {who}", file=sys.stderr)
        print("그 기록은 PDF 를 만들 때 막힙니다 (기록에서 그 첨부를 빼면 풀림). 원본의 files 폴더를 확인하고, 그래도 옮기려면 --allow-missing 을 붙여 다시 하세요",
              file=sys.stderr)
        return 1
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


HURT = {"live": "서버의 파일이 손상됨 — 이 백업에는 온전한 것이 있음", "both": "서버와 백업의 파일이 모두 손상됨 — 옛 백업을 확인하거나 다시 붙이세요",
        "unread": "서버의 파일을 읽을 수 없어 이 백업에 없음 — 옛 백업을 확인하거나 다시 붙이세요"}


def _backup() -> int:
    from .backup import LIVE, BackupError, owners, run
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            r = run(db, _data(), _backup_dir(), "command")
            odd = {**r["bad"], **r["changed"]}
            who = owners(db.q(LIVE), odd) if odd else {}
        finally:
            db.close()
    except (DBError, BackupError) as e:
        print(f"백업하지 못했습니다: {e}", file=sys.stderr)
        return 1
    print(f"백업했습니다: {r['name']} — 기록 {r['records']} · 첨부 파일 {r['files']} · {r['bytes'] / 2 ** 20:.1f}MB (남겨 둔 백업 {r['kept']}개)")
    if r["missing"]:
        print(f"파일이 없는 첨부: {r['missing']}개 — 첨부 폴더를 확인하세요")
    if r["repaired"]:
        print(f"지난 백업에서 손상된 첨부 {r['repaired']}개를 원본에서 다시 베꼈습니다 — 백업 디스크를 확인하세요")
    if r["bad"]:
        print(f"손상된 첨부: {len(r['bad'])}개 — 서버의 디스크를 확인하세요")
        for rel, kind in sorted(r["bad"].items()):
            print(f"  {rel} ← {who[rel]} : {HURT[kind]}")
    if r["changed"]:
        print(f"크기와 시각이 그대로인데 내용이 바뀐 첨부: {len(r['changed'])}개 — 열어 보고, 이상하면 바뀌기 전의 것을 되돌려 놓으세요")
        for rel, (_, name) in sorted(r["changed"].items()):
            print(f"  {rel} ← {who[rel]} : 바뀌기 전의 것은 백업 {name} 에 있음")
    return 0


def _damaged(items: list) -> None:
    for rel, why, who in items:
        print(f"  {rel} ({why}){who and ' ← ' + who}", file=sys.stderr)


def _clearfiles() -> int:
    from .backup import RestoreError, set_aside
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            to = set_aside(db, _data())
        finally:
            db.close()
    except (DBError, RestoreError) as e:
        print(f"아무것도 하지 않았습니다: {e}", file=sys.stderr)
        return 1
    print(f"첨부 폴더를 옆으로 옮겼습니다: {to}" if to else "치울 것이 없습니다")
    return 0


def _place(cmd: str, name: str) -> int:
    from . import place
    from .pg import DBError, PostgresDB
    if not (url := _url()):
        return 1
    try:
        db = PostgresDB(url)
        try:
            if cmd == "usedb":
                now = db.q1("SELECT current_database() d")["d"]
                if name != now:
                    raise place.PlaceError(f"설정의 DB 는 {now} 입니다 — .env 의 QIS_DB_NAME 을 먼저 고치세요")
                if not place.allow(db, _data()):
                    raise place.PlaceError("데이터 폴더에 적을 수 없습니다")
                print(f"다음에 서버를 켜면 {name} 을 씁니다")
                return 0
            old = place.Old(url, db, _data(), name)
        finally:
            db.close()
        print("지울 것:\n" + "\n".join(f"  {x}" for x in old.what) + f"\n지우면 되돌릴 수 없습니다. 지우려면 이름 ({name}) 을 한 번 더 넣으세요: ", end="", flush=True)
        if sys.stdin.readline().strip() != name:
            raise place.PlaceError("넣은 이름이 다릅니다")
        old.remove()
    except (DBError, place.PlaceError) as e:
        print(f"{'허락하지' if cmd == 'usedb' else '지우지'} 않았습니다: {e}", file=sys.stderr)
        return 1
    print("지웠습니다")
    return 0


OLDER = "더 옛 백업에는 온전한 것이 있을 수 있습니다 (설치 안내 6장 '손상된 첨부')"


def _restore(src: str, damaged_ok: bool) -> int:
    from .backup import Damaged, RestoreError, read, restore
    from .pg import DBError, PostgresDB
    from .place import allow
    if not (url := _url()):
        return 1
    try:
        m = read(Path(src))
        print(f"백업 {m['name']} (기록 {m['records']} · 첨부 파일 {len(m['list'])}) 을 빈 DB 와 {_data() / 'files'} 로 되살립니다. 백업은 바꾸지 않습니다\n첨부를 모두 읽어 확인하므로 오래 걸릴 수 있습니다", flush=True)
        db = PostgresDB(url)
        try:
            try:
                r = restore(Path(src), db, _data(), allow_damaged=damaged_ok)
            except RestoreError as e:
                if e.done:                                  # 기록은 되살아났으니 켤 수 있게
                    allow(db, _data())
                raise
            allow(db, _data())
        finally:
            db.close()
    except Damaged as e:
        print(f"되살리지 않았습니다: {e}", file=sys.stderr)
        _damaged(e.items)
        print("다른 백업으로 하거나, 복사한 것이면 다시 복사하세요. 그래도 이 백업으로 되살리려면 --allow-damaged 를 붙여 다시 하세요", file=sys.stderr)
        return 1
    except (DBError, RestoreError) as e:
        print(str(e) if getattr(e, "done", False) else f"되살리지 않았습니다: {e}", file=sys.stderr)
        return 1
    print(f"되살렸습니다\n  기록: {r['records']}\n  변경 이력: {r['audit']}\n  첨부 파일 (보관본 포함): {r['files']}")
    if r["damaged"]:
        print(f"손상된 채 되살렸거나 되살리지 못한 첨부: {len(r['damaged'])}개", file=sys.stderr)
        _damaged(r["damaged"])
        print(OLDER, file=sys.stderr)
    print("로그인은 모두 끝났습니다 — 서버를 켠 뒤 다시 로그인하세요 (아이디와 비밀번호는 백업한 때의 것)")
    if r["missing"]:
        print(f"기록이 가리키는데 파일이 없는 첨부: {len(r['missing'])}개")
        for i, who in r["missing"]:
            print(f"  {i} ← {who}")
        print(OLDER)
    return 0


def main(argv: list[str] | None = None) -> int:
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(errors="backslashreplace")            # 쓸 수 없는 글자 때문에 끝난 일이 실패로 보이지 않게
    ap = argparse.ArgumentParser(prog="python -m qis_server", description="QIS 서버")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="서버를 켬")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--wait-db", type=float, default=0, metavar="초", help="DB 가 아직 켜지지 않았으면 기다리는 시간")
    p = sub.add_parser("useradd", help="사용자를 만듦 (비밀번호는 물어봄)")
    p.add_argument("username", help="아이디")
    p.add_argument("name", help="이름")
    p.add_argument("--role", choices=list(ROLES), default="editor")
    p.add_argument("--stdin", action="store_true", help="비밀번호를 표준 입력의 한 줄로 받음")
    p = sub.add_parser("import", help="쓰던 qis.db 를 빈 서버 DB 로 옮김")
    p.add_argument("src", help="qis.db 의 위치")
    p.add_argument("--allow-missing", action="store_true", help="원본에 파일이 없는 첨부가 있어도 옮김")
    sub.add_parser("backup", help="지금 백업")
    p = sub.add_parser("restore", help="백업을 빈 DB 로 되살림")
    p.add_argument("src", help="백업 폴더의 위치 (qis_날짜_시각)")
    p.add_argument("--allow-damaged", action="store_true", help="백업의 첨부가 손상됐거나 없어도 되살림")
    sub.add_parser("clearfiles", help="옮기다 멈춘 첨부 폴더를 옆으로 옮김 (DB 가 비어 있을 때만)")
    sub.add_parser("usedb", help="마지막으로 쓴 DB 가 아닌 것으로 켜는 것을 한 번 허락함").add_argument("name", help="설정에 적은 DB 의 이름")
    sub.add_parser("removeold", help="쓰지 않는 옛 DB 와 그 폴더를 지움").add_argument("name", help="옛 DB 의 이름 (또는 clearfiles 가 만든 files_old_… 폴더)")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return _serve(a.host, a.port, a.wait_db)
    if a.cmd == "useradd":
        return _useradd(a.username, a.name, a.role, a.stdin)
    if a.cmd == "backup":
        return _backup()
    if a.cmd == "restore":
        return _restore(a.src, a.allow_damaged)
    if a.cmd == "clearfiles":
        return _clearfiles()
    if a.cmd in ("usedb", "removeold"):
        return _place(a.cmd, a.name)
    return _import(a.src, a.allow_missing)


if __name__ == "__main__":
    sys.exit(main())
