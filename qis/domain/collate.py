"""한국어 글자 순서 — v6 의 localeCompare(…, 'ko') 를 흉내 냄 (ICU 'ko' 순서).

- 묶음 순서: 공백 → 기호 (ICU 의 기호 순서: _ - , ; : ! ? . ' " ( ) [ ] { } @ * / \\ & # % ` ^ + < = > | ~ $ …) → 숫자 → 한글 → 한자 → 영문 등.
- 한글은 자모로 풀어 비교 (가 < 가나 < 각, ㄱ < 가 < ㄴ). 전각 글자는 반각과 같게 (NFKD).
- kcmp_key: v6 kcmp = localeCompare(a, b, 'ko', {numeric: true, sensitivity: 'base'}) — 숫자는 크기로, 대소문자 · 악센트 무시.
- ko_key: localeCompare(a, b, 'ko') — 숫자는 글자 하나씩, 앞이 같으면 악센트 없는 것 → 소문자가 먼저.
- 한자는 한글 뒤에 둠 (ICU 는 한글 읽는 소리 자리에 넣음 — 다루지 않음).
"""
from __future__ import annotations

import re
import unicodedata

# ICU 기본 순서의 공백 · 기호 (node 22 · 크롬의 ICU 로 확인 — tests/test_collate.py)
PUNCT = "_-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$"


def _norm(v) -> str:
    t = "" if v is None else str(v)
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def _char(c: str):
    if c.isspace():
        return (0, 0, "")
    i = PUNCT.find(c)
    if i >= 0:
        return (0, 1 + i, "")
    if c.isdigit():
        return (1, int(c), "")
    o = ord(c)
    if 0x1100 <= o <= 0x11FF or 0xA960 <= o <= 0xA97F or 0xD7B0 <= o <= 0xD7FF:      # 한글 자모 (글자는 NFKD 로 자모가 됨)
        return (2, o, "")
    if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF:
        return (3, o, "")
    if c.isalpha():
        return (4, 0, c.lower())
    return (0, 100 + o, "")                                                             # 그 밖의 기호는 기호 묶음 끝


def _key(t: str, numeric: bool):
    out = []
    for m in re.finditer(r"\d+|\D", t) if numeric else t:
        x = m.group() if numeric else m
        if numeric and x.isdigit():
            out.append((1, int(x), ""))
        else:
            out.append(_char(x))
    return out


def kcmp_key(v):
    """v6 kcmp (numeric · sensitivity base) 의 정렬 열쇠."""
    return _key(_norm(v), True)


def kcmp(a, b) -> int:
    ka, kb = kcmp_key(a), kcmp_key(b)
    return (ka > kb) - (ka < kb)


def _accents(v) -> tuple:
    out: list[int] = []
    for c in unicodedata.normalize("NFKD", "" if v is None else str(v)):
        if unicodedata.combining(c) and out:
            out[-1] = ord(c)
        else:
            out.append(0)
    return tuple(out)


def ko_key(v):
    """localeCompare(…, 'ko') 의 정렬 열쇠 — 글자 순서가 같으면 악센트 없는 것, 그다음 소문자 먼저."""
    t = _norm(v)
    return (_key(t, False), _accents(v), tuple(0 if c.islower() else 1 for c in t if c.isalpha()))
