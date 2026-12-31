"""표시 언어 — 한국어 (기본) · English.

소스의 글은 모두 한국어 그대로 둔다. 영문으로 켰을 때만, 화면에 그리기 직전에 글을 영문으로 바꾼다.
  · 저장되는 값 · 비교하는 값 · 사용자가 적은 글은 바꾸지 않는다 (qis/ui/lang.py 가 화면 부품의 앞뒤에서만 바꿈).
  · 사전 = qis/resources/en.json — {한국어 글: 영문}. `{}` 는 숫자 · 이름이 들어가는 자리, 영문에서 순서가 바뀌면 `{0}` `{1}`.
  · 사전에 빠진 글이 있는지는 tools/i18n_keys.py 가 소스와 맞춰 봄 (tests/test_i18n.py).
한국어일 때 tr() 은 받은 글을 그대로 돌려준다.
"""
from __future__ import annotations

import json
import re
import sys
from html import escape, unescape
from pathlib import Path

LANGS = {"ko": "한국어", "en": "English"}
DEFAULT = "ko"
CURRENT = [DEFAULT]

_HAN = re.compile("[가-힣]")
_TAG = re.compile(r"(<[^<>]*>)")
_HOLE = re.compile(r"\{(\d*)\}")
_EXACT: dict[str, str] = {}
_TPL: list[tuple[str, int, int, re.Pattern, str]] = []       # (가장 긴 글 토막, 글자 수, 한글 수, 틀, 영문)
_CACHE: dict[str, str] = {}
_CACHE_MAX = 50000
_KEEP: set[str] = set()             # 기록에 적힌 글 (사용자가 적은 것) — 그대로 보임
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_DAY = {"일": "Sun", "월": "Mon", "화": "Tue", "수": "Wed", "목": "Thu", "금": "Fri", "토": "Sat"}


def _dict_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", "")) / "qis" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return base / "resources" / "en.json"


def has_ko(s: str) -> bool:
    return bool(_HAN.search(s))


def on() -> bool:
    return CURRENT[0] != "ko"


def use(lang: str) -> str:
    """언어를 정함 — 화면을 만들기 전에 한 번 (바꾸면 프로그램을 다시 켬)."""
    CURRENT[0] = lang if lang in LANGS else DEFAULT
    _CACHE.clear()
    if on() and not _EXACT:
        _load(json.loads(_dict_path().read_text(encoding="utf-8")))
    return CURRENT[0]


_TRIM = " \u00a0·—:+"                   # 이어 붙이는 글의 앞뒤 기호 — 떼고도 찾을 수 있게 함께 실어 둠


_HEAD = re.compile(r"\{\} (?:[—·] )?")


def _load(d: dict[str, str]) -> None:
    more = {}
    for ko, en in d.items():
        k = ko.strip(_TRIM)
        if k != ko and k not in d and _HAN.search(k):
            t = en.strip(_TRIM)
            more.setdefault(k, t[:1].upper() + t[1:])
        a, b = _HEAD.match(ko), _HEAD.match(en)
        if a and b and ko[a.end():] not in d and _HAN.search(ko):      # '{} — 직접 기록 {}' → '직접 기록 {}' (앞의 글과 나눠서 찾을 때)
            t = en[b.end():]
            more.setdefault(ko[a.end():], t[:1].upper() + t[1:])
    for ko, en in (d | more).items():
        if "{}" not in ko:
            _EXACT[ko] = en
            continue
        parts = ko.split("{}")
        lit = "".join(parts)
        pat = "(.*?)".join(re.escape(p) for p in parts)
        _TPL.append((max(parts, key=len), len(lit), len(_HAN.findall(lit)), re.compile(pat, re.S), en))
    _TPL.sort(key=lambda t: -t[1])                  # 글자가 많이 맞는 틀부터


def keep(texts) -> None:
    """기록에 적힌 글 — 사전에 있는 말 (구분 · 상태처럼 고르는 값) 이 아니면 그대로 보인다."""
    _KEEP.clear()
    for s in texts:
        if _HAN.search(s):
            for part in {s, *s.split("\n")}:
                part = part.strip()
                if part and part not in _EXACT and not _ours(part):
                    _KEEP.add(part)
    _CACHE.clear()


