"""저장됐는지 모르는 저장을 다시 만들기 (qis/domain/again.py) — 화면 · 서버 없이."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from qis.domain import again
from qis.domain.defect_form import now_iso, uid
from qis.domain.model import Db


def made(title="가", n=2):
    return NS(changes=[("issues", uid(), {"title": title, "at": now_iso(), "log": uid()}) for _ in range(n)])


@pytest.fixture()
def db(monkeypatch):
    from qis.domain import defect_form as DF
    ticks = iter(range(100))
    monkeypatch.setattr(DF, "_now_iso", lambda: f"t{next(ticks)}")
    return NS(revs={}, trying=None)


def press(db, owner, make, **how):
    b = again.build(db, owner, "k", make)
    again.settle(db, b.changes, **{"ok": False, "unsure": False, **how})
    return b.changes


def ids(ch):
    return [(i, d["log"]) for _, i, d in ch]


def test_unknown_result_builds_the_same_again(db):
    w = NS()
    one = press(db, w, made, unsure=True)
    assert press(db, w, made, unsure=True) == one == press(db, w, made, ok=True)
    assert not set(sum(ids(press(db, w, made, ok=True)), ())) & set(sum(ids(one), ()))         # 저장된 뒤에는 새 것


def test_definite_failure_builds_new(db):
    w = NS()
    assert press(db, w, made) != press(db, w, made)


def test_changed_input_keeps_the_ids(db):
    w = NS()
    one = press(db, w, made, unsure=True)
    two = press(db, w, lambda: made("나"), unsure=True)
    assert ids(two) == ids(one) and two[0][2]["title"] == "나" and two[0][2]["at"] != one[0][2]["at"]


def test_shown_or_refused_and_read_again_builds_new(db):
    w = NS()
    one = press(db, w, made, unsure=True)
    db.revs = {("issues", one[0][1]): 1}
    two = press(db, w, made, unsure=True)
    assert not set(ids(one)) & set(ids(two))
    assert press(db, w, made) == two == press(db, w, made)      # 거부됐지만 아직 새로 읽지 않음
    db.revs = dict(db.revs)
    assert press(db, w, made) != two


def test_owners_and_other_changes_do_not_mix(db):
    a, b = NS(), NS()
    one = press(db, a, made, unsure=True)
    assert press(db, b, made, unsure=True) != one
    again.build(db, a, "k", made)
    again.settle(db, [("issues", "x", {})], ok=True, unsure=False)      # 이 묶음의 것이 아닌 저장
    assert press(db, a, made) == one


def test_solo_never_replays():
    db, w = NS(revs=None, trying=None), NS()
    one = press(db, w, made, unsure=True)
    assert press(db, w, made) != one and not vars(w)


def test_tape_ends_with_the_build(db):
    def bad():
        uid()
        raise ValueError
    with pytest.raises(ValueError):
        again.build(db, NS(), "k", bad)
    assert uid() != uid() and Db.trying is None
