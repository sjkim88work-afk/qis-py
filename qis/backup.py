"""백업 · 복원 · 서버판 data 폴더 가져오기 (6단계-사2a) — v6.1 qis/backup.py · restore.py · desktop/core.py 와 같은 일.

백업 (지금 백업 · 매일 자동):
  backup/db/qis_YYYYMMDD_HHMM.sqlite      DB 전체 사본 (SQLite 온라인 백업 → 임시 파일 → 검사 → 이름 바꾸기)
  backup/json/QIS_서버백업_YYYYMMDD.json   기록 전체 (v6 store.export 와 같은 모양, 사진 제외)
  backup/files/…                          첨부 사본 (새 파일 · 바뀐 파일만)
  있는 파일은 덮어쓰지 않음 — 같은 이름이 있으면 _2 · _3 … 를 붙임.

복원 · 가져오기 (지금 DB 를 바꾸는 일):
  1. 원본 검사 — integrity_check · 스키마 4 · 관계형 표 판 · 건수 (원본은 바꾸지 않음)
  2. 원본을 qis.db.restoring 으로 복사 (SQLite 백업 — WAL 내용까지) 하고 다시 검사 · 건수 확인
  3. 프로그램의 DB 연결을 닫고 지금 qis.db (+ -wal · -shm) 를 data/restore_before_<시각>/ 로 옮김 (지우지 않음)
  4. os.replace 로 qis.db.restoring → qis.db (한 번에 바뀜 — 반쯤 쓴 qis.db 는 생기지 않음)
  5. 다시 검사 · 건수 확인 · 다시 열기 · 기록 읽기
  어느 걸음에서든 실패하면 옮겨 둔 파일을 제자리로 되돌리고 원래 DB 를 다시 엶 (메모리의 기록은 그대로).
  6. 성공하면 백업 폴더의 files/ 에서 지금 없는 첨부만 채움 (있는 첨부는 덮어쓰지 않음)
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .db import SUPPORTED_SCHEMA
from .write.relational import REL_VERSION

COLLS = ("suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections")
NEED_TABLES = ("meta", "records", "users", "record_versions", "audit")


class BackupError(Exception):
    pass


class RestoreError(Exception):
    """broken: 되돌린 뒤 DB 를 다시 열지 못함 (또는 되돌리지 못함) — 프로그램은 저장하지 말아야 함 (보기 전용으로)."""

    def __init__(self, msg: str, broken: bool = False):
        super().__init__(msg)
        self.broken = broken


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---------------------------------------------------------------- 파일 도우미
def free_name(p: Path) -> Path:
    """있는 파일을 덮어쓰지 않을 이름 — 없으면 그대로, 있으면 이름_002 · 이름_003 … (세 자리 — 이름순 = 만든 순서라 보관 개수 정리와 맞음)."""
    if not p.exists():
        return p
    for n in range(2, 1000):
        q = p.with_name(f"{p.stem}_{n:03d}{p.suffix}")
        if not q.exists():
            return q
    raise BackupError(f"같은 이름의 파일이 너무 많습니다: {p}")


def _tmp_of(p: Path) -> Path:
    return p.with_name(p.name + ".tmp")


def _put_new(tmp: Path, dest: Path) -> None:
    """임시 파일을 dest 로 (os.replace — 한 번에). dest 가 이미 있으면 덮어쓰지 않고 멈춤."""
    if dest.exists():
        raise BackupError(f"같은 이름의 파일이 이미 있습니다: {dest}")
    os.replace(tmp, dest)


def _move(a: Path, b: Path) -> None:
    """파일 옮기기. 다른 디스크면 (db_url 로 DB 를 다른 곳에 둔 경우) 복사 → 이름 바꾸기 → 원본 지우기."""
    try:
        os.replace(a, b)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        t = _tmp_of(b)
        try:
            shutil.copy2(a, t)
            os.replace(t, b)
        finally:
            t.unlink(missing_ok=True)              # 디스크가 차서 복사가 끊겨도 반쪽 파일을 남기지 않음
        os.unlink(a)


def _integrity(con: sqlite3.Connection) -> str:
    return con.execute("PRAGMA integrity_check").fetchone()[0]


@contextmanager
def open_ro(path: Path, tmp_root: Path | None = None):
    """원본 폴더를 전혀 바꾸지 않고 DB 를 읽음.
    -wal 이 없으면 immutable 로 바로 엶 (-shm 을 만들지 않음 — v6 inspect_file 과 같음).
    -wal 이 있으면 (서버판이 켜져 있다 꺼진 채) qis.db · -wal 을 임시 폴더에 복사해 거기서 엶 — 원본의 -shm 도 건드리지 않음."""
    path = Path(path)
    wal = Path(str(path) + "-wal")
    if not (wal.exists() and wal.stat().st_size > 0):
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=10)
        try:
            yield con
        finally:
            con.close()
        return
    with tempfile.TemporaryDirectory(dir=tmp_root, prefix="qis_read_") as d:
        q = Path(d) / path.name
        shutil.copy2(path, q)
        shutil.copy2(wal, Path(str(q) + "-wal"))
        con = sqlite3.connect(str(q), timeout=10)
        try:
            yield con
        finally:
            con.close()


def inspect_file(path: Path) -> dict:
    """QIS DB 파일을 읽기 전용으로 열어 무결성 · 스키마 · 순번 · 건수 · 사용자 수 (v6 SqliteDB.inspect_file + 관계형 표 판 · 표 목록)."""
    try:
        with open_ro(path) as con:
            con.row_factory = sqlite3.Row
            ok = _integrity(con)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            meta = {r["k"]: r["v"] for r in con.execute("SELECT k,v FROM meta")}
            colls = {r["coll"]: r["n"] for r in con.execute(
                "SELECT coll, COUNT(*) n FROM records WHERE deleted=0 GROUP BY coll ORDER BY coll")}
            users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    except sqlite3.DatabaseError as e:
        raise RestoreError(f"QIS 백업 DB가 아닙니다: {e}") from e
    try:
        schema, seq = int(meta.get("schema") or 0), int(meta.get("seq") or 0)
    except ValueError as e:
        raise RestoreError(f"QIS 백업 DB가 아닙니다: {e}") from e
    return {"integrity": ok, "schema": schema, "seq": seq, "records": colls, "users": users,
            "rel": meta.get("rel"), "tables": sorted(tables)}


def check(src: Path) -> dict:
    """복원 · 가져오기 전에 원본 검사 (v6 restore.check + 이 프로그램이 저장할 수 있는 DB 인지)."""
    src = Path(src)
    if not src.is_file():
        raise RestoreError(f"백업 파일이 없습니다: {src}")
    info = inspect_file(src)
    if info["integrity"] != "ok":
        raise RestoreError(f"백업 파일이 손상됐습니다 (integrity_check: {info['integrity']})")
    if info["schema"] != SUPPORTED_SCHEMA:
        raise RestoreError(f"이 백업은 스키마 {info['schema']} 입니다. 이 프로그램은 스키마 {SUPPORTED_SCHEMA} (v6.0 · v6.1) 만 복원합니다 — "
                           "v6.1 에서 복원하세요")
    missing = [t for t in NEED_TABLES if t not in info["tables"]]
    if missing:
        raise RestoreError(f"v6 관계형 표가 없는 DB 입니다 ({', '.join(missing)}) — v6.1 에서 복원하세요")
    try:
        rel = int(info["rel"]) if info["rel"] is not None else 0
    except ValueError:
        rel = 0
    if rel > int(REL_VERSION):
        raise RestoreError(f"이 백업은 더 새 판의 QIS 가 만든 관계형 표(판 {info['rel']})를 씁니다 — 이 프로그램을 새 판으로 바꾼 뒤 복원하세요")
    return info


def copy_db(src: Path, dest: Path) -> None:
    """DB 파일을 원본은 바꾸지 않고 WAL 내용까지 담아 한 파일로 복사 (v6 SqliteDB.copy_file)."""
    with open_ro(src, tmp_root=Path(dest).parent) as con:
        out = sqlite3.connect(str(dest))
        try:
            con.backup(out)
        finally:
            out.close()


def records_text(path_or_conn) -> str:
    """시험 · 확인용: 지워지지 않은 기록 전체를 한 글자로."""
    sql = "SELECT coll,id,rev,seq,data,deleted FROM records ORDER BY coll,id"
    if isinstance(path_or_conn, sqlite3.Connection):
        rows = path_or_conn.execute(sql).fetchall()
    else:
        with open_ro(path_or_conn) as con:
            rows = con.execute(sql).fetchall()
    return json.dumps([list(r) for r in rows], ensure_ascii=False)


# ---------------------------------------------------------------- 백업
def export(conn: sqlite3.Connection) -> dict:
    """v6 Store.export — 종류별 기록 + 설정 · BOM + meta. 같은 SQL (같은 순서)."""
    out: dict = {c: [] for c in COLLS}
    for coll, rid, data in conn.execute("SELECT coll,id,data FROM records WHERE deleted=0").fetchall():
        d = json.loads(data)
        if coll == "doc":
            out[rid] = d
        elif coll in out:
            out[coll].append(d)
    out.setdefault("settings", {})
    out.setdefault("bom", {"updatedAt": "", "rows": []})
    out["meta"] = {"version": 1, "saved": now(), "exportedFrom": "QIS"}
    out["deleted"] = []
    return out


def _cfg_int(writer, k: str, default: int) -> int:
    try:
        return int(writer.cfg.get(k, default))
    except (TypeError, ValueError):
        return default


def mirror_files(src: Path, dst: Path) -> int:
    """첨부 사본 — 새 파일 · 바뀐 파일 (크기 · 시각) 만 복사, 지우지 않음 (v6 _mirror_files). 임시 파일 → 이름 바꾸기."""
    n = 0
    if not src.exists():
        return 0
    for p in src.rglob("*.json"):
        q = dst / p.relative_to(src)
        try:
            st = p.stat()
            if q.exists() and q.stat().st_size == st.st_size and q.stat().st_mtime >= st.st_mtime:
                continue
            q.parent.mkdir(parents=True, exist_ok=True)
            t = _tmp_of(q)
            shutil.copy2(p, t)
            os.replace(t, q)
            n += 1
        except OSError:
            pass
    return n


def prune(d: Path, pat: str, keep: int) -> None:
    """같은 묶음의 오래된 사본 지우기 — 이름순 마지막 keep 개만 둠 (v6 _prune)."""
    for f in sorted(d.glob(pat))[:-max(1, int(keep))]:
        try:
            f.unlink()
        except OSError:
            pass


def _backup_db(conn: sqlite3.Connection, dest: Path) -> None:
    tmp = _tmp_of(dest)
    tmp.unlink(missing_ok=True)
    try:
        out = sqlite3.connect(str(tmp))
        try:
            conn.backup(out)
            ok = _integrity(out)
        finally:
            out.close()
        if ok != "ok":
            raise BackupError(f"백업 사본 검사 실패 (integrity_check: {ok})")
        _put_new(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _write_new(dest: Path, text: str) -> None:
    tmp = _tmp_of(dest)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _put_new(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def run(writer, reason: str = "manual", note: bool = True) -> dict:
    """백업 한 번 (v6 Backup.run). writer: qis.write.Writer (그 연결로 사본을 뜨고 meta · 변경 이력을 씀).
    note=False: meta · 변경 이력을 쓰지 않음 — 가져오기 전 사본 (가져오기 묶음이 이력에 적고, 실패하면 DB 는 하나도 바뀌지 않게)."""
    root = writer.backup_root
    t0 = time.time()
    dt = datetime.now()  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)
    stamp = dt.strftime("%Y%m%d_%H%M")
    day = stamp[:8]
    if reason not in ("auto", "manual"):
        stamp = dt.strftime("%Y%m%d_%H%M%S") + "_" + reason
    (root / "db").mkdir(parents=True, exist_ok=True)
    (root / "json").mkdir(parents=True, exist_ok=True)
    conn = writer.db.conn
    dbf = free_name(root / "db" / f"qis_{stamp}.sqlite")
    _backup_db(conn, dbf)
    jf = free_name(root / "json" / f"QIS_서버백업_{day}.json")
    _write_new(jf, json.dumps(export(conn), ensure_ascii=False))
    copied = mirror_files(writer.data_dir / "files", root / "files")
    keep = _cfg_int(writer, "backup_keep", 30)
    prune(root / "db", "qis_*.sqlite", keep)
    prune(root / "json", "QIS_서버백업_*.json", keep)
    info = {"at": now(), "reason": reason, "db": dbf.name, "files_copied": copied,
            "seconds": round(time.time() - t0, 1), "dir": str(root)}
    if note:
        with writer.db.tx() as c:
            c.execute("INSERT INTO meta(k,v) VALUES('last_backup',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                      (json.dumps(info, ensure_ascii=False),))
            writer.db.audit(c, user=writer.user, action="backup", label=dbf.name, detail=info)
    return info


def last(writer) -> dict | None:
    v = writer.db.get_meta("last_backup")
    try:
        x = json.loads(v) if v else None
    except ValueError:
        return None
    return x if isinstance(x, dict) else None


def due(writer, now_dt: datetime | None = None) -> bool:
    """v6 Backup.due — 정한 시각(기본 2시) 이후이고 마지막 백업이 오늘 전이면."""
    n = now_dt or datetime.now()  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)
    if n.hour < _cfg_int(writer, "backup_hour", 2):
        return False
    lb = last(writer)
    if not lb:
        return True
    try:
        at = datetime.fromisoformat(str(lb["at"]).replace("Z", "+00:00")).astimezone()
    except Exception:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
        return True
    return at.date() < n.date()


def note_error(writer, e: Exception) -> None:
    """자동 백업 실패는 기록만 (v6 last_backup_error)."""
    try:
        with writer.db.tx() as c:
            c.execute("INSERT INTO meta(k,v) VALUES('last_backup_error',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                      (json.dumps({"at": now(), "error": str(e)}, ensure_ascii=False),))
    except Exception:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
        pass


# ---------------------------------------------------------------- 복원
def keep_dir(data_dir: Path) -> Path:
    """지금 DB 를 보관할 폴더 — data/restore_before_<시각>/ (이미 있으면 _2 …)."""
    return free_name(Path(data_dir) / f"restore_before_{datetime.now().strftime('%Y%m%d_%H%M%S')}")  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)


def fill_files(files_dir: Path, src_files: Path) -> tuple[int, list[str]]:
    """src_files 의 첨부 중 지금 없는 것만 채움 (있는 첨부는 덮어쓰지 않음). 돌려줌: (채운 수, 못 채운 파일)."""
    filled, failed = 0, []
    if not src_files.is_dir():
        return 0, []
    for p in src_files.rglob("*.json"):
        q = files_dir / p.relative_to(src_files)
        if q.exists():
            continue
        t = _tmp_of(q)
        try:
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, t)
            os.replace(t, q)
            filled += 1
        except OSError:
            failed.append(str(p))
        finally:
            t.unlink(missing_ok=True)
    return filled, failed


def _same(a: dict, b: dict) -> bool:
    return a["records"] == b["records"] and a["users"] == b["users"] and a["seq"] == b["seq"]


def _stage(src: Path, tmp: Path, info: dict) -> None:
    """원본을 qis.db.restoring 으로 복사하고 다시 검사 — 원본과 건수 · 순번이 같아야 함."""
    tmp.unlink(missing_ok=True)
    copy_db(src, tmp)
    got = check(tmp)
    if not _same(got, info):
        raise RestoreError("복사한 DB 의 건수가 원본과 다릅니다 — 원본을 쓰는 프로그램(QIS 서버판 등)을 끈 뒤 다시 하세요")


def _aside(dest: Path, keep: Path) -> list[str]:
    """dest (+ -wal · -shm) 를 keep 으로. 하나라도 못 옮기면 옮긴 것을 되돌리고 멈춤."""
    keep.mkdir(parents=True, exist_ok=False)
    moved: list[str] = []
    try:
        for suf in ("", "-wal", "-shm"):
            f = Path(str(dest) + suf)
            if f.exists():
                _move(f, keep / f.name)
                moved.append(f.name)
    except BaseException:
        _back(dest, keep, moved, restored=False)
        raise
    return moved


def _back(dest: Path, keep: Path, moved: list[str], restored: bool = True) -> None:
    """keep 에 옮겨 둔 파일을 제자리로.
    restored: 옮기기를 마친 뒤 (그 자리의 -wal · -shm 은 복원한 DB 의 것) — 먼저 지움 (원래 DB 위에 적용되지 않게).
    옮기다 실패한 경우 (restored=False) 그 자리에 남은 -wal · -shm 은 원래 DB 의 것이라 건드리지 않음."""
    if restored:
        for suf in ("-wal", "-shm"):
            Path(str(dest) + suf).unlink(missing_ok=True)
    for name in sorted(moved, key=len):         # qis.db 먼저, 그다음 -wal · -shm
        _move(keep / name, dest.parent / name)
    try:
        keep.rmdir()                            # 비었으면 (모두 되돌렸으면) 폴더도 지움
    except OSError:
        pass


def restore(data_dir: Path, dest: Path, src: Path, *, close: Callable[[], None], reopen: Callable[[], None],
            load: Callable[[], object], files_from: list[Path] | None = None) -> tuple[dict, object]:
    """src (백업 DB 파일 · 서버판 qis.db) 로 지금 DB(dest) 를 바꿈. close · reopen: 프로그램의 DB 연결 닫기 · 다시 열기.
    load: 다시 연 DB 에서 기록을 읽어 돌려줌 (화면에 넣을 것). 어느 걸음에서든 실패하면 원래 DB 로 되돌리고 다시 열고 RestoreError.
    돌려줌: (결과, load 의 값)."""
    src, dest = Path(src), Path(dest)
    if src.resolve() == dest.resolve():
        raise RestoreError("지금 쓰고 있는 DB 파일입니다")
    with _snapshot(src, dest.parent) as snap:
        return _restore(data_dir, dest, src, snap, close=close, reopen=reopen, load=load, files_from=files_from)


@contextmanager
def _snapshot(src: Path, tmp_root: Path):
    """복원 한 번에 원본을 한 번만 복사 — -wal 이 있으면 (서버판이 켜진 채 꺼짐) qis.db · -wal 을 임시 폴더에 복사하고
    WAL 을 합쳐 한 파일로 만듦 (그 뒤의 검사 · 복사는 이 파일을 immutable 로 엶 — 다시 복사하지 않음). 원본 폴더는 바꾸지 않음."""
    wal = Path(str(src) + "-wal")
    if not (wal.exists() and wal.stat().st_size > 0):
        yield src
        return
    with tempfile.TemporaryDirectory(dir=tmp_root, prefix="qis_read_") as d:
        q = Path(d) / src.name
        shutil.copy2(src, q)
        shutil.copy2(wal, Path(str(q) + "-wal"))
        try:
            con = sqlite3.connect(str(q), timeout=10)
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                con.execute("PRAGMA journal_mode=DELETE")
            finally:
                con.close()
        except sqlite3.DatabaseError as e:
            raise RestoreError(f"QIS 백업 DB가 아닙니다: {e}") from e
        yield q


def _restore(data_dir: Path, dest: Path, src: Path, snap: Path, *, close, reopen, load, files_from) -> tuple[dict, object]:
    info = check(snap)
    tmp = dest.with_name(dest.name + ".restoring")
    try:
        try:
            _stage(snap, tmp, info)
        except RestoreError:
            raise
        except Exception as e:
            raise RestoreError(f"백업을 복사하지 못했습니다: {e}") from e
        close()
        try:
            keep = keep_dir(data_dir)
            moved = _aside(dest, keep)
        except BaseException as e:
            _reopen_or_fail(reopen, f"지금 DB 는 제자리({dest})에 그대로 있습니다")
            raise RestoreError(f"지금 DB 를 보관 폴더로 옮기지 못했습니다 (그대로 둠): {e}") from e
        try:
            os.replace(tmp, dest)
            after = check(dest)
            if not _same(after, info):
                raise RestoreError("복원한 DB의 건수가 백업과 다릅니다")
            reopen()
            out = load()
            _mark_done(keep, src)
        except BaseException as e:
            try:
                close()
                _back(dest, keep, moved)
            except BaseException as e2:  # noqa: BLE001 — 어떤 실패든 알리거나 되돌림
                raise RestoreError(f"복원하지 못했고 되돌리지도 못했습니다: {e2} — 원래 DB 는 {keep} 에 있습니다", broken=True) from e
            _reopen_or_fail(reopen, f"원래 DB 는 제자리({dest})로 되돌렸습니다")
            if isinstance(e, RestoreError):
                raise
            raise RestoreError(f"복원하지 못했습니다 (원래 DB 로 되돌림): {e}") from e
    finally:
        tmp.unlink(missing_ok=True)
    filled, failed = 0, []
    for d in files_from or []:
        n, f = fill_files(Path(data_dir) / "files", d)
        filled += n
        failed += f
    res = {k: info[k] for k in ("records", "schema", "seq", "users")}
    return {**res, "kept": str(keep) if moved else "", "moved": moved, "files_filled": filled, "files_failed": failed}, out


def _mark_done(keep: Path, src: Path) -> None:
    """복원을 마쳤다는 표시 (켤 때 unfinished_notice 가 봄). 쓰지 못해도 복원은 된 것 — 넘어감."""
    try:
        (keep / DONE_MARK).write_text(f"{now()} 복원을 마쳤습니다 — 원본: {src}\n", encoding="utf-8")
    except OSError:
        pass


def _reopen_or_fail(reopen: Callable[[], None], where: str) -> None:
    try:
        reopen()
    except BaseException as e:
        raise RestoreError(f"복원하지 못했고 DB 를 다시 열지도 못했습니다: {e} — {where}. 프로그램을 다시 켜세요", broken=True) from e


def recover(data_dir: Path, dest: Path) -> str:
    """켤 때: 지난번 복원이 qis.db 를 보관 폴더로 옮긴 뒤 · 바꾸기 전에 멈췄으면 (전원이 꺼짐 같은) 원래 DB 를 되돌림.
    표시: qis.db 가 없고 qis.db.restoring 이 있음. 사용자는 복원 성공을 본 적이 없으므로 원래 DB 가 안전한 쪽.
    원래 DB 를 먼저 제자리로 (qis.db → -wal → -shm). 하나라도 못 옮기면 옮긴 것을 보관 폴더로 되돌리고 .restoring 도 그대로 둠
    (다음에 켤 때 다시 함). 다 옮긴 뒤에야 .restoring 을 이름을 바꿔 둠 (지우지 않음). 빈 DB 를 만들지 않음.
    돌려줌: 알릴 글 (할 일이 없었으면 "")."""
    dest = Path(dest)
    tmp = dest.with_name(dest.name + ".restoring")
    if dest.exists() or not tmp.exists():
        return ""
    keeps = kept_dbs(data_dir, dest)
    if not keeps:
        return (f"{dest.name} 가 없고 복원하던 사본 {tmp} 만 있습니다. 원래 DB 를 찾지 못해 그대로 둡니다 — "
                "백업에서 다시 복원하세요")
    keep = keeps[-1].parent
    moved: list[str] = []
    try:
        for name in (dest.name, dest.name + "-wal", dest.name + "-shm"):        # qis.db 먼저
            if (keep / name).exists() and not (dest.parent / name).exists():
                _move(keep / name, dest.parent / name)
                moved.append(name)
    except OSError as e:
        for name in reversed(moved):                    # 반만 옮긴 채 (qis.db 만 있고 -wal 은 없는 채) 열지 않게 — 모두 보관 폴더로
            try:
                _move(dest.parent / name, keep / name)
            except OSError:
                pass
        return (f"지난번 복원이 끝나지 못했습니다. 원래 DB 를 제자리로 옮기지 못했습니다: {e}\n"
                f"원래 DB 는 {keep} 에 그대로 있습니다 (복원하던 사본: {tmp}).")
    aside = free_name(dest.with_name(f"{dest.name}.restoring.{datetime.now().strftime('%Y%m%d_%H%M%S')}"))  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)
    try:
        os.replace(tmp, aside)
    except OSError:
        aside = tmp                                     # 원래 DB 는 이미 제자리 — 사본은 그 이름 그대로 (다음에 켤 때는 qis.db 가 있어 건드리지 않음)
    try:
        keep.rmdir()
    except OSError:
        pass
    return (f"지난번 복원이 끝나지 못해 원래 DB 를 되돌렸습니다 ({keep} 에서).\n"
            f"복원하던 사본은 {aside} 에 그대로 둡니다. 복원하려면 다시 하세요.")


def kept_dbs(data_dir: Path, dest: Path) -> list[Path]:
    """복원 · 가져오기 전에 보관한 DB (data/restore_before_*/qis.db) — 오래된 것부터."""
    return sorted(d / Path(dest).name for d in Path(data_dir).glob("restore_before_*") if (d / Path(dest).name).is_file())


def missing_hint(data_dir: Path, dest: Path) -> str:
    """qis.db 가 없을 때 알릴 글 — 보관된 DB 가 있으면 그 자리 (가장 새 것부터)."""
    ks = kept_dbs(data_dir, dest)
    if Path(dest).exists() or not ks:
        return ""
    return ("보관된 DB 가 있습니다 (복원 · 가져오기 전에 옮겨 둔 것): " + " · ".join(str(k) for k in reversed(ks))
            + f" — 이 파일을 {Path(dest).parent} 에 {Path(dest).name} 으로 옮기면 그때의 데이터로 켜집니다")


DONE_MARK = "복원됨.txt"
RECENT_SEC = 600


def unfinished_notice(data_dir: Path, now_ts: float | None = None) -> str:
    """켤 때: 10분 안에 만든 보관 폴더 (restore_before_*) 인데 복원을 마쳤다는 표시가 없으면 한 줄로 알림
    (복원 · 되돌리기가 모두 실패했거나 그 사이에 꺼짐 — 원래 DB 는 그 폴더에 있음)."""
    t = time.time() if now_ts is None else now_ts
    for d in sorted(Path(data_dir).glob("restore_before_*"), reverse=True):
        try:
            if d.is_dir() and t - d.stat().st_mtime < RECENT_SEC and not (d / DONE_MARK).exists():
                return f"방금 한 복원이 끝났다는 기록이 없습니다 — 그 전 DB 는 {d} 에 보관돼 있습니다. 데이터를 확인하세요."
        except OSError:
            continue
    return ""


def find_server_db(folder: Path) -> Path | None:
    """서버판 data 폴더 (또는 그 위 폴더) 에서 qis.db 찾기 (v6 find_server_db)."""
    folder = Path(folder)
    for p in (folder / "qis.db", folder / "data" / "qis.db"):
        if p.is_file():
            return p
    return None


def backup_files_dir(src: Path) -> Path:
    """backup/db/x.sqlite → backup/files (v6 restore 의 첨부 채우기 자리)."""
    return Path(src).resolve().parent.parent / "files"
