"""배포 도구 — 버전 넣기 (tools/set_version.py) · 묶음에 서버 코드가 없는지 (tools/check_bundle.py) · 릴리스에 올리는 파일의 이름 (release.yml)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def tool(name, *args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "tools" / name), *map(str, args)], capture_output=True, encoding="utf-8", env=ENV, timeout=120)


# ---------------------------------------------------------------- 버전
def test_set_version(tmp_path):
    f = tmp_path / "__init__.py"
    f.write_bytes((ROOT / "qis" / "__init__.py").read_bytes())
    r = tool("set_version.py", "v7.0.0-beta.30", f)
    assert r.returncode == 0, r.stderr
    old, new = ((p.read_text(encoding="utf-8")) for p in (ROOT / "qis" / "__init__.py", f))
    assert '__version__ = "7.0.0-beta.30"' in new and re.sub(r'"[^"]*"(?=   # )', '"7.0.0-beta.30"', old) == new


@pytest.mark.parametrize("tag", ["7.0.0", "v7", "v7.0.0 ", "v7.0.0\nv8.0.0", 'v7.0.0"', ""])
def test_set_version_refuses(tmp_path, tag):
    f = tmp_path / "__init__.py"
    f.write_text('__version__ = "1"\n', encoding="utf-8")
    assert tool("set_version.py", tag, f).returncode == 1 and f.read_text(encoding="utf-8") == '__version__ = "1"\n'


def test_set_version_needs_the_line(tmp_path):
    f = tmp_path / "__init__.py"
    f.write_text("x = 1\n", encoding="utf-8")
    assert tool("set_version.py", "v7.0.0", f).returncode == 1


# ---------------------------------------------------------------- 묶음
@pytest.fixture(scope="module")
def bundles(tmp_path_factory) -> dict:
    """진짜 PyInstaller 로 만든 작은 묶음 둘 — with_server 는 qis 가 서버를 부름."""
    d, out = tmp_path_factory.mktemp("bundle"), {}
    for name, line in (("clean", ""), ("with_server", "import qis_server.app\n")):
        at = d / name
        for f, body in {"qis/__init__.py": "", "qis/__main__.py": line, "qis_server/__init__.py": "", "qis_server/app.py": "", "run.py": "import qis.__main__\n"}.items():
            (at / f).parent.mkdir(parents=True, exist_ok=True)
            (at / f).write_text(body, encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--name", "QIS", "--paths", str(at), "--distpath", str(at / "dist"),
                            "--workpath", str(at / "work"), "--specpath", str(at), str(at / "run.py")], cwd=at, capture_output=True, encoding="utf-8", errors="replace",
                           env={**ENV, "PYINSTALLER_CONFIG_DIR": str(d / "cache")}, timeout=300)
        assert r.returncode == 0, r.stderr[-2000:]
        out[name] = at / "dist" / "QIS"
    return out


def test_bundle_without_server(bundles):
    r = tool("check_bundle.py", bundles["clean"])
    assert (r.returncode, r.stderr) == (0, "")


def test_server_hidden_inside_the_program(bundles):
    """파이썬 모듈은 실행 파일 안에 들어가 폴더의 파일 이름에는 보이지 않음."""
    assert not [p for p in bundles["with_server"].rglob("*") if "qis_server" in p.name]
    r = tool("check_bundle.py", bundles["with_server"])
    assert r.returncode == 1 and "qis_server.app" in r.stderr


@pytest.mark.parametrize("name", ["psycopg_binary/_psycopg.so", "psycopg_binary.libs/libpq.so", "pydantic_core-2.50.dist-info/METADATA", "qis_server/app.py"])
def test_server_file_in_the_folder(bundles, tmp_path, name):
    import shutil
    at = tmp_path / "QIS"
    shutil.copytree(bundles["clean"], at, symlinks=True)
    f = at / "_internal" / name
    f.parent.mkdir(parents=True)
    f.write_bytes(b"")
    r = tool("check_bundle.py", at)
    assert r.returncode == 1 and name.split("/")[0] in r.stderr


def test_nothing_to_look_into_is_a_failure(tmp_path):
    """없는 폴더 · 읽을 목록이 없는 폴더가 통과하지 않게."""
    (tmp_path / "QIS.exe").write_bytes(b"MZ")
    assert tool("check_bundle.py", tmp_path).returncode == 1 and tool("check_bundle.py", tmp_path / "none").returncode == 1
    assert tool("check_bundle.py").returncode == 1


def test_spec_leaves_the_server_out():
    spec = (ROOT / "packaging" / "QIS.spec").read_text(encoding="utf-8")
    out = set(re.findall(r'"([\w.]+)"', re.search(r"excludes=\[(.*?)\]", spec, re.S)[1]))
    assert {"qis_server", "fastapi", "starlette", "uvicorn", "pydantic", "pydantic_core", "psycopg", "psycopg_binary"} <= out


# ---------------------------------------------------------------- 릴리스
def test_release_waits_for_every_file():
    """올리는 파일마다: 만들고, 체크섬을 만들고, 모두 있을 때만 공개함."""
    files = re.search(r'^  ASSETS: "(.+)"$', RELEASE, re.M)[1].split()
    assert set(files) == {"QIS-windows.zip", "QIS-mac.zip", "QIS-server.tar.gz", "qis-server-image.tar.gz"}
    head, sums = RELEASE.split("\n  checksums:\n")
    assert "needs: [build, server]" in sums and "--draft=false" in sums and "--draft=false" not in head and "--draft " in head
    assert "$ASSETS SHA256SUMS.txt" in sums
    for f in ("QIS-server.tar.gz", "qis-server-image.tar.gz"):
        assert f in head.split("\n  server:")[1]


def test_both_sides_get_the_same_version():
    assert RELEASE.count("python tools/set_version.py") == 2
