"""실행 기록 (불량 · NCR 공통) — v6.1 records/15e-defect-log.js (autoEvents · caseReadonly · tlReadonly · caseEntries ·
caseLast · caseLastManual · lgCmpDesc · lgMove · tlPushDraft · saveLog · lgVoid · delLog · tlCommit · tlPersist),
core/01-util.js (logNorm), issue/11-issue.js (dtpVal · TBAND_T) 에서 옮김.

기록 한 건: id · date · time · band(오전/오후/야간) · kind · party · method · text · result · photos · by · at ·
hist[수정 전 원문 + 사유] · void{취소} · ord(같은 날 손으로 정한 순서) · sys.
기록은 추가 · 수정 · 취소 · 삭제 · 순서 바꿈을 할 때마다 바로 저장한다 (v6 tlPersist).
결과가 v6.1 과 같은지는 tests/test_logs_golden.py 가 확인한다. 증빙 사진 붙이기는 아직 없음 (있던 사진은 그대로 둠).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from functools import cmp_to_key

from . import defect_list as DL
from . import progress as P
from . import rules as R
from .defect_form import Built, _after_save, _changed, _work_copy, now_iso, uid
from .js import js_str, js_trim, locale_num, num, or_, s, truthy
from .far import rounds
from .model import Db, log_norm
from .progress import def_label

LOG_KINDS = ["협력사 연락", "현장 확인", "측정·시험", "회의·보고", "조치 실시", "조사", "기타"]
LOG_METHODS = ["전화", "메일", "방문", "회의", "메신저", "공문", "기타"]
LOG_CLS = {"조사": "inf", "협력사 연락": "warn", "현장 확인": "inf", "측정·시험": "inf", "시험·분석": "inf", "회의·보고": "mut",
           "조치 실시": "ok", "조치": "ok", "기타": "mut", "자동": "mut"}
from .model import TBANDS  # noqa: E402
TBAND_T = {"오전": "09:00", "오후": "15:00", "야간": "22:00"}
TEXT_LABEL = "실행 내용"
ISS_KINDS = ["발견", "격리", "공유", "인터뷰", "회의", "조사 · 측정", "기타"]
ISS_KCLS = {"발견": "bad", "격리": "ok", "공유": "mut", "인터뷰": "warn", "회의": "inf", "조사 · 측정": "inf", "분류": "inf", "종결": "ok",
            "다시 열기": "warn", "기타": "mut"}
COLL = {"defect": "defects", "ncr": "ncrs", "issue": "issues", "qrqc": "qrqcs"}
QQ_KINDS = ["현장 조치", "선별 · 격리", "원인 조사", "협력사 연락", "고객 연락", "회의 · 협의", "검사 · 측정", "시험 · 분석", "표준 · 문서 개정", "교육", "기타"]
_PH = "무엇을 했는가 — 예: 출하 대기 재고 300개 전수 선별, 협력사에 불량 시료 5개 전달"
# 종류별로 다른 것 (v6 LOGCFG): 구분 목록 · 새 기록의 일시(now: 지금 시각) · 수정 사유 필수 · 쓰는 칸 제목 · 안내 · 글 이름 · 안내 글
LOGCFG = {
    "defect": {"kinds": LOG_KINDS, "now": False, "reason": True, "ch": "실행 기록 남기기", "hint": "실제로 한 일과 결과만 적습니다.",
               "text": TEXT_LABEL, "ph": _PH, "add": "+ 실행 기록 남기기", "count": "조사 · 진행 기록"},
    "ncr": {"kinds": LOG_KINDS, "now": False, "reason": True, "ch": "실행 기록 남기기", "hint": "실제로 한 일과 결과만 적습니다.",
            "text": TEXT_LABEL, "ph": _PH, "add": "+ 실행 기록 남기기", "count": "조사 · 진행 기록"},
    "issue": {"kinds": ISS_KINDS, "now": True, "reason": False, "ch": "기록 남기기", "hint": "확인한 사실과 결정 사항을 적습니다.",
              "text": "내용", "ph": "확인한 사실 · 원인 추정 · 결정 사항", "add": "+ 기록 남기기", "count": "기록"},
    "qrqc": {"kinds": QQ_KINDS, "now": True, "reason": True, "ch": "조치 · 진행 기록 남기기", "hint": "실제로 한 일과 결과만 적습니다.",
             "text": TEXT_LABEL, "ph": _PH, "add": "+ 조치 · 진행 기록 남기기", "count": "조치 · 진행 기록"},
}


def cfg(kind: str) -> dict:
    return LOGCFG.get(kind) or LOGCFG["defect"]


def _with(base: list[str], more: list[str]) -> list[str]:
    """처음부터 있는 항목 + 더한 항목 ('기타' 는 늘 끝)."""
    a = [x for x in base if x != "기타"]
    return [*a, *(x for x in more if x not in base), *(["기타"] if "기타" in base else [])]


def list_key(which: str, kind: str) -> str:
    """더한 항목을 두는 이름 (설정 logLists) — 구분은 창마다 (불량 · NCR 은 같은 목록), 방법은 모두 함께."""
    return "method" if which == "method" else "defect" if kind == "ncr" else kind


def base_list(which: str, kind: str) -> list[str]:
    return LOG_METHODS if which == "method" else cfg(kind)["kinds"]


def added(db: Db, which: str, kind: str = "defect") -> list[str]:
    """사용자가 목록에 더한 항목 (v6.1 에 없음)."""
    m = db.settings.get("logLists")
    v = m.get(list_key(which, kind)) if isinstance(m, dict) else None
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def kinds_of(db: Db, kind: str) -> list[str]:
    """기록 구분 목록 (v6 LOGCFG.kinds + 더한 항목)."""
    return _with(cfg(kind)["kinds"], added(db, "kind", kind))


def methods_of(db: Db) -> list[str]:
    """방법 목록 (+ 더한 항목)."""
    return _with(LOG_METHODS, added(db, "method"))


def text_label(kind: str) -> str:
    return cfg(kind)["text"]


def kind_cls(k) -> str:
    """v6 lgKindCls."""
    return LOG_CLS.get(k) or ISS_KCLS.get(k) or "mut"


def _t(v) -> str:
    """`${v || ''}` — 빈 값은 '', 아니면 글자."""
    return js_str(v) if truthy(v) else ""


# ---- 순서 (최근 것이 위) ----
def _cmp_str(a: str, b: str) -> int:
    return (a > b) - (a < b)


def _ord(x):
    return 1e9 if x.get("ord") is None else x["ord"]


def _tk(x) -> str:
    return _t(x.get("time")) or TBAND_T.get(x.get("band"), "") or "24:00"


def lg_cmp_desc(a: dict, c: dict) -> int:
    """날짜 → 직접 쓴 기록이 자동 기록보다 위 → 손으로 정한 순서(ord) → 시각 · 시간대 → 작성 시각."""
    r = _cmp_str(_t(c.get("date")), _t(a.get("date")))
    if r:
        return r
    r = (1 if truthy(a.get("auto")) else 0) - (1 if truthy(c.get("auto")) else 0)
    if r:
        return r
    if a.get("ord") is not None or c.get("ord") is not None:
        r = _ord(c) - _ord(a)
        if r:
            return -1 if r < 0 else 1
    r = _cmp_str(_tk(c), _tk(a))
    if r:
        return r
    return _cmp_str(_t(c.get("at")), _t(a.get("at")))


KEY_DESC = cmp_to_key(lg_cmp_desc)


def lg_when(x: dict) -> str:
    return _t(x.get("date")) + (" " + js_str(x["time"]) if truthy(x.get("time")) else " " + js_str(x["band"]) if truthy(x.get("band")) else "")


# ---- 자동 기록 (저장하지 않고 기록에서 만들어 보임) ----
def auto_events(db: Db, d: dict | None, n: dict | None, lbl: str = "") -> list[dict]:
    E: list[dict] = []

    def add(date, text, src):
        if truthy(date):
            E.append({"date": date, "kind": "자동", "text": text, "auto": True, "src": src})

    if d:
        sl = lbl or ""
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        ic = d.get("ica") if truthy(d.get("ica")) else {}
        again = rounds(iv) if truthy(iv.get("farRounds")) else []      # 재요청한 건 (v6.1 에 없음): 회차마다 요청 · 회신
        for i, r in enumerate(again):
            if i:
                add(r.get("req"), f"FAR 재요청 {i}차 — 회신 기한 {or_(r.get('due'), '-')} · {js_str(r.get('why') or '')}", sl)
            else:
                add(r.get("req"), f"FAR 요청 — 회신 기한 {or_(r.get('due'), '-')}{' · 비용 청구 가능성 통보' if truthy(iv.get('costNotice')) else ''}", sl)
            late = truthy(r.get("due")) and s(r.get("recv") or "") > s(r["due"])
            add(r.get("recv"), f"{'FAR 재회신 접수' if i else 'FAR 회신 접수'}{' (기한 초과)' if late else ''}", sl)
        if not again and truthy(iv.get("farReq")):
            add(iv["farReq"], f"FAR 요청 — 회신 기한 {or_(iv.get('farDue'), '-')}{' · 비용 청구 가능성 통보' if truthy(iv.get('costNotice')) else ''}", sl)
        if not again and truthy(iv.get("farRecv")):
            late = truthy(iv.get("farDue")) and s(iv["farRecv"]) > s(iv["farDue"])
            add(iv["farRecv"], f"FAR 회신 접수{' (기한 초과)' if late else ''}", sl)
        if truthy(iv.get("verdict")):
            sh = f" (협력사 {js_str(iv.get('share'))}%)" if iv["verdict"] == "공동" and iv.get("share") not in ("", None) else ""
            add(iv.get("verdictDate"), f"귀책 판정 — {iv['verdict']}{sh}{' · ' + js_str(iv['basis']) if truthy(iv.get('basis')) else ''}", sl)
        if truthy(ic.get("doneDate")):
            add(ic["doneDate"], f"사내 대책 완료 ({R.ica_level(db, d)}) — 유효성 검증 기한 {or_(ic.get('verifyDue'), '-')}", sl)
        if truthy(ic.get("verifyDate")):
            add(ic["verifyDate"], f"사내 대책 유효성 검증 — {or_(ic.get('verifyResult'), '결과 미입력')}", sl)
        cl = d.get("closed")
        if truthy(cl):
            cd = cl if isinstance(cl, dict) else {}
            add(cd.get("date"), f"수동 종결 — {or_(cd.get('reason'), '')}", sl)
        if truthy(d.get("doneDate")) and not truthy(d.get("ncrId")):
            add(d["doneDate"], "처리 완료", sl)
        add(d.get("date"), f"불량 등록 — {or_(d.get('source'), '')} {or_(d.get('type'), '')} {locale_num(num(d.get('qty')))}개 · "
                           f"심각도 {R.sev_of(db, d)['grade']}", sl)
        c = d.get("claim")
        if truthy(c):
            if truthy(c.get("reqDate")):
                add(c["reqDate"], f"구상 청구 {DL.won(c.get('reqAmt'))}원", sl)
            if truthy(c.get("agreeDate")):
                add(c["agreeDate"], f"구상 합의 {DL.won(c.get('agreeAmt'))}원", sl)
            m = f" ({js_str(c['method'])})" if truthy(c.get("method")) else ""
            rv = c.get("recvs") if isinstance(c.get("recvs"), list) else []
            if rv:
                for x in rv:
                    if truthy(x.get("date")):
                        add(x["date"], f"구상 회수 {DL.won(x.get('amt'))}원{m}", sl)
            elif truthy(c.get("recvDate")):
                add(c["recvDate"], f"구상 회수 {DL.won(c.get('recvAmt'))}원{m}", sl)
    if n:
        add(n.get("issueDate"), f"{js_str(n.get('no'))} 발행 — {or_(n.get('reqType'), '8D 보고서')}"
                                f"{' · 근거: ' + js_str(n['basis']) if truthy(n.get('basis')) else ''}", "NCR")
        add(n.get("notifyDate"), f"협력사 통보{' (' + js_str(n['notifyMethod']) + ')' if truthy(n.get('notifyMethod')) else ''}", "NCR")
        if n.get("reqType") != "단순 통보":
            add(n.get("requestDate"), f"대책 요청 — 회신 기한 {or_(n.get('dueDate'), '-')}", "NCR")
            late = truthy(n.get("d3Due")) and s(n.get("d3Date")) > s(n["d3Due"])
            add(n.get("d3Date"), f"D3 봉쇄 회신 접수{' (기한 초과)' if late else ''}"
                                 f"{' — 클린 포인트 ' + js_str(n['cleanPoint']) if truthy(n.get('cleanPoint')) else ''}", "NCR")
            late = truthy(n.get("dueDate")) and truthy(n.get("replyDate")) and s(n["replyDate"]) > s(n["dueDate"])
            add(n.get("replyDate"), f"대책서 회신 접수{' (기한 초과)' if late else ''}", "NCR")
            for k, x in enumerate(n.get("resubs") or []):
                add(x.get("date"), f"보완 대책서 재회신 접수 ({k + 1}차)", "NCR")
        for i, e in enumerate([e for e in (n.get("evals") or []) if R.eval_done(e)]):
            add(e.get("date"), f"대책서 평가 {i + 1}차 — {R.eval_score(e)}점 {R.eval_verdict(db, e)}", "NCR")
        if truthy(n.get("approvedDate")):
            add(n["approvedDate"], f"대책서 승인 — 연결 불량 완료 처리 · 유효성 검증 기한 {or_(n.get('verifyDue'), '-')}", "NCR")
        if truthy(n.get("verifyDate")):
            add(n["verifyDate"], f"유효성 검증 — {or_(n.get('verifyResult'), '결과 미입력')}", "NCR")
        for x in [*(n.get("forceHist") or []), *([n["forceClose"]] if truthy(n.get("forceClose")) else [])]:
            add(x.get("date"), f"강제 종결 — {js_str(or_(x.get('reason'), ''))}{' · ' + js_str(x['text']) if truthy(x.get('text')) else ''}", "NCR")
            if truthy(x.get("cancelDate")):
                add(x["cancelDate"], "강제 종결 취소", "NCR")
        f = n.get("far")
        if truthy(f) and truthy(f.get("reqDate")):
            src = db.by_id("defects", f["src"]) if truthy(f.get("src")) else None
            rds = rounds((src or {}).get("inv"))
            if len(rds) > 1:                             # 재요청한 건: 요청일은 처음 것이므로 기한도 처음 것
                f = {**f, "due": rds[0].get("due")}
            add(f["reqDate"], f"FAR 요청 — {or_(f.get('purpose'), '불량 분석')}{' · 시료 ' + js_str(f['sampleQty']) if truthy(f.get('sampleQty')) else ''}"
                              f" · 회신 기한 {or_(f.get('due'), '-')}", "NCR")
            add(f.get("shipDate"), f"FAR 시료 발송{' — ' + js_str(f['shipRef']) if truthy(f.get('shipRef')) else ''}", "NCR")
            if len(rds) > 1:
                f["due"] = rds[-1]["due"]
            late = truthy(f.get("due")) and s(f.get("replyDate")) > s(f["due"])
            add(f.get("replyDate"), f"FAR 분석 결과 회신 — {or_(f.get('verdict'), '판정 미입력')}{' (기한 초과)' if late else ''}", "NCR")
    return E


def _logs(o: dict) -> list[dict]:
    return [l for l in (o.get("logs") or []) if isinstance(l, dict)]


def case_readonly(db: Db, kind: str, obj: dict) -> list[dict]:
    """함께 보이는 읽기 전용 기록: 자동 기록 + 연결된 NCR(불량 창) 또는 연결 불량(NCR 창)의 기록."""
    if kind in ("issue", "qrqc"):
        return []
    if kind == "defect":
        n = R._ncr_of(db, obj)
        return (auto_events(db, obj, None) + (auto_events(db, None, n) if n else [])
                + ([{**l, "src": "NCR", "ro": True} for l in _logs(n)] if n else []))
    ds = [d for d in (db.by_id("defects", i) for i in (obj.get("defectIds") or [])) if d]
    out = auto_events(db, None, obj)
    for d in ds:
        out += auto_events(db, d, None, def_label(d)) + [{**l, "src": def_label(d), "ro": True, "_did": d.get("id")} for l in _logs(d)]
    return out


def came_from(db: Db, defs: list[dict]) -> tuple[list[dict], list[dict]]:
    """불량들이 나온 (신속대응, 정기검사 기록) — v6.1 이력에는 없음 (P.LINKS)."""
    if not P.LINKS or not defs:
        return [], []
    ids, qs = {d.get("id") for d in defs}, {d["qrqcId"] for d in defs if truthy(d.get("qrqcId"))}
    return ([r for r in db.c["qrqcs"] if r.get("id") in qs or ids & {x for x in (r.get("defectIds") or []) if isinstance(x, str)}],
            [r for r in db.c["inspections"] if truthy(r.get("defectId")) and r["defectId"] in ids])


def insp_text(r: dict) -> str:
    """정기검사 한 줄 — 결과 · 검사자 — 비고."""
    return (f"{js_str(or_(r.get('result'), '-'))}{' · ' + js_str(r['inspector']) if truthy(r.get('inspector')) else ''}"
            f"{' — ' + js_str(r['note']) if truthy(r.get('note')) else ''}")


def tl_readonly(db: Db, kind: str, obj: dict) -> list[dict]:
    """기록 창에 보이는 읽기 전용 기록 = case_readonly + 이 건이 나온 이슈 · 신속대응 · 정기검사의 기록."""
    if kind == "qrqc":
        return []
    if kind == "issue":                      # 이슈 창: 이 이슈에서 만든 불량 · NCR 의 자동 기록과 실행 기록
        from .issue import links
        L = links(db, obj)
        out = []
        for d in L["ds"]:
            out += auto_events(db, d, None, def_label(d)) + [{**l, "src": def_label(d), "ro": True} for l in _logs(d)]
        for n in L["ns"]:
            out += auto_events(db, None, n) + [{**l, "src": js_str(n.get("no")), "ro": True} for l in _logs(n)]
        return out
    ds = [obj] if kind == "defect" else [d for d in (db.by_id("defects", i) for i in (obj.get("defectIds") or [])) if d]
    seen, iss = [], []
    for d in ds:
        i = d.get("issueId")
        if truthy(i) and i not in seen:
            seen.append(i)
            x = db.by_id("issues", i)
            if x:
                iss.append(x)
    out = case_readonly(db, kind, obj)
    for i in iss:
        out += [{**log_norm(l), "src": f"이슈 {js_str(i.get('no'))}", "ro": True} for l in _logs(i)]
    qs, xs = came_from(db, ds)
    for r in qs:
        out += [{**log_norm(l), "src": f"신속대응 {js_str(r.get('no'))}", "ro": True} for l in _logs(r)]
    out += [{"date": r.get("date"), "kind": "자동", "text": f"정기검사 {insp_text(r)}", "auto": True, "src": "정기검사"} for r in xs if truthy(r.get("date"))]
    return out


def case_entries(db: Db, kind: str, obj: dict) -> list[dict]:
    return _logs(obj) + case_readonly(db, kind, obj)


def case_last_manual(db: Db, kind: str, obj: dict) -> dict | None:
    """가장 최근의 직접 쓴 기록 (진행 현황의 '마지막 기록')."""
    L = sorted((e for e in case_entries(db, kind, obj) if not truthy(e.get("auto"))), key=KEY_DESC)
    return L[0] if L else None


def last_log(d: dict) -> dict | None:
    L = sorted(_logs(d), key=KEY_DESC)
    return L[0] if L else None


# ---- 기록 창 ----
@dataclass
class LogBook:
    kind: str                 # defect · ncr · issue
    oid: str
    own: list                 # 이 건의 기록 (고칠 수 있는 사본)
    hide_auto: bool = False
    far: bool = False         # FAR 창의 '메일 · 연락 기록' — 불량의 기록 중 FAR 로 남긴 것 (x.far) 과 FAR 자동 기록만 보임
    me: str = ""
    obj: dict | None = None   # 아직 저장하지 않은 새 건 (새 NCR) — 기록은 창을 저장할 때 함께 저장 (v6 tlPersist 가 저장하지 않음)


def open_book(db: Db, kind: str, oid: str, far: bool = False) -> LogBook | None:
    o = db.by_id(COLL[kind], oid)
    if not o:
        return None
    owners = db.settings.get("owners") or []
    return LogBook(kind=kind, oid=oid, own=[log_norm(l) for l in copy.deepcopy(_logs(o))], me=owners[0] if owners else "", far=far)


def new_book(db: Db, kind: str, obj: dict) -> LogBook:
    """아직 저장하지 않은 새 건의 기록 (새 NCR 창)."""
    owners = db.settings.get("owners") or []
    return LogBook(kind=kind, oid="", own=[], me=owners[0] if owners else "", obj=obj)


def _obj(db: Db, b: LogBook):
    if b.obj is not None:
        return b.obj
    return db.by_id(COLL[b.kind], b.oid)


def entries(db: Db, b: LogBook) -> list[dict]:
    """창에 보이는 줄 (최근 것이 위). 직접 쓴 기록에는 _i (own 의 자리)가 붙음."""
    if b.far:
        L = [{**x, "_i": i} for i, x in enumerate(b.own) if truthy(x.get("far"))] \
            + [e for e in auto_events(db, _obj(db, b), None) if e["text"].startswith("FAR ")]
    else:
        L = [{**x, "_i": i} for i, x in enumerate(b.own)] + tl_readonly(db, b.kind, _obj(db, b))
    if b.hide_auto:
        L = [e for e in L if not truthy(e.get("auto"))]
    return sorted(L, key=KEY_DESC)


def can_move(b: LogBook, i: int) -> tuple[bool, bool]:
    """(위로, 아래로) — 같은 날 직접 쓴 기록이 2건 이상일 때."""
    x = b.own[i]
    D = sorted((y for y in b.own if _t(y.get("date")) == _t(x.get("date"))), key=KEY_DESC)
    n = next(k for k, y in enumerate(D) if y is x)
    return (len(D) > 1 and n > 0, len(D) > 1 and n < len(D) - 1)


def dtp(date: str, band: str, time: str) -> tuple[str, str]:
    """일시 칸 (날짜 · [시각 입력 | 오전 | 오후 | 야간 | 시간 모름] · 시각) → (at, band). v6 dtpVal."""
    d, bnd = date or "", band or ""
    t = "" if bnd else (time or "")
    return ((d + "T" + t if t else d) if d else ""), (bnd if bnd in TBANDS else "")


def _persist(db: Db, b: LogBook, now: str, msg: str) -> Built:
    """v6 tlPersist: 기록을 대상에 넣고 바로 저장할 묶음을 만듦 (db 는 바꾸지 않음).
    아직 저장하지 않은 새 건이면 묶음 없이 돌려줌 — 기록은 b.own 에 남아 창을 저장할 때 함께 저장 (v6 도 같음)."""
    if b.obj is not None:
        return Built(record=b.obj, message="")
    coll = COLL[b.kind]
    o = copy.deepcopy(_obj(db, b))
    o["logs"] = [{k: v for k, v in x.items() if k not in ("_new", "_dirty")} for x in b.own]
    o["updatedAt"] = now
    if not truthy(o.get("createdAt")):
        o["createdAt"] = now
    colls = _work_copy(db)
    colls[coll] = [o if x.get("id") == o["id"] else x for x in colls[coll]]
    _after_save(db, colls, db.today, now)
    o = next(x for x in colls[coll] if x.get("id") == b.oid)
    return Built(changes=_changed(db, colls), record=o, message=msg)


def ncr_target(db: Db, b: LogBook) -> dict | None:
    """불량 기록 창에서 새 기록을 대신 남길 수 있는 NCR = 그 불량에 연결된 NCR (v6.1 에 없음 — 사용자 요청 2026-12-17).
    그 NCR 의 기록은 불량 창에도 읽기 전용으로 보이므로 (case_readonly), NCR 에 남기면 두 창에 모두 보인다."""
    if b.kind != "defect" or b.obj is not None:
        return None
    d = _obj(db, b)
    return R._ncr_of(db, d) if d else None


def add_log(db: Db, b: LogBook, date: str, band: str, time: str, kind: str, party: str, method: str, text: str, result: str,
            now: str | None = None, new_id: str | None = None, photos: list | None = None, to_ncr: bool = False) -> Built:
    """to_ncr: 불량 창에서 쓴 기록을 연결된 NCR 의 기록으로 저장 (ncr_target). 이때 b 는 바뀌지 않고, 저장할 묶음의 대상은 NCR 이다."""
    now = now or now_iso()
    if to_ncr:
        n = ncr_target(db, b)
        if not n:
            return Built(error="연결된 NCR 이 없습니다")
        nb = open_book(db, "ncr", n["id"])
        nb.me = b.me or nb.me
        x, err = draft_entry(db, nb, date, band, time, kind, party, method, text, result, now, new_id, photos)
        if err:
            return Built(error=err)
        nb.own.append(x)
        return _persist(db, nb, now, f"기록을 NCR {js_str(n.get('no'))} 에 저장했습니다")
    x, err = draft_entry(db, b, date, band, time, kind, party, method, text, result, now, new_id, photos)
    if err:
        return Built(error=err)
    b.own.append(x)
    return _persist(db, b, now, "기록을 저장했습니다")


def draft_entry(db: Db, b: LogBook, date: str, band: str, time: str, kind: str, party: str, method: str, text: str, result: str,
                now: str, new_id: str | None = None, photos: list | None = None) -> tuple[dict | None, str]:
    """쓰는 칸의 값 → 새 기록 (v6 tlPushDraft). photos: 붙인 증빙 id (v6 tl.draftPh). 돌려줌: (기록, '') 또는 (None, 확인 문구)."""
    t = js_trim(text)
    if not t:
        return None, f"{text_label(b.kind)}을 입력하세요"
    at, bnd = dtp(date, band, time)
    d = at[:10] or db.today
    if d > db.today:
        return None, "실행일은 오늘 이후일 수 없습니다. 실제로 한 일만 기록합니다."
    return ({"id": new_id or uid(), "date": d, "time": at[11:16], "band": bnd, "kind": kind, "party": js_trim(party), "method": method,
             "text": t, "result": js_trim(result), "photos": list(photos or []), "by": b.me, "at": now, **({"far": True} if b.far else {})}, "")


def edit_log(db: Db, b: LogBook, i: int, date: str, band: str, time: str, kind: str, party: str, method: str, text: str, result: str,
             reason: str = "", now: str | None = None, photos: list | None = None) -> Built:
    """v6 saveLog. photos: 증빙 id (v6 tl.editPh — None 이면 그대로). 바뀐 것이 없으면 아무것도 하지 않음 (Built 의 changes 가 비고 message 도 빔)."""
    now = now or now_iso()
    x = b.own[i]
    t = js_trim(text)
    if not t:
        return Built(error=f"{text_label(b.kind)}을 입력하세요")
    at, bnd = dtp(date, band, time)
    d = at[:10] or x.get("date")
    if s(d) > db.today:
        return Built(error="실행일은 오늘 이후일 수 없습니다")
    nv = {"date": d, "time": at[11:16] if at else or_(x.get("time"), ""), "band": bnd if at else or_(x.get("band"), ""), "kind": kind,
          "party": js_trim(party), "method": method, "text": t, "result": js_trim(result),
          "photos": list(photos) if photos is not None else list(x.get("photos") or [])}
    same = all(_t(x.get(k)) == _t(nv.get(k)) for k in ("date", "time", "band", "kind", "party", "method", "text", "result")) \
        and list(x.get("photos") or []) == nv["photos"]
    if same:
        return Built()
    r = js_trim(reason)
    if not r and cfg(b.kind)["reason"]:     # 이슈 기록은 수정 사유가 선택 (v6 LOGCFG.issue.reason = false)
        return Built(error="수정 사유를 입력하세요")
    x["hist"] = list(x.get("hist") or []) + [{
        "at": now, "by": b.me, "reason": r, "date": x.get("date"), "time": or_(x.get("time"), ""), "band": or_(x.get("band"), ""),
        "kind": x.get("kind"), "party": or_(x.get("party"), ""), "method": or_(x.get("method"), ""), "text": x.get("text"),
        "result": or_(x.get("result"), ""), "photos": list(x.get("photos") or [])}]
    x["editedAt"] = now
    if nv["date"] != x.get("date") or nv["time"] != or_(x.get("time"), "") or nv["band"] != or_(x.get("band"), ""):
        days = [x.get("date"), nv["date"]]      # 일시를 고치면 그날의 손으로 정한 순서는 풀림
        for y in b.own:
            if y.get("date") in days:
                y.pop("ord", None)
    x.update(nv)
    for k in ("next", "nextDate", "done"):
        x.pop(k, None)
    return _persist(db, b, now, "기록을 수정했습니다")


def void_log(db: Db, b: LogBook, i: int, reason: str, now: str | None = None) -> Built:
    now = now or now_iso()
    r = js_trim(reason)
    if not r:
        return Built(error="취소 사유를 입력하세요")
    b.own[i]["void"] = {"at": now, "by": b.me, "reason": r}
    return _persist(db, b, now, "기록을 취소 처리했습니다")


def del_log(db: Db, b: LogBook, i: int, now: str | None = None) -> Built:
    b.own.pop(i)
    return _persist(db, b, now or now_iso(), "기록을 삭제했습니다")


def move_log(db: Db, b: LogBook, i: int, direction: int, now: str | None = None) -> Built:
    """같은 실행일의 직접 쓴 기록을 한 칸 옮김 (-1 위로 · +1 아래로)."""
    x = b.own[i]
    D = sorted((y for y in b.own if _t(y.get("date")) == _t(x.get("date"))), key=KEY_DESC)
    a = next(k for k, y in enumerate(D) if y is x)
    c = a + direction
    if c < 0 or c >= len(D):
        return Built()
    D[a], D[c] = D[c], D[a]
    for n, y in enumerate(D):
        y["ord"] = len(D) - 1 - n
    return _persist(db, b, now or now_iso(), "순서를 바꿨습니다")


def is_late(x: dict) -> bool:
    """사후 기록: 작성일이 실행일보다 2일 이상 늦음 (작성 시각은 UTC 로 저장 — 표시는 이 PC 의 날짜)."""
    from datetime import datetime
    from .js import diff_days
    if not truthy(x.get("at")) or not truthy(x.get("date")):
        return False
    try:
        day = datetime.fromisoformat(str(x["at"]).replace("Z", "+00:00")).astimezone().date().isoformat()
        return diff_days(x["date"], day) >= 2
    except ValueError:
        return False


def far_defaults(db: Db, did: str) -> dict:
    """FAR 창의 새 기록 칸 — 협력사와 주고받은 메일이 처음 값. 상대방은 그 협력사의 대표 담당자."""
    from .master import primary_of
    sp = db.by_id("suppliers", (db.by_id("defects", did) or {}).get("supplierId") or "")
    att = primary_of(sp) if sp else None
    who = " ".join(str(x) for x in ((sp or {}).get("name"), (att or {}).get("name")) if x)
    return {**draft_defaults(db, "defect"), "kind": "협력사 연락", "method": "메일", "party": who}


def draft_defaults(db: Db, kind: str = "defect", now_min: str | None = None) -> dict:
    """새 기록 칸의 처음 값 (v6: 날짜 = 오늘, 시각은 '시간 모름'. 이슈 · 신속대응은 지금 시각. 구분은 '인터뷰'가 있으면 그것, 없으면 첫째)."""
    C = cfg(kind)
    k = "인터뷰" if "인터뷰" in C["kinds"] else C["kinds"][0]
    if C["now"]:
        nm = now_min or db.now_min()
        return {"date": nm[:10], "band": "", "time": nm[11:16], "kind": k, "party": "", "method": "", "text": "", "result": ""}
    return {"date": db.today, "band": "?", "time": "", "kind": k, "party": "", "method": "", "text": "", "result": ""}


def now_local_min() -> str:
    """v6 nowMin — 이 PC 의 지금 'YYYY-MM-DDTHH:MM'."""
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%dT%H:%M")


def edit_defaults(x: dict) -> dict:
    """수정 칸의 처음 값 (v6 dtpHTML: 시각이 있으면 시각, 없으면 시간대, 그것도 없으면 '시간 모름')."""
    t = _t(x.get("time"))
    return {"date": _t(x.get("date")), "band": "" if t else (x.get("band") if x.get("band") in TBANDS else "?"), "time": t,
            "kind": _t(x.get("kind")), "party": _t(x.get("party")), "method": _t(x.get("method")), "text": _t(x.get("text")),
            "result": _t(x.get("result"))}
