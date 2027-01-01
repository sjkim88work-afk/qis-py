"""v6 첨부 저장소 읽기 (사진 · 통보서 · 대책서 파일) — 읽기만 함.

v6.1 qis/files.py 와 같은 자리: 데이터 폴더의 files/<id 앞 2글자>/<id>.json (첨부 한 건 = id · name · mime · data(data URL) · caption · defectId …).
v6 photoGetMany 와 같이 id 순서대로 돌려주고, 없거나 읽을 수 없는 것은 뺀다. 붙이기 · 지우기는 아직 없음.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


class Files:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "files"
        self._cache: dict[str, dict] = {}

    def path(self, fid: str) -> Path:
        return self.root / fid[:2] / f"{fid}.json"

    def get(self, fid) -> dict | None:
        if not isinstance(fid, str) or not FILE_ID_RE.match(fid):
            return None
        if fid not in self._cache:
            p = self.path(fid)
            try:
                rec = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
            except Exception:
                rec = None
            if not isinstance(rec, dict):
                return None
            self._cache[fid] = rec
        return self._cache[fid]

    def get_many(self, ids) -> list[dict]:
        return [r for r in (self.get(i) for i in (ids or [])) if r is not None]


class NoFiles:
    """데이터 폴더를 모름 — 첨부가 없는 것으로 봄 (현재 폴더의 files/ 를 읽지 않게)."""

    def get(self, fid) -> None:
        return None

    def get_many(self, ids) -> list[dict]:
        return []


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


def must_exist(named: dict, listed: dict, only: str = "") -> dict:
    """있어야 하는 첨부 {id: 가리키는 기록} — 살아 있는 기록이 가리키는 것 (named) 과 목록에 있는 것, 뺀 것 (목록의 deleted=1) 은 빼고.
    listed: files 표 {id: deleted}. only: 목록에만 있는 것의 이름. 옮기기 · 백업 · 되살리기 · 옮기기 연습이 모두 이것으로 셈."""
    out = {i: who for i, who in named.items() if not listed.get(i)}
    for i, gone in listed.items():
        if not gone:
            out.setdefault(i, only)
    return out


def open_files(data_dir) -> Files | NoFiles:
    return Files(Path(data_dir)) if data_dir else NoFiles()


def reader(data_dir):
    """첨부를 읽는 함수 (id 목록 → 기록 목록)."""
    return open_files(data_dir).get_many