def _ours(t: str) -> bool:
    """기록에 적혔지만 프로그램이 만든 글 (RCA 의 다음 조치 '협력사 대책서 평가 (NCR …)' 등) — 틀과 통째로 같음."""
    if len(t) > 80:
        return False
    for part in t.split(" — "):
        if part in _EXACT:
            continue
        if not any(han >= 5 and lit in part and (m := pat.fullmatch(part)) and not any(_HAN.search(g) for g in m.groups())
                   for lit, _n, han, pat, _en in _TPL):
            return False
    return len(_HAN.findall(t)) >= 5


def tr(s):
    """화면에 보일 글. 한국어로 켰거나 한글이 없으면 그대로."""
    if not on() or not isinstance(s, str) or not s:
        return s
    hit = _CACHE.get(s)
    if hit is None:
        hit = _tr(s) if _HAN.search(s) else s
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[s] = hit
    return hit


_ENT = re.compile(r"&(?:amp|lt|gt|quot|nbsp|#\d+);")
_INLINE = re.compile(r"</?(?:b|i|u|a|span|font|small|strong|em)(?:\s[^<>]*)?>", re.I)
_OPEN, _CLOSE, _MANY = 0xE000, 0xF000, 0x800           # 글자 안 태그 (<b> · <span>) 를 잠깐 바꿔 둘 글자 (사용자 정의 영역) — 여는 · 닫는 태그
_TAGS = "\ue000-\uf8ff"


def tr_html(s):
    """HTML 조각 — 태그는 두고 글만. 문장 안의 태그 (<b> …) 는 한 글자로 바꿔 두고 문장째로 찾음."""
    if not on() or not isinstance(s, str) or not _HAN.search(s):
        return s
    if "<" not in s:
        return tr(s) if "&" not in s else escape(tr(unescape(s)), quote=False)
    out, buf, tags = [], [], []
    base = max((ord(c) & (_MANY - 1) for c in re.findall(f"[{_TAGS}]", s)), default=-1) + 1     # 바깥 문장의 태그 자리가 이미 있으면 그다음부터

    def flush() -> None:
        t = "".join(buf)
        buf.clear()
        if _HAN.search(t):
            t = escape(tr(unescape(t.replace("&nbsp;", "\u00a0"))), quote=False).replace("\u00a0", "&nbsp;")
        out.append(re.sub(f"[{_TAGS}]", lambda m: tags[i - base] if (i := ord(m[0]) & (_MANY - 1)) >= base else m[0], t))
        tags.clear()
    for part in _TAG.split(s):
        if not (part.startswith("<") and part.endswith(">")):
            buf.append(part)
        elif _INLINE.fullmatch(part) and base + len(tags) < _MANY:
            buf.append(chr((_CLOSE if part[1] == "/" else _OPEN) + base + len(tags)))
            tags.append(part)
        else:
            flush()
            out.append(part)
    flush()
    return "".join(out)


def _tr(s: str) -> str:
    if s.strip() in _KEEP:
        return s
    if _TAG.search(s) or _ENT.search(s):
        return tr_html(s)
    if "\n" in s:
        whole = _core(s)
        return whole if whole is not None else "\n".join(tr(x) for x in s.split("\n"))
    r = _core(s)
    if r is None:
        return _split(s)
    parts = _SEP[3].split(s) if _left(r) else ()
    if len(parts) >= 3:                                 # 틀의 자리에 한글이 남음 — 토막마다 사전에 있으면 그쪽이 맞음
        got = _runs(parts)
        if all(ok for _t, ok in got) and _left(x := "".join(t for t, _ok in got)) < _left(r):
            return x
    return r


_MARK = r"\s\u00a0+＋★✓✎⚠▸▾▲▼▶↑↓←→↕■●○×✕📎①-⑳·•\-—*:|/," + _TAGS
_TAG_EDGE = re.compile(rf"^([\s{_TAGS}]*)(.*?)([\s{_TAGS}]*)$", re.S)
_EDGE = re.compile(rf"^([{_MARK}(\[]*)(.*?)([{_MARK}.)\]]*)$", re.S)


