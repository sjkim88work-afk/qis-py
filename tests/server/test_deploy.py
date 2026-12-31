"""설치 파일 (deploy/server · .dockerignore · docs/서버_설치.md) 이 프로그램과 맞는지. 컨테이너 자체는 CI 의 container 작업 (tools/server_smoke.sh) 이 확인함."""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

import qis_server.__main__ as M
import qis_server.routes as R

from .test_backup import new_url, opened  # noqa: F401 (pytest 준비물)

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"


def text(name) -> str:
    return (DEPLOY / name).read_text(encoding="utf-8")


def code(name) -> str:
    """주석을 뺀 내용."""
    return "\n".join(x for x in text(name).splitlines() if not x.lstrip().startswith("#"))


def seconds(v: str) -> int:
    return int(v[:-1]) * {"s": 1, "m": 60}[v[-1]]


# ---------------------------------------------------------------- 이미지
def ignored() -> tuple[set, set]:
    """.dockerignore → (넣는 것, 그 안에서 빼는 것)."""
    lines = [x.strip() for x in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    assert lines[0] == "*"                                          # 적은 것만 넣음 — 새 폴더나 .env 가 저절로 들어가지 않게
    return {x[1:] for x in lines if x.startswith("!")}, set(lines[1:]) - {x for x in lines if x.startswith("!")}


def test_image_holds_only_the_server():
    put, out = ignored()
    assert put == {"qis", "qis_server", "requirements-server.txt"}
    assert {"qis/ui", "qis/remote", "qis/resources", "**/__pycache__"} <= out
    copied = re.findall(r"^COPY (.+)$", code("Dockerfile"), re.M)
    assert {src for line in copied for src in line.split()[:-1]} <= put


BLOCK = """
import sys
class No:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("PySide6", "shiboken6", "pytest"):
            raise ImportError(name)
sys.meta_path.insert(0, No())
from qis_server.__main__ import main
sys.exit(main(sys.argv[1:]))
"""


def test_the_image_tree_is_enough(new_url, tmp_path):  # noqa: F811
    """이미지에 넣는 것만으로 모든 명령이 돎."""
    app, out = tmp_path / "app", ignored()[1]
    for d in ("qis", "qis_server"):
        shutil.copytree(ROOT / d, app / d, ignore=lambda at, ns: [n for n in ns if n == "__pycache__" or Path(at, n).relative_to(ROOT).as_posix() in out])
    assert not any((app / "qis" / x).exists() for x in ("ui", "remote", "resources"))
    for d in ("data", "backup"):
        (tmp_path / d).mkdir()
    env = {**{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, "PYTHONIOENCODING": "utf-8", "QIS_SERVER_DB_URL": new_url(),
           "QIS_SERVER_DATA": str(tmp_path / "data"), "QIS_SERVER_BACKUP": str(tmp_path / "backup")}

    def run(*args, **kw):
        r = subprocess.run([sys.executable, "-c", BLOCK, *args], cwd=app, env={**env, **kw.pop("env", {})}, capture_output=True, encoding="utf-8", timeout=60, **kw)
        assert (r.returncode, r.stderr) == (0, ""), args
        return r.stdout
    run("useradd", "admin1", "관리자", "--role", "admin", "--stdin", input="first-pass-1\n")
    with subprocess.Popen([sys.executable, "-c", BLOCK, "serve", "--port", "0", "--wait-db", "5"], cwd=app, env=env, stdout=subprocess.PIPE, encoding="utf-8") as p:
        try:
            url = re.search(r"http://\S+", p.stdout.readline())[0]
            assert b'"ok":true' in urllib.request.urlopen(url + "/api/health", timeout=10).read()
        finally:
            p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 0
    run("backup")
    (made,) = (tmp_path / "backup").glob("qis_*")
    assert "되살렸습니다" in run("restore", str(made), env={"QIS_SERVER_DB_URL": new_url(), "QIS_SERVER_DATA": str(tmp_path / "data2")})


# ---------------------------------------------------------------- 설정
def test_same_postgres_everywhere():
    """pg_dump · DB · 시험의 판이 같음."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    found = re.findall(r"postgres(?:ql-client)?[:-](\d+)", "\n".join((code("Dockerfile"), code("compose.yaml"), ci)))
    assert len(found) >= 3 and set(found) == {"16"}


def test_only_one_port_is_open():
    c = code("compose.yaml")
    assert c.count("ports:") == 1 and re.search(r'ports: \["\$\{QIS_PORT:-8443\}:8443"\]', c) and "network_mode" not in c and "privileged" not in c


def test_no_secret_has_a_default():
    """비밀번호는 .env 에만: 비어 있으면 켜지지 않고, 견본에는 값이 없음."""
    c, env = code("compose.yaml"), dict(re.findall(r"^#? ?([A-Z_]+)=(.*)$", text(".env.example"), re.M))
    used = dict(re.findall(r"\$\{([A-Z_]+)(:[-?][^}]*)?\}", c))
    secret = {k for k in used if "PASSWORD" in k}
    assert len(secret) == 2 and all(used[k].startswith(":?") for k in secret | {"QIS_HOST", "QIS_BACKUP_DIR"})
    assert all(env[k] == "" for k in secret | {"QIS_HOST", "QIS_BACKUP_DIR"})
    assert set(used) <= set(env) | {"QIS_IMAGE"}, "견본에 설명이 없는 설정"
    assert not re.search(r"PASSWORD: (?!\$)", c)


def test_secrets_stay_out_of_git():
    r = subprocess.run(["git", "check-ignore", "deploy/server/.env", "deploy/server/certs/server.key", "deploy/server/.env.example"], cwd=ROOT, capture_output=True,
                       text=True)
    if r.returncode == 128:
        pytest.skip("git 폴더가 아님")
    assert r.stdout.split() == ["deploy/server/.env", "deploy/server/certs/server.key"]


def test_limits_fit_the_server():
    c = code("compose.yaml")
    app = c[c.index("\n  app:"):c.index("\n  web:")]
    assert seconds(re.search(r"stop_grace_period: (\w+)", app)[1]) > M.STOP_WAIT
    assert int(re.search(r"max_size (\d+)MiB", code("Caddyfile"))[1]) * 2 ** 20 > R.LARGE       # 큰 것의 거부는 서버가 말함
    assert "timeout" not in code("Caddyfile")                       # 저장의 답은 300초까지 기다림
    names = set(re.findall(r"QIS_SERVER_[A-Z_]+", app))
    assert names == {f"QIS_SERVER_{x}" for x in ("DB_URL", "DATA", "BACKUP", "PROXIES", "RULES")}
    assert re.search(r"^USER \d+", code("Dockerfile"), re.M)


def test_guide_uses_real_commands():
    guide = (ROOT / "docs" / "서버_설치.md").read_text(encoding="utf-8")
    cmds = re.findall(r"python -m qis_server (\w+)(.*)", guide)
    assert {c for c, _ in cmds} == {"useradd", "import", "backup", "restore", "clearfiles"}
    for c, rest in cmds:
        for opt in re.findall(r"--[a-z-]+", rest):
            r = subprocess.run([sys.executable, "-m", "qis_server", c, "--help"], cwd=ROOT, capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            assert opt in r.stdout, (c, opt)
    for name in re.findall(r"^#? ?([A-Z_]+)=", text(".env.example"), re.M):
        assert name in guide or name in text("compose.yaml"), name


def test_guide_never_removes_the_live_files():
    """첨부를 지우는 명령은 지금 쓰는 폴더인지 먼저 보는 것뿐."""
    guide = (ROOT / "docs" / "서버_설치.md").read_text(encoding="utf-8")
    removes = [x for x in guide.splitlines() if "rm -rf" in x]
    assert removes and all('case "$QIS_SERVER_DATA" in' in x or "files_old_" in x for x in removes)


def test_health_check_logs_in_as_the_server():
    db = code("compose.yaml").split("\n  app:")[0]
    probe = re.search(r"test: (\[.*\])", db)[1]
    assert '"psql"' in probe and '"-U", "qis_app"' in probe and '"${QIS_DB_NAME:-qis}"' in probe


def test_scripts_are_readable_by_the_shell():
    for sh in [ROOT / "tools" / "server_smoke.sh"]:
        assert subprocess.run(["bash", "-n", str(sh)], capture_output=True).returncode == 0
