"""서버의 명령.

  python -m qis_server import <qis.db>     쓰던 데이터를 빈 서버 DB 로 옮김 (첨부는 qis.db 옆의 files 폴더)

환경변수: QIS_SERVER_DB_URL (PostgreSQL 주소) · QIS_SERVER_DATA (데이터 폴더, 기본 /data)
끝나면 0, 거부 · 실패는 1 (까닭은 stderr), 명령을 잘못 쓰면 2.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

NAMES = {"records": "기록", "record_versions": "이전 판", "audit": "변경 이력", "files": "첨부 목록", "copied": "첨부 파일 (보관본 포함)"}


def _import(src: str) -> int:
    from .importdb import ImportError_, import_db
    from .pg import DBError, PostgresDB
    url = os.environ.get("QIS_SERVER_DB_URL", "")
    if not url:
        print("환경변수 QIS_SERVER_DB_URL 에 PostgreSQL 주소를 적으세요", file=sys.stderr)
        return 1
    try:
        db = PostgresDB(url)
        try:
            r = import_db(Path(src), None, db, Path(os.environ.get("QIS_SERVER_DATA") or "/data"))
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
    sub.add_parser("import", help="쓰던 qis.db 를 빈 서버 DB 로 옮김").add_argument("src", help="qis.db 의 위치")
    return _import(ap.parse_args(argv).src)


if __name__ == "__main__":
    sys.exit(main())
