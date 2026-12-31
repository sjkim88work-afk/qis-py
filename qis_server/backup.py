"""백업과 되살리기 — DB (pg_dump) 와 첨부를 한 폴더에.

백업 폴더/qis_20270101_020000/   backup.json (건수 · 첨부 목록 · db.dump 의 해시) · db.dump · files/…

DB 와 첨부가 맞는 까닭 (run):
  1. 첨부를 먼저 베낌 — 저장을 막지 않고, 그사이 달라진 것은 다시 베낌
  2. 저장 잠금을 잠깐 쥐고: DB 의 시점을 정하고 (pg_export_snapshot), 1 뒤에 달라진 첨부를 데이터 디스크 안에 붙잡아 둠 (하드 링크)
  3. 잠금을 놓은 뒤 붙잡아 둔 것으로 사본을 그 시점에 맞추고, 그 시점의 DB 를 뜸 — 그사이 첨부를 빼거나 바꿔도 상관없음
     백업 디스크에는 잠금을 놓고만 쓰므로, 그 디스크가 멈춰도 저장은 됨
· 만드는 동안의 이름은 ….part, 다 쓰고 이름을 바꿈 — 도중에 죽은 백업은 끝난 것처럼 보이지 않고, 다음 백업이 치움
· 지난 백업과 같은 첨부는 하드 링크로 이어 자리를 더 쓰지 않음 (못 하는 디스크면 베낌). 이은 것은 이레에 걸쳐 모두 다시 읽어 확인함 (_Files.check)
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
import stat
import subprocess
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import psycopg

from qis import __version__
from qis.files import FILE_ID_RE, must_exist, refs
from qis.write.attach import path_of
from qis.write.writer import now as stamp

from .importdb import CHUNK, EMPTY, ONLY, ImportError_, _Copied, holder
from .pg import BACKUP_KEY, BUSY, LOCK_KEY, DBError, PostgresDB, Stopped, pg_program
from .schema import VERSION

log = logging.getLogger("qis.server.backup")
KST = timezone(timedelta(hours=9))      # 한국은 서머타임이 없음
HOUR = 2                                # 매일 이때 (KST)
KEEP = 30                               # 남겨 두는 백업의 수 · 그 밖에 하루에 하나씩 남겨 두는 날의 수
WEEK = 7                                # 지난 백업과 이은 첨부를 이만큼의 날에 나누어 모두 다시 읽음
RETRY = timedelta(hours=1)              # 실패하면 이만큼 뒤에 다시
STOP_WAIT = 30                          # 초. 서버를 멈출 때 하던 백업이 치우기를 기다림
STALE = timedelta(days=2)               # 마지막 백업이 이보다 오래되면 알림
MARK = "server-backup"
NAME = re.compile(r"qis_[0-9]{8}_[0-9]{6}(_[0-9]{3})?")
PART = re.compile(NAME.pattern + r"_[0-9a-f]{8}\.part")
STAGE = re.compile(r"backup-[0-9a-f]{8}\.tmp")        # 데이터 폴더 안에 잠깐 붙잡아 둔 첨부
TOLD = ("name", "at", "reason", "records", "files", "bytes", "missing", "damaged", "repaired", "replaced")       # 관리자 화면에 알리는 것
UNREAD = {errno.EIO, errno.EACCES, errno.EPERM, errno.EBADMSG, getattr(errno, "EUCLEAN", errno.EIO)}      # 그 파일만의 일 — 나머지는 백업함
T_DB = "DB 를 읽거나 쓰지 못했습니다"


class BackupError(Exception):
    """백업하지 못함 — 글을 그대로 보여도 됨 (주소 · 비밀번호 · 폴더 위치 없음). noted: DB 에도 적었는지."""
    noted = True


class BackupBusy(BackupError):
    """다른 백업이 하는 중."""


class RestoreError(Exception):
    """되살리지 않음 — 아무것도 바꾸지 않음. 글을 그대로 보여도 됨. done: 기록과 첨부는 되살아났고 그 뒤의 일을 하지 못함."""
    done = False


class Damaged(RestoreError):
    """백업의 첨부가 손상됨. items: [(파일, 까닭, 그 첨부를 가리키는 기록)]."""

    def __init__(self, items: list):
        super().__init__(f"백업의 첨부 {len(items)}개가 손상되거나 없습니다")
        self.items = items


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


def _sha(p: Path) -> str | None:
    """내용의 SHA-256. 읽지 못하면 None."""
    try:
        return _digest(p)[1]
    except OSError:
        return None


class _Unread(Exception):
    """원본의 파일 하나를 읽을 수 없음."""


# ---------------------------------------------------------------- 첨부의 사본
class _Files:
    """첨부 폴더를 따라가는 사본. 원본의 파일은 늘 새 파일로 바뀌므로 (임시 파일 → 이름 바꾸기) 번호 · 크기 · 시각으로 달라진 것을 앎.
    지난 백업 (prev) 과 크기 · 시각이 같은 것은 베끼지 않고 이음 (하드 링크). known: 지난 백업의 목록, was: 그때 손상돼 있던 것,
    changed: 그때까지의 changed, saved_at(rel): 그 첨부를 마지막으로 저장한 때 (변경 이력 — 지금보다 뒤의 것은 빼고). 모르면 ""."""

    def __init__(self, src: Path, dest: Path, prev: Path | None = None, known: dict | None = None, was=(), changed: dict | None = None,
                 saved_at=lambda rel: "", stop=None):
        self.src, self.dest, self.prev, self.known, self.was, self.stop = src, dest, prev, known or {}, set(was), stop
        self.saved_at, self.changed = saved_at, dict(changed or {})      # changed: 크기 · 시각은 그대로인데 저장한 이력이 있어 새것을 쓴 첨부 → [때, 옛것이 있는 백업]
        self.have: dict[str, tuple] = {}        # 사본에 있는 것 → 그때 원본의 (번호, 크기, 시각)
        self.sums: dict[str, tuple] = {}        # → (SHA-256, 원본과 같음을 마지막으로 확인한 때)
        self.fresh: set[str] = set()            # 이번에 새로 쓴 것 (디스크에 내려쓸 것)
        self.late: list[tuple] = []             # 저장을 막은 동안 붙잡아 둔 것
        self.gone: set[str] = set()
        self.damaged: dict[str, str] = {}       # live: 원본이 손상됨 (백업의 것은 온전함) · both: 둘 다 · unread: 원본을 읽을 수 없어 백업에 없음
        self.unread: dict[str, tuple] = {}      # 읽을 수 없는 것 → 그때의 (번호, 크기, 시각)
        self.repaired: list[str] = []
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

    def _go(self) -> None:
        if self.stop is not None and self.stop.is_set():
            raise Stopped

    def catch_up(self) -> int:
        """달라진 것만 맞춤 → 그 수."""
        now, n = self.look(), 0
        for rel in (self.have.keys() | self.unread.keys()) - now.keys():
            self.drop(rel)
            n += 1
        for rel, sig in now.items():
            if self._new(rel, sig):
                self._go()
                self.copy(rel, sig)
                n += 1
        return n

    def _new(self, rel: str, sig: tuple) -> bool:
        return sig not in (self.have.get(rel), self.unread.get(rel))

    def freeze(self, stage: Path) -> None:
        """저장을 막은 동안: 그사이 달라진 첨부를 데이터 디스크의 stage 에 붙잡아 둠 (하드 링크). 백업 디스크는 건드리지 않음 —
        그 디스크가 느리거나 멈춰도 저장은 곧 풀림."""
        now = self.look()
        self.gone = (self.have.keys() | self.unread.keys()) - now.keys()
        for rel, sig in now.items():
            if self._new(rel, sig):
                to = stage / str(len(self.late))
                try:
                    os.link(self.src / rel, to)
                except OSError:                 # 하드 링크가 없는 디스크
                    try:
                        shutil.copy2(self.src / rel, to)
                    except OSError as e:
                        if e.errno not in UNREAD:
                            raise
                        to = None               # 읽을 수 없음
                self.late.append((rel, sig, to))

    def settle(self) -> None:
        """저장을 푼 뒤: 붙잡아 둔 것으로 사본을 그 시점에 맞춤."""
        for rel in self.gone:
            self.drop(rel)
        for rel, sig, at in self.late:
            self._go()
            if at is None:
                self._skip(rel, sig)
            else:
                self.copy(rel, sig, at)

    def drop(self, rel: str) -> None:
        (self.dest / rel).unlink(missing_ok=True)
        self.forget(rel)

    def forget(self, rel: str) -> None:
        for d in (self.have, self.sums, self.damaged, self.unread):
            d.pop(rel, None)
        self.fresh.discard(rel)

    def copy(self, rel: str, sig: tuple, at: Path | None = None) -> None:
        """at: 읽을 곳이 원본의 자리가 아닐 때."""
        to = self._clear(rel)
        same = self._same(rel, sig)
        if same:
            try:
                os.link(self.prev / rel, to)
                self.have[rel], self.sums[rel] = sig, tuple(self.known[rel][1:])
                return
            except OSError:                     # 하드 링크가 없는 디스크
                pass
        try:
            got = self._pour(at or self.src / rel, to)
        except _Unread:
            got = None, sig
        if got is None:                         # 그사이 뺌 — 다음에 맞춰짐
            return
        sha, sig = got
        if self._same(rel, sig) and sha != (want := self.known[rel][1]):          # 이을 수 없는 디스크에서도 손상된 원본이 온전한 것의 자리를 차지하지 않게
            mine = _sha(self.prev / rel)
            kind = self._judge(rel, want, self.known[rel][2], mine, sha)
            if kind != "source" and (mine or sha):
                if mine:                        # 백업의 것도 읽을 수 없으면 방금 베낀 원본을 둠 (적어 둔 값은 옛것 — 되살릴 때 손상됐다고 나옴)
                    try:
                        self._pour(self.prev / rel, self._clear(rel))
                    except _Unread:             # 방금은 읽혔음
                        return self._skip(rel, sig)
                self.have[rel], self.sums[rel], self.damaged[rel] = sig, tuple(self.known[rel][1:]), kind
                self.fresh.add(rel)
                return
        if sha is None:
            return self._skip(rel, sig)
        self.have[rel], self.sums[rel] = sig, (sha, self.when)
        self.fresh.add(rel)

    def _skip(self, rel: str, sig: tuple) -> None:
        """읽을 수 없는 것 — 백업에 넣지 않고 알림."""
        self._clear(rel)
        self.unread[rel], self.damaged[rel] = sig, "unread"

    def _clear(self, rel: str) -> Path:
        to = self.dest / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        to.unlink(missing_ok=True)              # 덮어쓰지 않음 — 지난 백업과 이어진 파일일 수 있음
        self.forget(rel)
        return to

    def _pour(self, a: Path, to: Path) -> tuple | None:
        """a → to (새 파일). 돌려줌: (SHA-256, a 의 (번호, 크기, 시각)) · a 가 없으면 None. a 를 읽지 못하면 _Unread."""
        self.when, h = stamp(), hashlib.sha256()
        try:
            src = open(a, "rb")
        except FileNotFoundError:
            return None
        except OSError as e:
            raise (_Unread if e.errno in UNREAD else e) from None
        with src, open(to, "xb") as b:
            while True:
                try:
                    part = src.read(CHUNK)
                except OSError as e:
                    raise (_Unread if e.errno in UNREAD else e) from None
                if not part:
                    break
                b.write(part)
                h.update(part)
            st = os.fstat(src.fileno())
        os.utime(to, ns=(st.st_atime_ns, st.st_mtime_ns))
        return h.hexdigest(), (st.st_ino, st.st_size, st.st_mtime_ns)

    def _same(self, rel: str, sig: tuple) -> bool:
        """지난 백업에 크기 · 시각이 같은 것이 있는지."""
        if self.prev is None or rel not in self.known or self.known[rel][0] != sig[1]:
            return False
        try:
            st = os.stat(self.prev / rel, follow_symlinks=False)
        except OSError:
            return False
        return stat.S_ISREG(st.st_mode) and (st.st_size, st.st_mtime_ns) == sig[1:]

    def _judge(self, rel: str, want: str, seen: str, mine: str | None, live: str | None) -> str:
        """크기 · 시각은 같은데 내용이 다름 — 어느 쪽이 맞는지. want: 적어 둔 값 (seen 때 원본에서 셈), mine: 백업의 것, live: 원본.
        want 와 같은 쪽 → 둘이 서로 같으면 그 내용 (손상돼 있던 것은 빼고 — 손상된 원본을 베낀 것일 수 있음) → seen 뒤에 저장한 이력이 있으면 원본 (백업의 것도 온전했으면 바뀌었다고 알림).
        그래도 모르면 (both) 백업의 것을 그대로 둠. 원본과 지난 백업은 어느 때에도 고치지 않음."""
        if live is not None and (live == want or live == mine and rel not in self.was or self.saved_at(rel) >= seen):
            if mine != want:
                self.repaired.append(rel)
            elif live != want:
                self.changed[rel] = [stamp(), self.prev.parent.name]
            return "source"
        return "live" if mine == want else "both"

    # ---- 이은 파일을 다시 읽기 ----
    def check(self) -> None:
        """이은 파일의 1/WEEK 을 — 확인한 지 오래된 것부터 — 원본과 함께 다시 읽어 적어 둔 값과 견줌. 손상돼 있던 것은 고쳐질 때까지 매번."""
        now = datetime.fromisoformat(stamp())
        today, week = (_utc(now - timedelta(**d)) for d in ({"hours": 12}, {"days": WEEK}))
        linked = sorted((t if t <= _utc(now) else "", rel) for rel, (_, t) in self.sums.items() if rel not in self.fresh)       # 앞선 시각은 시계가 틀렸던 때의 것
        old = [(t, rel) for t, rel in linked if t < today]
        n = -(-len(linked) // WEEK)
        for rel in dict.fromkeys([rel for _, rel in old[:n]] + [rel for t, rel in old[n:] if t <= week] + [rel for _, rel in linked if rel in self.was]):
            self._go()
            self._check(rel)

    def _check(self, rel: str) -> None:
        (want, seen), when = self.sums[rel], stamp()
        mine, live = _sha(self.dest / rel), _sha(self.src / rel)
        try:
            st = os.stat(self.src / rel, follow_symlinks=False)
        except OSError:
            st = None
        if st is None or (st.st_ino, st.st_size, st.st_mtime_ns) != self.have[rel]:         # 그사이 저장됨 — 다음에 맞춰짐
            return
        if mine == live == want:
            self.sums[rel] = want, when
        elif (kind := self._judge(rel, want, seen, mine, live)) != "source":
            self.damaged[rel] = kind
        elif got := self._pour(self.src / rel, self._clear(rel)):
            self.sums[rel], self.have[rel] = (got[0], self.when), got[1]
            self.fresh.add(rel)

    def lately(self) -> dict:
        """지난 KEEP 일의 changed — 옛것이 든 백업이 남아 있는 동안 알림."""
        since = _utc(datetime.fromisoformat(stamp()) - timedelta(days=KEEP))
        return {rel: x for rel, x in self.changed.items() if x[0] > since and rel in self.have}

    def listed(self) -> dict:
        return {rel: [self.have[rel][1], *self.sums[rel]] for rel in sorted(self.have)}

    def sync(self) -> None:
        for rel in self.fresh:
            _fsync(self.dest / rel)
        for d in {(self.dest / rel).parent for rel in self.have} | {self.dest}:
            _fsync(d)


def _utc(t: datetime) -> str:
    """stamp() 와 같은 모양 — 글자로 견줄 수 있음."""
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _fid(rel: str) -> str:
    """첨부 폴더 안의 자리 → 첨부 id. 보관본 (_versions · _trash) 등은 ""."""
    p = PurePosixPath(rel)
    return p.stem if FILE_ID_RE.match(p.stem) and path_of(Path(), p.stem).as_posix() == rel else ""


def _holders(rows, ids: set | None = None) -> dict[str, str]:
    """{첨부 id: 그 첨부를 가리키는 기록} — ids 가운데 찾은 것만 (None: 모두). rows: 기록 (coll, id, data)."""
    out: dict[str, str] = {}
    for r in rows if ids is None or ids else ():
        d = json.loads(r["data"]) if r["data"] else None
        for i in refs(d) if ids is None else refs(d) & ids:
            out.setdefault(i, holder(r["coll"], r["id"], d))
    return out


LIVE = "SELECT coll, id, data FROM records WHERE deleted=0 ORDER BY coll, id"
LISTED = "SELECT id, deleted FROM files"


def owners(rows, rels) -> dict[str, str]:
    """{파일: 그 첨부를 가리키는 기록 (모르면 "")}."""
    who = _holders(rows, {i for i in map(_fid, rels) if i})
    return {rel: who.get(_fid(rel), "") if _fid(rel) else "빼거나 바꾸기 전의 보관본" for rel in rels}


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


def _listed(m: dict) -> dict[str, tuple]:
    """backup.json 의 첨부 목록 {파일: (크기, SHA-256, 확인한 때)}. 모양이 틀리면 ValueError · TypeError · KeyError."""
    out = {}
    for rel, (size, sha, when) in m["list"].items():
        _safe(rel)
        if type(size) is not int or not isinstance(sha, str) or not isinstance(when, str):
            raise ValueError
        out[rel] = size, sha, when
    return out


def _last(backup_dir: Path) -> tuple[Path | None, dict, list, dict]:
    """가장 새 백업의 (첨부 폴더, 목록, 손상돼 있던 것, 바뀌었다고 알리던 것)."""
    for p in reversed(finished(backup_dir)):
        m = _manifest(p) or {}
        try:
            return p / "files", _listed(m), list(m.get("damaged") or {}), dict(m.get("replaced") or {})
        except (ValueError, TypeError, KeyError, AttributeError):
            break                               # 이을 수 없음 — 모두 새로 베낌
    return None, {}, [], {}


def _drop_parts(d: Path, name: re.Pattern) -> None:
    for p in d.iterdir():
        if name.fullmatch(p.name) and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)


def _prune(backup_dir: Path, new: Path) -> int:
    """가장 새 KEEP 개와, 백업이 있는 마지막 KEEP 일의 그날 마지막 것을 남김 (하루에 여러 번 해도 한 달치가 밀려나지 않게) → 남은 수.
    지우다 멈춰도 반쪽이 끝난 백업으로 보이지 않게 이름부터 바꿈."""
    old = finished(backup_dir)
    daily = {p.name[4:12]: p for p in old}      # 이름의 날짜 → 그날의 마지막 것
    keep = {new, *old[-KEEP:], *(daily[d] for d in sorted(daily)[-KEEP:])}
    for p in old:
        if p in keep:
            continue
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
    돌려줌: TOLD 의 것과 kept (남은 백업의 수) · bad (손상된 첨부 {파일: live · both · unread}) · changed (_Files.changed) · noted (결과를 DB 에 적었는지 — 적지 못했으면 옛 백업을 지우지 않음).
    하지 못하면 BackupError — 까닭은 meta 의 last_backup_error 에도 남고 옛 백업은 그대로.
    stop (threading.Event) 이 켜지면 치우고 Stopped."""
    data_dir, backup_dir = Path(data_dir).resolve(), Path(backup_dir)
    try:
        with db.alone(BACKUP_KEY) as conn:
            if conn is None:
                raise BackupBusy("다른 백업을 하는 중입니다 — 끝난 뒤 다시 하세요")
            out = _run(db, conn, data_dir, backup_dir, reason, stop)
    except (BackupBusy, Stopped):
        raise
    except (BackupError, DBError) as e:
        why = "저장이 끝나기를 기다리다 그만둠" if str(e) == BUSY else str(e).removeprefix("백업하지 못했습니다 — ")
    except psycopg.Error as e:                  # 글에 주소가 들어 있을 수 있음
        why = f"{T_DB} ({type(e).__name__})"
    except OSError as e:
        why = _disk(e)
    except Exception as e:  # noqa: BLE001 — 무엇이든 알리고 쉼. 글에는 파일 이름 · 내용이 들어 있을 수 있어 종류만
        from .app import where                  # app 이 이 파일을 씀
        log.error("백업하다 생각하지 못한 오류: %s", where(e))
        why = f"생각하지 못한 오류 ({type(e).__name__}) — 서버의 로그를 확인하세요"
    else:
        by = user or {"id": None, "username": "", "name": "서버"}
        told = {k: out[k] for k in TOLD}
        noted = _try_note(db, "last_backup", told, lambda c: db.audit(c, user=by, action="backup", label=out["name"], detail={
            "db": out["name"], "files_copied": out["files"], "reason": reason}) if _used(db) else None)
        try:                                    # 적지 못했으면 지우지 않음 — 되풀이되면 옛 백업이 모두 밀려남
            kept = _prune(backup_dir, backup_dir / out["name"]) if noted else len(finished(backup_dir))
        except OSError as e:
            log.warning("옛 백업을 정리하지 못함 (%s)", _disk(e))
            kept = 1
        return {**out, "kept": kept, "noted": noted}
    err = BackupError(why)
    err.noted = _try_note(db, "last_backup_error", {"at": stamp(), "why": why})
    raise err


