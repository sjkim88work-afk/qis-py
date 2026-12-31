"""DB 와 데이터 폴더의 짝 (qis_server/place.py) · 새 판으로 바꾸기 (deploy/server/update.sh) — 안내 (docs/서버_설치.md) 에 적힌 명령을 그대로 잘라 돌림.
Docker 자리에는 그 명령을 임시 폴더와 임시 DB 로 돌리는 가짜를 둠."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from test_writer_server import att, put

import qis_server.place as P
from qis.write.attach import FileOps, path_of
from qis_server.__main__ import main

from .conftest import PG_URL
from .test_backup import box, new_url, opened, rot  # noqa: F401 (pytest 준비물)
from .test_import import snap
from .test_pg import writer

pytestmark = pytest.mark.skipif(os.name == "nt", reason="서버는 리눅스")
ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "docs" / "서버_설치.md").read_text(encoding="utf-8")

DOCKER = r'''
import json, os, re, subprocess, sys
a, box = sys.argv[1:], os.environ["FAKE"]
state = json.load(open(box + "/state.json"))
def configured():
    x = re.findall(r"^QIS_DB_NAME=(\S+)", open(".env", encoding="utf-8").read(), re.M)
    return x[-1] if x else state["first"]
assert a[0] == "compose", a
with open(box + "/log", "a", encoding="utf-8") as f:
    f.write(json.dumps([os.getcwd(), *a[1:]]) + "\n")
if a[1] in ("exec", "run"):
    i = a.index("app")
    name = configured() if a[1] == "run" else state["running"]
    if name is None:
        sys.exit("service is not running")
    env = {**os.environ, "QIS_SERVER_DB_URL": state["url"].replace("NAME", name), "QIS_SERVER_DATA": state["data"] + "/" + name, "QIS_SERVER_BACKUP": state["backup"]}
    cmd = a[i + 1:]
    if cmd[0] == "python":
        cmd[0], env["PYTHONPATH"] = sys.executable, state["root"]
    sys.exit(subprocess.run(cmd, env=env).returncode)
if a[1] == "up":
    state["running"] = configured()
    json.dump(state, open(box + "/state.json", "w"))
'''


def blocks(text: str) -> list[str]:
    """안내의 명령 묶음 (들여쓰기를 뺌)."""
    return [re.sub(rf"^{x[1]}", "", x[2], flags=re.M) for x in re.finditer(r"^( *)```\n(.*?)^ *```", text, re.M | re.S)]


def part(start: str, end: str) -> str:
    i = GUIDE.index(start)
    return GUIDE[i:GUIDE.index(end, i)]


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    """PATH 앞에 docker · sudo 의 가짜를 둠. run(명령, 입력) 으로 셸에서 돌림."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "docker.py").write_text(DOCKER, encoding="utf-8")
    (b / "docker").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{b}/docker.py" "$@"\n')
    (b / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    for n in ("docker", "sudo"):
        (b / n).chmod(0o755)
    for d in ("data", "backup"):
        (tmp_path / d).mkdir(exist_ok=True)

    class Fake:
        def state(self, **kw):
            p = tmp_path / "state.json"
            s = json.loads(p.read_text()) if p.exists() else {"first": "qis", "running": None, "url": "", "data": str(tmp_path / "data"),
                                                               "backup": str(tmp_path / "backup"), "root": str(ROOT)}
            p.write_text(json.dumps({**s, **kw}))
            return {**s, **kw}

        def run(self, cmd: str, say: str = "", cwd=tmp_path):
            return subprocess.run(["bash", "-ec", cmd], input=say, cwd=cwd, capture_output=True, encoding="utf-8", timeout=60,
                                  env={**os.environ, "PATH": f"{b}{os.pathsep}{os.environ['PATH']}", "FAKE": str(tmp_path), "PYTHONIOENCODING": "utf-8"})
    f = Fake()
    f.state()
    return f


@pytest.fixture()
def two(new_url, opened, tmp_path, fake):  # noqa: F811
    """안내대로 되살린 서버: 옛 DB 와 지금 쓰는 DB, 저마다 기록과 첨부 → (옛 이름, 지금 이름)."""
    out = []
    for _ in range(2):
        db = opened(new_url())
        name = db.q1("SELECT current_database() d")["d"]
        d = tmp_path / "data" / name
        d.mkdir(parents=True)
        assert writer(db, d).sync([put("issues", "i1", 0, title="x", photos=["fa1"])], files=FileOps(put=[att("fa1")]))["files"]["saved"]
        P.check(db, d) if not out else (P.allow(db, d), P.check(db, d))
        db.close()
        out.append(name)
    fake.state(running=out[1], url=make_conninfo(PG_URL, dbname="NAME"))
    return out


def exists(name) -> bool:
    with psycopg.connect(PG_URL) as c:
        return c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone() is not None


# ---------------------------------------------------------------- 옛 데이터 지우기
def test_the_guide_removes_only_the_old_data(two, fake, tmp_path):
    old, now = two
    (cmd,) = [x for x in blocks(part("**옛 데이터 지우기**", "**서버 장비가 고장")) if "printenv" not in x]
    assert len(re.findall(r"\bqis\b", cmd)) == 1, "이름을 적는 자리는 하나"
    was = snap(tmp_path / "data")
    r = fake.run(re.sub(r"\bqis\b", now, cmd), now + "\n")
    assert r.returncode == 1 and "지금 쓰는" in r.stderr and snap(tmp_path / "data") == was and exists(now)
    line = re.sub(r"\bqis\b", old, cmd)
    for said in ("", "\n", "y\n", now + "\n"):
        r = fake.run(line, said)
        assert r.returncode == 1 and "지우지 않았습니다" in r.stderr and snap(tmp_path / "data") == was and exists(old)
    r = fake.run(line, old + "\n")
    assert r.returncode == 0, r.stderr
    assert "기록 1" in r.stdout and not exists(old) and not (tmp_path / "data" / old).exists()
    assert exists(now) and (tmp_path / "data" / now / "files" / "fa" / "fa1.json").exists()
    r = fake.run(line, old + "\n")                                  # 일 년 뒤에 같은 줄을 또 함
    assert r.returncode == 1 and "없습니다" in r.stderr


def test_nothing_is_removed_when_the_settings_are_stale(two, fake, tmp_path):
    """서버가 꺼져 있고 설정이 옛 DB 를 가리켜도, 마지막으로 쓴 것은 지우지 않음."""
    old, now = two
    fake.state(running=old)
    r = fake.run(f"docker compose exec app python -m qis_server removeold {now}", now + "\n")
    assert r.returncode == 1 and "마지막으로 쓴" in r.stderr and exists(now) and (tmp_path / "data" / now).exists()


def test_removeold_refuses(two, fake, tmp_path):
    old, now = two
    was = snap(tmp_path / "data")
    (tmp_path / "outside").mkdir()
    for name in ("..", "../" + old, old.upper(), old + "/", "'" + old + " '", "postgres", "template1", "''", "files_old_1", "없는이름", "none_such"):
        assert fake.run(f"docker compose exec app python -m qis_server removeold {name}", old + "\n").returncode in (1, 2), name
    with psycopg.connect(make_conninfo(PG_URL, dbname=old)):                                    # 누가 접속해 있음
        r = fake.run(f"docker compose exec app python -m qis_server removeold {old}", old + "\n")
        assert r.returncode == 1 and "접속" in r.stderr
    assert snap(tmp_path / "data") == was and exists(old)
    shutil.move(tmp_path / "data" / old, tmp_path / "outside" / old)
    (tmp_path / "data" / old).symlink_to(tmp_path / "outside" / old)
    r = fake.run(f"docker compose exec app python -m qis_server removeold {old}", old + "\n")
    assert r.returncode == 1 and exists(old) and (tmp_path / "outside" / old / "files").exists()


def test_removeold_of_something_else(two, fake, new_url, tmp_path):  # noqa: F811
    """QIS 의 표가 아닌 DB 는 지우지 않음. 만들고 쓰지 않은 빈 DB (멈춘 되살리기) 는 지움."""
    name = re.search(r"qis_t_\w+", new_url())[0]
    cmd = f"docker compose exec app python -m qis_server removeold {name}"
    with psycopg.connect(make_conninfo(PG_URL, dbname=name), autocommit=True) as c:
        c.execute("CREATE TABLE theirs(x int)")
    assert fake.run(cmd, name + "\n").returncode == 1 and exists(name)
    with psycopg.connect(make_conninfo(PG_URL, dbname=name), autocommit=True) as c:
        c.execute("DROP TABLE theirs")
    assert fake.run(cmd, name + "\n").returncode == 0 and not exists(name)


def test_the_guide_clears_what_was_set_aside(two, fake, tmp_path):
    now = two[1]
    (cmd,) = [x for x in blocks(part("## 3.", "## 4.")) if "removeold" in x]
    d = tmp_path / "data" / now / re.search(r"files_old_\w+", cmd)[0]
    d.mkdir()
    (d / "x.json").write_text("{}")
    was = snap(tmp_path / "data" / now / "files")
    assert fake.run(cmd, "\n").returncode == 1 and d.exists()
    assert fake.run(cmd, d.name + "\n").returncode == 0 and not d.exists() and snap(tmp_path / "data" / now / "files") == was


def test_the_guide_puts_one_attachment_back(two, fake, tmp_path):
    now = two[1]
    live = path_of(tmp_path / "data" / now / "files", "fa1")
    (cmd,) = [x for x in blocks(part("**손상된 첨부**", "**다른 장비로")) if "cp -p" in x]
    name = re.search(r"/backup/(\w+)/", cmd)[1]
    keep = path_of(tmp_path / "backup" / name / "files", "fa1")
    keep.parent.mkdir(parents=True)
    shutil.copy2(live, keep)
    good = live.read_bytes()
    rot(live)
    cmd = cmd.replace("/backup/", f"{tmp_path}/backup/")
    assert cmd.count("ab/ab12.json") == 1
    assert fake.run(cmd).returncode != 0 and live.exists()          # 이름을 바꾸지 않고 그대로 한 줄
    r = fake.run(cmd.replace("ab/ab12.json", "fa/fa1.json"))
    assert r.returncode == 0 and live.read_bytes() == good and live.stat().st_mtime_ns == keep.stat().st_mtime_ns and len(list(live.parent.iterdir())) == 1


def test_guide_has_no_bare_removal():
    for line in "\n".join(blocks(GUIDE)).splitlines():
        assert not re.search(r"(^|[\s;&'\"])rm\s|\bdropdb\b|down -v|sudo mv|--delete", line), line
    assert "cp .env.example" not in GUIDE, "다시 하면 쓰던 .env 를 덮음"


# ---------------------------------------------------------------- 마지막으로 쓴 DB
def env(monkeypatch, tmp_path, name) -> None:
    monkeypatch.setenv("QIS_SERVER_DB_URL", make_conninfo(PG_URL, dbname=name))
    monkeypatch.setenv("QIS_SERVER_DATA", str(tmp_path / "data" / name))
    monkeypatch.setenv("QIS_SERVER_BACKUP", str(tmp_path / "backup"))


def started(monkeypatch) -> int:
    import uvicorn
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, **k: [s.close() for s in k["sockets"]])
    return main(["serve", "--port", "0"])


