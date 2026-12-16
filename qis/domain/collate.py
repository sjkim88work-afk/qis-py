"""한국어 글자 순서 — v6 의 localeCompare(…, 'ko') 를 흉내 냄 (ICU 'ko' 순서).

- 묶음 순서: 공백 → 기호 (ICU 의 기호 순서: _ - , ; : ! ? . · ' " ( ) [ ] { } 〈〉 《》 「」 『』 【】 @ * / \\ & # % ` ^ + < = > | ~ $ — PUNCT) → 숫자 → 한글 → 한자 → 영문 등.
- 한글은 자모로 풀어 비교 (가 < 가나 < 각, ㄱ < 가 < ㄴ). 전각 글자는 반각과 같게.
- kcmp_key: v6 kcmp = localeCompare(a, b, 'ko', {numeric: true, sensitivity: 'base'}) — 숫자는 크기로, 대소문자 · 악센트 무시.
- ko_key: localeCompare(a, b, 'ko') — 숫자는 글자 하나씩, 앞이 같으면 악센트 없는 것 → 소문자가 먼저.
- … 는 점 셋 (...) 과 같게 봄 (ICU 와 같음).
- 한자는 한글 뒤에 코드 순서로 둠. 괄호 글자 (㈜ · ㈲ · ㈠ 등) 는 풀어 쓴 모양 (주) · (有) 자리, 같으면 풀어 쓴 것이 먼저.
"""
from __future__ import annotations

import re
import unicodedata

# ICU 기본 순서의 공백 · 기호 (크롬 158 의 ICU 로 확인 — tests/test_collate.py). 같은 자리인 것: ' ‘ ’ / " “ ”
PUNCT = (" _-–—〜・,;:!?.·'\"()[]{}〈〉《》「」『』【】〔〕§¶@*/\\&#%†‡※`^°←→↑↓↔+<=>|~■□▲△▼▽◆◇○◎●★☆♡♥$£¥₩€")
SAME = {"‘": "'", "’": "'", "“": '"', "”": '"'}


def _decomp(c: str) -> str:
    """한 글자를 비교용으로 — 전각 → 반각, 한글 글자 · 호환 자모 → 자모, 그 밖은 정준 분해 (악센트는 따로).
    ℃ 같은 그 밖의 호환 글자는 풀지 않음. … 는 점 셋 (ICU 와 같음).
    괄호 글자 ㈜ (= (주)) · ㈲ (= (有)) · ㈠ (= (一)) 는 ICU 처럼 NFKC 로 풀어서 (같으면 풀어 쓴 것이 먼저). NFKC 가 바꾸지 않는 글자
    (U+321F 처럼 비어 있는 자리) 는 기호로 봄. 풀어 낸 글자는 한 번만 더 다듬음 (되부르지 않음 — NFKC 결과는 다시 NFKC 해도 같음)."""
    o = ord(c)
    if 0x3200 <= o <= 0x3243:
        n = unicodedata.normalize("NFKC", c)
        if n != c:
            return "".join(_decomp1(x) for x in n)
    return _decomp1(c)


def _decomp1(c: str) -> str:
    o = ord(c)
    if 0xFF01 <= o <= 0xFF5E:
        return chr(o - 0xFEE0)
    if c == "\u3000":
        return " "
    if c == "…":                      # ICU 도 점 셋으로 봄
        return "..."
    if 0xAC00 <= o <= 0xD7A3 or 0x3131 <= o <= 0x318E:
        return unicodedata.normalize("NFKD", c)
    return unicodedata.normalize("NFD", SAME.get(c, c))


def _chars(v) -> list[str]:
    return [x for c in ("" if v is None else str(v)) for x in _decomp(c)]


def _norm(v) -> str:
    return "".join(c for c in _chars(v) if not unicodedata.combining(c))


CTRL = "\t\n\v\f\r\x85\u2028\u2029"          # ICU: 이 공백들이 빈칸 ( ) 보다 앞


def _char(c: str):
    i = CTRL.find(c)
    if i >= 0:
        return (0, i - len(CTRL), "")
    if c.isspace():
        return (0, 1, "")
    i = PUNCT.find(c)
    if i >= 0:
        return (0, 1 + i, "")
    if c in "0123456789":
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
    for m in re.finditer(r"[0-9]+|[^0-9]", t) if numeric else t:
        x = m.group() if numeric else m
        if numeric and x[0] in "0123456789":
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
    for c in _chars(v):
        if unicodedata.combining(c) and out:
            out[-1] = ord(c)
        else:
            out.append(0)
    return tuple(out)


def ko_key(v):
    """localeCompare(…, 'ko') 의 정렬 열쇠 — 글자 순서가 같으면 악센트 없는 것, 그다음 소문자 먼저."""
    t = _norm(v)
    return (_key(t, False), _accents(v), tuple(0 if c.islower() else 1 for c in t if c.isalpha()),
            tuple(1 if c in "…\u3000" or 0xFF01 <= ord(c) <= 0xFF5E or 0x3200 <= ord(c) <= 0x3243 else 0
                  for c in ("" if v is None else str(v))))   # … · 전각 · 괄호 글자는 같은 글자 중 뒤


_ROOT = {2: 5, 3: 6}


def root_key(v):
    """localeCompare(a, b) (언어를 주지 않음 — 크롬 기본 en-US · ICU 기본 순서) 의 정렬 열쇠.
    'ko' 와 다른 점은 한글 · 한자가 영문 뒤라는 것뿐."""
    k = ko_key(v)
    return ([(_ROOT.get(g, g), a, b) for g, a, b in k[0]],) + k[1:]