def _try_note(db, k: str, v: dict, also=None) -> bool:
    try:
        _note(db, k, v, also)
        return True
    except Exception as e:  # noqa: BLE001 — 백업의 결과는 그대로
        log.warning("백업의 결과를 DB 에 적지 못함 (%s)", type(e).__name__)
        return False


def _run(db, conn, data_dir: Path, backup_dir: Path, reason: str, stop) -> dict:
    root = data_dir / "files"
    if not backup_dir.is_dir():                 # 만들지 않음 — 연결되지 않은 디스크 자리에 쓰고 끝났다고 하지 않게
        raise BackupError("백업 폴더가 없습니다")
    if backup_dir.resolve().is_relative_to(root):
        raise BackupError("백업 폴더가 첨부 폴더 안에 있습니다 — 다른 곳으로 정하세요")
    if not data_dir.is_dir():
        raise BackupError("서버의 데이터 폴더가 없습니다 — 첨부가 있는 디스크가 연결돼 있는지 확인하세요")
    _drop_parts(backup_dir, PART)
    _drop_parts(data_dir, STAGE)
    name = f"qis_{datetime.now(KST):%Y%m%d_%H%M%S}"
    dest = next(p for n in range(1, 1000) if not (p := backup_dir / (name if n == 1 else f"{name}_{n:03d}")).exists())
    part = backup_dir / f"{dest.name}_{uuid.uuid4().hex[:8]}.part"
    stage = data_dir / f"backup-{uuid.uuid4().hex[:8]}.tmp"
    at, me = stamp(), db.db_id()
    part.mkdir(mode=0o700)                      # 모든 기록과 비밀번호의 해시가 들어 있음
    try:
        files = _Files(root, part / "files", *_last(backup_dir), stop=stop, saved_at=lambda rel: db.q1(
            "SELECT COALESCE(MAX(ts),'') t FROM audit WHERE coll='files' AND rec_id=? AND action<>'file.delete' AND ts<=?", (_fid(rel), stamp()))["t"])
        for _ in range(5):                      # 베끼는 사이 달라진 것이 얼마 남지 않을 때까지
            if files.catch_up() < 5:
                break
        files.check()
        files.catch_up()
        stage.mkdir(mode=0o700)
        # 저장이 모두 끝난 순간. recover: 되돌리기처럼 오래 (150초) 기다림 — 기다리는 것은 백업뿐이고, 30초에 그만두면 큰 저장과 겹친 날의 백업이 빠짐
        with db.tx(recover=True):
            conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            snap = conn.execute("SELECT pg_export_snapshot() s").fetchone()["s"]
            files.freeze(stage)
        files.settle()
        db.backup_to(part / "db.dump", snapshot=snap, stop=stop)
        count = conn.execute("SELECT (SELECT COUNT(*) FROM records) records, (SELECT COUNT(*) FROM audit) audit, current_schema() schema_name, "
                             "(SELECT v FROM meta WHERE k='seq') seq").fetchone()
        listed = {r["id"]: r["deleted"] for r in conn.execute(LISTED)}
        with conn.cursor(name="qis_refs") as c:      # 기록을 한꺼번에 들고 있지 않게
            need = must_exist(_holders(c.execute(LIVE)), listed)
        gone = {x for i in need if (x := path_of(Path(), i).as_posix()) not in files.have}
        lost, changed = len(gone - files.unread.keys()), files.lately()
        live = {path_of(Path(), i).as_posix() for i, off in listed.items() if not off}       # 기록만 가리키는 것은 전부터 없던 것일 수 있음
        if live and live <= gone:                    # 첨부의 디스크가 빠져 있음 — 빈 백업이 옛 백업을 밀어내지 않게
            if live & files.unread.keys():
                raise BackupError("첨부를 하나도 읽을 수 없습니다 — 첨부가 있는 디스크와 첨부 폴더의 권한을 확인하세요")
            raise BackupError("첨부 폴더에 첨부가 하나도 없습니다 — 첨부가 있는 디스크가 연결돼 있는지 확인하세요")
        files.sync()
        _fsync(part / "db.dump")
        size, sha = _digest(part / "db.dump")
        out = {"name": dest.name, "at": at, "reason": reason, "records": count["records"], "files": len(files.have),
               "bytes": size + sum(s[1] for s in files.have.values()), "missing": lost, "damaged": len(files.damaged), "repaired": len(files.repaired),
               "replaced": len(changed)}
        (part / "backup.json").write_text(json.dumps({          # ASCII 로 — 글자로 쓸 수 없는 파일 이름도 그대로 적히고 읽힘
            "qis": MARK, **out, "damaged": files.damaged, "repaired": files.repaired, "replaced": changed, "db": me, "version": __version__, "schema": VERSION, "schema_name": count["schema_name"], "seq": int(count["seq"]),
            "audit": count["audit"], "dump": {"size": size, "sha256": sha}, "list": files.listed()}), encoding="utf-8")
        _fsync(part / "backup.json")
        _fsync(part)
        os.rename(part, dest)
        _fsync(backup_dir)
    finally:
        shutil.rmtree(part, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)
    for rel, kind in files.damaged.items():
        log.warning("손상된 첨부 (%s): %a", {"live": "백업에는 온전한 것이 있음", "both": "서버와 백업 모두", "unread": "읽을 수 없어 백업에 없음"}[kind], rel)
    if files.repaired:
        log.warning("백업에서 손상된 첨부 %d개를 원본에서 다시 베낌", len(files.repaired))
    for rel, (_, name) in changed.items():
        log.warning("크기와 시각이 그대로인데 내용이 바뀐 첨부: %a (바뀌기 전의 것은 %s 에)", rel, name)
    return {**out, "bad": files.damaged, "changed": changed}


