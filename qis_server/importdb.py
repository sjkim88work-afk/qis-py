"""지금 데이터 옮기기 — 쓰던 qis.db (SQLite) 와 첨부를 빈 서버 DB (PostgreSQL) 로. 회사마다 한 번, QIS 를 끈 뒤에.

· 전부 옮기거나 하나도 옮기지 않음: DB 는 한 묶음 (tx), 실패하면 이 옮기기가 만든 첨부 사본만 지움. 원본은 바꾸지 않음
· 순서: 원본 검사 (모든 값까지) → 첨부 복사 (묶음 밖 — 오래 걸려도 DB 가 묶음을 끝내지 않게) → 묶음: 넣기 → 줄마다 원본과 비교 → 관계형 표
· 번호 · 순번 · 시각 · 기록의 글자를 그대로 둠. 다르게 저장될 값이 하나라도 있으면 옮기지 않고 어느 기록인지 알림
· 기록이 가리키는데 원본에 없는 첨부가 있으면 아무것도 쓰기 전에 알리고 멈춤 (missing_ok 면 이어서 함)
· 옮긴 DB 는 새 번호 (db_id) 가 됨
· 옮기지 않는 것: 사용자 (users · members — 서버에서 새로 만듦), 이력의 옛 사용자 번호 (새 번호와 섞이지 않게),
  meta 는 순번 (seq) 만 — 만든 때 · 스키마 · 관계형 표의 판은 서버 DB 의 것, 마지막 백업 (last_backup…) 은 옛 PC 의 것이라 뺌
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import sqlite3
from itertools import zip_longest
from pathlib import Path

import psycopg

from qis.backup import NEED_TABLES, open_ro
from qis.db import SUPPORTED_SCHEMA
from qis.files import FILE_ID_RE
from qis.write.attach import path_of
from qis.write.relational import COLLS, REL_VERSION, Relational
from qis.write.writer import COLL_NAME, label_of

from .pg import DBError, PostgresDB, _arg

log = logging.getLogger("qis.server.import")

# 표 → (열: 종류, 줄을 가려내는 열). 종류: text · int (숫자는 비트 수) · name (서버가 저장할 때도 NUL 을 빼는 글자 — 원본은 기록 ·
# 첨부 파일에 남아 있음) · drop (비움)
TABLES = {
    "records": ({"coll": "text", "id": "text", "rev": 32, "seq": 64, "data": "text", "deleted": 32, "updated_at": "text", "updated_by": "text"},
                ("coll", "id")),
    "record_versions": ({"coll": "text", "id": "text", "rev": 32, "data": "text", "saved_at": "text", "saved_by": "text"}, ("coll", "id", "rev")),
    "audit": ({"id": 64, "ts": "text", "user_id": "drop", "username": "text", "name": "text", "action": "text", "coll": "text", "rec_id": "text",
               "label": "name", "detail": "text", "ip": "text"}, ("id",)),
    "files": ({"id": "text", "name": "name", "mime": "name", "size": 64, "kind": "text", "created_at": "text", "created_by": "text",
               "deleted": 32, "deleted_at": "text", "deleted_by": "text"}, ("id",)),
}
EMPTY = (*TABLES, "users", "sessions")          # 대상에서 비어 있어야 하는 표
ROWS, CHARS = 500, 8_000_000                    # 한 번에 보내고 읽는 줄 수 · 글자 수 (넘긴 줄까지) — 큰 기록이 많아도 메모리를 적게 쓰게
CHUNK = 1 << 20


class ImportError_(Exception):
    """옮기지 않음 — 글을 그대로 보여도 됨 (DB 주소 · 비밀번호 없음)."""


class MissingFiles(ImportError_):
    """원본에 파일이 없는 첨부가 있어 옮기지 않음. items: [(첨부 id, 그 첨부를 가리키는 기록)]."""

    def __init__(self, items: list):
        super().__init__(f"원본에 파일이 없는 첨부가 {len(items)}개 있습니다")
        self.items = items


# ---------------------------------------------------------------- 원본 DB
def _stamp(src: Path) -> list:
    """원본이 그사이 바뀌었는지 볼 값."""
    out = []
    for suf in ("", "-wal", "-journal"):
        try:
            st = os.stat(f"{src}{suf}")
            out.append((st.st_size, st.st_mtime_ns))
        except FileNotFoundError:
            out.append(None)
    return out


def _tables(con) -> set:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _check_source(con) -> int:
    """QIS DB 인지 · 손상 · 스키마. 돌려줌: 순번 (seq)."""
    have = _tables(con)
    if not have.issuperset(NEED_TABLES):
        raise ImportError_("QIS DB 가 아닙니다 (필요한 표가 없음)")
    bad = con.execute("PRAGMA integrity_check").fetchone()[0]
    if bad != "ok":
        raise ImportError_("원본 DB 가 손상됐습니다 — 백업에서 복원한 qis.db 로 다시 하세요")
    meta = dict(con.execute("SELECT k,v FROM meta"))
    if meta.get("schema") != str(SUPPORTED_SCHEMA):
        raise ImportError_(f"원본 DB 의 스키마가 {meta.get('schema')} 입니다 (필요한 판 {SUPPORTED_SCHEMA}) — 최신 QIS 로 한 번 연 뒤 다시 하세요")
    rel = str(meta.get("rel") or "0")
    if rel.isdecimal() and int(rel) > int(REL_VERSION):
        raise ImportError_("원본 DB 는 더 새 판의 QIS 가 만든 것입니다 — 서버를 새 판으로 바꾼 뒤 다시 하세요")
    seq = str(meta.get("seq") or "")
    top = con.execute("SELECT COALESCE(MAX(seq),0) FROM records").fetchone()[0]
    if not (seq.isascii() and seq.isdecimal() and isinstance(top, int) and int(seq) >= top):
        raise ImportError_(f"원본 DB 의 순번이 맞지 않습니다 (순번 {seq or '없음'}, 기록의 마지막 순번 {top}) — 옮긴 뒤의 저장과 겹치므로 옮기지 않습니다")
    return int(seq)


def _where(table: str, row, col: str = "") -> str:
    cols, keys = TABLES[table]
    at = dict(zip(cols, row))
    s = f"{table} 표의 {'/'.join(str(at[k]) for k in keys)}{f' ({col})' if col else ''}"
    return s.encode("utf-8", "backslashreplace").decode()


def _rows(con, table: str, nul: list | None = None):
    """원본의 줄을 저장될 모양으로, 번호 순서로. 그대로 저장할 수 없는 값이면 ImportError_. nul: NUL 을 뺀 곳을 담을 목록."""
    if table not in _tables(con):               # files 표는 첨부를 처음 붙일 때 생기던 판이 있음
        return
    cols, keys = TABLES[table]
    for r in con.execute(f"SELECT {','.join(cols)} FROM {table} ORDER BY {','.join(keys)}"):
        out = list(r)
        for i, (col, kind) in enumerate(cols.items()):
            v = r[i]
            if kind == "drop":
                out[i] = None
            elif v is None:
                if col in keys:
                    raise ImportError_(f"번호가 없는 줄이 있어 옮길 수 없습니다: {_where(table, r, col)}")
            elif isinstance(kind, int):
                if not isinstance(v, int) or not -(1 << kind - 1) <= v < 1 << kind - 1:
                    raise ImportError_(f"숫자가 아니거나 너무 큰 값이 있어 옮길 수 없습니다: {_where(table, r, col)}")
            elif not isinstance(v, str):
                raise ImportError_(f"글자가 아닌 값이 있어 옮길 수 없습니다: {_where(table, r, col)}")
            else:
                if "\0" in v:
                    if kind != "name":
                        raise ImportError_(f"PostgreSQL 에 둘 수 없는 글자 (NUL) 가 있어 옮길 수 없습니다: {_where(table, r, col)}")
                    out[i] = v.replace("\0", "")
                    if nul is not None:
                        nul.append(_where(table, r, col))
                try:
                    v.encode()
                except UnicodeEncodeError:
                    raise ImportError_(f"깨진 글자 (UTF-8 이 아님) 가 있어 옮길 수 없습니다: {_where(table, r, col)}") from None
        yield tuple(out)


def _parts(rows):
    """줄을 ROWS · CHARS 까지씩 묶음."""
    part, size = [], 0
    for r in rows:
        part.append(r)
        size += sum(len(v) for v in r if isinstance(v, str))
        if len(part) >= ROWS or size >= CHARS:
            yield part
            part, size = [], 0
    if part:
        yield part


class _Probe:
    """DB 대신 주어 Relational.apply 가 보낼 값을 봄 — 저장할 수 없는 값이면 ValueError."""

    def __init__(self):
        self.sent = set()

    def execute(self, sql: str, args=()):
        args = tuple(_arg(v) for v in args)     # 저장할 때처럼 NUL 을 빼고
        for v in args:
            if isinstance(v, str):
                v.encode()
        if sql.startswith("INSERT"):
            if (sql, args) in self.sent:        # NUL 을 빼면 같은 연결이 둘
                raise ValueError("같은 줄이 둘")
            self.sent.add((sql, args))
        return self

    def fetchone(self) -> dict:
        return {"part_no": None}


def _check_relational(row, r: dict, data: dict) -> None:
    """관계형 표를 다시 만들 때 (지운 기록도 들어감) 이 기록에서 실패하지 않을지 — 같은 코드로 미리 만들어 봄."""
    try:
        Relational(None).apply(_Probe(), r["coll"], r["id"], data, r["rev"], bool(r["deleted"]), r["updated_at"])
    except Exception as e:
        why = type(e).__name__
    else:
        return
    raise ImportError_(f"관계형 표에 넣을 수 없는 값이 있어 옮길 수 없습니다 ({why}): {_where('records', row)}")


def refs(data) -> set:
    """기록이 가리키는 첨부 id — photos · docs · reportDocs · farDocs … (진행 기록 · 그 고치기 전 내용까지)."""
    out, todo = set(), [data]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, list) and k.lower().endswith(("photos", "docs", "files")):
                    out.update(i for i in v if isinstance(i, str) and FILE_ID_RE.match(i))
                todo.append(v)
        elif isinstance(x, list):
            todo += x
    return out


def holder(coll: str, rid: str, data) -> str:
    """사람이 찾을 수 있는 기록의 이름: 종류 · 번호나 제목 · (id)."""
    name = label_of(coll, rid, data if isinstance(data, dict) else None)
    return " ".join(x for x in (COLL_NAME.get(coll, coll), name if name != rid else "", f"({rid})") if x)


def _survey(con) -> tuple[dict, dict, int]:
    """아무것도 쓰기 전에 모든 값을 봄. 돌려줌: ({표: 건수}, {있어야 하는 첨부 id: 그 첨부를 가리키는 기록}, NUL 을 뺀 곳의 수)."""
    counts, ids, nul = {}, {}, []
    for table, (cols, _) in TABLES.items():
        n = 0
        for n, row in enumerate(_rows(con, table, nul), 1):
            r = dict(zip(cols, row))
            if table == "records" and r["data"]:
                try:
                    d = json.loads(r["data"])
                except (ValueError, RecursionError):
                    d = ()
                if d is not None and not isinstance(d, dict):
                    raise ImportError_(f"기록의 내용을 읽을 수 없어 옮길 수 없습니다: {_where(table, row)}")
                if d is not None and r["coll"] in COLLS:
                    _check_relational(row, r, d)
                if not r["deleted"]:
                    for i in refs(d):
                        ids.setdefault(i, holder(r["coll"], r["id"], d))
            elif table == "files" and not r["deleted"]:
                ids.setdefault(r["id"], "첨부 목록에만 있음")
        counts[table] = n
    return counts, ids, len(nul)


# ---------------------------------------------------------------- 첨부
def _listing(root: Path) -> tuple[list[Path], list[str]]:
    """폴더 안의 모든 파일, 옮기지 않는 것 (바로가기 — 폴더 밖을 가리킬 수 있어 따라가지 않음 · 파일이 아닌 것). root 에서 본 경로로."""
    files, skipped, todo = [], [], [root]
    while todo:
        with os.scandir(todo.pop()) as it:
            for e in it:
                rel = Path(e.path).relative_to(root)
                if e.is_dir(follow_symlinks=False):
                    todo.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    files.append(rel)
                else:
                    skipped.append(rel.as_posix())
    return sorted(files), sorted(skipped)


def _digest(p: Path) -> tuple[int, bytes]:
    with open(p, "rb") as f:
        h = hashlib.file_digest(f, "sha256").digest()
        return f.tell(), h


class _Copied:
    """이 옮기기가 만든 첨부 사본 — 실패하면 (undo) 이것만 지움. 있는 파일은 덮어쓰지 않음."""

    def __init__(self, root: Path):
        self.root = root
        self.files: list[Path] = []
        self.dirs: list[Path] = []

    def _mkdir(self, d: Path) -> None:
        new = []
        while not d.exists():
            new.append(d)
            d = d.parent
        for x in reversed(new):
            x.mkdir()
            self.dirs.append(x)

    def copy(self, src: Path, rel: Path) -> None:
        dest = self.root / rel
        self._mkdir(dest.parent)
        h, n = hashlib.sha256(), 0
        with open(src, "rb") as a, open(dest, "xb") as b:
            self.files.append(dest)
            while part := a.read(CHUNK):
                b.write(part)
                h.update(part)
                n += len(part)
            b.flush()
            os.fsync(b.fileno())
            st = os.fstat(a.fileno())
        if st.st_size != n or _digest(dest) != (n, h.digest()):
            raise ImportError_(f"첨부의 사본이 원본과 다릅니다: {rel.as_posix()} — 디스크를 확인한 뒤 다시 하세요")
        os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns))

    def sync(self) -> None:
        """새 파일 · 폴더의 이름까지 디스크에 — DB 에는 있는데 전원이 꺼져 첨부가 사라지지 않게. 폴더를 열 수 없는 윈도우는 넘어감."""
        if not hasattr(os, "O_DIRECTORY"):
            return
        for d in sorted({p.parent for p in (*self.files, *self.dirs)} | set(self.dirs)):
            fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.EBADF):              # 폴더의 fsync 가 없는 디스크 (네트워크 드라이브 등)
                    raise
            finally:
                os.close(fd)

    def undo(self) -> None:
        for p in reversed(self.files):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                log.warning("첨부 사본을 지우지 못함: %s", p)
        for d in reversed(self.dirs):
            try:
                d.rmdir()
            except OSError:                     # 그사이 다른 파일이 생김
                log.warning("폴더를 지우지 못함: %s", d)


# ---------------------------------------------------------------- 대상 DB
def _require_empty(db: PostgresDB) -> None:
    busy = [t for t in EMPTY if db.q1(f"SELECT 1 x FROM {t} LIMIT 1")]
    if busy:
        raise ImportError_(f"서버 DB 가 비어 있지 않습니다 ({', '.join(busy)}) — 새로 만든 빈 DB 로만 옮길 수 있습니다")


def _insert(c, table: str, rows) -> None:
    cols = TABLES[table][0]
    one = f"({','.join('?' * len(cols))})"
    for part in _parts(rows):
        try:
            c.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES {','.join([one] * len(part))}", [v for r in part for v in r])
        except (psycopg.DataError, psycopg.IntegrityError) as e:
            raise ImportError_(f"DB 가 받지 않는 값이 있어 옮길 수 없습니다 ({type(e).__name__}): {_where(table, part[0])} ~ {_where(table, part[-1])}") from None


def _compare(c, con, counts: dict) -> None:
    """저장된 줄을 다시 읽어 원본과 하나씩 (모든 열) 비교 — 건수도 함께 맞음."""
    for table, (cols, keys) in TABLES.items():
        # 글자의 차례를 SQLite 와 같게
        order = ",".join(k if isinstance(cols[k], int) else f'{k} COLLATE "C"' for k in keys)
        c.execute(f"DECLARE qis_import CURSOR FOR SELECT {','.join(cols)} FROM {table} ORDER BY {order}")

        def stored(n: int) -> list:
            return [tuple(r[k] for k in cols) for r in c.execute(f"FETCH {n} FROM qis_import").fetchall()]
        n = 0
        for part in _parts(_rows(con, table)):
            for want, got in zip_longest(part, stored(len(part))):
                if want != got:
                    raise ImportError_(f"옮긴 내용이 원본과 다릅니다: {_where(table, want)}")
            n += len(part)
        if more := stored(1):
            raise ImportError_(f"옮긴 내용이 원본과 다릅니다: {_where(table, more[0])}")
        if n != counts[table]:
            raise ImportError_(f"옮긴 건수가 원본과 다릅니다: {table} 표 (원본 {counts[table]} · 대상 {n})")
        c.execute("CLOSE qis_import")


def _committed(db: PostgresDB, xid: str) -> bool | None:
    """COMMIT 의 응답을 받지 못한 묶음이 저장됐는지. 알 수 없으면 None."""
    try:
        with db.tx(recover=True) as c:
            s = c.execute("SELECT pg_xact_status(CAST(? AS xid8)) s", (xid,)).fetchone()["s"]
    except (DBError, psycopg.Error):
        return None
    return {"committed": True, "aborted": False}.get(s)


# ---------------------------------------------------------------- 옮기기
def import_db(src: Path, src_files: Path | None, db: PostgresDB, data_dir: Path, missing_ok: bool = False) -> dict:
    """src (qis.db) 와 첨부 폴더 (None 이면 src 옆의 files) 를 빈 db 와 data_dir/files 로. 옮기지 못하면 ImportError_ (아무것도 남지 않음).
    원본에 파일이 없는 첨부가 있으면 MissingFiles — missing_ok 면 그대로 옮김.
    돌려줌: {records · record_versions · audit · files: 건수, copied: 복사한 첨부 파일 수, missing: 파일이 없는 첨부 id,
    members: 옮기지 않은 함께 쓰기 사용자 수, skipped: 복사하지 않은 바로가기 등, nul: NUL 을 뺀 이름의 수}."""
    try:
        return _import(Path(src), src_files, db, Path(data_dir) / "files", missing_ok)
    except ImportError_:
        raise
    except DBError as e:
        why = str(e)
    except psycopg.Error as e:                  # 글에 주소가 들어 있을 수 있어 옮기지 않음
        why = f"DB 에 저장하지 못했습니다 ({type(e).__name__})"
    except sqlite3.Error:
        why = "원본을 읽을 수 없습니다 — QIS DB 가 아니거나 손상된 파일입니다"
    except OSError as e:
        why = f"파일을 읽거나 쓰지 못했습니다: {e.filename or ''} ({e.strerror or type(e).__name__})"
    except Exception as e:                      # 글에 기록의 내용이나 주소가 들어 있을 수 있음
        why = f"예상하지 못한 오류로 옮기지 못했습니다 ({type(e).__name__})"
        log.error("옮기다 예상하지 못한 오류: %s", type(e).__name__)
    raise ImportError_(why)


def _import(src: Path, src_files: Path | None, db: PostgresDB, dest: Path, missing_ok: bool) -> dict:
    src = src.resolve()                         # 링크면 진짜 파일 옆의 -wal · -journal · files 를 봄 (SQLite 와 같게)
    if not src.is_file():
        raise ImportError_(f"원본 DB 파일이 없습니다: {src}")
    stamp = _stamp(src)
    if stamp[2] and stamp[2][0]:
        raise ImportError_("원본에 끝나지 않은 저장이 남아 있습니다 (-journal 파일) — QIS 로 한 번 열었다가 끈 뒤 다시 하세요")
    folder = src.parent / "files" if src_files is None else Path(src_files).resolve()
    if src_files is not None and not folder.is_dir():
        raise ImportError_(f"첨부 폴더가 없습니다: {folder}")
    with open_ro(src) as con:
        con.text_factory = lambda b: b.decode("utf-8", "surrogateescape")       # 깨진 글자는 _rows 가 어느 기록인지 알림
        seq = _check_source(con)
        _require_empty(db)
        if dest.exists() and any(_listing(dest)):
            raise ImportError_(f"서버의 첨부 폴더에 이미 파일이 있습니다: {dest} — 옮기다 멈춘 것이면 clearfiles 명령으로 치운 뒤 다시 하세요 (DB 가 비어 있을 때만 됨)")
        counts, ids, nul = _survey(con)
        members = con.execute("SELECT COUNT(*) FROM members").fetchone()[0] if "members" in _tables(con) else 0
        files, skipped = _listing(folder) if folder.is_dir() else ([], [])
        there = set(files)
        missing = sorted(i for i in ids if path_of(Path(), i) not in there)
        if missing and not missing_ok:
            raise MissingFiles([(i, ids[i]) for i in missing])
        made, xid = _Copied(dest), None
        try:
            made._mkdir(dest.parent)            # 첨부가 하나도 없어도 — 데이터 폴더가 없으면 서버가 켜지지 않음
            for rel in files:
                made.copy(folder / rel, rel)
            made.sync()
            with db.tx() as c:
                _require_empty(db)              # 복사하는 사이에 저장됐을 수 있음
                for table in TABLES:
                    _insert(c, table, _rows(con, table))
                c.execute("UPDATE meta SET v=? WHERE k='seq'", (str(seq),))
                db.new_id(c)
                _compare(c, con, counts)
                Relational(db).rebuild(c)
                last = c.execute("SELECT MAX(id) n FROM audit").fetchone()["n"]
                if last is not None:            # setval 과 달리 묶음이 취소되면 함께 취소됨
                    c.execute(f"ALTER TABLE audit ALTER COLUMN id RESTART WITH {last + 1}")
                if _stamp(src) != stamp:
                    raise ImportError_("옮기는 동안 원본이 바뀌었습니다 — 모든 PC 의 QIS 를 끈 뒤 다시 하세요")
                xid = c.execute("SELECT CAST(pg_current_xact_id() AS TEXT) x").fetchone()["x"]
        except BaseException as e:
            done = _committed(db, xid) if xid else False                        # xid 가 있으면 COMMIT 에서 실패한 것
            if done is False:
                made.undo()
                raise
            if done is None and isinstance(e, Exception):
                raise ImportError_(f"DB 연결이 끊겨 저장됐는지 알 수 없습니다 — 서버 DB 에 기록이 있으면 끝난 것이고, 비어 있으면 {dest} 를 비운 뒤 다시 하세요") from None
            if not isinstance(e, Exception):
                raise
    return {**counts, "copied": len(files), "missing": missing, "members": members, "skipped": skipped, "nul": nul}
