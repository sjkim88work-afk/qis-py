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
    return NS(revs={}, trying=None, read_no=0)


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
    db.read_no += 1
    assert press(db, w, made) != two


def test_owners_and_other_changes_do_not_mix(db):
    a, b = NS(), NS()
    one = press(db, a, made, unsure=True)
    assert press(db, b, made, unsure=True) != one
    again.build(db, a, "k", made)
    again.settle(db, [("issues", "x", {})], ok=True, unsure=False)      # 이 묶음의 것이 아닌 저장
    assert press(db, a, made) == one


def test_solo_never_replays():
    db, w = NS(revs=None, trying=None, read_no=0), NS()
    one = press(db, w, made, unsure=True)
    assert press(db, w, made) != one and not vars(w)


def test_tape_ends_with_the_build(db):
    def bad():
        uid()
        raise ValueError
    with pytest.raises(ValueError):
        again.build(db, NS(), "k", bad)
    assert uid() != uid() and Db.trying is None


def test_other_kind_of_record_never_gets_the_id(db):
    """같은 열쇠로 다른 종류의 기록을 만들면 앞의 번호를 쓰지 않음."""
    w = NS()
    act = lambda: NS(changes=[("actions", (i := uid()), {"id": i})])  # noqa: E731
    log = lambda: NS(changes=[("cases", "c1", {"id": "c1", "logs": [{"id": uid()}]})])  # noqa: E731
    one = press(db, w, act, unsure=True)
    two = press(db, w, log, unsure=True)
    assert two[0][2]["logs"][0]["id"] != one[0][1]
    three = press(db, w, act)
    assert three[0][1] not in (one[0][1], two[0][2]["logs"][0]["id"])


def test_only_its_own_key_is_settled(db):
    w = NS()
    one = press(db, w, made, unsure=True)
    b = again.build(db, w, "other", made)
    again.settle(db, b.changes, ok=True, unsure=False)
    assert press(db, w, made) == one


def test_new_clock_after_a_read_or_minutes(db, monkeypatch):
    w, now = NS(), [1000.0]
    monkeypatch.setattr(again.time, "time", lambda: now[0])
    one = press(db, w, made, unsure=True)
    now[0] += 60
    assert press(db, w, made, unsure=True) == one
    db.read_no += 1
    two = press(db, w, made, unsure=True)
    assert ids(two) == ids(one) and two != one and press(db, w, made, unsure=True) == two
    now[0] += again.FRESH + 1
    three = press(db, w, made, unsure=True)
    assert ids(three) == ids(one) and three != two


def test_missing_records_make_it_another_import(db):
    """앞에서 보낸 기록이 빠지면 다른 것 — 그사이 저장된 것만 빠질 수 있음."""
    def go(*names, tidied=True, **how):
        def make():
            ch = [("parts", uid(), {"no": x}) for x in names]
            return NS(changes=ch + [("defects", "d1", {"memo": "정리"})] * tidied)
        b = again.build(db, db, "k", make, wait="기다림")
        again.settle(db, b.changes, **{"ok": False, "unsure": True, **how})
        return b.changes
    db.revs = {("defects", "d1"): 3}
    one = go("가", "나", "다")
    for other in ("가나", "가다", "나다", "나가다", "가나라", "가나다라", ""):
        with pytest.raises(again.Unsettled):
            go(*other)
    with pytest.raises(again.Unsettled):
        go("가", "나", "다", tidied=False)
    db.revs[("defects", "d1")] = 4                                  # 정리된 기록은 다른 저장에 함께 저장됨
    assert go("가", "나", "다", tidied=False) == one[:3]
    db.read_no += 1                                                 # 새로 읽어 보니 들어가지 않음 → 고친 것도 됨
    two = go("가", "나", tidied=False)
    assert go("가", "나", tidied=False) == two                       # 처음에 보낸 '다' 는 이제 셈하지 않음
    with pytest.raises(again.Unsettled):
        go("가", tidied=False)