def _digest(p: Path) -> tuple[int, str]:
    with open(p, "rb") as f:
        h = hashlib.file_digest(f, "sha256").hexdigest()
        return f.tell(), h


# ---------------------------------------------------------------- 매일
def _when(x: dict) -> datetime:
    return datetime.fromisoformat(x["at"]).astimezone()


def _told(db, k: str) -> dict | None:
    try:
        v = json.loads(db.get_meta(k) or "null")
        datetime.fromisoformat(v["at"]).astimezone()
        return v
    except (ValueError, TypeError, KeyError):
        return None


def _newest(db, backup_dir: Path) -> datetime | None:
    """백업 폴더에 있는 이 DB 의 가장 새 백업이 된 때 — 결과를 DB 에 적지 못했을 때."""
    try:
        me = db.db_id()
        for p in reversed(finished(backup_dir)):
            if (m := _manifest(p) or {}).get("db") == me:
                return datetime.fromisoformat(m["at"]).astimezone()
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def due(db: PostgresDB, now: datetime, hour: int = HOUR, backup_dir: Path | None = None, tried: datetime | None = None) -> bool:
    """매일 하는 백업을 할 때인지 — 가장 가까운 지난 hour 시 (KST) 뒤에 된 백업이 DB 에도 backup_dir 에도 없으면.
    실패했거나 방금 해 봤으면 (tried — 결과가 어떻든) 한 시간 뒤에 다시.
    기록도 사용자도 없는 DB 는 하지 않음 (데이터를 옮기기 전 — 이력이 생기면 옮길 수 없음)."""
    now = now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)
    start = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if start > now:
        start -= timedelta(days=1)
    last, err = (v and datetime.fromisoformat(v["at"]) for v in (_told(db, "last_backup"), _told(db, "last_backup_error")))
    if last and start <= last <= now or any(t and now - RETRY < t <= now for t in (err, tried)) or not _used(db):
        return False
    new = backup_dir and _newest(db, backup_dir)
    return not (new and start <= new <= now)


