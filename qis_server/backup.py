"""백업과 되살리기 — DB (pg_dump) 와 첨부를 한 폴더에.

백업 폴더/qis_20270101_020000/   backup.json (건수 · 첨부 목록 · db.dump 의 해시) · db.dump · files/…

DB 와 첨부가 맞는 까닭 (run):
  1. 첨부를 먼저 베낌 — 저장을 막지 않고, 그사이 달라진 것은 다시 베낌
  2. 저장 잠금을 잠깐 쥐고: DB 의 시점을 정하고 (pg_export_snapshot), 1 뒤에 달라진 첨부만 맞춤 → 그 시점의 첨부와 똑같음
  3. 잠금을 놓은 뒤 그 시점의 DB 를 뜸 — 그사이 첨부를 빼거나 바꿔도 백업에는 이미 들어 있음
· 만드는 동안의 이름은 ….part, 다 쓰고 이름을 바꿈 — 도중에 죽은 백업은 끝난 것처럼 보이지 않고, 다음 백업이 치움
· 지난 백업과 같은 첨부는 하드 링크로 이어 자리를 더 쓰지 않음 (못 하는 디스크면 베낌)
· 이 프로그램이 만든 것 (이름의 모양 + backup.json 의 표시) 만 지움. 옛 백업은 새 백업이 된 뒤에만
되살리기 (restore) 는 빈 DB 와 빈 첨부 폴더로만. 백업과 다른 DB 는 바꾸지 않음. 로그인과 DB 의 번호는 백업에 없어서 되살리면 새로 시작함.
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import psycopg

from qis import __version__
from qis.write.attach import path_of
from qis.write.writer import now as stamp

from .importdb import CHUNK, EMPTY, ImportError_, _Copied, holder, refs
from .pg import BACKUP_KEY, BUSY, LOCK_KEY, DBError, PostgresDB, Stopped, pg_program
from .schema import VERSION

log = logging.getLogger("qis.server.backup")
KST = timezone(timedelta(hours=9))      # 한국은 서머타임이 없음
HOUR = 2                                # 매일 이때 (KST)
KEEP = 30                               # 남겨 두는 백업의 수
RETRY = timedelta(hours=1)              # 실패하면 이만큼 뒤에 다시
STALE = timedelta(days=2)               # 마지막 백업이 이보다 오래되면 알림
MARK = "server-backup"
NAME = re.compile(r"qis_[0-9]{8}_[0-9]{6}(_[0-9]{3})?")
PART = re.compile(NAME.pattern + r"_[0-9a-f]{8}\.part")
T_DB = "DB 를 읽거나 쓰지 못했습니다"


class BackupError(Exception):
    """백업하지 못함 — 글을 그대로 보여도 됨 (주소 · 비밀번호 · 폴더 위치 없음)."""


class BackupBusy(BackupError):
    """다른 백업이 하는 중."""


class RestoreError(Exception):
    """되살리지 않음 — 아무것도 바꾸지 않음. 글을 그대로 보여도 됨."""


def _disk(e: OSError) -> str:
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return "디스크가 가득 참"
    if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "폴더를 쓸 권한이 없음"
    return f"파일을 읽거나 쓰지 못함 ({errno.errorcode.get(e.errno, type(e).__name__)})"


def _fsync(p: Path) -> None:
    """파일 · 폴더의 내용을 디스크에. 폴더를 열 수 없거나 fsync 가 없는 디스크 (네트워크 드라이브 등) 는 넘어감."""
    try:
        fd = os.open(p, os.O_RDONLY)
    except OSError:
        if p.is_dir():
            return
        raise
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.EBADF, errno.ENOTSUP):
            raise
    finally:
        os.close(fd)


# ---------------------------------------------------------------- 첨부의 사본
class _Files:
    """첨부 폴더를 따라가는 사본. 원본의 파일은 늘 새 파일로 바뀌므로 (임시 파일 → 이름 바꾸기) 번호 · 크기 · 시각으로 달라진 것을 앎."""

    def __init__(self, src: Path, dest: Path, prev: Path | None, stop=None):
        self.src, self.dest, self.prev, self.stop = src, dest, prev, stop
        self.have: dict[str, tuple] = {}        # 베낀 것 → 그때의 (번호, 크기, 시각)
        self.fresh: set[str] = set()            # 이번에 새로 쓴 것 (디스크에 내려쓸 것)
        dest.mkdir()

    def look(self) -> dict:
        out, todo = {}, [(self.src, "")] if self.src.is_dir() else []
        while todo:
            d, at = todo.pop()
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        todo.append((Path(e.path), f"{at}{e.name}/"))
                    elif e.is_file(follow_symlinks=False) and not e.name.endswith((".tmp", ".undo")):       # 쓰다 만 것 (qis/write/attach.py)
                        try:
                            st = e.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        out[at + e.name] = (st.st_ino, st.st_size, st.st_mtime_ns)
        return out

    def catch_up(self) -> int:
        """달라진 것만 맞춤 → 그 수."""
        now, n = self.look(), 0
        for rel in self.have.keys() - now.keys():
            (self.dest / rel).unlink()
            del self.have[rel]
            self.fresh.discard(rel)
            n += 1
        for rel, sig in now.items():
            if self.have.get(rel) != sig:
                if self.stop is not None and self.stop.is_set():
                    raise Stopped
                self.copy(rel, sig)
                n += 1
        return n

    def copy(self, rel: str, sig: tuple) -> None:
        to = self.dest / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        to.unlink(missing_ok=True)              # 덮어쓰지 않음 — 지난 백업과 이어진 파일일 수 있음
        self.have.pop(rel, None)
        if self.prev is not None and self._link(rel, sig, to):
            self.have[rel] = sig
            return
        try:
            a = open(self.src / rel, "rb")
        except FileNotFoundError:               # 그사이 뺌 — 다음에 맞춰짐
            return
        with a, open(to, "xb") as b:
            while part := a.read(CHUNK):
                b.write(part)
            st = os.fstat(a.fileno())
        os.utime(to, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.have[rel] = (st.st_ino, st.st_size, st.st_mtime_ns)
        self.fresh.add(rel)

    def _link(self, rel: str, sig: tuple, to: Path) -> bool:
        old = self.prev / rel
        try:
            st = os.stat(old, follow_symlinks=False)
            if (st.st_size, st.st_mtime_ns) != sig[1:]:
                return False
            os.link(old, to)
            return True
        except OSError:
            return False

    def sync(self) -> None:
        for rel in self.fresh:
            _fsync(self.dest / rel)
        for d in {(self.dest / rel).parent for rel in self.have} | {self.dest}:
            _fsync(d)


# ---------------------------------------------------------------- 백업 폴더
def finished(backup_dir: Path) -> list[Path]:
    """이 프로그램이 끝까지 만든 백업 — 오래된 것부터."""
    return [p for p in sorted(Path(backup_dir).iterdir()) if NAME.fullmatch(p.name) and not p.is_symlink() and _manifest(p) is not None]


def _manifest(d: Path) -> dict | None:
    try:
        m = json.loads((d / "backup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return m if isinstance(m, dict) and m.get("qis") == MARK else None


def _drop_parts(backup_dir: Path) -> None:
    for p in backup_dir.iterdir():
        if PART.fullmatch(p.name) and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)


def _prune(backup_dir: Path, new: Path) -> int:
    """KEEP 개만 남김 → 남은 수. 지우다 멈춰도 반쪽이 끝난 백업으로 보이지 않게 이름부터 바꿈."""
    old = [p for p in finished(backup_dir) if p != new]
    drop = old[:max(0, len(old) + 1 - KEEP)]
    for p in drop:
        try:
            gone = p.with_name(f"{p.name}_{uuid.uuid4().hex[:8]}.part")
            os.rename(p, gone)
            shutil.rmtree(gone)
        except OSError as e:
            log.warning("옛 백업을 지우지 못함: %s (%s)", p.name, _disk(e))
    return len(finished(backup_dir))


# ---------------------------------------------------------------- 백업
def _used(db) -> bool:
    return db.q1("SELECT 1 x FROM records UNION ALL SELECT 1 FROM users LIMIT 1") is not None


def _note(db, k: str, v: dict | None, also=None) -> None:
    """백업의 결과를 DB 에. 저장 잠금은 기다리지 않음 — 기록과 상관없는 줄."""
    with db.short_tx() as c:
        c.execute("DELETE FROM meta WHERE k IN (?, 'last_backup_error')", (k,))
        c.execute("INSERT INTO meta(k,v) VALUES(?,?)", (k, json.dumps(v, ensure_ascii=False)))
        if also is not None:
            also(c)


def run(db: PostgresDB, data_dir: Path, backup_dir: Path, reason: str, *, user: dict | None = None, stop=None) -> dict:
    """지금 백업. reason: auto (매일) · manual (관리자 화면) · command. user: 시킨 사람 (이력에 적음).
    돌려줌: {name, at, reason, records, files, bytes, missing, kept}. 하지 못하면 BackupError — 까닭은 meta 의 last_backup_error 에도 남고 옛 백업은 그대로.
    stop (threading.Event) 이 켜지면 치우고 Stopped."""
    data_dir, backup_dir = Path(data_dir).resolve(), Path(backup_dir)
    try:
        with db.alone(BACKUP_KEY) as conn:
            if conn is None:
                raise BackupBusy("다른 백업을 하는 중입니다 — 끝난 뒤 다시 하세요")
            out = _run(db, conn, data_dir, backup_dir, reason, stop)
    except BackupBusy:
        raise
    except (BackupError, DBError) as e:
        why = "저장이 끝나기를 기다리다 그만둠" if str(e) == BUSY else str(e).removeprefix("백업하지 못했습니다 — ")
    except psycopg.Error as e:                  # 글에 주소가 들어 있을 수 있음
        why = f"{T_DB} ({type(e).__name__})"
    except OSError as e:
        why = _disk(e)
    else:
        try:
            _note(db, "last_backup", out, (lambda c: db.audit(c, user=user or {"id": None, "username": "", "name": "서버"}, action="backup", label=out["name"],
                                                              detail={"db": out["name"], "files_copied": out["files"], "reason": reason})) if _used(db) else None)
        except (DBError, psycopg.Error) as e:   # 백업은 됐음
            log.warning("백업의 결과를 DB 에 적지 못함 (%s)", type(e).__name__)
        return out
    try:
        _note(db, "last_backup_error", {"at": stamp(), "why": why})
    except (DBError, psycopg.Error) as e:
        log.warning("백업의 오류를 DB 에 적지 못함 (%s)", type(e).__name__)
    raise BackupError(why)


def _run(db, conn, data_dir: Path, backup_dir: Path, reason: str, stop) -> dict:
    root = data_dir / "files"
    if not backup_dir.is_dir():                 # 만들지 않음 — 연결되지 않은 디스크 자리에 쓰고 끝났다고 하지 않게
        raise BackupError("백업 폴더가 없습니다")
    if backup_dir.resolve().is_relative_to(root):
        raise BackupError("백업 폴더가 첨부 폴더 안에 있습니다 — 다른 곳으로 정하세요")
    _drop_parts(backup_dir)
    name = f"qis_{datetime.now(KST):%Y%m%d_%H%M%S}"
    dest = next(p for n in range(1, 1000) if not (p := backup_dir / (name if n == 1 else f"{name}_{n:03d}")).exists())
    part = backup_dir / f"{dest.name}_{uuid.uuid4().hex[:8]}.part"
    old = finished(backup_dir)
    at = stamp()
    part.mkdir(mode=0o700)                      # 모든 기록과 비밀번호의 해시가 들어 있음
    try:
        files = _Files(root, part / "files", old[-1] / "files" if old else None, stop)
        for _ in range(5):                      # 베끼는 사이 달라진 것이 얼마 남지 않을 때까지
            if files.catch_up() < 5:
                break
        with db.tx(recover=True):               # 저장이 모두 끝난 순간 — 여기서는 달라진 첨부만 맞추므로 짧음
            conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            snap = conn.execute("SELECT pg_export_snapshot() s").fetchone()["s"]
            files.catch_up()
        db.backup_to(part / "db.dump", snapshot=snap, stop=stop)
        count = conn.execute("SELECT (SELECT COUNT(*) FROM records) records, (SELECT COUNT(*) FROM audit) audit, current_schema() schema_name, "
                             "(SELECT v FROM meta WHERE k='seq') seq").fetchone()
        live = [r["id"] for r in conn.execute("SELECT id FROM files WHERE deleted=0").fetchall()]
        lost = sum(path_of(Path(), i).as_posix() not in files.have for i in live)
        if live and lost == len(live):          # 첨부의 디스크가 빠져 있음 — 빈 백업이 옛 백업을 밀어내지 않게
            raise BackupError("첨부 폴더에 첨부가 하나도 없습니다 — 첨부가 있는 디스크가 연결돼 있는지 확인하세요")
        files.sync()
        _fsync(part / "db.dump")
        size, sha = _digest(part / "db.dump")
        out = {"name": dest.name, "at": at, "reason": reason, "records": count["records"], "files": len(files.have),
               "bytes": size + sum(s[1] for s in files.have.values()), "missing": lost}
        (part / "backup.json").write_text(json.dumps({
            "qis": MARK, **out, "version": __version__, "schema": VERSION, "schema_name": count["schema_name"], "seq": int(count["seq"]),
            "audit": count["audit"], "dump": {"size": size, "sha256": sha}, "list": {k: files.have[k][1] for k in sorted(files.have)}},
            ensure_ascii=False, indent=1), encoding="utf-8")
        _fsync(part / "backup.json")
        _fsync(part)
        os.rename(part, dest)
        _fsync(backup_dir)
    finally:
        shutil.rmtree(part, ignore_errors=True)
    return {**out, "kept": _prune(backup_dir, dest)}


def _digest(p: Path) -> tuple[int, str]:
    with open(p, "rb") as f:
        h = hashlib.file_digest(f, "sha256").hexdigest()
        return f.tell(), h


# ---------------------------------------------------------------- 매일
def _told(db, k: str) -> dict | None:
    try:
        v = json.loads(db.get_meta(k) or "null")
        datetime.fromisoformat(v["at"]).astimezone()
        return v
    except (ValueError, TypeError, KeyError):
        return None


def due(db: PostgresDB, now: datetime, hour: int = HOUR) -> bool:
    """매일 하는 백업을 할 때인지 — 가장 가까운 지난 hour 시 (KST) 뒤에 된 백업이 없으면. 실패했으면 한 시간 뒤에 다시.
    기록도 사용자도 없는 DB 는 하지 않음 (데이터를 옮기기 전 — 이력이 생기면 옮길 수 없음)."""
    now = now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)
    start = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if start > now:
        start -= timedelta(days=1)
    last, err = (v and datetime.fromisoformat(v["at"]) for v in (_told(db, "last_backup"), _told(db, "last_backup_error")))
    if last and start <= last <= now or err and now - RETRY < err <= now:
        return False
    return _used(db)


class Backups:
    """서버가 돌리는 백업 — 매일 한 번과 관리자 화면의 '지금 백업'. 스레드 하나라 겹치지 않음."""

    def __init__(self, db, data_dir: Path, backup_dir: Path, clock=lambda: datetime.now(KST), every: float = 60):
        self.db, self.data_dir, self.backup_dir, self.clock, self.every = db, Path(data_dir), Path(backup_dir), clock, every
        self.running = False                    # 시킨 때부터 끝날 때까지
        self._asked: dict | None = None
        self._mu, self._wake, self._stop = threading.Lock(), threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._loop, name="qis-backup", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """하던 백업은 그만두고 치움."""
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join()

    def ask(self, user: dict) -> None:
        with self._mu:
            if not self.running:
                self._asked, self.running = user, True
        self._wake.set()

    def state(self) -> dict:
        """관리자 화면에 보일 것."""
        last, error = _told(self.db, "last_backup"), _told(self.db, "last_backup_error")
        return {"running": self.running or self.db.backing_up(), "last": last, "error": error, "keep": KEEP, "hour": HOUR,
                "stale": last is None or self.clock() - datetime.fromisoformat(last["at"]) > STALE}

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self.every)
            self._wake.clear()
            if self._stop.is_set():
                return
            try:
                self._once()
            except Stopped:
                return
            except Exception as e:  # noqa: BLE001 — 어떤 오류든 내일의 백업은 해야 함
                from .app import where          # app 이 이 파일을 씀
                log.error("백업을 확인하지 못함: %s", where(e))
            finally:
                with self._mu:
                    self.running = self._asked is not None

    def _once(self) -> None:
        with self._mu:
            user, self._asked = self._asked, None
            self.running = user is not None
        if user is None and not due(self.db, self.clock()):
            return
        try:
            run(self.db, self.data_dir, self.backup_dir, "manual" if user else "auto", user=user, stop=self._stop)
        except BackupBusy:
            pass
        except BackupError as e:
            log.warning("백업하지 못함: %s", e)


# ---------------------------------------------------------------- 되살리기
def read(src: Path) -> dict:
    """백업이 온전한지 봄 → backup.json 의 내용."""
    src = Path(src)
    if src.name.endswith(".part"):
        raise RestoreError("끝나지 않은 백업입니다 — .part 가 붙지 않은 폴더를 고르세요")
    m = _manifest(src)
    if m is None:
        raise RestoreError("QIS 서버의 백업 폴더가 아닙니다 (backup.json 이 없거나 읽을 수 없음)")
    if m.get("schema") != VERSION:
        newer = isinstance(m.get("schema"), int) and m["schema"] > VERSION
        raise RestoreError("더 새 판의 QIS 서버가 만든 백업입니다 — 서버를 새 판으로 바꾼 뒤 다시 하세요" if newer else "이 서버가 읽을 수 없는 판의 백업입니다")
    try:
        want, paths = (m["dump"]["size"], m["dump"]["sha256"]), {src / "files" / _safe(rel): size for rel, size in m["list"].items()}
        ok = _digest(src / "db.dump") == want
    except (KeyError, TypeError, AttributeError, ValueError, OSError):
        ok = False
    if not ok:
        raise RestoreError("백업의 DB 사본 (db.dump) 이 손상됐습니다 — 다른 백업으로 하세요")
    bad = sum(not p.is_file() or p.is_symlink() or p.stat().st_size != size for p, size in paths.items())
    if bad:
        raise RestoreError(f"백업에 첨부가 모자랍니다 ({len(paths)}개 중 {bad}개가 없거나 크기가 다름) — 다른 백업으로 하거나, 복사하다 만 것이면 다시 복사하세요")
    return m


def _safe(rel: str) -> PurePosixPath:
    p = PurePosixPath(rel)
    if p.is_absolute() or not p.parts or ".." in p.parts:
        raise ValueError
    return p


def _in_use(conn) -> list:
    return [t for t in EMPTY if conn.execute(f"SELECT 1 x FROM {t} LIMIT 1").fetchone()]


def _restore_why(said: str, code: int | None) -> str:
    """pg_restore 가 실패한 까닭 — 그 글에는 주소 · 기록의 내용이 들어 있을 수 있어 옮기지 않음."""
    for part, why in (("unsupported version", "pg_restore 와 백업을 만든 pg_dump 의 판이 다름"), ("connection to server", "DB 서버에 접속하지 못함"),
                      ("permission denied", "DB 사용자의 권한이 모자람"), ("No space left", "DB 의 디스크가 가득 참")):
        if part in said:
            return why
    return "정한 시간 안에 끝나지 않음" if code is None else f"pg_restore 가 실패함 (종료 코드 {code})"


def restore(src: Path, db: PostgresDB, data_dir: Path) -> dict:
    """백업 (src) 을 빈 db 와 빈 data_dir/files 로. 하지 못하면 RestoreError — db · 폴더는 처음 그대로 (비어 있음), 백업은 읽기만 함.
    돌려줌: {name, at, records, audit, files, missing: [(파일이 없는 첨부 id, 그 첨부를 가리키는 기록)]}."""
    src, dest = Path(src).resolve(), Path(data_dir).resolve() / "files"
    why, back = "", False
    try:
        m = read(src)
        with db.alone(BACKUP_KEY, LOCK_KEY) as conn:                    # 되살리는 사이 아무도 저장하지 못하게
            if conn is None:
                raise RestoreError("서버가 이 DB 를 쓰는 중입니다 — 서버를 멈춘 뒤 다시 하세요")
            _restore(src, m, db, conn, dest)
        back = True
        db._prepare()                                                   # 새 번호
        with db.tx() as c:
            c.execute("DELETE FROM meta WHERE k IN ('last_backup', 'last_backup_error')")        # 옛 서버의 것
            db.audit(c, user={"id": None, "username": "", "name": "서버"}, action="backup.restore", label=m["name"])
        lost: dict[str, str] = {}
        for r in db.q("SELECT coll, id, data FROM records WHERE deleted=0 ORDER BY coll, id"):
            d = json.loads(r["data"]) if r["data"] else None
            for i in refs(d):
                if not path_of(dest, i).is_file():
                    lost.setdefault(i, holder(r["coll"], r["id"], d))
        return {"name": m["name"], "at": m["at"], "records": m["records"], "audit": m["audit"], "files": len(m["list"]), "missing": sorted(lost.items())}
    except RestoreError:
        raise
    except (DBError, ImportError_) as e:
        why = str(e)
    except psycopg.Error as e:
        why = f"{T_DB} ({type(e).__name__})"
    except OSError as e:
        why = _disk(e)
    raise RestoreError(f"기록과 첨부는 되살아났지만 마무리하지 못했습니다 ({why}) — 서버를 켜서 내용을 확인하세요" if back else why)


def _restore(src: Path, m: dict, db: PostgresDB, conn, dest: Path) -> None:
    exe = pg_program("pg_restore")
    at = conn.execute("SELECT current_database() d, current_schema() s").fetchone()
    if used := _in_use(conn):
        raise RestoreError(f"이 DB 는 비어 있지 않습니다 ({', '.join(used)}) — 지금 데이터를 지키려고 되살리지 않습니다. 새로 만든 빈 DB 로 하세요")
    if m["schema_name"] != at["s"]:
        raise RestoreError(f"백업과 DB 의 스키마 이름이 다릅니다 (백업 {m['schema_name']}, DB {at['s']})")
    if dest.exists() and any(p.is_file() or p.is_symlink() for p in dest.rglob("*")):
        raise RestoreError(f"첨부 폴더에 이미 파일이 있습니다: {dest} — 빈 폴더로 하세요 (되살리다 멈춘 것이면 비운 뒤 다시)")
    made = _Copied(dest)
    try:
        made._mkdir(dest)
        for rel in m["list"]:
            made.copy(src / "files" / rel, Path(rel))
        made.sync()
        # 한 묶음으로 — 실패하면 DB 는 그대로. 비어 있는 우리 표를 지우고 백업의 표를 만듦
        code, said = db.run_tool([exe, "--single-transaction", "--exit-on-error", "--clean", "--if-exists", "--no-owner", "--no-privileges", "--no-password",
                                  "--dbname", at["d"], str(src / "db.dump")])
        if code != 0:
            raise RestoreError(f"되살리지 못했습니다 — {_restore_why(said, code)}")
    except BaseException:
        try:
            done = bool(_in_use(conn))
        except psycopg.Error:
            log.warning("DB 에 되살아났는지 알 수 없어 첨부를 그대로 둠")
            raise
        if not done:                            # DB 에 들어갔는데 답만 잃은 것이면 첨부를 지우지 않음
            made.undo()
        raise
