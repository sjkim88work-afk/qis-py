"""저장됐는지 모르는 저장을 다시 누를 때, 처음과 같은 묶음을 만들어 냄.

저장할 묶음을 만들 때마다 새 번호 (uid) 와 시각 (now_iso · now_min) 이 들어가므로, 내용을 그대로 두고 다시 눌러도 다른 묶음이 된다.
서버는 같은 묶음이 다시 온 것을 알아보지 못해 거부하거나 두 건을 만든다. 그래서 서버에 저장할 때 (qis/remote) 는
  · build() 로 묶음을 만들며 쓴 번호와 시각을 적어 두고 (Tape)
  · 답을 받지 못했으면 (settle(…, unsure=True)) 다음에 만들 때 같은 번호 · 시각을 차례대로 다시 줌 → 내용이 그대로면 똑같은 묶음
  · 그사이 내용이 바뀌었으면 시각은 새로, 번호는 그대로 → 처음 것이 이미 들어가 있어도 두 건이 되지 않음
  · 서버의 DB 가 다른 것으로 바뀌었으면 (되살림 — db_id) 모두 버림
  · 새로 읽어 보니 들어가지 않았거나 (read_no) 몇 분이 지났으면 (FRESH) 시각은 새로 — 옛 시각이 '만든 때' 로 남지 않게
db 에 기억하는 일 (다른 창 · 다른 단추로도 다시 할 수 있는 일) 은 앞의 것의 결과를 알기 전에는 내용이 다른 것을 하지 않음 (wait → Unsettled):
고친 표를 다시 가져오면 앞의 표와 겹치는 줄이 두 번 들어간다.
번호는 같은 일에만 다시 줌: 열쇠 (key) 에 하는 일과 그 대상을 넣을 것. 다른 일이 물려받으면 앞의 기록과 번호가 겹쳐 저장되지 않는다.
혼자 쓰기 · 공유 폴더에서는 저장의 결과를 모르는 일이 없어 적어 둔 것을 다시 쓰지 않음.
"""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field

FRESH = 300                                     # 이보다 오래된 시각은 다시 쓰지 않음 (초)
_here = threading.local()                       # tape: 지금 만드는 묶음의 Tape


class Unsettled(Exception):
    """앞서 보낸 비슷한 저장의 결과를 아직 모름 — 아무것도 하지 않음. str(e) 를 그대로 보여도 됨."""


@dataclass
class Tape:
    tries: dict                                 # 저장됐는지 모르면 여기 (tries[key]) 에 남음
    key: object
    ids: list = field(default_factory=list)
    clocks: dict = field(default_factory=dict)
    changes: list = field(default_factory=list)
    sent: dict = field(default_factory=dict)    # 저장됐는지 모르는 기록 → 그때의 rev
    born: float = 0.0                           # clocks 를 처음 찍은 때
    read_no: int = 0                            # 그때까지 새로 읽은 횟수 (db.read_no)
    refused: int | None = None                  # 다시 보냈다가 거부됨 — 그때의 db.read_no
    by: object = None
    at: int = 0
    db_id: str = ""                             # 어느 DB 에 하려던 일인지

    def shown(self, revs: dict, read_no: int) -> bool:
        """새로 읽은 기록으로 그 저장의 결과를 앎 — 새 기록이 있었으면 그 기록이 생겼는지로 (다른 기록은 남도 고칠 수 있음)."""
        if self.refused is not None and self.refused != read_no:
            return True                         # 거부된 뒤 새로 읽음 — 들어갔으면 이미 보임 (그사이 지워졌으면 같은 번호로는 늘 거부됨)
        new = [k for k, rev in self.sent.items() if not rev]
        return any(k in revs for k in new) if new else any(revs.get(k, 0) > rev for k, rev in self.sent.items())

    def same(self, changes: list, revs: dict) -> bool:
        """changes 가 이 묶음과 같은 저장인지. 보낸 것이 빠졌으면 다른 저장 (한 줄을 뺀 표 · 되돌려 놓은 칸 …) — 그 뒤 저장된 것만 빠져도 됨:
        읽을 때 정리돼 함께 가던 기록은 다른 저장에, 새 협력사는 부품보다 먼저 저장됨."""
        new = {(c, i) for c, i, _ in changes}
        gone = ((c, i) for c, i, _ in self.changes if (c, i) in self.sent and (c, i) not in new)
        return all(ch in self.changes for ch in changes) and all(revs.get(k, 0) > self.sent[k] for k in gone)

    def play(self, make):
        _here.tape, self.at = self, 0
        try:
            out = make()
        finally:
            _here.tape = None
        self.changes = changes_of(out)
        return out


def take_id(make) -> str:
    t = getattr(_here, "tape", None)
    if t is None:
        return make()
    if t.at == len(t.ids):
        t.ids.append(make())
    t.at += 1
    return t.ids[t.at - 1]