class Backups:
    """서버가 돌리는 백업 — 매일 한 번과 관리자 화면의 '지금 백업'. 스레드 하나라 겹치지 않음."""

    def __init__(self, db, data_dir: Path, backup_dir: Path, clock=lambda: datetime.now(KST), every: float = 60):
        self.db, self.data_dir, self.backup_dir, self.clock, self.every = db, Path(data_dir), Path(backup_dir), clock, every
        self.running = False                    # 시킨 때부터 끝날 때까지
        self._asked: dict | None = None
        self._tried: datetime | None = None     # 마지막으로 해 본 때
        self._untold: tuple | None = None       # DB 에 적지 못한 (마지막 백업, 오류)
        self._mu, self._wake, self._stop = threading.Lock(), threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._loop, name="qis-backup", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """하던 백업은 그만두고 치움. 백업 디스크가 멈춰 끝나지 않으면 두고 감 — 반쪽은 다음 백업이 치움."""
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(STOP_WAIT)

    def ask(self, user: dict) -> None:
        with self._mu:
            if not self.running:
                self._asked, self.running = user, True
        self._wake.set()

    def state(self) -> dict:
        """관리자 화면에 보일 것."""
        last, error = _told(self.db, "last_backup"), _told(self.db, "last_backup_error")
        if (mine := self._untold) and not any(x and _when(x) > _when(mine[1]) for x in (last, error)):         # 그 뒤에 적힌 것이 있으면 옛것
            last, error = mine[0] or last, mine[1]
        return {"running": self.running or self.db.backing_up(), "last": last, "error": error, "keep": KEEP, "hour": HOUR,
                "stale": _used(self.db) if last is None else self.clock() - datetime.fromisoformat(last["at"]) > STALE}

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
        if user is None and not due(self.db, self.clock(), HOUR, self.backup_dir, self._tried):
            return
        before, self._tried = self._tried, self.clock()
        try:
            r = run(self.db, self.data_dir, self.backup_dir, "manual" if user else "auto", user=user, stop=self._stop)
            self._untold = None if r["noted"] else ({k: r[k] for k in TOLD}, {
                "at": stamp(), "why": "백업은 됐지만 그 결과를 DB 에 적지 못했습니다 — 옛 백업을 지우지 않았습니다"})
        except BackupBusy:
            self._tried = before
        except BackupError as e:
            self._untold = None if e.noted else (None, {"at": stamp(), "why": str(e)})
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
        want = m["dump"]["size"], m["dump"]["sha256"]
        ok = isinstance(m["name"], str) and isinstance(m["schema_name"], str) and all(type(m[k]) is int for k in ("records", "audit"))
        datetime.fromisoformat(m["at"])
        m["list"] = _listed(m)
    except (KeyError, TypeError, AttributeError, ValueError):
        ok = False
    if not ok:
        raise RestoreError("backup.json 에 빠졌거나 잘못된 것이 있습니다 — 다른 백업으로 하거나, 복사한 것이면 다시 복사하세요")
    try:
        ok = _digest(src / "db.dump") == want
    except OSError:
        ok = False
    if not ok:
        raise RestoreError("백업의 DB 사본 (db.dump) 이 손상됐습니다 — 다른 백업으로 하세요")
    return m


