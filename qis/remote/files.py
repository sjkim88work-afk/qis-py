"""서버의 첨부 읽기 — qis.files.Files 와 같은 메서드. 연결할 수 없으면 예외 (첨부가 없는 것으로 보이지 않게).

들고 있는 것은 문서 (kind 'doc') 뿐: 사진은 설명을 고치면 같은 id 로 내용이 바뀌는데 (FileOps.replace), 그때 기록의 순번은 그대로라
다른 PC 에서 바꾼 것을 알 수 없음 → 사진은 볼 때마다 다시 받음. 문서는 붙인 뒤 바뀌지 않음.
"""
from __future__ import annotations

import threading
from collections import OrderedDict

from ..files import FILE_ID_RE
from .client import T_BAD, Client, Refused

AT_ONCE = 20                            # 한 번에 묻는 개수 (서버의 한도)
CACHE_MAX = 64 * 2 ** 20                # 들고 있는 문서의 크기 (글자 수)


def _size(rec: dict) -> int:
    return 200 + sum(len(v) for v in rec.values() if isinstance(v, str))


class Unreadable(Refused):
    """서버가 있어야 할 첨부를 읽지 못함 (파일이 사라짐 · 깨짐 · 폴더에 닿지 못함). ids: 그 첨부 · got: 나머지 (물은 차례대로)."""

    def __init__(self, ids: list, got: list):
        super().__init__("unreadable", f"첨부 {len(ids)}개를 서버에서 읽지 못했습니다 — 관리자에게 첨부 파일을 확인해 달라고 하세요")
        self.ids, self.got = ids, got


class RemoteFiles:
    def __init__(self, client: Client):
        self.client = client
        self._cache: OrderedDict[str, dict] = OrderedDict()     # 오래 쓰지 않은 것부터
        self._size, self._mu = 0, threading.Lock()

    def get(self, fid) -> dict | None:
        return next(iter(self.get_many([fid])), None)

    def get_many(self, ids) -> list[dict]:
        """ids 의 차례대로. 없는 것 · 지운 것 · 모양이 틀린 id 는 뺌. 서버가 읽지 못한 것이 있으면 Unreadable (나머지는 그 예외의 got)."""
        ids = [i for i in (ids or []) if isinstance(i, str) and FILE_ID_RE.fullmatch(i)]
        got = {}
        with self._mu:
            for i in ids:
                if i in self._cache:
                    self._cache.move_to_end(i)
                    got[i] = self._cache[i]
        todo, bad = [i for i in dict.fromkeys(ids) if i not in got], []

        def ask_all(todo):
            while todo:
                ask, todo = todo[:AT_ONCE], todo[AT_ONCE:]
                new, rest, lost = self._ask(ask)
                got.update(new)
                bad.extend(lost)
                todo = rest + todo
        if todo:
            self.client.run(lambda: ask_all(todo))
        out = [dict(got[i]) for i in ids if i in got]           # 읽는 쪽이 고쳐도 들고 있는 것은 그대로
        if bad:
            raise Unreadable(bad, out)
        return out

    def _ask(self, ids: list[str]) -> tuple[dict, list, list]:
        """→ (받은 것 {id: 첨부}, 다시 물을 id, 서버가 읽지 못한 id)."""
        out = self.client.post("/api/files/get", {"ids": ids})
        recs, *others = (out.get(k) for k in ("files", "rest", "missing", "unreadable"))
        rest, _, bad = others
        ok = all(isinstance(x, list) for x in (recs, *others)) and all(isinstance(r, dict) for r in recs)
        sent = [i for i in ids if not any(i in x for x in others)] if ok else []         # 답은 물은 차례대로
        if not ok or len(sent) != len(recs) or not set(rest) < set(ids):
            raise Refused("bad_answer", T_BAD)
        new = dict(zip(sent, recs))
        with self._mu:
            for i, r in new.items():
                if r.get("kind") == "doc" and i not in self._cache and _size(r) <= CACHE_MAX:
                    self._cache[i] = r
                    self._size += _size(r)
            while self._size > CACHE_MAX:
                self._size -= _size(self._cache.popitem(last=False)[1])
        return new, rest, bad
