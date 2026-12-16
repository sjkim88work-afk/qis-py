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