def _core(s: str, loose: bool = False) -> str | None:
    """글 전체가 사전에 있음 — 앞뒤의 빈칸 · 기호는 떼고도 찾아봄."""
    t = s.replace("\u00a0", " ")
    a = len(t) - len(t.lstrip())
    b = len(t.rstrip())
    r = _find(t[a:b], loose)
    if r is not None:
        return s[:a] + r + s[b:]
    k = _TAG_EDGE.match(t)
    if k and k[2] != t[a:b]:                            # 앞뒤 태그만 뗌 (끝 괄호까지 떼면 괄호로 끝나는 틀을 놓침)
        r = _find(k[2], loose)
        if r is not None:
            return s[:k.end(1)] + r + s[k.start(3):]
    m = _EDGE.match(t)
    if m and m[2] and m[2] != t[a:b]:
        if m[2] in _KEEP:
            return s
        for i, j in ((m.end(1), m.start(3)), (m.end(1), b), (a, m.start(3))):
            r = _EXACT.get(t[i:j])
            if r is not None:
                return s[:i] + r + s[j:]
        r = _find(m[2], loose)
        if r is not None:
            return s[:m.end(1)] + r + s[m.start(3):]
    return None


_JOIN = re.compile(r"(?:^|\s)[·—](?:\s|$)|[.?!] ")


def _hole_ok(g: str, loose: bool) -> bool:
    n = 0
    for c in g:
        if 0xE000 <= ord(c) <= 0xF8FF:
            n += 1 if ord(c) < _CLOSE else -1
            if n < 0:
                return False                        # 태그의 여닫음이 자리 밖으로 걸침
    if n:
        return False
    return loose or not (_JOIN.search(g) and _HAN.search(g)) or g.strip() in _KEEP


def _find(t: str, loose: bool = False) -> str | None:
    """사전 · 날짜 · 틀. loose=False 면 자리 안에 ` · ` 로 이어진 다른 글이 든 것은 맞지 않은 것으로 봄 (나눠서 찾는 쪽이 정확함)."""
    if t in _EXACT:
        return _EXACT[t]
    r = _date(t)
    if r is not None:
        return r
    for lit, _n, han, pat, en in _TPL:
        if lit and lit not in t:
            continue
        m = pat.fullmatch(t)
        if not m or not all(_hole_ok(g, loose) for g in m.groups()):
            continue
        got = [g if g.strip() in _KEEP else tr(g) for g in m.groups()]
        if any(_HAN.search(g) and g.strip() not in _KEEP for g in got):
            # 자리 안의 글을 다 옮기지 못함 — 틀에 글자가 적으면 엉뚱한 틀일 수 있음
            if han <= 2:
                continue
        elif han <= 1 and any(_HAN.search(g) for g in m.groups()):
            continue
        it = iter(got)
        return _HOLE.sub(lambda h: got[int(h.group(1))] if h.group(1) else next(it), en)
    return None


_DATES: list[tuple[re.Pattern, object]] = [
    (re.compile(r"(\d{4})년 ?(\d{1,2})월"), lambda m: f"{_mon(m[2])} {m[1]}"),
    (re.compile(r"(\d{4})년 ?(\d{1,2})월 ?(\d{1,2})일"), lambda m: f"{_mon(m[2])} {m[3]}, {m[1]}"),
    (re.compile(r"(\d{1,2})월 ?(\d{1,2})일"), lambda m: f"{_mon(m[1])} {m[2]}"),
    (re.compile(r"(\d{1,2})월"), lambda m: _mon(m[1])),
    (re.compile(r"(\d+(?:HR|D)) (.+)"), lambda m: f"{m[1]} {_EXACT[m[2]]}" if m[2] in _EXACT else None),
    (re.compile(r"(-?[\d,.]+)만"), lambda m: _won(m[1], 1e4)),
    (re.compile(r"(-?[\d,.]+)억"), lambda m: _won(m[1], 1e8)),
    (re.compile(r"(\d{4})년"), lambda m: m[1]),
    (re.compile(r"(.*\d)\s?\(([일월화수목금토])\)(.*)", re.S), lambda m: f"{m[1]} ({_DAY[m[2]]}){tr(m[3])}"),
]


