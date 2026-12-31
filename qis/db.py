"""기존 qis.db (v6.x, 스키마 4) 읽기.

0단계는 **읽기 전용**으로만 연다 — 새 프로그램이 아직 쓰는 기능이 없으므로 기존 데이터를 바꿀 일이 없다.
쓰기는 2단계(불량 관리)부터 v6 과 같은 규칙(기록 버전 · 변경 이력 · 순번)으로 추가한다.

기록 표 records: coll(종류) · id · rev · seq · data(JSON) · deleted
설정 · BOM 은 coll='doc' 인 단일 문서 (id = settings · bom)
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SUPPORTED_SCHEMA = 4   # v6.0 · v6.1 의 스키마


class DBError(Exception):
    pass


class Store:
    def __init__(self, path: Path, shared: bool = False):
        """shared: 공유 폴더의 DB (qis/shared.py) — 기록마다 rev 도 읽어 저장할 때 다른 사람의 수정을 알아챔."""
        self.path, self.shared = Path(path), shared
        if not self.path.exists():
            raise DBError(f"QIS 데이터 파일이 없습니다: {self.path}")
        # mode=ro: 파일을 바꾸지 않음. WAL 에 남은 최근 변경도 읽음 (immutable 은 쓰지 않음)
        self.con = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False,
                                   timeout=15 if shared else 5)
        self.con.row_factory = sqlite3.Row
        try:
            meta = {r["k"]: r["v"] for r in self.con.execute("SELECT k, v FROM meta")}
        except sqlite3.DatabaseError as e:
            raise DBError(f"QIS 데이터 파일이 아닙니다: {self.path} ({e})") from e
        self.schema = int(meta.get("schema") or 0)
        if self.schema > SUPPORTED_SCHEMA:
            raise DBError(f"이 데이터는 더 새 판(스키마 {self.schema})이 만든 것입니다. 프로그램을 업데이트하세요.")

    @contextmanager
    def snapshot(self):
        """with 안의 읽기는 모두 한 시점의 내용 (함께 쓰기: 읽는 동안 다른 사람이 저장해도). 혼자 쓰기는 할 일 없음."""
        if not self.shared:
            yield self
            return
        self.con.execute("BEGIN")
        try:
            yield self
        finally:
            self.con.execute("ROLLBACK")

    def records(self, coll: str) -> list[dict]:
        """지워지지 않은 기록 — 저장 순서대로."""
        rows = self.con.execute("SELECT data FROM records WHERE coll=? AND deleted=0 ORDER BY seq", (coll,))
        return [json.loads(r["data"]) for r in rows if r["data"]]

    def doc(self, rid: str):
        """단일 문서 (coll='doc'): 'settings' · 'bom'. 없으면 None."""
        r = self.con.execute("SELECT data FROM records WHERE coll='doc' AND id=? AND deleted=0", (rid,)).fetchone()
        return json.loads(r["data"]) if r and r["data"] else None

    def settings(self) -> dict:
        return self.doc("settings") or {}

    def revs(self) -> dict[tuple[str, str], int]:
        """지운 기록도 — 되살릴 때 (되돌리기) 비교함."""
        return {(r["coll"], r["id"]): r["rev"] for r in self.con.execute("SELECT coll, id, rev FROM records")}

    def seq(self) -> int:
        r = self.con.execute("SELECT v FROM meta WHERE k='seq'").fetchone()
        return int(r["v"]) if r else 0

    def counts(self) -> dict[str, int]:
        return {r["coll"]: r["n"] for r in self.con.execute(
            "SELECT coll, COUNT(*) n FROM records WHERE deleted=0 GROUP BY coll ORDER BY coll")}

    def close(self) -> None:
        self.con.close()

    def reopen(self) -> None:
        """같은 파일을 다시 엶 (복원 · 가져오기 뒤). 열 수 없으면 DBError."""
        self.close()
        self.__init__(self.path, self.shared)
