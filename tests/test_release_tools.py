"""배포 도구 — 버전 넣기 (tools/set_version.py) · 묶음에 서버 코드가 없는지 (tools/check_bundle.py) · 릴리스에 올리는 파일의 이름 (release.yml)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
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


def scripts(name: str) -> list[str]:
    """release.yml 에서 이름이 name 인 단계들의 셸 명령."""
    return [textwrap.dedent(x) for x in re.findall(rf"^      - name: {re.escape(name)}\n(?:        .*\n)*?        run: \|\n((?:(?:          .*)?\n)+)", RELEASE, re.M)]


GH = r"""
import json, os, re, sys
a, d = sys.argv[1:], os.environ["FAKE"]
s = json.load(open(d + "/release.json"))
if a[:2] == ["release", "view"]:
    if s is None:
        sys.exit("release not found")
    out = {"isDraft": s["draft"], "targetCommitish": s["target"], "assets": s["assets"], "url": "x", "isPrerelease": False}
    q = a[a.index("--jq") + 1] if "--jq" in a else ""
    if "assets" in q:
        print("\n".join(s["assets"]))
    elif q:
        print(re.sub(r"\\\(\.(\w+)\)", lambda m: json.dumps(out[m[1]]).strip('"'), q).strip('"'))
    else:
        print(json.dumps(out))
elif a[0] == "api":
    sys.exit(1)                                                 # 태그가 아직 없음
else:
    open(d + "/did", "a").write(" ".join(a[:2]) + "\n")
    if a[:2] == ["release", "download"]:
        open("out/" + a[a.index("-p") + 1], "w").close()
"""


@pytest.fixture()
def step(tmp_path):
    """(단계의 명령, 릴리스의 상태) → (끝값, gh 로 바꾼 것)."""
    if os.name == "nt":
        pytest.skip("리눅스의 셸로 봄")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "gh.py").write_text(GH, encoding="utf-8")
    for name, body in {"gh": f'exec "{sys.executable}" "{b}/gh.py" "$@"', "sleep": "exit 0", "sha256sum": "echo sum",
                       "jq": f"exec \"{sys.executable}\" -c 'import json,sys; print(json.dumps(json.load(sys.stdin)[sys.argv[2][1:]]).strip(chr(34)))' \"$@\""}.items():
        (b / name).write_text(f"#!/bin/sh\n{body}\n")
        (b / name).chmod(0o755)
    top = re.search(r"^env:\n((?:(?:  .*)?\n)+)", RELEASE, re.M)[1]
    env = {"ASSETS": re.search(r'^  ASSETS: "(.+)"$', top, re.M)[1]}
    env |= {k: textwrap.dedent(v) for k, v in re.findall(r"^  (\w+): \|\n((?:    .*\n)+)", top, re.M)}

    def go(script: str, state) -> tuple[int, list[str]]:
        (tmp_path / "release.json").write_text(json.dumps(state))
        (tmp_path / "did").write_text("")
        r = subprocess.run(["bash", "-e", "-c", script.replace("${{ matrix.name }}", "mac")], cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=60,
                           env={**os.environ, **env, "PATH": f"{b}{os.pathsep}{os.environ['PATH']}", "FAKE": str(tmp_path), "TAG": "v7.0.0-beta.99",
                                "GITHUB_REPOSITORY": "o/r", "GITHUB_SHA": "abc"})
        return r.returncode, (tmp_path / "did").read_text().splitlines()
    return go


OURS = {"draft": True, "target": "abc", "assets": ["QIS-windows.zip", "QIS-mac.zip", "QIS-server.tar.gz", "qis-server-image.tar.gz", "SHA256SUMS.txt"]}
NOT_OURS = [{**OURS, "draft": False}, {**OURS, "target": "other"}]


def test_release_starts_only_with_its_own_draft(step):
    (prepare,) = scripts("같은 태그가 다른 커밋에 있으면 멈춤 · 초안 릴리스 만들기")
    assert step(prepare, None) == (0, ["release create"]) and step(prepare, OURS) == (0, [])
    for state in NOT_OURS:                                      # 공개된 릴리스의 파일을 그 자리에서 바꾸지 않음 — 같은 커밋이어도
        assert step(prepare, state) == (1, []), state


def test_nothing_changes_in_a_release_that_was_published_meanwhile(step):
    uploads = scripts("릴리스(초안)에 올리기")
    assert len(uploads) == 2                                    # 클라이언트 · 서버
    todo = [(x, ["release upload"]) for x in uploads]
    todo += [(x, [*["release download"] * 4, "release upload"]) for x in scripts("체크섬 만들기 (SHA256SUMS.txt)")]
    todo += [(x, ["release edit"]) for x in scripts("공개 (파일과 체크섬이 모두 올라간 뒤)")]
    assert len(todo) == 4
    for script, did in todo:
        assert step(script, OURS) == (0, did)
        for state in NOT_OURS:
            code, did = step(script, state)
            assert code != 0 and not {"release upload", "release edit"} & set(did), (script, state)
