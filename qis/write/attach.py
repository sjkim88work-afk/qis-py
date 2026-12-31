"""첨부 저장 (7단계-가) — v6.1 qis/files.py Files.put_many · delete_many 와 같은 결과 (files/<앞 2글자>/<id>.json · files 표 · 변경 이력).

Writer.sync(changes, files=FileOps) 가 기록과 함께 쓴다. v6 과 같은 것:
  - 파일 내용 = 첨부 기록을 json.dumps(ensure_ascii=False, separators=(",", ":")) 한 글자 (키 순서 그대로).
  - 한도: id 모양 (FILE_ID_RE) · 내용 max_file_mb (기본 30MB). 같은 내용이 이미 있으면 할 일 없음.
    바뀐 내용이면 이전 파일을 _versions/<id>_<시각>.json 에 보관 (file.replace). 지운 것 · 파일이 없어진 것을 다시 넣으면 file.restore.
  - 빼기: 파일을 _trash/<id>_<시각>.json 으로 옮기고 files 표에 '지움' (file.delete). 지우지는 않음.
  - 이력 순서: 넣기 → 빼기 → 기록 (v6 은 photoPut · photoDel 을 기다린 뒤 기록을 저장).
v6 과 다른 점 (데이터 안전 — v6 은 첨부를 따로 먼저 저장해서, 기록이 거부되면 첨부만 남음):
  1. 묶음을 열기 전에는 요청만 검사 (id 모양 · 크기 · 같은 id 두 번). files/ 는 DB 의 저장 잠금을 쥔 동안에만 고침 —
     겹친 저장이 서로의 파일을 덮거나 되돌리지 않게.
  2. 묶음 안에서, 권한 · rev 확인 뒤: 새 · 바뀐 파일을 files/ 에 씀 (임시 파일 → fsync → os.replace). 이미 있는 id 에 다른 내용인
     새 첨부는 거부 (덮어쓰지 않음). 이어서 (SAVEPOINT) files 표 · 이력 → 기록.
     고친 기록 (owners) 이 이미 거부될 것이면 파일을 쓰지 않음.
  3. 고친 기록 (owners) 이 저장하다 거부되면, 묶음을 닫기 전에 files 표 · 이력을 되돌리고 쓴 파일을 지움
     (바뀐 파일은 예전 내용으로, _versions 보관본도 지움) — files/ · qis.db 의 첨부 쪽은 처음 그대로.
     DB 오류 · COMMIT 실패면 DB 가 이미 잠금을 놓았을 수 있으므로, 새 묶음을 열어 그사이 아무도
     저장하지 않은 파일만 되돌림. 열 수 없으면 파일을 두고 로그에 남김.
  4. 빼는 파일은 저장된 뒤 짧은 둘째 묶음에서, 그사이 되살아나지 않았으면 _trash/ 로 옮김.
     옮기지 못하면 파일은 제자리에 남음 (기록 · files 표는 이미 저장됨).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("qis.attach")
FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
FILES_DDL = """CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, name TEXT, mime TEXT, size INTEGER, kind TEXT,
  created_at TEXT, created_by TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT, deleted_by TEXT
)"""


class AttachRefused(ValueError):
    """첨부를 저장할 수 없음 — 아무것도 쓰지 않음."""


@dataclass
class FileOps:
    """기록과 함께 저장할 첨부. put: 첨부 기록 (v6 이 보내는 모양 그대로) · drop: 뺄 첨부 id.
    replace: 이미 있는 내용을 바꿔도 되는 id (사진 설명 고치기 — v6 처럼 이전 내용은 _versions 에 보관)."""
    put: list = field(default_factory=list)
    drop: list = field(default_factory=list)
    replace: set = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.put or self.drop)


def body_of(rec: dict) -> str:
    return json.dumps(rec, ensure_ascii=False, separators=(",", ":"))


def path_of(root: Path, fid: str) -> Path:
    return Path(root) / fid[:2] / f"{fid}.json"


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)


def check(recs: list, max_mb: float) -> list[tuple[dict, str]]:
    """v6 put_many 의 검사 — 하나라도 틀리면 AttachRefused (v6 과 같은 글)."""
    lim = float(max_mb) * 1048576
    out = []
    for r in recs:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not FILE_ID_RE.match(r["id"]):
            raise AttachRefused("첨부 형식이 올바르지 않습니다")
        body = body_of(r)
        if len(body.encode()) > lim:
            raise AttachRefused(f"첨부가 너무 큽니다 (최대 {float(max_mb):g}MB): {r.get('name') or r['id']}")
        out.append((r, body))
    return out


@dataclass
class _Item:
    rec: dict
    body: str
    path: Path
    prev: bytes | None            # 쓰기 전 내용 (없으면 None)
    changed: bool                 # 디스크 내용이 바뀌었는지 (같으면 쓰지 않음)


class Staged:
    """기록과 함께 저장하는 첨부. 순서: prepare → (묶음 안) with st: write · apply_db → (저장된 뒤, 새 묶음 안) trash.
    with 안에서 거부 (ValueError) 되면 잠금을 쥔 채 처음 그대로 되돌림. 그 밖의 실패 (DB 오류 · COMMIT 실패 · 중단) 는 DB 가 이미
    잠금을 놓았을 수 있으므로 여기서 되돌리지 않음 — 묶음을 닫은 뒤 새 묶음 안에서 undo_uncommitted."""

    def __init__(self, root: Path, ops: FileOps):
        self.root = Path(root)
        self.ops = ops
        self.pairs: list[tuple[dict, str]] = []
        self.items: list[_Item] = []
        self._undo: list[tuple[_Item, Path | None]] = []          # (쓴 첨부, 이전 내용을 둔 _versions 파일)
        self._audit0 = 0
        self.trash_failed: list[str] = []

    def __enter__(self) -> "Staged":
        return self

    def __exit__(self, et, e, tb) -> bool:
        if et and issubclass(et, ValueError):
            self.undo()
        return False

    @property
    def written(self) -> bool:
        """되돌릴 수 있는 쓴 첨부가 있는지."""
        return bool(self._undo)

    @property
    def drops(self) -> list[str]:
        """뺄 첨부 id — 모양이 틀린 것 · 같은 저장에서 다시 넣는 것은 뺌."""
        put = {r["id"] for r, _ in self.pairs}
        return [f for f in self.ops.drop if isinstance(f, str) and FILE_ID_RE.match(f) and f not in put]

    def prepare(self, max_mb: float) -> "Staged":
        """묶음을 열기 전: 요청만 보고 하는 검사 — files/ 는 읽지도 쓰지도 않음."""
        self.pairs = check(self.ops.put, max_mb)
        seen = set()
        for r, _ in self.pairs:
            if r["id"] in seen:
                raise AttachRefused(f"같은 첨부가 두 번 들어 있습니다: {r['id']}")
            seen.add(r["id"])
        return self

    def write(self, max_mb: float | None = None, c=None) -> "Staged":
        """묶음 (저장 잠금, c) 안에서: 지금 있는 내용을 보고 씀. max_mb 를 주면 prepare 부터."""
        if max_mb is not None:
            self.prepare(max_mb)
        if c is not None:                                         # 파일을 건드리기 전에 — undo_uncommitted 가 봄
            self._audit0 = c.execute("SELECT COALESCE(MAX(id),0) n FROM audit").fetchone()["n"]
        for r, body in self.pairs:                                # 먼저 모두 봄 — 거부면 아무것도 쓰지 않음
            p = path_of(self.root, r["id"])
            prev = p.read_bytes() if p.exists() else None
            if prev is not None and prev != body.encode() and r["id"] not in self.ops.replace:
                raise AttachRefused(f"같은 번호의 첨부가 이미 있어 저장하지 않았습니다 (덮어쓰지 않음): {r.get('name') or r['id']}")
            self.items.append(_Item(r, body, p, prev, prev != body.encode()))
        try:
            for it in self.items:
                if not it.changed:
                    continue
                it.path.parent.mkdir(parents=True, exist_ok=True)
                vp = None
                if it.prev is not None:                           # v6: 바뀐 내용 → 이전 내용을 _versions 에
                    v = self.root / "_versions"
                    v.mkdir(parents=True, exist_ok=True)
                    vp = v / f"{it.rec['id']}_{_stamp()}.json"
                self._undo.append((it, vp))
                if vp:
                    shutil.copy2(it.path, vp)
                _write_atomic(it.path, it.body.encode())
        except (ValueError, OSError):
            self.undo()
            raise
        return self

    def undo(self) -> None:
        """쓴 첨부를 되돌림 — 새 파일은 지우고, 바뀐 파일은 예전 내용으로 (임시 파일 → os.replace), 보관본은 지움. 저장 잠금 안에서만."""
        for it, vp in reversed(self._undo):
            try:
                if it.prev is None:
                    it.path.unlink(missing_ok=True)
                else:
                    _write_atomic(it.path, it.prev, ".undo")
                if vp:
                    vp.unlink(missing_ok=True)
            except OSError:
                log.exception("첨부 되돌리기 실패: %s", it.path)
        self._undo = []

    def undo_uncommitted(self, c) -> None:
        """묶음이 저장되지 않은 채 끝난 뒤 새 묶음 (c) 안에서 되돌림. 그사이 잠금을 놓았으므로 지금도 이 저장이 쓴 내용이고,
        그 첨부를 저장했다는 이력이 새로 없을 때만 (다른 사람이 저장함 · COMMIT 은 됐는데 응답만 잃음). 아니면 보관본까지 그대로 둠."""
        mine = []
        for it, vp in self._undo:
            cur = it.path.read_bytes() if it.path.exists() else None
            if cur == it.prev:                                    # 쓰기 전에 멈췄음 — 보관본만 지움
                if vp:
                    vp.unlink(missing_ok=True)
            elif cur == it.body.encode() and not c.execute("SELECT 1 FROM audit WHERE coll='files' AND rec_id=? AND id>?", (it.rec["id"], self._audit0)).fetchone():
                mine.append((it, vp))
            else:
                log.warning("그사이 저장된 첨부라 되돌리지 않음: %s", it.path)
        self._undo = mine
        self.undo()

    def apply_db(self, c, db, user, now: str) -> None:
        """files 표 · 변경 이력 (v6 put_many 다음 delete_many 와 같음). 묶음 (c) 안에서."""
        c.execute(FILES_DDL)
        for it in self.items:
            r, fid = it.rec, it.rec["id"]
            old = c.execute("SELECT name,deleted FROM files WHERE id=?", (fid,)).fetchone()
            if not it.changed and old and not old["deleted"]:
                continue                                          # 같은 내용 다시 저장 — 할 일 없음
            replaced = it.changed and it.prev is not None
            size = int(r.get("size") or len(r.get("data") or "") * 3 // 4)
            kind = r.get("kind") or "photo"
            c.execute("""INSERT INTO files(id,name,mime,size,kind,created_at,created_by,deleted) VALUES(?,?,?,?,?,?,?,0)
                         ON CONFLICT(id) DO UPDATE SET name=excluded.name, mime=excluded.mime, size=excluded.size, deleted=0""",
                      (fid, r.get("name") or "", r.get("mime") or r.get("type") or "", size, kind, now, user["name"]))
            label = r.get("name") or ("사진" if kind != "doc" else fid)
            if not old:
                db.audit(c, user=user, action="file.add", coll="files", rec_id=fid, label=label, detail={"size": size, "kind": kind})
            elif old["deleted"] or it.prev is None:               # 지웠던 것 · 파일이 없어졌던 것을 다시 넣음 (undo_uncommitted 가 이 이력을 봄)
                db.audit(c, user=user, action="file.restore", coll="files", rec_id=fid, label=label, detail={"size": size})
            elif replaced:
                db.audit(c, user=user, action="file.replace", coll="files", rec_id=fid, label=label, detail={"size": size, "kept": "_versions"})
        for fid in self.drops:
            row = c.execute("SELECT name,deleted FROM files WHERE id=?", (fid,)).fetchone()
            if row and not row["deleted"]:
                c.execute("UPDATE files SET deleted=1, deleted_at=?, deleted_by=? WHERE id=?", (now, user["name"], fid))
                db.audit(c, user=user, action="file.delete", coll="files", rec_id=fid, label=row["name"] or fid)

    def trash(self, c=None) -> None:
        """저장된 뒤: 뺀 첨부 파일을 _trash/ 로 (v6 delete_many). 못 옮기면 제자리에 둠.
        c: 새 묶음 — 그사이 다른 저장이 되살린 첨부는 옮기지 않음 (files 줄이 없는 예전 파일은 옮김)."""
        for fid in self.drops:
            p = path_of(self.root, fid)
            if not p.exists():
                continue
            row = c.execute("SELECT deleted FROM files WHERE id=?", (fid,)).fetchone() if c is not None else None
            if row and not row["deleted"]:
                continue
            try:
                t = self.root / "_trash"
                t.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(t / f"{fid}_{_stamp()}.json"))
            except OSError:
                log.exception("첨부를 _trash 로 옮기지 못함: %s", fid)
                self.trash_failed.append(fid)


def _write_atomic(p: Path, data: bytes, suffix: str = ".tmp") -> None:
    tmp = p.with_suffix(f".{uuid.uuid4().hex[:8]}{suffix}")       # 겹친 저장이 같은 임시 파일을 쓰지 않게
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)