def test_server_does_not_start_on_an_older_database(two, monkeypatch, tmp_path, capsys):
    old, now = two
    env(monkeypatch, tmp_path, now)
    assert started(monkeypatch) == 0 and started(monkeypatch) == 0
    env(monkeypatch, tmp_path, old)
    assert started(monkeypatch) == 1
    err = capsys.readouterr().err
    assert now in err and old in err and f"usedb {old}" in err and "QIS_DB_NAME" in err
    assert main(["usedb", now]) == 1 and started(monkeypatch) == 1              # 설정과 다른 이름은 받지 않음
    assert main(["usedb", old]) == 0 and started(monkeypatch) == 0 and started(monkeypatch) == 0      # 되돌리기
    env(monkeypatch, tmp_path, now)
    assert started(monkeypatch) == 1                                            # 허락은 한 번만


def test_a_restored_database_starts_by_itself(two, new_url, monkeypatch, tmp_path):  # noqa: F811
    old, now = two
    env(monkeypatch, tmp_path, now)
    assert main(["backup"]) == 0
    (b,) = (tmp_path / "backup").iterdir()
    new = re.search(r"qis_t_\w+", new_url())[0]
    env(monkeypatch, tmp_path, new)
    assert main(["restore", str(b)]) == 0
    env(monkeypatch, tmp_path, now)
    assert started(monkeypatch) == 0                                            # 되살려 보기만 함 — 쓰던 것도 그대로 켜짐
    env(monkeypatch, tmp_path, new)
    assert started(monkeypatch) == 0


