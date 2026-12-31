"""저장됐는지 모르는 저장을 다시 누를 때, 처음과 같은 묶음을 만들어 냄.

저장할 묶음을 만들 때마다 새 번호 (uid) 와 시각 (now_iso · now_min) 이 들어가므로, 내용을 그대로 두고 다시 눌러도 다른 묶음이 된다.
서버는 같은 묶음이 다시 온 것을 알아보지 못해 거부하거나 두 건을 만든다. 그래서 서버에 저장할 때 (qis/remote) 는
  · build() 로 묶음을 만들며 쓴 번호와 시각을 적어 두고 (Tape)
  · 답을 받지 못했으면 (settle(…, unsure=True)) 다음에 만들 때 같은 번호 · 시각을 차례대로 다시 줌 → 내용이 그대로면 똑같은 묶음
  · 그사이 내용이 바뀌었으면 시각은 새로, 번호는 그대로 → 처음 것이 이미 들어가 있어도 두 건이 되지 않음
혼자 쓰기 · 공유 폴더에서는 저장의 결과를 모르는 일이 없어 적어 둔 것을 다시 쓰지 않음.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

_here = threading.local()                       # tape: 지금 만드는 묶음의 Tape


@dataclass
class Tape:
    tries: dict                                 # 저장됐는지 모르면 여기 (tries[key]) 에 남음
    key: object
    ids: list = field(default_factory=list)
    clocks: dict = field(default_factory=dict)
    changes: list = field(default_factory=list)
    sent: dict = field(default_factory=dict)    # 저장됐는지 모르는 기록 → 그때의 rev
    refused: dict | None = None                 # 다시 보냈다가 거부됨 — 그때의 db.revs
    at: int = 0

    def shown(self, revs: dict) -> bool:
        """새로 읽은 기록으로 그 저장의 결과를 앎 — 새 기록이 있었으면 그 기록이 생겼는지로 (다른 기록은 남도 고칠 수 있음)."""
        if self.refused is not None and self.refused is not revs:
            return True                         # 거부된 뒤 새로 읽음 — 들어갔으면 이미 보임 (그사이 지워졌으면 같은 번호로는 늘 거부됨)
        new = [k for k, rev in self.sent.items() if not rev]
        return any(k in revs for k in new) if new else any(revs.get(k, 0) > rev for k, rev in self.sent.items())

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


def build(db, owner, key, make, given=None):
    """make() 의 결과 — save_changes 에 넘길 묶음. owner: 답을 모르는 동안 기억할 곳 — 창 (창마다 따로) 또는 db (어디서 누르든 같은 일).
    key: owner 안에서 어떤 일인지. given: 만들 때 따로 넘기는 새 기록의 id (창의 _new_id).
    make 는 두 번 불릴 수 있음: 부를 때마다 같은 결과를 내고 다른 것을 바꾸지 않아야 함."""
    if db.revs is None:
        return make()
    tries = owner.__dict__.setdefault("_tries", {})
    old = tries.get(key)
    if old is not None and old.shown(db.revs):
        del tries[key]
        old = None
    t = db.trying = Tape(tries, key)
    if old is None:
        return t.play(make)
    saved = {i for _, i in db.revs}
    t.ids, t.clocks, t.sent = [i for i in old.ids if i != given and i not in saved], dict(old.clocks), dict(old.sent)
    out = t.play(make)
    if t.changes != old.changes:
        t.clocks.clear()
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
        t.tries[t.key].refused = db.revs
