"""릴리스의 버전 넣기 — 태그 (v7.0.0) 를 qis/__init__.py 의 __version__ 으로. 클라이언트와 서버가 같은 파일을 읽으므로 한 릴리스의 버전은 하나.

  python tools/set_version.py v7.0.0-beta.1 [파일]        release.yml 이 부름
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TAG = re.compile(r"v\d+(\.\d+){1,3}([.-][0-9A-Za-z.]+)?")


def main(tag: str, path: str = "") -> None:
    if not TAG.fullmatch(tag):
        raise SystemExit(f"bad version tag: {tag!r} (example: v7.0.0 or v7.0.0-beta.1)")       # 윈도우 콘솔 (cp1252) 이라 영문으로
    f = Path(path) if path else Path(__file__).resolve().parents[1] / "qis" / "__init__.py"
    s, n = re.subn(r'__version__\s*=\s*"[^"]*"', f'__version__ = "{tag[1:]}"', f.read_text(encoding="utf-8"))
    if n != 1:
        raise SystemExit("__version__ not found")
    f.write_text(s, encoding="utf-8")
    print("version", tag[1:])


if __name__ == "__main__":
    main(*sys.argv[1:])
