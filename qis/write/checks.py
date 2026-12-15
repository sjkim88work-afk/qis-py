"""(v6.1 qis/rules/checks.py 와 같은 내용 — 두 프로그램이 같은 규칙으로 저장하도록. 바꾸면 양쪽을 같이 바꾼다.)


각 규칙은 화면 소스의 저장 전 확인과 같은 내용이다 (괄호 안은 화면 쪽 위치).
규칙을 바꾸면 화면 쪽도 같이 바꾼다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
SYS_BASIS = ("공정 감사", "PPM 초과")          # 불량 없이 발행하는 NCR (03-judgement.js isSysBasis)
DEFECT_NUM = ("qty", "inspQty", "fgQty")       # 15g-defect-save.js NUMF
NCR_DATES = ("issueDate", "notifyDate", "requestDate", "d3Date", "replyDate", "verifyDate", "dueDate", "d3Due", "verifyDue")
NCR_AFTER_ISSUE = (("notifyDate", "통보일"), ("requestDate", "대책 요청일"), ("d3Date", "봉쇄 회신일"),
                   ("replyDate", "대책서 회신일"), ("verifyDate", "유효성 검증일"))


@dataclass(frozen=True)
class Violation:
    code: str        # 규칙 번호 (변경 이력에 남는 이름) — 예: ncr.verifyDate.before_reply
    message: str     # 사용자에게 보여 줄 문장


def _s(v) -> str:
    return v.strip() if isinstance(v, str) else ("" if v is None else str(v))


def is_date(v) -> bool:
    """YYYY-MM-DD 이고 실제로 있는 날짜인지."""
    if not isinstance(v, str) or not DATE_RE.match(v):
        return False
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def to_num(v):
    """수량 값 → 숫자. 빈 값은 None, 숫자가 아니면 ValueError. (엑셀에서 온 '1,200' 같은 문자열도 숫자로 봄)"""
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, (int, float)):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError
        return v
    if isinstance(v, str):
        t = v.replace(",", "").strip()
        if not t:
            return None
        return float(t)
    raise ValueError


def _dates(d: dict, keys, prefix: str, out: list) -> set:
    """날짜 형식 확인. 형식이 틀린 항목 이름을 돌려줌 (순서 비교에서 빼려고)."""
    bad = set()
    for k in keys:
        v = d.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        if not is_date(v):
            bad.add(k)
            out.append(Violation(f"{prefix}.{k}.format", f"날짜 형식이 올바르지 않습니다 ({k}: {str(v)[:20]})"))
    return bad


def _numbers(d: dict, keys, prefix: str, out: list) -> dict:
    vals = {}
    for k in keys:
        try:
            n = to_num(d.get(k))
        except ValueError:
            out.append(Violation(f"{prefix}.{k}.number", f"수량은 숫자여야 합니다 ({k}: {str(d.get(k))[:20]})"))
            continue
        if n is not None and n < 0:
            out.append(Violation(f"{prefix}.{k}.negative", f"수량은 0 이상이어야 합니다 ({k}: {n:g})"))
            continue
        vals[k] = n
    return vals


def check_defect(d: dict, today: str) -> list[Violation]:
    out: list[Violation] = []
    bad = _dates(d, ("date",), "defect", out)
    if not _s(d.get("date")):
        out.append(Violation("defect.date.required", "발생일을 입력하세요"))                      # 15g saveDefect
    elif "date" not in bad and d["date"] > _plus(today, 1):   # 서버와 PC의 날짜 차이(시간대)로 하루는 허용
        out.append(Violation("defect.date.future", f"발생일이 오늘보다 뒤입니다 ({d['date']})"))
    n = _numbers(d, DEFECT_NUM, "defect", out)
    if (n.get("inspQty") or 0) > 0 and (n.get("qty") or 0) > n["inspQty"]:
        out.append(Violation("defect.qty.exceeds_insp",
                             f"불량 수량 ({n['qty']:g}) 이 입고 · 검사 수량 ({n['inspQty']:g}) 보다 큽니다"))
    return out


def check_ncr(d: dict, today: str) -> list[Violation]:
    out: list[Violation] = []
    bad = _dates(d, NCR_DATES, "ncr", out)
    issue = _s(d.get("issueDate"))
    if not issue:
        out.append(Violation("ncr.issueDate.required", "발행일을 입력하세요"))                     # 17f gatherNcr
    elif "issueDate" not in bad:
        for k, lbl in NCR_AFTER_ISSUE:
            v = d.get(k)
            if v and k not in bad and v < issue:
                out.append(Violation(f"ncr.{k}.before_issue", f"{lbl}이 발행일 ({issue}) 보다 빠릅니다"))
    v, r = d.get("verifyDate"), d.get("replyDate")
    if v and r and not ({"verifyDate", "replyDate"} & bad) and v < r:
        out.append(Violation("ncr.verifyDate.before_reply", f"유효성 검증일이 대책서 회신일 ({r}) 보다 빠릅니다"))
    no = _s(d.get("no"))
    if no and _s(d.get("repeatOf")) == no:
        out.append(Violation("ncr.repeatOf.self", "재발 이전 NCR 번호에 자기 번호를 넣을 수 없습니다"))
    if d.get("basis") in SYS_BASIS and not _s(d.get("supplierId")):
        out.append(Violation("ncr.supplier.required", "감사·PPM 근거 NCR은 협력사를 선택하세요"))
    return out


def check_supplier(d: dict, today: str) -> list[Violation]:
    if not _s(d.get("name")):
        return [Violation("supplier.name.required", "협력사명을 입력하세요")]                      # 20-master-data
    return []


def check_part(d: dict, today: str) -> list[Violation]:
    if not _s(d.get("partNo")):
        return [Violation("part.partNo.required", "품번을 입력하세요")]
    return []


def check_receipt(d: dict, today: str) -> list[Violation]:
    out: list[Violation] = []
    _dates(d, ("date",), "receipt", out)
    m = d.get("month")
    if m not in (None, "") and not (isinstance(m, str) and MONTH_RE.match(m)):
        out.append(Violation("receipt.month.format", f"월 형식이 올바르지 않습니다 (month: {str(m)[:20]})"))
    _numbers(d, ("qty",), "receipt", out)
    return out


CHECKS = {"defects": check_defect, "ncrs": check_ncr, "suppliers": check_supplier, "parts": check_part,
          "receipts": check_receipt}


def _plus(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def check_record(coll: str, data: dict | None, today: str | None = None) -> list[Violation]:
    """기록 한 건의 위반 전체. 규칙이 없는 종류 · 빈 기록은 []."""
    f = CHECKS.get(coll)
    if not f or not isinstance(data, dict):
        return []
    return f(data, today or date.today().isoformat())


def new_violations(coll: str, cur: dict | None, new: dict | None, today: str | None = None) -> list[Violation]:
    """이번 저장으로 새로 생긴 위반만 — 고치기 전(cur)에도 있던 위반은 뺀다."""
    had = {v.code for v in check_record(coll, cur, today)}
    return [v for v in check_record(coll, new, today) if v.code not in had]
