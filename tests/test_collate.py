"""한국어 글자 순서 (qis/domain/collate.py) 가 크롬의 localeCompare(…, 'ko') 와 같은지 — 골든: tools/make_collate_golden.py."""
from __future__ import annotations

import json
from pathlib import Path

from qis.domain import collate as C

GOLD = json.loads((Path(__file__).parent / "golden" / "collate_icu.json").read_text(encoding="utf-8"))


def test_kcmp_order_like_chrome():
    assert sorted(GOLD["names"], key=C.kcmp_key) == GOLD["kcmp"]


def test_ko_order_like_chrome():
    assert sorted(GOLD["names"], key=C.ko_key) == GOLD["ko"]


def test_root_order_like_chrome():
    """언어 없는 localeCompare (root_key) — 한글 · 한자가 영문 뒤, 괄호 글자 ㈜ 는 (주) 바로 뒤."""
    assert sorted(GOLD["names"], key=C.root_key) == GOLD["root"]


def test_review_example():
    """검토에서 든 예 (node ICU 순서)."""
    w = ["가10", "아이오닉5", "가-1", "A1", "-가", "가 나", "가9", "(주)가", "가1", "가_1", "가나", "1가", "아이오닉 6"]
    assert sorted(w, key=C.kcmp_key) == ["-가", "(주)가", "1가", "가 나", "가_1", "가-1", "가1", "가9", "가10", "가나", "아이오닉 6", "아이오닉5", "A1"]
    assert C.kcmp("a1", "A1") == 0 and C.kcmp("가", "A") < 0 and C.kcmp("가01", "가1") == 0


def test_parenthesized_range_no_recursion():
    """U+3200–3243 (괄호 글자) 전부 — 비어 있는 자리 (U+321F, NFKC 가 그대로 돌려줌) 도 멈추지 않음. ㈟ 는 기호 묶음."""
    for o in range(0x3200, 0x3244):
        c = chr(o)
        for f in (C.ko_key, C.kcmp_key, C.root_key):
            f(c)
            f("협력" + c + "가")
    assert sorted(["협력㈟", "협력가"], key=C.ko_key) == ["협력㈟", "협력가"]
    assert C.kcmp("㈜가", "(주)가") == 0 and C.ko_key("(주)") < C.ko_key("㈜")


def test_every_bmp_char_has_a_key():
    """BMP 의 모든 글자 (대리 · 비어 있는 자리 포함) 에서 세 열쇠가 예외 없이 나옴."""
    s = "".join(chr(o) for o in range(0x10000))
    for k in range(0, len(s), 4096):
        part = s[k:k + 4096]
        for f in (C.ko_key, C.kcmp_key, C.root_key):
            f(part)
    for o in range(0x10000):
        for f in (C.ko_key, C.kcmp_key, C.root_key):
            f(chr(o))
