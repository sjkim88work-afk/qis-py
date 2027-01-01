"""설치 파일 (deploy/server · .dockerignore · docs/서버_설치.md) 이 프로그램과 맞는지. 컨테이너 자체는 CI 의 container 작업 (tools/server_smoke.sh) 이 확인함."""
from __future__ import annotations

import getpass
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import unicodedata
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


@pytest.fixture(scope="module")
def archive(tmp_path_factory) -> Path:
    """릴리스에 올리는 서버 파일 (tools/pack_server.py)."""
    if not (ROOT / ".git").exists():
        pytest.skip("git 폴더가 아님")
    f = tmp_path_factory.mktemp("pack") / "QIS-server.tar.gz"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "pack_server.py"), str(f)], capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0, r.stderr
    return f


def unpack(f: Path, to: Path) -> Path:
    """안내 (8장 2번) 의 명령 그대로. sudo 와 체크섬 확인만 뺌."""
    guide = (ROOT / "docs" / "서버_설치.md").read_text(encoding="utf-8")
    (cmd,) = re.findall(r"^ +sudo mkdir /opt/qis-new &&\n.*\n.*--strip-components=1$", guide, re.M)
    subprocess.run(["bash", "-ec", cmd.replace("sudo ", "").replace("/opt/qis-new", str(to))], cwd=f.parent, check=True, env={**os.environ, "USER": getpass.getuser()},
                   preexec_fn=lambda: os.umask(0o077))
    return to


def test_archive_holds_what_the_guide_needs(archive, tmp_path):
    at = unpack(archive, tmp_path / "qis-new")
    names = {p.relative_to(at).as_posix() for p in at.rglob("*") if p.is_file()}
    assert {unicodedata.normalize("NFC", n) for n in names if not n.startswith(("qis/", "qis_server/"))} == {
        "LICENSE", "NOTICE", ".dockerignore", "requirements-server.txt", "docs/서버_설치.md",
        *(f"deploy/server/{x}" for x in (".env.example", "Caddyfile", "Dockerfile", "compose.yaml", "db-init.sql", "update.sh"))}
    assert {n.split("/")[1] for n in names if n.startswith("qis/")} >= {"write", "domain", "db.py"}
    assert not [n for n in names if n.startswith(("qis/ui/", "qis/remote/", "qis/resources/")) or "__pycache__" in n or n.endswith((".env", ".key", ".db"))]
    for n in names:                                                 # 내용 그대로, 컨테이너의 사용자도 읽을 수 있게
        assert (at / n).read_bytes() == (ROOT / n).read_bytes() and (at / n).stat().st_mode & 0o044 == 0o044, n
    assert all(p.stat().st_mode & 0o055 == 0o055 for p in at.rglob("*") if p.is_dir())


def test_archive_has_one_folder_and_no_owner(archive):
    with tarfile.open(archive) as t:
        assert {m.name.split("/")[0] for m in t} == {"qis-server"}
        assert {(m.uid, m.gid, m.uname, m.gname) for m in t} == {(0, 0, "", "")} and all(m.isfile() or m.isdir() for m in t)


def test_archive_is_the_same_each_time(archive, tmp_path):
    """다시 만들어도 체크섬이 같음."""
    f = tmp_path / "again.tar.gz"
    subprocess.run([sys.executable, str(ROOT / "tools" / "pack_server.py"), str(f)], check=True, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert f.read_bytes() == archive.read_bytes()


def test_archive_takes_only_files_in_git(tmp_path):
    """폴더에 남아 있는 설정 · 인증서 · 데이터는 들어가지 않고, 빠진 것이 있으면 만들지 않음."""
    repo = tmp_path / "repo"
    for f in ("tools/pack_server.py", ".dockerignore", "qis/__init__.py", "qis/ui/x.py", "qis_server/__init__.py", "requirements-server.txt", "docs/서버_설치.md",
              "deploy/server/compose.yaml", "LICENSE"):
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_bytes((ROOT / f).read_bytes() if (ROOT / f).exists() else b"")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-C", str(repo)]

    def pack():
        return subprocess.run([sys.executable, str(repo / "tools/pack_server.py"), str(tmp_path / "x.tar.gz")], capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "t"], check=True)
    r = pack()
    assert r.returncode == 1 and "NOTICE" in r.stderr and not (tmp_path / "x.tar.gz").exists()
    (repo / "NOTICE").write_bytes(b"")
    subprocess.run([*git, "add", "NOTICE"], check=True)
    for f in ("deploy/server/.env", "deploy/server/certs/server.key", "qis_server/qis.db"):
        (repo / f).parent.mkdir(exist_ok=True)
        (repo / f).write_bytes(b"secret")
    assert pack().returncode == 0
    with tarfile.open(tmp_path / "x.tar.gz") as t:
        names = {unicodedata.normalize("NFC", m.name.partition("/")[2]) for m in t if m.isfile()}
    assert names == {".dockerignore", "qis/__init__.py", "qis_server/__init__.py", "requirements-server.txt", "docs/서버_설치.md", "deploy/server/compose.yaml", "LICENSE",
                     "NOTICE"}


def test_the_image_tree_is_enough(new_url, archive, tmp_path):  # noqa: F811
    """배포 파일에서 이미지에 넣는 것만으로 모든 명령이 돎."""
    app, src, (put, out) = tmp_path / "app", unpack(archive, tmp_path / "src"), ignored()
    app.mkdir()
    for d in put:
        (shutil.copytree if (src / d).is_dir() else shutil.copy)(src / d, app / d)
    assert not any((app / x).exists() for x in out)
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
    assert {c for c, _ in cmds} == {"useradd", "import", "backup", "restore", "clearfiles", "usedb", "removeold"}
    for c, rest in cmds:
        for opt in re.findall(r"--[a-z-]+", rest):
            r = subprocess.run([sys.executable, "-m", "qis_server", c, "--help"], cwd=ROOT, capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            assert opt in r.stdout, (c, opt)
    for name in re.findall(r"^#? ?([A-Z_]+)=", text(".env.example"), re.M):
        assert name in guide or name in text("compose.yaml"), name


def test_health_check_logs_in_as_the_server():
    db = code("compose.yaml").split("\n  app:")[0]
    probe = re.search(r"test: (\[.*\])", db)[1]
    assert '"psql"' in probe and '"-U", "qis_app"' in probe and '"${QIS_DB_NAME:-qis}"' in probe


def test_scripts_are_readable_by_the_shell():
    for sh in [ROOT / "tools" / "server_smoke.sh", ROOT / "tools" / "pack_image.sh", DEPLOY / "update.sh"]:
        assert subprocess.run(["bash", "-n", str(sh)], capture_output=True).returncode == 0


def test_guide_names_the_release_files():
    guide, release = ((ROOT / f).read_text(encoding="utf-8") for f in ("docs/서버_설치.md", ".github/workflows/release.yml"))
    for f in ("QIS-server.tar.gz", "qis-server-image.tar.gz"):
        assert f in guide and f in release
    used = set(re.findall(r"^    image: ([a-z]+:\S+)$", code("compose.yaml"), re.M))
    assert len(used) == 2 and all(f"docker pull --platform linux/amd64 {x}" in guide for x in used)      # 이미지 파일에 없는 둘
    (save,) = re.findall(r"docker save .*", guide)
    assert "--platform linux/amd64" in save and all(x in save for x in used) and "|" not in save         # 앞이 실패한 채로 이어지지 않게
    smoke = (ROOT / "tools" / "server_smoke.sh").read_text(encoding="utf-8")
    assert '"docker save" in x' in smoke and all(x in smoke for x in used)
