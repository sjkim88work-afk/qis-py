"""DB 와 데이터 폴더의 짝 — 설치 안내대로면 DB <이름> 의 첨부는 /data/<이름> 에 있고, 되살리면 새 이름의 짝이 옆에 하나 더 생김.

· used.json (/data 에): 서버가 마지막으로 쓴 DB (used). 다른 DB 로 켜려 하면 멈춤 (check) — 옛 .env 로 켜져 옛 데이터에 입력하지 않게.
  되살린 DB (restore) 와 관리자가 usedb 로 허락한 DB 는 한 번 받아들임 (allow)
· 옛 짝을 지우기 (Old) — 지금 쓰는 것 · 마지막으로 쓴 것은 지우지 않고, 마지막으로 쓴 것을 모르면 아무것도 지우지 않음
짝이 아닌 설치 (폴더의 이름이 DB 의 이름과 다름) 에서는 적지도 막지도 않음.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from pathlib import Path

import psycopg
import psycopg.sql
from psycopg.conninfo import make_conninfo

from qis.write.writer import now as stamp

log = logging.getLogger("qis.server.place")
NOTE = "used.json"
NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
ASIDE = re.compile(r"files_old_[0-9]{8}_[0-9]{6}")          # clearfiles 가 옆으로 옮긴 것
SYSTEM = {"postgres", "template0", "template1"}


class PlaceError(Exception):
    """하지 않음 — 글을 그대로 보여도 됨."""


def _me(db) -> dict:
    return {"db": db.q1("SELECT current_database() d")["d"], "id": db.db_id()}


def _read(data: Path) -> dict:
    """마지막으로 쓴 DB {db, id, at, allowed}. 없거나 읽을 수 없으면 {}."""
    try:
        x = json.loads((data.parent / NOTE).read_text(encoding="utf-8"))
        return x if isinstance(x["db"], str) and isinstance(x["id"], str) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("마지막으로 쓴 DB 를 적은 것을 읽지 못함 (%s)", type(e).__name__)
        return {}


def _write(data: Path, x: dict) -> bool:
    to = data.parent / NOTE
    tmp = to.with_name(f"{NOTE}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(x), encoding="utf-8")
        os.replace(tmp, to)
        return True
    except OSError as e:                        # 적지 못한다고 서버를 막지 않음
        log.warning("마지막으로 쓴 DB 를 적지 못함 (%s)", type(e).__name__)
        return False


def check(db, data: Path) -> None:
    """서버를 켤 때: 마지막으로 쓴 DB 와 다르면 PlaceError. 아무것도 적지 않음."""
    data, me = Path(data).resolve(), _me(db)
    if data.name != me["db"]:
        return
    was = _read(data)
    if was and me["db"] != was["db"] and me["id"] != was["id"] and was.get("allowed") != me:
        raise PlaceError(f"마지막으로 쓴 DB 는 {was['db']} 인데 지금 설정은 {me['db']} 입니다 — 옛 데이터로 켜지 않으려고 멈췄습니다. "
                         f"잘못 바뀐 것이면 .env 의 QIS_DB_NAME 을 {was['db']} 로 고치세요. 일부러 바꾼 것이면 usedb {me['db']} 명령을 한 번 한 뒤 켜세요 (설치 안내 7장)")


def used(db, data: Path) -> None:
    """서버가 켜진 뒤: 마지막으로 쓴 DB 로 적음. 이 DB 를 허락한 것은 이것으로 씀."""
    data, me = Path(data).resolve(), _me(db)
    if data.name != me["db"]:
        return
    was = _read(data)
    left = was.get("allowed")
    _write(data, {**me, "at": stamp(), "allowed": left if left != me and was.get("db") == me["db"] else None})


def allow(db, data: Path) -> bool:
    """다음에 이 DB 로 켜는 것을 받아들임."""
    data, me = Path(data).resolve(), _me(db)
    was = _read(data)
    return data.name != me["db"] or not was or _write(data, {**was, "allowed": me})


class Old:
    """지울 옛 짝. 만들면서 지워도 되는지 봄 (아니면 PlaceError) — remove 를 부르기 전에는 아무것도 바꾸지 않음."""

    def __init__(self, url: str, db, data: Path, name: str):
        self.url, self.name, self.has_db = url, name, False
        data, me = Path(data).resolve(), _me(db)
        if data.name != me["db"]:
            raise PlaceError("데이터 폴더의 이름이 DB 의 이름과 다른 설치입니다 — 무엇이 옛것인지 알 수 없습니다")
        aside = ASIDE.fullmatch(name)
        if not aside and (not NAME.fullmatch(name) or name in SYSTEM):
            raise PlaceError("이름이 올바르지 않습니다")
        if name == me["db"]:
            raise PlaceError(f"지금 쓰는 데이터입니다 ({name})")
        last = _read(data).get("db")
        if last is None:
            raise PlaceError("서버가 마지막으로 쓴 DB 를 알 수 없습니다 — 서버를 한 번 켠 뒤 하세요")
        if name == last:
            raise PlaceError(f"서버가 마지막으로 쓴 데이터입니다 ({name}) — .env 의 QIS_DB_NAME 이 맞는지 보세요")
        self.root, self.live = data if aside else data.parent, data
        self.dir = self.root / name
        if self.dir.is_symlink() or self.dir.exists() and not self.dir.is_dir():
            raise PlaceError(f"{name} 폴더가 보통 폴더가 아닙니다")
        self.what = [f"폴더 {self.dir}"] if self.dir.exists() else []
        if aside:
            if self.what and not db.q1("SELECT 1 x FROM records LIMIT 1"):
                raise PlaceError("서버의 DB 가 비어 있습니다 — 이 첨부가 필요할 수 있으니 데이터를 옮긴 뒤에 하세요")
        elif db.q1("SELECT 1 x FROM pg_database WHERE datname=?", (name,)):
            self.has_db = True
            self.what.insert(0, self._look())
        if not self.what:
            raise PlaceError(f"{name} 이라는 옛 데이터가 없습니다")

    def _look(self) -> str:
        try:
            with psycopg.connect(make_conninfo(self.url, dbname=self.name), autocommit=True) as c:
                tables = {r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")}
                # 저절로 도는 정리 (autovacuum) 는 빼고 셈. 다른 사용자의 접속은 종류가 보이지 않고 (NULL) 사용자만 보임
                others = c.execute("SELECT COUNT(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() "
                                   "AND (backend_type='client backend' OR backend_type IS NULL AND usesysid IS NOT NULL)").fetchone()[0]
                if tables and not {"records", "db_id", "meta", "audit"} <= tables:
                    raise PlaceError(f"{self.name} 은 QIS 서버의 DB 가 아닙니다")
                if others:
                    raise PlaceError(f"{self.name} 에 접속한 프로그램이 있습니다 — 누가 쓰는 중입니다")
                n, last = c.execute("SELECT (SELECT COUNT(*) FROM records WHERE deleted=0), (SELECT MAX(ts) FROM audit)").fetchone() if tables else (0, None)
        except psycopg.Error as e:
            raise PlaceError(f"DB 를 열어 볼 수 없습니다: {self.name} ({type(e).__name__})") from None
        return f"DB {self.name} (기록 {n}, 마지막 변경 {last or '없음'})"

    def remove(self) -> None:
        """DB 를 먼저 — 접속한 곳이 있으면 PostgreSQL 이 거부하고 폴더도 그대로."""
        at = self.dir.resolve()                 # 이름을 보는 곳이 틀렸더라도 쓰는 첨부를 지우지 않게
        if self.dir.is_symlink() or at.parent != self.root or at.name != self.name or self.live.is_relative_to(at):
            raise PlaceError(f"지울 옛 폴더가 아닙니다: {self.dir}")
        if self.has_db:
            try:
                with psycopg.connect(self.url, autocommit=True) as c:
                    c.execute(psycopg.sql.SQL("DROP DATABASE {}").format(psycopg.sql.Identifier(self.name)))
            except psycopg.Error as e:
                raise PlaceError(f"DB 를 지울 수 없습니다: {self.name} ({type(e).__name__})") from None
        try:
            if self.dir.exists():
                shutil.rmtree(self.dir)
        except OSError as e:
            raise PlaceError(f"폴더를 다 지우지 못했습니다: {self.dir} ({type(e).__name__}) — 같은 명령을 다시 하세요") from None
