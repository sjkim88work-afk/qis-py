"""협력사 인증 현황 (v6.1 에 없음 — 2026-12-30 사용자 승인) — 협력사마다 품질경영시스템 인증과 만료일.

심사에서 묻는 것: 협력사의 품질경영시스템 수준 (IATF 16949 8.4.2.3 — 적어도 ISO 9001 인증, 고객이 달리 승인한 경우는 그 사유).
저장: 협력사 기록의 certs [{id, kind, no, org, exp, note}] · certNA (인증 대상이 아닌 사유 — 비어 있지 않으면 대상 아님) ·
certDocs [첨부 id] (인증서 사본 — 협력사마다 한 묶음).
상태는 저장하지 않고 오늘 날짜로 그때그때 낸다:
  ok (유효) · soon (SOON_DAYS 일 안에 만료) · late (만료 지남) · nodate (만료일을 적지 않음) · none (품질 인증 기록 없음) · na (대상 아님)
  nodoc (인증은 유효하지만 인증서 사본이 없음 — 2026-12-31 사용자 요청: 보완 필요로 셈. 만료 · 만료일 없음 · 기록 없음이 먼저)
품질 인증 (QMS) 은 ISO 9001 · IATF 16949 만 센다. 그 밖의 인증 (ISO 14001 등) 은 적어 두기만 한다.
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass

from .defect_form import Built, _after_save, _changed, _work_copy, now_iso, uid
from .js import diff_days, js_trim, s
from .master import _touch
from .model import Db

KINDS = ["IATF 16949", "ISO 9001", "ISO 14001"]
QMS = ("IATF 16949", "ISO 9001")
SOON_DAYS = 90
FIELDS = ("kind", "no", "org", "exp", "note")
VIEWS = [("", "전체 상태"), ("gap", "보완 필요"), ("soon", "곧 만료"), ("ok", "유효"), ("na", "대상 아님")]
GAP = ("late", "nodate", "none", "nodoc")
ORDER = ("late", "nodate", "none", "nodoc", "soon", "ok", "na")
SEARCH = "검색 (협력사 · 코드 · 인증 · 인증기관)"
NA_HELP = "고객이 달리 승인했거나 품질 인증이 필요 없는 협력사 (예: 고객 지정 업체, 유통 업체). 사유를 적으면 '보완 필요' 로 세지 않습니다."


@dataclass
class St:
    key: str                     # ok · soon · late · nodate · none · nodoc · na
    t: str                       # 화면 글
    cls: str                     # 배지 색 (ok · warn · bad · mut)
    kind: str = ""               # 판정에 쓴 인증
    exp: str = ""
    days: int | None = None      # 만료까지 남은 날 (지났으면 음수)

    @property
    def gap(self) -> bool:
        return self.key in GAP


def _is_date(v) -> bool:
    from ..write.checks import is_date
    return is_date(v)


def certs(sp: dict) -> list[dict]:
    v = sp.get("certs")
    return [c for c in v if isinstance(c, dict)] if isinstance(v, list) else []


def docs(sp: dict) -> list:
    v = sp.get("certDocs")
    return [x for x in v if x] if isinstance(v, list) else []


def docs_txt(sp: dict) -> str:
    n = len(docs(sp))
    return f"사본 {n}개" if n else "사본 없음"


def na_reason(sp: dict) -> str:
    return js_trim(s(sp.get("certNA") or ""))


def left(db: Db, exp) -> int | None:
    return diff_days(db.today, exp) if _is_date(exp) else None


def c_state(db: Db, c: dict) -> St:
    """인증 하나의 상태."""
    kind, exp = s(c.get("kind") or ""), s(c.get("exp") or "")
    n = left(db, exp)
    if n is None:
        return St("nodate", "만료일 없음", "warn", kind)
    if n < 0:
        return St("late", f"만료 지남 {-n}일", "bad", kind, exp, n)
    if n <= SOON_DAYS:
        return St("soon", f"만료 D-{n}", "warn", kind, exp, n)
    return St("ok", "유효", "ok", kind, exp, n)


def state(db: Db, sp: dict) -> St:
    """협력사의 품질 인증 상태 — 품질 인증 가운데 가장 오래 남은 것으로 판정 (갱신한 인증이 있으면 옛 인증의 만료는 보지 않음)."""
    na = na_reason(sp)
    if na:
        return St("na", "대상 아님", "mut")
    q = [c_state(db, c) for c in certs(sp) if s(c.get("kind") or "") in QMS]
    if not q:
        return St("none", "인증 기록 없음", "bad")
    dated = [x for x in q if x.days is not None]
    if not dated:
        return q[0]
    best = max(dated, key=lambda x: (x.days, x.kind == "IATF 16949"))
    if best.key in ("ok", "soon") and not docs(sp):          # 인증은 유효 — 증거 (사본) 가 없음
        return St("nodoc", "사본 없음", "warn", best.kind, best.exp, best.days)
    return best


def have(sp: dict) -> str:
    """가진 인증의 종류 (적은 순서, 겹치면 한 번)."""
    return " · ".join(dict.fromkeys(s(c.get("kind") or "") for c in certs(sp) if c.get("kind")))


def _hay(sp: dict) -> str:
    return " ".join([s(sp.get(k) or "") for k in ("name", "short", "code")]
                    + [s(c.get(k) or "") for c in certs(sp) for k in ("kind", "no", "org", "note")] + [na_reason(sp)]).lower()


def in_view(st: St, view: str) -> bool:
    return not view or (st.gap if view == "gap" else st.key == view)


def rows(db: Db, q: str = "", view: str = "") -> list[tuple[dict, St]]:
    """협력사마다 (기록, 상태) — 보완할 것부터, 같은 상태에서는 만료가 가까운 순 · 이름 순."""
    q = js_trim(q or "").lower()
    out = [(sp, state(db, sp)) for sp in db.c["suppliers"] if not q or q in _hay(sp)]
    out = [(sp, st) for sp, st in out if in_view(st, view)]
    return sorted(out, key=lambda x: (ORDER.index(x[1].key), x[1].days if x[1].days is not None else 0, s(x[0].get("name") or "")))


def kpis(db: Db) -> dict:
    sts = [state(db, sp) for sp in db.c["suppliers"]]
    return {"all": len(sts), "gap": sum(1 for x in sts if x.gap), "soon": sum(1 for x in sts if x.key == "soon"),
            "ok": sum(1 for x in sts if x.key == "ok"), "na": sum(1 for x in sts if x.key == "na")}


def blank() -> dict:
    return {"kind": KINDS[0], "no": "", "org": "", "exp": "", "note": ""}


def open_rows(sp: dict) -> list[dict]:
    """창에 보일 줄 — 저장된 인증의 복사본 (칸은 글)."""
    return [{"id": c.get("id"), **{k: s(c.get(k) or "") for k in FIELDS}} for c in certs(sp)]


def used(r: dict) -> bool:
    return any(js_trim(s(r.get(k) or "")) for k in ("no", "org", "exp", "note"))


def save(db: Db, sid: str, rs: list[dict], na: str = "", now: str | None = None, ids: Callable[[], str] | None = None,
         files: list | None = None) -> Built:
    """인증 줄 · '대상 아님' 사유 · 인증서 사본 (files — 첨부 id 목록, None 이면 그대로) 을 협력사 기록에 저장.
    아무것도 적지 않은 줄은 버린다. 오류는 Built.error."""
    now, ids = now or now_iso(), ids or uid
    out = []
    for r in rs:
        o = {k: js_trim(s(r.get(k) or "")) for k in FIELDS}
        if not used(o):
            continue
        if not o["kind"]:
            return Built(error="인증 종류를 고르세요")
        if o["exp"] and not _is_date(o["exp"]):
            return Built(error=f"만료일이 날짜가 아닙니다 ({o['exp']})")
        out.append({"id": r.get("id") or ids(), **o})
    colls = _work_copy(db)
    colls["suppliers"] = copy.deepcopy(db.c["suppliers"])
    sp = next((x for x in colls["suppliers"] if x.get("id") == sid), None)
    if sp is None:
        return Built(error="협력사를 찾을 수 없습니다 (다른 곳에서 삭제됨)")
    sp["certs"], sp["certNA"] = out, js_trim(na or "")
    if files is not None:
        sp["certDocs"] = list(files)
    _touch(sp, now)
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls), record=sp, message="인증 현황을 저장했습니다")
