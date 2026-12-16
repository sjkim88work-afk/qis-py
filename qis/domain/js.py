"""v6 JavaScript 규칙을 그대로 옮기기 위한 작은 도구 — 참 · 거짓, 숫자, 날짜를 JavaScript 와 같게 다룬다.

v6 기록(JSON)에는 숫자 칸에 글자("4", "", "x")가 들어 있기도 하다. 규칙의 결과가 v6 과 같으려면
JavaScript 의 `Number(v) || 0`, `a || b`, 빈 객체 = 참 같은 동작을 똑같이 따라야 한다.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

_NUM = re.compile(r"^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?\Z")


def truthy(v) -> bool:
    """JavaScript 의 참 · 거짓. 빈 목록 [] 과 빈 객체 {} 도 참."""
    if v is None or v is False:
        return False
    if isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return not (v == 0 or (isinstance(v, float) and math.isnan(v)))
    if isinstance(v, str):
        return v != ""
    return True


def or_(*vals):
    """JavaScript 의 `a || b || c` — 처음으로 참인 값, 없으면 마지막 값."""
    for v in vals[:-1]:
        if truthy(v):
            return v
    return vals[-1]


def _clean(x: float):
    if math.isnan(x):
        return 0
    if math.isfinite(x) and x == int(x):
        return int(x)
    return x


def number(v) -> float | int | None:
    """JavaScript 의 Number(v). 숫자가 아니면 None (NaN)."""
    if v is None:
        return 0  # null → 0 (undefined → NaN 이지만 num() 에서는 둘 다 0)
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        t = js_trim(v)
        if t == "":
            return 0
        if _NUM.match(t):
            return float(t)
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", t):
            return int(t, 16)
        if t in ("Infinity", "+Infinity"):
            return math.inf
        if t == "-Infinity":
            return -math.inf
        return None
    if isinstance(v, list):
        if not v:
            return 0
        if len(v) == 1:
            return number(v[0] if not isinstance(v[0], (list, dict)) else str(v[0]))
    return None


def num(v):
    """v6 의 num(v) = Number(v) || 0. 정수면 int 로 돌려줌 (글자로 보일 때 12.0 이 아니라 12)."""
    x = number(v)
    if x is None:
        return 0
    return _clean(float(x)) if not isinstance(x, int) else x


def is_finite_number(v) -> bool:
    """JavaScript 의 isFinite(Number(v))."""
    if v is None:
        return True  # Number(null) = 0
    x = number(v)
    return x is not None and math.isfinite(x)


def js_round(x: float) -> int:
    """Math.round — .5 는 위로 (파이썬 round 는 짝수 쪽)."""
    return math.floor(x + 0.5)


# ---- 날짜 (기록의 날짜는 'YYYY-MM-DD' 글자) ----

def _d(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def add_days(s, n) -> str:
    """addDays — 빈 날짜면 ''."""
    if not truthy(s):
        return ""
    return (_d(s) + timedelta(days=int(number(n) or 0))).isoformat()


def diff_days(a, b) -> int:
    """diffDays(a, b) = b − a (일)."""
    return (_d(b) - _d(a)).days


def add_biz(s, n) -> str:
    """addBiz — 토 · 일을 빼고 n 영업일 뒤."""
    if not truthy(s):
        return ""
    d, k, want = _d(s), 0, num(n)
    while k < want:
        d += timedelta(days=1)
        if d.weekday() < 5:
            k += 1
    return d.isoformat()


def s(v) -> str:
    """비교용 글자 — None 은 ''."""
    return "" if v is None else str(v)


def add_months(s_, n) -> str:
    """addMonths — 그 달에 같은 날이 없으면 말일 (1-31 + 1개월 = 2-28)."""
    if not truthy(s_):
        return ""
    import calendar
    d = _d(s_)
    m = d.month - 1 + int(number(n) or 0)
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()


def js_str(v) -> str:
    """글자 틀(`${v}`)에 넣었을 때의 JavaScript 글자. 없는 값은 'undefined'."""
    if v is None:
        return "undefined"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if v == int(v) and abs(v) < 1e21:
            return str(int(v))
        return repr(v)
    return str(v)


def js_string(v) -> str:
    """String(v) — 배열은 쉼표로 이음 (빈 값은 빈 글자), 객체는 '[object Object]'."""
    if v is None:
        return "null"
    if isinstance(v, float) and math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    if isinstance(v, list):
        return ",".join("" if x is None else js_string(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return js_str(v)


def locale_num(x) -> str:
    """Number.toLocaleString() (en-US): 천 단위 쉼표, 소수는 3자리까지 (반올림)."""
    from decimal import ROUND_HALF_UP, Decimal
    q = Decimal(str(x)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    neg = q < 0
    i, _, f = f"{abs(q):f}".partition(".")
    f = f.rstrip("0")
    out = f"{int(i):,}" + (f".{f}" if f else "")
    return ("-" if neg and out != "0" else "") + out


_NFKC_STRIP = __import__("re").compile(r"[\s\-_.·‐-―]")


def mkey(v) -> str:
    """품번 비교 열쇠 — 전각 · 대소문자 · 공백 · 하이픈 · 점 차이를 없앰 (v6 mkey)."""
    import unicodedata
    return _NFKC_STRIP.sub("", unicodedata.normalize("NFKC", "" if v is None else str(v)).upper())


# JavaScript String.prototype.trim() 이 지우는 공백 (파이썬 strip 과 다름: \x1c-\x1f · \x85 는 남기고 \ufeff 는 지움)
_JS_WS = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


def js_trim(v: str) -> str:
    """String.prototype.trim() 과 같은 결과."""
    return v.strip(_JS_WS)


def has(v) -> bool:
    """v6 has(): 값이 있고 공백만이 아님."""
    return v is not None and js_trim(str(v)) != ""
