"""클라이언트 묶음 (PyInstaller) 에 서버 코드가 들어가지 않았는지 — 있으면 끝값 1.

  python tools/check_bundle.py dist/QIS          윈도우. 맥은 dist/QIS.app

폴더의 파일 이름과, 실행 파일 안의 목록을 함께 봄 — 파이썬 모듈은 실행 파일 안에 묶여 폴더에는 보이지 않음.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from PyInstaller.archive.readers import ArchiveReadError, CArchiveReader

SERVER = {"qis_server", "fastapi", "starlette", "uvicorn", "pydantic", "pydantic_core", "psycopg", "psycopg_binary", "psycopg_c", "psycopg_pool"}


def is_server(name: str) -> bool:
    """경로나 모듈 이름의 어느 칸이 서버의 것인지 (psycopg_binary.libs · fastapi-0.1.dist-info 도)."""
    return any(re.split(r"[.-]", part)[0].lower() in SERVER for part in re.split(r"[\\/]", name))


def inside(exe: Path) -> list[str] | None:
    """실행 파일 안의 파일 · 모듈 이름. PyInstaller 의 것이 아니면 None."""
    try:
        a = CArchiveReader(str(exe))
    except ArchiveReadError:
        return None
    names = list(a.toc)
    for name, entry in a.toc.items():
        if entry[-1] == "z":                                    # 파이썬 모듈의 묶음 (PYZ)
            names += a.open_embedded_archive(name).toc
    return names


def check(root: Path) -> list[str]:
    """잘못된 것들 (없으면 빈 목록)."""
    files = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
    bad, seen = [str(p.relative_to(root)) for p in files if is_server(p.relative_to(root).as_posix())], False
    for p in files:
        if p.suffix.lower() in ("", ".exe", ".pkg"):
            names = inside(p) or []
            seen = seen or "qis.__main__" in names
            bad += [f"{p.name}: {n}" for n in names if is_server(n)]
    return bad if seen else [*bad, "no QIS program found, nothing was checked"]


def main(args: list[str]) -> int:                               # 윈도우 콘솔 (cp1252) 이라 영문으로
    if not args:
        raise SystemExit("usage: check_bundle.py FOLDER...")
    code = 0
    for a in args:
        if bad := check(Path(a)):
            print(f"{a}: {len(bad)} problem(s) - server code must not be in the client", *bad[:20], sep="\n  ", file=sys.stderr)
            code = 1
        else:
            print(f"{a}: no server code")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