def _spoiled(root: Path, listed: dict) -> dict[str, str]:
    """백업의 첨부를 모두 읽어 적어 둔 값과 견줌 → {파일: 까닭}."""
    out = {}
    for rel, (size, sha, _) in listed.items():
        p = root / rel
        if p.is_symlink() or not p.is_file():
            out[rel] = "없음"
        elif (got := _sha(p)) is None:
            out[rel] = "읽을 수 없음"
        elif got != sha or p.stat().st_size != size:
            out[rel] = "내용이 다름"
    return out


COPY = re.compile(r"COPY \S+ \((.*)\) FROM stdin;")
ESC = {"N": None, "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


def _cell(x: str) -> str | None:
    return None if x == "\\N" else re.sub(r"\\(.)", lambda e: ESC.get(e[1], e[1]), x)


def _dumped(dump: Path):
    """DB 사본에 든 기록 — DB 에 넣지 않고 읽음. 읽지 못하면 거기까지."""
    cmd = [pg_program("pg_restore"), "--data-only", "--table=records", "--file=-", str(dump)]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace") as p:
        cols = None
        for line in p.stdout:
            line = line.rstrip("\n")
            if cols is None:
                cols = (x := COPY.match(line)) and x[1].split(", ")
            elif line == "\\.":
                cols = None
            elif (r := dict(zip(cols, map(_cell, line.split("\t")))))["deleted"] == "0":
                yield r


def set_aside(db: PostgresDB, data_dir: Path) -> Path | None:
    """db 가 비어 있을 때만 data_dir/files (옮기다 멈춘 첨부) 를 옆으로 옮김 → 옮긴 자리. 지우지 않음 — 폴더를 잘못 골랐어도 되돌릴 수 있게."""
    root = Path(data_dir).resolve() / "files"
    try:
        with db.alone(BACKUP_KEY, LOCK_KEY) as conn:
            if conn is None:
                raise RestoreError("서버가 이 DB 를 쓰는 중입니다 — 서버를 멈춘 뒤 다시 하세요")
            if used := _in_use(conn):
                raise RestoreError(f"이 DB 는 비어 있지 않습니다 ({', '.join(used)}) — 지금 쓰는 첨부입니다")
            if not root.exists():
                return None
            to = root.with_name(f"files_old_{datetime.now(KST):%Y%m%d_%H%M%S}")
            os.rename(root, to)
            return to
    except psycopg.Error as e:
        why = f"{T_DB} ({type(e).__name__})"
    except OSError as e:
        why = _disk(e)
    raise RestoreError(why)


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


def restore(src: Path, db: PostgresDB, data_dir: Path, *, allow_damaged: bool = False) -> dict:
    """백업 (src) 을 빈 db 와 빈 data_dir/files 로. 하지 못하면 RestoreError — db · 폴더는 처음 그대로 (비어 있음), 백업은 읽기만 함.
    첨부가 손상됐거나 없으면 Damaged. allow_damaged: 그래도 되살림 (내용이 다른 것은 백업에 있는 그대로, 읽을 수 없는 것은 뺌).
    돌려줌: {name, at, records, audit, files, damaged: Damaged.items 와 같은 것, missing: [(파일이 없는 첨부 id, 그 첨부를 가리키는 기록)]}."""
    src, dest = Path(src).resolve(), Path(data_dir).resolve() / "files"
    why, back = "", False
    try:
        m = read(src)
        with db.alone(BACKUP_KEY, LOCK_KEY) as conn:                    # 되살리는 사이 아무도 저장하지 못하게
            if conn is None:
                raise RestoreError("서버가 이 DB 를 쓰는 중입니다 — 서버를 멈춘 뒤 다시 하세요")
            bad = _restore(src, m, db, conn, dest, allow_damaged)
        back = True
        db._prepare()                                                   # 새 번호
        with db.tx() as c:
            c.execute("DELETE FROM meta WHERE k IN ('last_backup', 'last_backup_error')")        # 옛 서버의 것
            db.audit(c, user={"id": None, "username": "", "name": "서버"}, action="backup.restore", label=m["name"])
        need = must_exist(_holders(db.q(LIVE)), {r["id"]: r["deleted"] for r in db.q(LISTED)}, ONLY)
        hurt = {_fid(x[0]) for x in bad}
        return {"name": m["name"], "at": m["at"], "records": m["records"], "audit": m["audit"], "files": len(m["list"]) - sum(x[1] not in KEPT for x in bad),
                "damaged": bad, "missing": sorted((i, w) for i, w in need.items() if i not in hurt and not path_of(dest, i).is_file())}
    except RestoreError:
        raise
    except (DBError, ImportError_) as e:
        why = str(e)
    except psycopg.Error as e:
        why = f"{T_DB} ({type(e).__name__})"
    except OSError as e:
        why = _disk(e)
    except Exception as e:  # noqa: BLE001 — 글에는 기록의 내용이 들어 있을 수 있어 종류만
        why = f"생각하지 못한 오류 ({type(e).__name__})"
    err = RestoreError(f"기록과 첨부는 되살아났지만 마무리하지 못했습니다 ({why}) — 서버를 켜서 내용을 확인하세요" if back else why)
    err.done = back
    raise err


KEPT = ("내용이 다름",)                   # 손상됐어도 옮길 수는 있는 것


def _restore(src: Path, m: dict, db: PostgresDB, conn, dest: Path, allow_damaged: bool) -> list:
    exe = pg_program("pg_restore")
    at = conn.execute("SELECT current_database() d, current_schema() s").fetchone()
    if used := _in_use(conn):
        raise RestoreError(f"이 DB 는 비어 있지 않습니다 ({', '.join(used)}) — 지금 데이터를 지키려고 되살리지 않습니다. 새로 만든 빈 DB 로 하세요")
    if m["schema_name"] != at["s"]:
        raise RestoreError(f"백업과 DB 의 스키마 이름이 다릅니다 (백업 {m['schema_name']}, DB {at['s']})")
    if dest.exists() and any(p.is_file() or p.is_symlink() for p in dest.rglob("*")):
        raise RestoreError(f"첨부 폴더에 이미 파일이 있습니다: {dest} — 지우지 말고 (지금 쓰는 첨부일 수 있음) 새 이름의 빈 DB 와 새 폴더로 처음부터 다시 하세요")
    spoiled = _spoiled(src / "files", m["list"])
    who = owners(_dumped(src / "db.dump"), spoiled)
    bad = [(rel, spoiled[rel], who[rel]) for rel in sorted(spoiled)]
    if bad and not allow_damaged:
        raise Damaged(bad)
    made = _Copied(dest)
    try:
        made._mkdir(dest)
        for rel in m["list"]:
            if spoiled.get(rel, KEPT[0]) in KEPT:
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
    return bad