def clock(name: str, make) -> str:
    t = getattr(_here, "tape", None)
    if t is None:
        return make()
    if name not in t.clocks:
        t.clocks[name] = make()
    return t.clocks[name]


def changes_of(out) -> list:
    """만든 것 (Built · Done · 튜플 …) 에 든 저장 묶음 [(coll, id, data)]."""
    if isinstance(out, (list, tuple)):
        if len(out) == 3 and isinstance(out[0], str) and (out[2] is None or isinstance(out[2], dict)):
            return [tuple(out)]
        return [ch for x in out if isinstance(x, (list, tuple)) for ch in changes_of(x)]
    if hasattr(out, "built"):
        out = out.built
    return list(getattr(out, "changes", None) or [])


def mark(*what) -> str:
    """긴 내용 (가져온 표 …) 을 열쇠에 넣을 짧은 글로."""
    return hashlib.sha256(repr(what).encode("utf-8", "surrogatepass")).hexdigest()


def _kinds(changes: list, ids: list) -> dict:
    """번호 → 그 번호를 가진 것이 놓인 자리 (coll, 칸 이름들) — 기록 · 그 안의 진행 기록 · 조치 … 를 가림."""
    want, out = set(ids), {}

    def walk(x, at: tuple) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                for i in (k, v if k == "id" else None):
                    if isinstance(i, str) and i.removeprefix("c_") in want:
                        out.setdefault(i.removeprefix("c_"), at if k == "id" else (*at, "*"))
                walk(v, (*at, k))
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v, at)
    for coll, i, d in changes:
        walk({"id": i, **(d or {})}, (coll,))
    return out


def build(db, owner, key, make, given=None, wait: str = "", by=None):
    """make() 의 결과 — save_changes 에 넘길 묶음. owner: 답을 모르는 동안 기억할 곳 — 창 (창마다 따로) 또는 db (어디서 누르든 같은 일).
    key: owner 안에서 어떤 일을 무엇에 하는지 — 기록 하나를 담은 창의 저장은 "save" 로 충분 (내용을 고쳐도 같은 기록). given: 만들 때 따로 넘기는 새 기록의 id (창의 _new_id).
    wait: 앞의 것의 결과를 새로 읽어 알기 전에 내용이 다른 것을 하려 하면 이 글로 Unsettled. by: 이 창에서 보낸 것을 고쳐 다시 누르는 것은 됨 (같은 기록).
    make 는 두 번 불릴 수 있음: 부를 때마다 같은 결과를 내고 다른 것을 바꾸지 않아야 함."""
    if db.revs is None:
        return make()
    tries = owner.__dict__.setdefault("_tries", {})
    old = tries.get(key)
    db_id = getattr(db, "db_id", "")
    if old is not None and (old.db_id != db_id or old.shown(db.revs, db.read_no)):
        del tries[key]
        old = None
    t = db.trying = Tape(tries, key, born=time.time(), read_no=db.read_no, by=by, db_id=db_id)
    if old is None:
        return t.play(make)
    saved = {i for _, i in db.revs}
    t.ids, t.sent = [i for i in old.ids if i != given and i not in saved], dict(old.sent)
    if old.read_no == db.read_no:
        now, t.clocks, t.born = t.born, dict(old.clocks), old.born
        out = t.play(make)
        same = old.same(t.changes, db.revs)
        if t.changes and same and abs(now - old.born) < FRESH:
            return out
        stop = getattr(getattr(out, "built", out), "error", "")   # 보낼 것이 없음 (빈 표 …) — 그 까닭을 그대로 알림
        if wait and not same and not stop and (by is None or by is not old.by):
            db.trying = None
            raise Unsettled(wait)
        t.clocks, t.born = {}, now
    out = t.play(make)
    was, now = _kinds(old.changes, t.ids), _kinds(t.changes, t.ids)
    if any(was.get(i, k) != k for i, k in now.items()):          # 다른 종류의 기록이 앞의 번호를 받음 → 모두 새 번호로
        t.ids, t.sent = [], {}
        out = t.play(make)
    return out


def settle(db, changes: list, ok: bool, unsure: bool) -> None:
    """저장한 결과 (save_changes 가 부름). changes 가 마지막에 만든 묶음의 것이 아니면 아무것도 하지 않음."""
    t = getattr(db, "trying", None)
    if t is None or db.revs is None:
        return
    mine = {(c, i): d for c, i, d in t.changes}
    if not changes or not all((c, i) in mine and mine[c, i] is d for c, i, d in changes):
        return
    if unsure:
        t.sent.update({(c, i): db.revs.get((c, i), 0) for c, i, _ in changes})
        t.tries[t.key] = t
    elif ok:
        t.tries.pop(t.key, None)
    elif t.key in t.tries:
        t.tries[t.key].refused = db.read_no