@pytest.mark.parametrize("bad", ["", "{", "[]", '{"db": 3}'])
def test_a_broken_note_does_not_stop_the_server(two, monkeypatch, tmp_path, bad):
    (tmp_path / "data" / P.NOTE).write_text(bad)
    env(monkeypatch, tmp_path, two[0])
    assert started(monkeypatch) == 0


def test_no_note_when_folder_and_database_are_not_a_pair(two, opened, tmp_path):  # noqa: F811
    db = opened(make_conninfo(PG_URL, dbname=two[0]))
    (tmp_path / "x" / "data").mkdir(parents=True)
    P.check(db, tmp_path / "x" / "data")
    assert [p.name for p in (tmp_path / "x").iterdir()] == ["data"]


# ---------------------------------------------------------------- 업데이트
def version(opt: Path, name: str, v: str) -> Path:
    d = opt / name / "deploy" / "server"
    d.mkdir(parents=True)
    shutil.copy2(ROOT / "deploy" / "server" / "update.sh", d)
    (opt / name / "V").write_text(v)
    return d


@pytest.fixture()
def opt(tmp_path, fake):
    o = tmp_path / "opt"
    d = version(o, "qis", "v1")
    (d / ".env").write_text("QIS_HOST=x\n# QIS_DB_NAME=qis\n")
    (d / ".env").chmod(0o600)
    (d / "certs").mkdir()
    (d / "certs" / "server.key").write_text("k1")
    fake.state(running="qis")
    return o