def _won(x: str, unit: float) -> str:
    v = float(x.replace(",", "")) * unit
    return f"{v / 1e6:,.2f}M" if abs(v) >= 1e6 else f"{v / 1e3:,.0f}K"


def _mon(n: str) -> str:
    return _MON[int(n) - 1] if 1 <= int(n) <= 12 else n


def _date(t: str) -> str | None:
    if len(t) > 40:
        return None
    for pat, f in _DATES:
        m = pat.fullmatch(t)
        r = f(m) if m else None
        if r is not None:
            return r
    return None


_SEP = [re.compile(p) for p in (r"(\t|\s*\|\s*)", rf"([{_TAGS}]+)", r"((?<=[.?!]) +)", r"( — | · | • |\s{2,})", r"(\s?→\s?|\s?← ?)")]
_SEP2 = [re.compile(p) for p in (r"(: )", r"(, | / )", r"([()\[\]])", r"(·|/|,)")]
_SPACE = re.compile(r"(\s)")


def _runs(parts: list[str]) -> list[tuple[str, bool]]:
    """구분 기호로 나눈 토막 (홀수 자리 = 기호) 을 왼쪽부터 가장 길게 묶어 사전에서 찾음. [(글, 찾았는지)]."""
    out, i, n = [], 0, len(parts)
    while i < n:
        for k in range(min(n, i + 17) - (1 - (n - i) % 2 if n < i + 17 else 0), i, -2):
            t = "".join(parts[i:k])
            r = t if not _HAN.search(t) or t.strip() in _KEEP else _core(t) if t != "".join(parts) else None
            if r is not None and (k - i == 1 or _HAN.search(t)):
                out.append((r, True))
                break
        else:
            k = i + 1
            out.append((parts[i], False))
        if k < n:
            out.append((parts[k], True))
        i = k + 1
    return out


def _left(s: str) -> int:
    return len(_HAN.findall(s))


def _split(s: str) -> str:
    """전체로는 없음 — 구분 기호로 나눠 토막마다 (이웃 토막을 묶은 글이 사전에 있으면 그것부터).
    빈칸으로는 모든 토막을 옮길 수 있을 때만 나눔 (사용자가 적은 문장의 낱말만 바뀌지 않게)."""
    best = None
    for sep in _SEP:
        parts = sep.split(s)
        if len(parts) >= 3:
            got = "".join(t if ok else tr(t) for t, ok in _runs(parts))
            if best is None or _left(got) < _left(best):     # 다 옮기지 못했으면 다른 기호로 나눈 것과 견줌
                best = got
            if not _left(best):
                return best
    if best is not None:
        r = _core(s, loose=True)                        # 자리를 넉넉히 본 틀이 더 많이 옮기면 그것
        return r if r is not None and _left(r) < _left(best) else best
    r = _core(s, loose=True)
    if r is not None:
        return r
    parts = _SPACE.split(s)
    if len(parts) >= 3:
        got = _runs(parts)
        if all(ok for _t, ok in got):
            return "".join(t for t, _ok in got)
    for i, sep in enumerate(_SEP2):
        parts = sep.split(s)
        if len(parts) < 3:
            continue
        got = [t if ok else tr(t) for t, ok in _runs(parts)]
        if i == 3 and any(_HAN.search(t) and t.strip() not in _KEEP for t in got):
            continue
        if got != parts:
            return "".join(got)
    return s


def josa_ro(text: str) -> str:
    """'대책(으)로' → '대책으로', '처분(으)로' → '처분으로', '종결(으)로' → '종결로' (받침이 없거나 ㄹ 이면 '로').
    영문 화면에서는 그대로 둠 (사전의 글과 맞아야 함)."""
    if on():
        return text

    def one(m) -> str:
        ch = m.group(1)
        if not "가" <= ch <= "힣":
            return m.group(0)
        jong = (ord(ch) - 0xAC00) % 28
        return ch + ("로" if jong in (0, 8) else "으로")
    return re.sub(r"(.)\(으\)로", one, text)
