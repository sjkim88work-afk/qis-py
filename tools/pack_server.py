"""서버의 배포 파일 (QIS-server.tar.gz) — 설치 안내 (docs/서버_설치.md) 대로 이미지를 만들고 업데이트하는 데 필요한 것만.

  python tools/pack_server.py QIS-server.tar.gz

Git 에 있는 파일만 넣음 — 폴더에 남아 있는 .env · 인증서 · 데이터가 섞이지 않게. 내용은 지금 폴더의 것 (릴리스는 버전을 넣은 뒤 묶음).
이미지에 넣지 않는 화면 코드 (.dockerignore) 는 여기서도 뺌. 같은 커밋이면 언제 묶어도 같은 파일이 됨.
"""
from __future__ import annotations

import gzip
import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WANT = ("deploy/server", "qis", "qis_server", "requirements-server.txt", ".dockerignore", "docs/서버_설치.md", "LICENSE", "NOTICE")
TOP = "qis-server"                      # 묶음 안의 맨 위 폴더 — 안내는 풀 때 이것을 벗김 (--strip-components=1)


def git(*args) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, encoding="utf-8").stdout


def files() -> list[str]:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    out = tuple(f"{x}/" for x in lines if x.startswith("qis/"))
    names = [n for n in git("ls-files", "-z", "--", *WANT).split("\0") if n and not n.startswith(out)]
    for w in WANT:
        if not any(n == w or n.startswith(w + "/") for n in names):
            raise SystemExit(f"묶을 파일이 없습니다: {w}")
    return sorted(names)


def pack(dest: Path) -> int:
    names, when = files(), int(git("log", "-1", "--format=%ct"))
    folders = {p.as_posix() for n in names for p in Path(n).parents} - {"."}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as t:
        for n in sorted([".", *folders, *names]):
            info = tarfile.TarInfo(TOP if n == "." else f"{TOP}/{n}")
            info.mtime = when
            if n in folders or n == ".":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                t.addfile(info)
            else:
                data = (ROOT / n).read_bytes()
                info.size, info.mode = len(data), 0o644          # 컨테이너의 사용자가 읽는 파일이 있음 (db-init.sql · Caddyfile)
                t.addfile(info, io.BytesIO(data))
    dest.write_bytes(gzip.compress(buf.getvalue(), mtime=when))
    return len(names)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    n = pack(Path(sys.argv[1]))
    version = re.search(r'__version__ = "([^"]*)"', (ROOT / "qis" / "__init__.py").read_text(encoding="utf-8"))[1]
    print(f"{sys.argv[1]}: {version} · 파일 {n}개")