def steps() -> list[str]:
    return blocks(part("## 8.", "## 9."))


def update(opt, fake) -> None:
    for x in [s.replace("/opt/", f"{opt}/") for s in steps() if "back" not in s]:
        r = fake.run(x, cwd=opt / "qis" / "deploy" / "server" if (opt / "qis").exists() else opt)
        assert r.returncode == 0, (x, r.stderr)


def back(opt, fake):
    (x,) = [s for s in steps() if "back" in s]
    return fake.run(x.replace("/opt/", f"{opt}/"))


def test_update_twice_and_back(opt, fake, tmp_path):
    server = opt / "qis" / "deploy" / "server"
    version(opt, "qis-new", "v2")
    update(opt, fake)
    assert (opt / "qis" / "V").read_text() == "v2" and (server / "certs" / "server.key").read_text() == "k1"
    (server / ".env").write_text("QIS_HOST=x\nQIS_DB_NAME=qis2\n")              # 그사이 되살림
    fake.state(running="qis2")
    version(opt, "qis-new", "v3")
    update(opt, fake)
    assert (opt / "qis" / "V").read_text() == "v3" and "QIS_DB_NAME=qis2" in (server / ".env").read_text()
    assert fake.state()["running"] == "qis2" and (server / ".env").stat().st_mode & 0o77 == 0
    (server / ".env").write_text("QIS_HOST=x\nQIS_DB_NAME=qis3\n")              # 새 판에서 또 되살림
    assert (r := back(opt, fake)).returncode == 0, r.stderr
    assert (opt / "qis" / "V").read_text() == "v2" and "QIS_DB_NAME=qis3" in (server / ".env").read_text()      # 바로 앞의 판 · 지금 쓰는 설정
    assert fake.state()["running"] == "qis3"
    assert back(opt, fake).returncode != 0 and (opt / "qis" / "V").read_text() == "v2"                          # 두 번 해도 더 옛 판으로 가지 않음
    assert sorted((p / "V").read_text() for p in opt.iterdir()) == ["v1", "v2", "v3"]                           # 지운 것이 없음
    version(opt, "qis-new", "v4")
    update(opt, fake)
    assert (opt / "qis" / "V").read_text() == "v4" and "QIS_DB_NAME=qis3" in (server / ".env").read_text()


def tree(o) -> dict:
    return {str(p.relative_to(o)): p.read_bytes() for p in o.rglob("*") if p.is_file()}


@pytest.mark.parametrize("what", ["other_db", "env_in_new", "no_env", "from_current", "certs_in_new"])
def test_update_refuses(opt, fake, what):
    new = version(opt, "qis-new", "v2")
    script = new / "update.sh"
    if what == "other_db":
        fake.state(running="qis2")
    elif what == "env_in_new":
        (new / ".env").write_text("x")
    elif what == "certs_in_new":
        (new / "certs").mkdir()
    elif what == "no_env":
        (opt / "qis" / "deploy" / "server" / ".env").unlink()
    else:
        script = opt / "qis" / "deploy" / "server" / "update.sh"
    was = tree(opt)
    r = fake.run(f"bash {script}")
    assert r.returncode == 1 and "바꾸지 않았습니다" in r.stderr and tree(opt) == was


def test_update_that_cannot_finish_changes_nothing(opt, fake, tmp_path):
    """폴더의 이름을 바꾸다 실패함 — 쓰던 폴더가 제자리에 있음."""
    version(opt, "qis-new", "v2")
    real = shutil.which("mv")
    (tmp_path / "bin" / "mv").write_text(f'#!/bin/sh\ncase "$1" in */qis-new) exit 1;; esac\nexec {real} "$@"\n')
    (tmp_path / "bin" / "mv").chmod(0o755)
    was = tree(opt)
    r = fake.run(f"bash {opt}/qis-new/deploy/server/update.sh")
    assert r.returncode == 1 and "바꾸지 않았습니다" in r.stderr and tree(opt) == was


def test_update_when_the_server_is_off(opt, fake):
    fake.state(running=None)
    version(opt, "qis-new", "v2")
    r = fake.run(f"bash {opt}/qis-new/deploy/server/update.sh")
    assert r.returncode == 0 and "견주지 못했습니다" in r.stdout and (opt / "qis" / "V").read_text() == "v2"
