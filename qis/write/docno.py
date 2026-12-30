"""(v6.1 qis/rules/docno.py 와 같은 내용 — 바꾸면 양쪽을 같이 바꾼다.)


화면 소스 03-judgement.js 의 fmtNo · docFmt · docReset · docPer · docRegex · genDocNo 와 같은 계산이다
(tests/test_rules.py 가 화면 소스를 직접 실행해 결과가 같은지 비교한다). 한쪽을 바꾸면 다른 쪽도 바꾼다.

형식 예: NCR-{YY}{MM}-{SEQ3}  →  NCR-2611-001   ({SEQ3} = 3자리 일련번호)
초기화: auto(형식에 날짜가 들어간 단위) · year · month · day · none
"""
from __future__ import annotations

import re
from datetime import date

# 번호를 다시 매길 수 있는 종류: coll → (형식 설정, 초기화 설정, 기본 형식, 번호 항목, 날짜 항목)
NUMBERED = {
    "ncrs": ("ncrFormat", "ncrReset", "NCR-{YY}{MM}-{SEQ3}", "no", "issueDate"),
    "issues": ("issFormat", "issReset", "ISS-{YY}{MM}-{SEQ3}", "no", "at"),
    "qrqcs": ("qrqcFormat", "qrqcReset", "QRQC-{YY}-{MM}-{SEQ2}", "no", "date"),
    "saudits": ("sauditFormat", "sauditReset", "SA-{YY}-{SEQ3}", "no", "planDate"),   # 협력사 심사 (v6.1 에 없음)
}
TOKEN = re.compile(r"\{(YYYY|YYY|YY|MM|DD|SEQ[0-9])\}")
SEQ = re.compile(r"\{SEQ([0-9])\}")
WIDTH = {"YYYY": 4, "YYY": 3, "YY": 2, "MM": 2, "DD": 2}


def fmt_no(f: str, day: str) -> str:
    return (f.replace("{YYYY}", day[0:4]).replace("{YYY}", day[1:4]).replace("{YY}", day[2:4])
             .replace("{MM}", day[5:7]).replace("{DD}", day[8:10]))


def doc_fmt(settings: dict, coll: str) -> str:
    key, _, default, _, _ = NUMBERED[coll]
    f = str(settings.get(key) or default).strip()
    if not SEQ.search(f):
        f += "-{SEQ3}"
    return f


def doc_reset(settings: dict, coll: str, f: str) -> str:
    r = settings.get(NUMBERED[coll][1]) or "auto"
    if r == "auto":
        r = "day" if "{DD}" in f else "month" if "{MM}" in f else "year" if re.search(r"\{Y{2,4}\}", f) else "none"
    return r


def doc_per(day: str, r: str) -> str:
    return day[:10] if r == "day" else day[:7] if r == "month" else day[:4] if r == "year" else ""


def doc_regex(f: str) -> re.Pattern:
    """형식에 맞는 번호를 찾는 식 — 첫 일련번호 자리만 묶음(1)으로 잡는다."""
    src, i, first = "", 0, True
    for m in TOKEN.finditer(f):
        src += re.escape(f[i:m.start()])
        if m.group(1).startswith("SEQ"):
            src += "([0-9]+)" if first else "[0-9]+"
            first = False
        else:
            src += "[0-9]{%d}" % WIDTH[m.group(1)]
        i = m.end()
    return re.compile(src + re.escape(f[i:]))   # fullmatch 로 씀 (처음부터 끝까지)


def rec_day(coll: str, data: dict) -> str:
    return str(data.get(NUMBERED[coll][4]) or "")[:10]


def next_no(coll: str, settings: dict | None, records: list[dict], day: str | None = None) -> str:
    """records(같은 종류의 지우지 않은 기록 전부) 다음에 올 번호. day 는 새 기록의 날짜 (없으면 오늘)."""
    settings = settings or {}
    day = day or date.today().isoformat()
    f = doc_fmt(settings, coll)
    r = doc_reset(settings, coll, f)
    rx, pk = doc_regex(f), doc_per(day, r)
    w = int(SEQ.search(f).group(1))
    mx, used = 0, set()
    for d in records:
        no = d.get("no")
        used.add(no)
        m = rx.fullmatch(no) if isinstance(no, str) else None
        if m and doc_per(rec_day(coll, d), r) == pk:
            mx = max(mx, int(m.group(1)))
    while True:
        mx += 1
        no = SEQ.sub(str(mx).zfill(w), fmt_no(f, day))
        if no not in used:
            return no
