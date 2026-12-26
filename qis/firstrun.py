"""첫 실행 — 데이터 폴더에 qis.db 가 없을 때 (새 컴퓨터): 기존 데이터를 가져오거나 빈 데이터로 시작 (2026-12-23).

이 파일은 화면 없이 도는 일만 한다 (고르는 창은 qis/ui/firstrun_dlg.py).
  · 원본 (다른 컴퓨터에서 복사해 온 qis.db · 백업 DB) 은 바꾸지 않는다.
  · qis.db 는 임시 파일에서 검사까지 마친 뒤 한 번에 이름을 바꿔 놓는다 — 실패하면 qis.db 는 생기지 않고, 다음에 켤 때 다시 고른다.
  · 이미 있는 qis.db 는 어떤 경우에도 덮어쓰지 않는다.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path

from . import backup as B
from .paths import DB_NAME, db_path
from .write.relational import REL_VERSION
from .write.schema import SCHEMA_4


class FirstRunError(Exception):
    pass


def needed(data_dir: Path) -> bool:
    """고르는 창을 띄울 때인가. 아래는 예전처럼 오류로 알린다 — 데이터가 다른 곳에 있는데 빈 데이터로 시작하지 않게:
    qis.json · QIS_DB_URL 로 다른 DB 파일을 정함 (외장 디스크가 빠졌을 수 있음) · 끝나지 못한 복원 · 복원 전에 보관한 DB 가 있음."""
    p = db_path(data_dir)
    if p.exists() or p != Path(data_dir) / DB_NAME:
        return False
    return not p.with_name(p.name + ".restoring").exists() and not B.kept_dbs(data_dir, p)


def local_backups(data_dir: Path) -> list[Path]:
    """이 데이터 폴더에 남아 있는 백업 DB (오래된 것부터)."""
    return sorted((Path(data_dir) / "backup" / "db").glob("*.sqlite"), key=lambda p: p.stat().st_mtime)


def files_dir_of(src: Path) -> Path | None:
    """고른 DB 의 첨부 폴더: qis.db 옆의 files/ (데이터 폴더를 복사해 온 것) 또는 backup/files/ (백업 DB). 없으면 None."""
    src = Path(src).resolve()
    if (src.parent / "files").is_dir():
        return src.parent / "files"
    d = B.backup_files_dir(src)
    return d if src.parent.name == "db" and d.is_dir() else None


def inspect(src: Path) -> dict:
    """가져오기 전 검사 (backup.check) + 첨부 폴더 · 첨부 수. 쓸 수 없으면 FirstRunError."""
    try:
        info = B.check(Path(src))
    except (B.RestoreError, OSError, sqlite3.Error) as e:
        raise FirstRunError(str(e)) from e
    d = files_dir_of(src)
    info["files_dir"] = d
    info["files"] = sum(1 for p in d.rglob("*.json") if not p.relative_to(d).parts[0].startswith("_")) if d else 0
    return info


def _place(tmp: Path, dest: Path) -> None:
    if dest.exists():
        raise FirstRunError(f"데이터 파일이 이미 있습니다: {dest}")
    # 앞선 qis.db 의 -wal 이 남아 있으면 새 DB 위에 적용될 수 있음 — 지우지 않고 이름만 바꿔 둠
    for suf in ("-wal", "-shm"):
        f = Path(str(dest) + suf)
        if f.exists():
            os.replace(f, B.free_name(f.with_name(f.name + ".old")))
    os.replace(tmp, dest)


def _drop(tmp: Path) -> None:
    for suf in ("", "-journal", "-wal", "-shm"):
        Path(str(tmp) + suf).unlink(missing_ok=True)


def create_empty(data_dir: Path) -> Path:
    """빈 qis.db (스키마 4) 를 만듦 — v6.1 이 처음 켤 때 만드는 것과 같은 표. 사용자 행은 Writer 가 넣음."""
    dest = db_path(data_dir)
    tmp = dest.with_name(dest.name + ".new")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _drop(tmp)
        con = sqlite3.connect(str(tmp))
        try:
            con.executescript(SCHEMA_4)
            con.executemany("INSERT INTO meta(k,v) VALUES(?,?)",
                            [("schema", "4"), ("seq", "0"), ("created", B.now()), ("rel", REL_VERSION)])
            con.commit()
        finally:
            con.close()
        _place(tmp, dest)
    except (OSError, sqlite3.Error) as e:
        raise FirstRunError(f"데이터 파일을 만들지 못했습니다: {e}") from e
    finally:
        _drop(tmp)
    return dest


def import_from(data_dir: Path, src: Path, prepare=None, dest: Path | None = None) -> dict:
    """src (qis.db · 백업 DB) 와 그 첨부를 데이터 폴더로 복사. 첨부를 먼저, qis.db 를 마지막에 놓음
    (도중에 멈추면 qis.db 가 없으므로 다시 고르게 됨 — 사진이 빠진 채 켜지지 않음). 첨부를 하나라도 못 복사하면 멈춤.
    prepare(임시 DB): 제자리에 놓기 직전에 손볼 일 · dest: DB 를 놓을 곳 (함께 쓰기 — qis/shared.py)."""
    src, dest = Path(src), dest or db_path(data_dir)
    info = inspect(src)
    tmp = dest.with_name(dest.name + ".new")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _drop(tmp)
        with B._snapshot(src, dest.parent) as snap:
            B._stage(snap, tmp, B.check(snap))
        filled, failed = 0, []
        to = Path(data_dir) / "files"
        if info["files_dir"] is not None and info["files_dir"] != to.resolve():
            filled, failed = B.fill_files(to, info["files_dir"])
        if failed:
            raise FirstRunError(f"사진 · 첨부 {len(failed)}개를 복사하지 못했습니다 (예: {failed[0]}). 저장 공간과 원본 폴더를 확인한 뒤 다시 하세요")
        if prepare is not None:
            prepare(tmp)
        _place(tmp, dest)
    except (B.RestoreError, B.BackupError, OSError, shutil.Error, sqlite3.Error) as e:
        raise FirstRunError(f"가져오지 못했습니다: {e}") from e
    finally:
        _drop(tmp)
    return {**info, "files_filled": filled}
