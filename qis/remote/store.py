"""서버의 기록 읽기 — qis.db.Store 와 같은 메서드. 받은 기록을 모두 들고 있다가, 다음부터는 바뀐 것만 받아 합침."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import NamedTuple

from .client import T_BAD, Client, Refused
from .files import RemoteFiles


class _Rec(NamedTuple):
    rev: int
    seq: int
    deleted: bool
    text: str | None                    # 내용의 JSON — 읽을 때마다 새로 풂 (읽는 쪽이 고침)


@dataclass(frozen=True)
class _State:
    """한 시점의 내용 — 만든 뒤에는 바꾸지 않음."""
    seq: int = 0
    db: str = ""                                    # 서버 DB 의 번호 — 되살리기 · 옮기기로 내용이 통째로 바뀌면 달라짐
    colls: dict = field(default_factory=dict)       # {종류: {id: _Rec}}


NOTHING = _State()


class RemoteStore:
    shared = True

    def __init__(self, client: Client):
        self.client = client
        self.files = RemoteFiles(client)            # Db.files 가 됨
        self._state = NOTHING
        self._mu, self._here = threading.Lock(), threading.local()

    @contextmanager
    def snapshot(self):
        """바뀐 것을 받아 합치고, with 안에서는 (이 스레드의) 읽기가 모두 그 시점의 내용. 다 받지 못하면 예외 — 가진 것은 그대로."""
        if getattr(self._here, "state", None):
            yield self
            return
        base = self._state
        new = self.client.run(lambda: self._fetch(base))
        with self._mu:
            if new.db != base.db:                   # 같은 번호의 첨부가 다른 것일 수 있음
                self.files.forget()
            if self._state is base:                 # 그사이 다른 스레드가 바꿨으면 그쪽을 둠 — 다음에 이어서 받음
                self._state = new
        self._here.state = new
        try:
            yield self
        finally:
            self._here.state = None

    @contextmanager
    def last(self):
        """with 안에서는 마지막에 받은 내용을 읽음 — 서버에 묻지 않음. 아직 받은 것이 없으면 snapshot 과 같음."""
        if self._state is NOTHING or getattr(self._here, "state", None):
            with self.snapshot():
                yield self
            return
        self._here.state = self._state
        try:
            yield self
        finally:
            self._here.state = None

    def _fetch(self, base: _State) -> _State:
        since, me, colls = base.seq, base.db, {c: dict(v) for c, v in base.colls.items()}
        while True:
            got = self.client.get("/api/changes", since=since)
            try:
                seq, more, db = int(got["seq"]), bool(got.get("more")), str(got["db"])
                if seq < since or since and db != me:           # 서버의 DB 가 다른 것으로 바뀜 (되살림) — 처음부터
                    since, me, colls = 0, db, {}
                    continue
                me = db
                for r in got["records"]:
                    text = None if r["deleted"] or r["data"] is None else json.dumps(r["data"], ensure_ascii=False, separators=(",", ":"))
                    colls.setdefault(r["coll"], {})[r["id"]] = _Rec(r["rev"], r["seq"], r["deleted"], text)
                bad = more and seq == since
            except (KeyError, TypeError, ValueError):
                bad = True
            if bad:
                raise Refused("bad_answer", T_BAD)
            since = seq
            if not more:
                return _State(seq, me, colls)

    def _now(self) -> _State:
        state = getattr(self._here, "state", None) or self._state
        if state is NOTHING:
            with self.snapshot():
                return self._here.state
        return state

    # ---- qis.db.Store 와 같은 것 (snapshot 밖에서는 마지막에 받은 내용) ----
    def records(self, coll: str) -> list[dict]:
        """지워지지 않은 기록 — 저장 순서대로."""
        rows = sorted((r.seq, i, r.text) for i, r in self._now().colls.get(coll, {}).items() if r.text)
        return [json.loads(t) for _, _, t in rows]

    def doc(self, rid: str):
        r = self._now().colls.get("doc", {}).get(rid)
        return json.loads(r.text) if r and r.text else None

    def settings(self) -> dict:
        return self.doc("settings") or {}

    def revs(self) -> dict[tuple[str, str], int]:
        """지운 기록도."""
        return {(c, i): r.rev for c, rs in self._now().colls.items() for i, r in rs.items()}

    def seq(self) -> int:
        """snapshot 안에서는 그 시점의 순번, 밖에서는 서버에 지금의 순번을 물음."""
        state = getattr(self._here, "state", None)
        if state:
            return state.seq
        return self.mark()[1]

    def mark(self) -> tuple[str, int]:
        """서버에 지금의 (DB 의 번호, 순번) 을 물음 — 가진 것과 다르면 새로 읽을 것."""
        got = self.client.get("/api/seq")
        if type(got.get("seq")) is not int or not isinstance(got.get("db"), str):
            raise Refused("bad_answer", T_BAD)
        return got["db"], got["seq"]

    @property
    def db_id(self) -> str:
        """읽은 DB 의 번호."""
        return self._now().db

    def counts(self) -> dict[str, int]:
        n = {c: sum(not r.deleted for r in rs.values()) for c, rs in sorted(self._now().colls.items())}
        return {c: k for c, k in n.items() if k}

    def close(self) -> None:
        """닫을 연결이 없음 (요청마다 새 연결)."""
