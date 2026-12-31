"""NCR 발행 · 수정 창 — 칸 값 · 칸을 바꿀 때 함께 바뀌는 값 · 저장 (v6.1 ncr/17b editNcr, 17f saveNcr · ncrNotify · ncrAutoDates ·
fillReq · refreshLinks · unlinkDefect, 17d applyReqType, 17a ncrFromDefect · ncrAddDefect, records/03-judgement applyBasis · genDocNo).

창의 칸 값은 v6 화면의 입력 칸과 같이 모두 글자로 둔다 (f.values). 저장 때 v6 gather() 처럼 앞뒤 빈칸을 지우고
'꺼진 칸'(단순 통보의 회신 기한)은 뺀다. 저장할 묶음은 save_ncr 가 만들고 db 는 바꾸지 않는다.

진행 기록은 이 창과 따로 바로 저장한다 (v6 tlPersist — 기록만 바뀜). 다른 칸의 바꾼 값은 창의 '저장'에서만 저장한다.
f.other 는 v6 tl.other 와 같이 '기록 밖에서 바꾼 것이 있음'을 뜻한다.
결과가 v6.1 과 같은지는 tests/test_ncr_form_golden.py.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from . import contain as K
from . import logs as G
from . import rules as R
from .defect_form import Built, _Scratch, _after_save, _changed, _html_date, _html_num, _html_text, _part_by_no, _work_copy, choice_list, now_iso, uid
from .far import far_align
from .ica import vf_valid_msg, vlots_init, vlots_out
from .js import add_days, js_str, js_trim, locale_num, num, or_, s, truthy
from .model import Db, type_days
from .ncr_list import REQ_TYPES
from .progress import def_label

NCR_BASIS = ["불량", "공정 감사", "PPM 초과", "기타"]
AUDIT_TYPES = ["정기 공정 감사", "특별 감사", "제품 감사", "시스템 감사"]
NOTIFY_METHODS = ["메일", "협력사 포털", "공문", "유선", "방문", "기타"]
VF_RESULTS = ["유효", "무효(재발)"]
CONC = ["없음", "특채 진행", "특채 승인"]
CONTAIN_DEF = ["협력사 완제품", "협력사 공정 재공", "운송 중", "당사 재고"]
STOCK_DEF = ["Customer", "W/H"]
D8 = [("d1", "D1 팀 구성"), ("d2", "D2 문제 기술 (5W2H)"), ("d3", "D3 임시조치 (봉쇄)"), ("d4", "D4 근본원인 (발생원인 / 유출원인)"),
      ("d5", "D5 영구대책 선정"), ("d6", "D6 영구대책 실행 및 효과 확인"), ("d7", "D7 재발방지 (표준화 · FMEA/CP 반영)"), ("d8", "D8 종결 및 팀 치하")]
D8_SIMPLE = {"d4": "원인 (발생·유출)", "d5": "대책 내용", "d6": "적용일·효과 확인"}
NCR_TABS = [("a", "발행 정보"), ("n", "통보서 내용"), ("t", "협력사 통보"), ("r", "대책서 회신"), ("b", "D3 봉쇄"), ("c", "유효성 검증 · 종결"),
            ("d", "진행 기록")]
NCR_MODES = {"issue": {"l": "발행 · 통보", "tabs": ["a", "n", "t", "d"], "t": "발행 정보"},
             "reply": {"l": "협력사 회신", "tabs": ["r", "b", "d"], "t": "협력사 회신"},
             "verify": {"l": "검증 · 종결", "tabs": ["c", "d"], "t": "검증 · 종결"}}
NCR_STEP_GO = {"발행": ("issue", "a"), "협력사 통보": ("issue", "t"), "D3 봉쇄": ("reply", "b"), "대책서 회신": ("reply", "r"),
               "대책 승인": ("reply", "r"), "유효성 검증": ("verify", "c"), "종결": ("verify", "c")}

# 칸의 종류 (HTML 입력 칸이 값을 보이는 방식이 다름): text · date · month · number · area(textarea) · select
KINDS = {
    "no": "text", "issueDate": "date", "supplierId": "select", "owner": "text", "partNo": "text", "partName": "text", "title": "text",
    "repeatOf": "text", "basis": "select", "auditDate": "date", "auditType": "select", "auditRef": "text", "finding": "area",
    "ppmFrom": "month", "ppmTo": "month", "ppmVal": "number", "ppmTarget": "number", "ppmDetail": "area",
    "supAttn": "text", "supDept": "text", "project": "text", "recvDate": "date", "lotNo": "text", "lotQty": "text", "defectQtyText": "text",
    "spec": "area", "actual": "area", "defectDesc": "area", "supplySit": "area", "requirements": "area",
    "notifyYN": "select", "notifyDate": "date", "notifyMethod": "select",
    "reqType": "select", "siteAudit": "select", "requestDate": "date", "dueDate": "date",
    "replyDate": "date", "validity": "select", **{k: "area" for k, _ in D8},
    "d3Due": "date", "d3Date": "date", "cleanPoint": "text", "cleanMark": "text",
    "verifyDue": "date", "verifyDate": "date", "verifyResult": "select", "concession": "select", "penalty": "number",
}
FIELDS = list(KINDS)      # v6 화면의 칸 순서 (gather 의 순서)
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_QTY = re.compile(r"^[\d,]+(\.\d+)?$")


# ---- 작은 규칙 ----
def desc_tpl_defect() -> str:
    return "\n".join(["1. 발견 일시/장소 (When/Where) : ", "2. 불량 현상 (What) : ", "3. 발생 수량/범위 (How many) : ", "4. 영향 (Impact) : ",
                      "5. 당사 조치 (Containment) : "])


def fmt_qty_txt(v) -> str:
    """숫자만 있으면 천 단위 쉼표 (10000 → 10,000), 단위 · 글자가 섞이면 그대로."""
    t = js_trim(js_str(v) if v is not None else "")
    if _QTY.match(t):
        i, _, f = t.replace(",", "").partition(".")
        return locale_num(int(i)) + ("." + f if f else "")
    return t


def lot_of(d: dict) -> str:
    return str(d["delivDate"]).replace("-", "") if truthy(d.get("delivDate")) else or_(d.get("lot"), "")


def d3_default_due(db: Db, req) -> str:
    return add_days(req, or_(num(db.settings.get("d3Days")), 1)) if truthy(req) else ""


def is_sys_basis(n) -> bool:
    return bool(n) and n.get("basis") in ("공정 감사", "PPM 초과")


def esc_level(ds: list[dict]) -> int:
    if any(R.esc_ask(d) and d.get("escJudge") == "샘플링 한계" for d in ds):
        return 2
    return 1 if any(R.esc_ask(d) for d in ds) else 0


def _md(due) -> str:
    return f"{int(due[5:7])}/{int(due[8:10])}" if truthy(due) else ""


def default_req0(t, due) -> str:
    if t == "단순 통보":
        return "1. For your information — please strengthen quality control (No reply required)\n2. 다음 입고 LOT에서 재발 여부 확인 예정"
    if t == "간이 대책서":
        return f"1. Need corrective action report (cause / countermeasure / effective date) : ~ {_md(due)} 限"
    return f"1. Need 8D report : ~ {_md(due)} 限\n2. Containment action (D3) reply within 24 hours"


def default_req(t, due, far=None, site=False, esc=0) -> str:
    b = default_req0(t, due)

    def k():
        return len(re.findall(r"^\d+\.", b, re.M)) + 1
    if esc and t != "단순 통보":
        b += (f"\n{k()}. Outflow cause — why not detected at your outgoing inspection, and detection countermeasure"
              f"{' (100% inspection or error-proofing before shipment)' if esc >= 2 else ''} (유출 원인 · 출하검사 대책"
              f"{' — 출하 전 전수 또는 자동 검출' if esc >= 2 else ''})")
    if far and truthy(far.get("reqDate")) and not truthy(far.get("replyDate")):
        fd = _md(far.get("due"))
        sq = far.get("sampleQty")
        b += f"\n{k()}. Failure analysis report (FAR) for returned samples{' (' + str(sq) + ')' if truthy(sq) else ''} : ~ {fd} 限"
    if site:
        b += f"\n{k()}. On-site audit at your plant will be conducted (현장 감사 예정)"
    return b


def ncr_due(db: Db, n: dict) -> str:
    if n.get("reqType") == "단순 통보":
        return ""
    return or_(n.get("dueDate"), add_days(or_(n.get("requestDate"), n.get("issueDate"), db.today), type_days(n.get("reqType"), db.settings)))


def verify_due_auto(db: Db, n: dict) -> str:
    if n.get("reqType") == "단순 통보":
        return ""
    b = n.get("approvedDate") if n.get("validity") == "적정" and truthy(n.get("approvedDate")) else n.get("issueDate")
    return add_days(b, db.settings.get("verifyDays")) if truthy(b) else ""


def latest_eval(db: Db, n: dict) -> dict | None:
    L = [e for e in (n.get("evals") or []) if isinstance(e, dict) and R.eval_done(e)]
    return L[-1] if L else None


def mode_default(n: dict, nid) -> str:
    if not nid:
        return "issue"
    from .ncr_list import mode_default as md
    return md(n)


# ---- 문서 번호 (설정 › 문서번호) ----
def _fmt_no(f: str, date: str) -> str:
    return (f.replace("{YYYY}", date[0:4]).replace("{YYY}", date[1:4]).replace("{YY}", date[2:4]).replace("{MM}", date[5:7])
            .replace("{DD}", date[8:10]))


DOCNO = {"ncr": ("ncrFormat", "ncrReset", "NCR-{YY}{MM}-{SEQ3}"), "iss": ("issFormat", "issReset", "ISS-{YY}{MM}-{SEQ3}"),
         "qrqc": ("qrqcFormat", "qrqcReset", "QRQC-{YY}-{MM}-{SEQ2}")}


def _doc_fmt(db: Db, k: str = "ncr") -> str:
    key, _, dflt = DOCNO[k]
    f = js_trim(js_str(or_(db.settings.get(key), dflt)))
    if not re.search(r"\{SEQ\d\}", f):
        f += "-{SEQ3}"
    return f


def _doc_reset(db: Db, f: str, k: str = "ncr") -> str:
    r = or_(db.settings.get(DOCNO[k][1]), "auto")
    if r == "auto":
        r = "day" if "{DD}" in f else "month" if "{MM}" in f else "year" if re.search(r"\{Y{2,4}\}", f) else "none"
    return r


def _doc_per(d: str, r: str) -> str:
    return d[0:10] if r == "day" else d[0:7] if r == "month" else d[0:4] if r == "year" else ""


def _doc_regex(f: str):
    W = {"YYYY": 4, "YYY": 3, "YY": 2, "MM": 2, "DD": 2}
    src, i, first = "", 0, True
    for m in re.finditer(r"\{(YYYY|YYY|YY|MM|DD|SEQ\d)\}", f):
        src += re.escape(f[i:m.start()])
        if m.group(1).startswith("SEQ"):
            src += r"(\d+)" if first else r"\d+"
            first = False
        else:
            src += r"\d{%d}" % W[m.group(1)]
        i = m.end()
    return re.compile("^" + src + re.escape(f[i:]) + "$")


def gen_doc_no(db: Db, k: str, date: str, recs: list[tuple]) -> str:
    """v6 genDocNo(k) — 같은 기간(형식의 초기화 기준)의 가장 큰 일련번호 + 1, 이미 쓴 번호는 건너뜀. recs: [(번호, 날짜)]."""
    date = date or db.today
    f = _doc_fmt(db, k)
    r, rx = _doc_reset(db, f, k), _doc_regex(f)
    pk, w = _doc_per(date, r), int(re.search(r"\{SEQ(\d)\}", f).group(1))
    mx = 0
    for no, d in recs:
        m = rx.match(js_str(no) if no else "")
        if m and _doc_per(js_str(d) if d is not None else "", r) == pk:
            mx = max(mx, int(m.group(1)) or 0)
    used = {x[0] for x in recs}
    while True:
        mx += 1
        no = re.sub(r"\{SEQ\d\}", str(mx).zfill(w), _fmt_no(f, date))
        if no not in used:
            return no


def gen_ncr_no(db: Db, date: str, ncrs: list[dict] | None = None) -> str:
    from .supaudit import moved_nos            # 협력사 심사로 옮긴 NCR 의 번호는 다시 쓰지 않음
    return gen_doc_no(db, "ncr", date, [(n.get("no"), n.get("issueDate")) for n in (ncrs if ncrs is not None else db.ncrs)] + moved_nos(db))


# ---- 창 ----
@dataclass
class NcrForm:
    nid: str | None
    values: dict                       # 칸 이름 → 보이는 글
    lists: dict                        # 선택 상자의 항목 (값 목록)
    disabled: set = field(default_factory=set)
    links: list = field(default_factory=list)       # 연결 불량 (v6 curLinks)
    stock: list = field(default_factory=list)       # 재고 현황 (curStock)
    contain: list = field(default_factory=list)     # 봉쇄 표 (curContain)
    vlots: list = field(default_factory=list)       # 검증 LOT (curVLots)
    excl: list = field(default_factory=list)        # 통보서에서 뺀 사진 (curExcl)
    evals: list = field(default_factory=list)       # 대책서 평가 (curEvals)
    ev_idx: int = 0                                 # 보고 있는 평가 회차 (curEvIdx — 열 때는 마지막 회차)
    docs: dict = field(default_factory=dict)        # 첨부: concDocs · noticeDocs · replyDocs (화면의 첨부 상자가 저장 직전에 채움)
    far: dict | None = None                         # 위쪽 FAR 요약 (보기만)
    sev: dict | None = None                         # 연결 불량 중 가장 높은 심각도 (권장 대응)
    prev: dict = field(default_factory=dict)        # data-prev (발행일 · 통보일의 바로 전 값)
    mode: str = "issue"
    book: object = None                             # 새 NCR 의 진행 기록 (저장 전 — 창을 저장할 때 함께). 이미 있는 NCR 은 None (기록은 바로 저장)
    other: bool = False                             # 기록 밖에서 바꾼 것이 있음 (v6 tl.other · mfDirty)


def _shown(kind: str, v) -> str:
    """기록 값 → 입력 칸에 보이는 글 (HTML value 의 정리와 같게)."""
    if kind == "date":
        return _html_date(v)
    if kind == "month":
        t = _html_text(v)
        return t if _MONTH.match(t) else ""
    if kind == "number":
        return _html_num(v)
    t = _html_text(v)
    if kind == "area":
        t = t.replace("\r\n", "\n").replace("\r", "\n")
        return t[1:] if t.startswith("\n") else t          # <textarea> 는 맨 앞 줄바꿈 하나를 버림
    return t.replace("\r", "").replace("\n", "")          # 한 줄 칸은 줄바꿈을 버림


def _pick(arr: list[str], v) -> str:
    v = "" if v is None else _html_text(v)
    return v if v in arr else (arr[0] if arr else "")


def sup_ids(db: Db) -> list[str]:
    return [""] + [sp.get("id") for sp in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or ""))]


def open_ncr(db: Db, nid: str | None = None, preset: dict | None = None, mode: str | None = None) -> NcrForm | None:
    """v6 editNcr(id, preset, mode)."""
    S = db.settings
    if nid:
        n0 = db.by_id("ncrs", nid)
        if not n0:
            return None
        n = copy.deepcopy(n0)
    else:
        owners = S.get("owners") or []
        n = {"issueDate": db.today, "owner": owners[0] if owners else "", **copy.deepcopy(preset or {})}
    links = list(n.get("defectIds") or [])
    r = far_align(lambda i: copy.deepcopy(db.by_id("defects", i)), n.get("far"), links)
    if r:
        n["far"] = r["far"]
    if not nid and not js_trim(js_str(or_(n.get("defectDesc"), ""))) and or_(n.get("basis"), "불량") == "불량":
        n["defectDesc"] = desc_tpl_defect()
    ds = [db.by_id("defects", i) for i in links]
    seed = None
    if not (isinstance(n.get("contain"), list) and n.get("contain")):
        seed = next((d for d in ds if d and K.ct_clean(d.get("contain"))), None)
    ct_rows = K.ct_clean(seed.get("contain") if seed else n.get("contain"))
    if isinstance(n.get("stock"), list) and n.get("stock"):
        st0 = n["stock"]
    elif ct_rows:
        st0 = [{"loc": x["loc"], "stocked": x["target"], "ng": x["ng"]} for x in ct_rows]
    else:
        st0 = [{"loc": x} for x in STOCK_DEF]
    nn = K._nn
    stock = [{"loc": or_(x.get("loc"), ""), "stocked": nn(x.get("stocked"), nn(x.get("qty"))), "ng": nn(x.get("ng"))} for x in st0]
    c_src = seed.get("contain") if seed else n.get("contain")
    contain = [K.ct_row(x) for x in (c_src if isinstance(c_src, list) and c_src else [{"loc": x} for x in CONTAIN_DEF])]
    sv = sorted((R.sev_of(db, d) for d in ds if d), key=lambda v: ("ABC".index(v["grade"]), -num(v["score"])))
    info = n.get("reqType") == "단순 통보"
    req_or_issue = or_(n.get("requestDate"), n.get("issueDate"))
    raw = {k: n.get(k) for k in FIELDS}
    raw.update({
        "basis": or_(n.get("basis"), "불량"), "auditType": or_(n.get("auditType"), AUDIT_TYPES[0]), "supDept": or_(n.get("supDept"), "Quality"),
        "lotQty": fmt_qty_txt(n.get("lotQty")), "notifyYN": "통보 완료" if R.ncr_notified(n) else "미통보",
        "notifyDate": or_(n.get("notifyDate"), ""), "reqType": or_(n.get("reqType"), REQ_TYPES[0]), "siteAudit": or_(n.get("siteAudit"), "없음"),
        "requestDate": or_(n.get("requestDate"), "" if info else or_(n.get("issueDate"), "")),
        "dueDate": or_(n.get("dueDate"), "" if (info or not truthy(req_or_issue)) else add_days(req_or_issue, type_days(n.get("reqType"), S))),
        "d3Due": or_(n.get("d3Due"), d3_default_due(db, req_or_issue) if (not nid and not info) else ""),
        "concession": or_(n.get("concession"), "없음"),
    })
    lists = {
        "supplierId": sup_ids(db), "basis": choice_list(NCR_BASIS, raw["basis"]), "auditType": choice_list(AUDIT_TYPES, raw["auditType"]),
        "notifyYN": ["미통보", "통보 완료"], "notifyMethod": choice_list(NOTIFY_METHODS, n.get("notifyMethod"), blank=True),
        "reqType": choice_list(REQ_TYPES, raw["reqType"]), "siteAudit": choice_list(["없음", "요청"], raw["siteAudit"]),
        "validity": choice_list(["적정", "보완요청"], n.get("validity"), blank=True),
        "verifyResult": choice_list(VF_RESULTS, n.get("verifyResult"), blank=True), "concession": choice_list(CONC, raw["concession"]),
    }
    values = {k: (_pick(lists[k], raw[k]) if KINDS[k] == "select" else _shown(KINDS[k], raw[k])) for k in FIELDS}
    f = NcrForm(nid=nid, values=values, lists=lists, links=links, stock=stock, contain=contain, vlots=vlots_init(n),
                excl=list(n.get("photoExcl") or []), evals=copy.deepcopy(n.get("evals") or []),
                docs={k: list(n.get(k) or []) for k in ("concDocs", "noticeDocs", "replyDocs")}, far=n.get("far"),
                sev=sv[0] if sv else None, prev={"issueDate": values["issueDate"], "notifyDate": values["notifyDate"]})
    f.ev_idx = max(0, len(f.evals) - 1)
    if not nid:
        f.book = G.new_book(db, "ncr", {**n, "id": "", "defectIds": f.links})
    apply_req_type(db, f, False)
    m = mode or mode_default(n, nid)
    f.mode = "issue" if (m not in NCR_MODES or (m == "reply" and f.values["reqType"] == "단순 통보")) else m
    return f


def tabs_of(f: NcrForm) -> list[str]:
    return list(NCR_MODES[f.mode]["tabs"])      # 새 NCR 도 진행 기록을 씀 (창을 저장할 때 함께 저장)


# ---- 칸을 바꿀 때 (v6 의 oninput · onchange) ----
def set_value(db: Db, f: NcrForm, key: str, value: str) -> None:
    """칸 하나를 바꾸고, v6 이 그 칸에 붙인 일을 한다."""
    if key in f.disabled:
        return
    k = KINDS[key]
    if k == "select":
        if value not in f.lists[key]:
            return
        f.values[key] = value
    else:
        f.values[key] = _shown(k, value) if k in ("date", "month", "number") else (value if k == "area" else value.replace("\r", "").replace("\n", ""))
    f.other = True
    if key == "issueDate":
        auto_dates(db, f, "issue")
    elif key == "requestDate":
        auto_dates(db, f, "req")
    elif key in ("notifyYN", "notifyDate"):
        notify(db, f, "yn" if key == "notifyYN" else "date")
    elif key == "reqType":
        apply_req_type(db, f, True)
    elif key == "basis":
        apply_basis(db, f, True)
        desc_basis_swap(f)
    elif key == "partNo":
        p = _part_by_no(db, js_trim(f.values["partNo"]))
        if p:
            f.values["partName"] = _shown("text", or_(p.get("name"), ""))
            if truthy(p.get("supplierId")) and p["supplierId"] in f.lists["supplierId"]:
                f.values["supplierId"] = p["supplierId"]


def auto_dates(db: Db, f: NcrForm, which: str) -> None:
    v, S = f.values, db.settings
    if which == "req" and v["requestDate"]:
        v["dueDate"] = add_days(v["requestDate"], type_days(v["reqType"], S))
    if which == "issue" and v["issueDate"]:
        prev = f.prev.get("issueDate", "")
        if v["reqType"] != "단순 통보" and not v["notifyDate"] and (not v["requestDate"] or v["requestDate"] == prev):
            v["requestDate"] = v["issueDate"]
            v["dueDate"] = add_days(v["issueDate"], type_days(v["reqType"], S))
        f.prev["issueDate"] = v["issueDate"]
    if v["reqType"] != "단순 통보" and v["requestDate"] and which in ("req", "issue"):
        v["d3Due"] = d3_default_due(db, v["requestDate"])


def notify(db: Db, f: NcrForm, src: str) -> None:
    v = f.values
    if src == "yn":
        if v["notifyYN"] == "통보 완료" and not v["notifyDate"]:
            v["notifyDate"] = db.today
        if v["notifyYN"] == "미통보":
            v["notifyDate"] = ""
    else:
        v["notifyYN"] = "통보 완료" if v["notifyDate"] else "미통보"
    d, prev = v["notifyDate"], f.prev.get("notifyDate", "")
    if d and v["reqType"] != "단순 통보" and not v["replyDate"]:
        r = v["requestDate"]
        if not r or r == prev or r == v["issueDate"] or r < d:
            v["requestDate"] = d
            auto_dates(db, f, "req")
    f.prev["notifyDate"] = d


def apply_req_type(db: Db, f: NcrForm, changed: bool) -> None:
    v, t = f.values, f.values["reqType"]
    info = t == "단순 통보"
    S = db.settings
    if changed and not info and not v["requestDate"] and v["issueDate"]:
        v["requestDate"] = v["issueDate"]
    if changed and v["requestDate"] and not info:
        v["dueDate"] = add_days(v["requestDate"], type_days(t, S))
    if changed:
        if info:
            v["d3Due"] = ""
        elif v["requestDate"] and not v["d3Due"]:
            v["d3Due"] = d3_default_due(db, v["requestDate"])
    if info:
        v["dueDate"] = ""
        f.disabled.add("dueDate")
    else:
        f.disabled.discard("dueDate")
    if info and changed:
        v["verifyDue"] = ""
    if changed and info and f.mode == "reply":
        f.mode = "issue"
    if changed:
        r = js_trim(v["requirements"])
        same = any(r == js_trim(default_req(x, v["dueDate"] or ncr_due(db, {"reqType": x, "issueDate": v["issueDate"],
                                                                              "requestDate": v["requestDate"]}))) for x in REQ_TYPES)
        if not r or same:
            v["requirements"] = ""


def apply_basis(db: Db, f: NcrForm, changed: bool) -> None:
    b = f.values["basis"]
    if changed and b in ("공정 감사", "PPM 초과") and f.values["reqType"] != "8D 보고서":
        f.values["reqType"] = "8D 보고서"
        apply_req_type(db, f, True)


def basis_hint(f: NcrForm) -> str:
    b = f.values["basis"]
    return ("불량 없이 감사 지적으로 시정조치(8D)를 요구합니다" if b == "공정 감사" else
            "불량 한 건이 아니라 기간 PPM 실적으로 품질 개선 대책(8D)을 요구합니다" if b == "PPM 초과" else "")


def desc_basis_swap(f: NcrForm) -> None:
    v = f.values
    blank = desc_tpl_defect().strip()
    if v["basis"] != "불량" and js_trim(v["defectDesc"]) == blank:
        v["defectDesc"] = ""
    elif v["basis"] == "불량" and not f.nid and not js_trim(v["defectDesc"]):
        v["defectDesc"] = desc_tpl_defect()


def far_cur(db: Db, f: NcrForm):
    """지금 창의 FAR (연결 불량 기준)."""
    pf = ((db.by_id("ncrs", f.nid) or {}).get("far") if f.nid else None) or None
    r = far_align(lambda i: copy.deepcopy(db.by_id("defects", i)), pf, f.links)
    return r["far"] if r else pf


def fill_req(db: Db, f: NcrForm) -> None:
    v = f.values
    due = v["dueDate"] or add_days(or_(v["requestDate"], v["issueDate"], db.today), type_days(v["reqType"], db.settings))
    ds = [d for d in (db.by_id("defects", i) for i in f.links) if d]
    v["requirements"] = default_req(v["reqType"], due, far_cur(db, f), v["siteAudit"] == "요청", esc_level(ds))
    f.other = True


def ppm_fill(db: Db, f: NcrForm) -> str:
    """'입고 · 불량 실적에서 계산' — 돌려줌: 안내 글."""
    from .ppm import ppm_range, ppm_txt
    v = f.values
    sid, frm, to = v["supplierId"], v["ppmFrom"], v["ppmTo"]
    if not sid:
        return "협력사를 먼저 선택하세요"
    if not frm or not to or frm > to:
        return "대상 기간(시작·끝 월)을 확인하세요"
    r = ppm_range(db, sid, frm, to)
    if not r or not truthy(r.get("rcv")):
        return "해당 기간 입고수량이 없습니다 — 협력사 품질 탭에서 입고수량을 먼저 입력하세요"
    from .js import js_round
    v["ppmVal"] = str(js_round(r["ppm"]))
    if not v["ppmTarget"]:
        v["ppmTarget"] = _html_num(or_(num(db.settings.get("ppmScar")), ""))
    v["ppmDetail"] = "\n".join(f"{x['m']}: {ppm_txt(x['ppm'])} PPM (불량 {locale_num(x['q'])} / 입고 {locale_num(x['rcv'])})" for x in r["rows"])
    f.other = True
    return f"기간 PPM {locale_num(js_round(r['ppm']))} 계산됨"


# ---- 연결 불량 ----
def link_candidates(db: Db, f: NcrForm) -> list[dict]:
    sid = f.values["supplierId"]
    c = [d for d in db.defects if d.get("id") not in f.links and not truthy(d.get("ncrId")) and (not sid or d.get("supplierId") == sid)]
    return sorted(c, key=lambda d: s(or_(d.get("date"), "")), reverse=True)[:100]


def add_link(f: NcrForm, did: str) -> None:
    if did and did not in f.links:
        f.links.append(did)
        f.other = True


def unlink(f: NcrForm, did: str) -> None:
    f.links = [x for x in f.links if x != did]
    f.other = True


def rep_hint(db: Db, f: NcrForm) -> tuple[str, str]:
    """(안내 글, 재발로 연결할 NCR 번호 또는 '')."""
    v, me = f.values, f.nid
    rep = js_trim(v["repeatOf"])
    if rep:
        p = next((x for x in db.ncrs if x.get("no") == rep and x.get("id") != me), None)
        if p:
            return (f"이전 NCR {p.get('issueDate') or ''} 발행 · {R.ncr_label(p)}" + (f" · 검증 {p['verifyResult']}" if truthy(p.get("verifyResult")) else ""), "")
        return "등록되지 않은 번호입니다 (그대로 저장은 됩니다)", ""
    sid, pn = v["supplierId"], js_trim(v["partNo"])
    if not pn:
        return "", ""
    c = sorted((x for x in db.ncrs if x.get("id") != me and truthy(x.get("no")) and x.get("partNo") == pn and (not sid or x.get("supplierId") == sid)),
               key=lambda x: s(or_(x.get("issueDate"), "")), reverse=True)
    if not c:
        return "", ""
    return f"같은 품번의 이전 NCR {c[0]['no']} ({c[0].get('issueDate') or ''} · {R.ncr_label(c[0])})", c[0]["no"]


# ---- 불량에서 NCR 발행 (v6 ncrFromDefect) ----
def from_defect_check(db: Db, did: str) -> dict:
    """발행 전에 물을 것: 같은 이슈 · 같은 품번 · 협력사의 진행 중 NCR, 귀책 조사 중, 원인 품번 없음."""
    d = db.by_id("defects", did)
    if not d:
        return {}
    iss = None
    if not truthy(d.get("ncrId")) and truthy(d.get("issueId")):
        iss = next((i for i in db.c.get("issues", []) if i.get("id") == d["issueId"]), None)
    same = [n for n in db.ncrs if n.get("partNo") == d.get("partNo") and n.get("supplierId") == d.get("supplierId")] \
        if (not truthy(d.get("ncrId")) and truthy(d.get("partNo")) and truthy(d.get("supplierId"))) else []
    from_iss = []
    if iss:
        ds = [db.by_id("defects", x) for x in (iss.get("defectIds") or [])]
        for x in dict.fromkeys(dd.get("ncrId") for dd in ds if dd and truthy(dd.get("ncrId"))):
            n = db.by_id("ncrs", x)
            if n:
                from_iss.append(n)
    ns, seen = [], set()
    for n in from_iss + same:
        if id(n) not in seen:
            seen.add(id(n))
            ns.append(n)
    ns = [n for n in ns if R.ncr_status(n) != "종결" and (not truthy(d.get("supplierId")) or not truthy(n.get("supplierId"))
                                                        or n.get("supplierId") == d.get("supplierId"))]
    ns.sort(key=lambda n: s(or_(n.get("issueDate"), "")), reverse=True)
    return {"open": ns, "issue": iss, "invOpen": R.inv_open(db, d), "noPart": not truthy(d.get("partNo"))}


def from_defect_questions(chk: dict) -> list[tuple[str, str, str]]:
    """발행 전에 차례로 묻는 것: (종류, 제목, 확인 단추). 종류: open (진행 중 NCR — 'alt' 이면 새 NCR) · inv · part."""
    q = []
    if chk.get("open"):
        iss = chk.get("issue")
        q.append(("open", f"같은 이슈({iss.get('no')})에 진행 중인 NCR이 있습니다" if iss else "같은 품번 · 협력사에 진행 중인 NCR이 있습니다",
                  f"{chk['open'][0].get('no')}에 연결"))
    if chk.get("invOpen"):
        q.append(("inv", "귀책 조사 중인 건입니다", "NCR 발행"))
    if chk.get("noPart"):
        q.append(("part", "원인 부품이 비어 있습니다", "그대로 발행"))
    return q


def from_defect_preset(db: Db, did: str, extra: list[str] | None = None) -> dict | None:
    from .far import far_from_inv
    d = db.by_id("defects", did)
    if not d:
        return None
    grp = [d] + [x for x in (db.by_id("defects", i) for i in (extra or [])) if x and x.get("id") != did and not truthy(x.get("ncrId"))]
    worst = sorted(R.sev_of(db, x)["grade"] for x in grp)[0]
    fg = ""
    if truthy(d.get("fgNo")) or truthy(d.get("fgName")):
        fg = (f"완성품 {' '.join(str(x) for x in (d.get('fgNo'), d.get('fgName')) if truthy(x))} 에서 발견"
              + (f" ({locale_num(num(d['fgQty']))}대)" if truthy(d.get("fgQty")) else ""))
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    inv_txt = "\n".join(x for x in (truthy(iv.get("farResult")) and "[FAR] " + str(iv["farResult"]), truthy(iv.get("rca")) and "[사내 RCA] " + str(iv["rca"])) if x)
    lot = lot_of(d)
    q = js_str(num(d.get("qty")))
    d2 = (f"[{_html_text(d.get('date'))} / {_html_text(d.get('source'))}]{' ' + fg + ' —' if fg else ''} {_html_text(or_(d.get('desc'), ''))}\n불량수량 {q}개"
          + (f" / 로트 {_html_text(d['inspQty'])}개" if truthy(d.get("inspQty")) else "")
          + (f"\n규격: {or_(d.get('spec'), '-')} / 실측: {or_(d.get('actual'), '-')}" if truthy(d.get("spec")) or truthy(d.get("actual")) else "")
          + (f" / LOT {lot}" if truthy(lot) else ""))
    p = {"supplierId": d.get("supplierId"), "partNo": d.get("partNo"), "partName": d.get("partName"),
         "title": f"{_html_text(or_(d.get('type'), ''))} - {_html_text(or_(d.get('partName'), d.get('partNo'), ''))}", "d2": d2,
         "d3": or_(d.get("containment"), "")}
    if inv_txt:
        p["d4"] = inv_txt
    p["defectIds"] = [x.get("id") for x in grp]
    if truthy(iv.get("farReq")):
        p["far"] = far_from_inv(d)
    p.update({"issueDate": db.today, "owner": d.get("owner"), "reqType": or_(R.RESP.get(worst), R.sev_of(db, d)["resp"]), "lotNo": lot,
              "lotQty": or_(d.get("inspQty"), ""), "foundAt": or_(d.get("source"), ""),
              "recvDate": or_(d.get("delivDate"), d.get("date") if "수입" in str(or_(d.get("source"), "")) else ""),
              "spec": or_(d.get("spec"), ""), "actual": or_(d.get("actual"), ""), "defectDesc": desc_tpl_defect(),
              "defectQtyText": f"{locale_num(num(d.get('qty')))} EA / {locale_num(num(d['inspQty'])) + ' EA' if truthy(d.get('inspQty')) else '-'}"})
    return p


def open_with_defect(db: Db, nid: str, did: str) -> NcrForm | None:
    """v6 ncrAddDefect — 기존 NCR 창(발행 정보)을 열고 연결 목록에 불량을 넣어 둠 (저장해야 반영)."""
    f = open_ncr(db, nid, mode="issue")
    if f and did not in f.links:
        f.links.append(did)
        f.other = True
    return f


# ---- 저장 (v6 saveNcr) ----
def gather(f: NcrForm) -> dict:
    return {k: js_trim(f.values[k]) for k in FIELDS if k not in f.disabled}


@dataclass
class Saved(Built):
    tab: str = ""                     # 확인에 걸린 칸이 있는 탭
    notes: list = field(default_factory=list)     # 저장 뒤 따로 뜨는 안내 (v6 의 늦은 toast · offerAction)
    nid: str = ""
    follow: tuple | None = None       # 안내의 단추 (v6 offerAction): ('defect' · 'issue', id, 단추 글)


NEED_NCR = {"issueDate": "발행일", "supplierId": "협력사", "links": "연결된 불량 1건 이상 (발행 근거가 ‘불량’일 때)"}


def missing(db: Db, f: NcrForm) -> list[str]:
    """저장을 막을 빈 칸 (2026-12-30 사용자 — v6.1 에 없는 확인이라 save_ncr 밖에 둠). 이미 있던 NCR 은 이번에 새로 비운 칸만,
    연결된 불량은 새로 발행할 때만 봄 (발행한 뒤 잘못 연결한 불량을 풀 수 있게)."""
    old = db.by_id("ncrs", f.nid) if f.nid else None
    out = [k for k in (("issueDate", "supplierId") if old is None else ("supplierId",))      # 있던 NCR 의 발행일은 save_ncr 이 봄
           if not js_trim(f.values.get(k) or "") and (old is None or truthy(old.get(k)))]
    if old is None and f.values.get("basis") == "불량" and not any(db.by_id("defects", i) for i in f.links):
        out.append("links")
    return out


def _err(msg: str, tab: str) -> Saved:
    return Saved(error=msg, tab=tab)


def save_ncr(db: Db, f: NcrForm, now: str | None = None, new_id: str | None = None, draft: dict | None = None,
             log_id: str | None = None) -> Saved:
    """draft: 진행 기록 칸에 쓰던 값 (내용이 있으면 이 기록도 함께 저장 — v6 tlPushDraft). 확인에 걸리면 아무것도 저장하지 않음.
    v6 saveNcr 은 내용(lgText)이 있을 때만 기록을 함께 저장한다 — 상대방 · 결과만 쓴 기록은 버리고 창은 저장한다."""
    now = now or now_iso()
    today, S, nid = db.today, db.settings, f.nid
    book = f.book if f.book is not None else (G.open_book(db, "ncr", nid) if nid else None)
    logs = list(book.own) if book else []
    if draft is not None and not js_trim(str(draft.get("text") or "")):
        draft = None
    if draft is not None:
        x, err = G.draft_entry(db, book or G.new_book(db, "ncr", {}), **draft, now=now, new_id=log_id)
        if err:
            return _err(err, "d")
        logs.append(x)
    o = gather(f)
    old = db.by_id("ncrs", nid) if nid else None
    was_closed = bool(old) and R.ncr_status(old) == "종결"
    colls = _work_copy(db)
    dmap = {}
    for d in colls["defects"]:
        dmap.setdefault(d.get("id"), d)

    def touch(x):
        x["updatedAt"] = now
        if not truthy(x.get("createdAt")):
            x["createdAt"] = now
    pf = (old.get("far") if old else None) or None
    r = far_align(dmap.get, copy.deepcopy(pf) if pf else pf, f.links)
    o["far"] = r["far"] if r else pf
    if r and r["chInv"] and r["src"] is not None:
        touch(r["src"])
    if not o["issueDate"]:
        return _err("발행일을 입력하세요", "a")
    if o.get("notifyYN") == "통보 완료" and not o["notifyDate"]:
        o["notifyDate"] = today
    o.pop("notifyYN", None)
    if o["notifyDate"] and o["notifyDate"] < o["issueDate"]:
        return _err("통보일이 발행일보다 빠릅니다", "t")
    for k, lbl, tab in (("requestDate", "대책 요청일", "r"), ("d3Date", "봉쇄 회신일", "r"), ("replyDate", "대책서 회신일", "r"),
                        ("verifyDate", "유효성 검증일", "c")):
        if o[k] and o[k] < o["issueDate"]:
            return _err(f"{lbl}이 발행일 ({o['issueDate']}) 보다 빠릅니다", tab)
    for e in f.evals:
        if R.eval_done(e) and truthy(e.get("date")) and s(e["date"]) < o["issueDate"]:
            return _err(f"대책서 평가일 ({e['date']}) 이 발행일 ({o['issueDate']}) 보다 빠릅니다", "r")
    if o["verifyDate"] and o["replyDate"] and o["verifyDate"] < o["replyDate"]:
        return _err(f"유효성 검증일이 대책서 회신일 ({o['replyDate']}) 보다 빠릅니다", "c")
    if o["no"] and any(x.get("id") != nid and x.get("no") == o["no"] for x in db.ncrs):
        return _err(f"NCR 번호 {o['no']} 은(는) 이미 사용 중입니다", "a")
    info = o["reqType"] == "단순 통보"
    if not info and not o["requestDate"]:
        o["requestDate"] = o["issueDate"]
    if info:
        o["dueDate"] = ""
    elif o["requestDate"] and not o.get("dueDate"):
        o["dueDate"] = add_days(o["requestDate"], type_days(o["reqType"], S))
    if info:
        o["d3Due"] = ""
        o["d3Date"] = ""
    if o["basis"] != "공정 감사":
        for k in ("auditDate", "auditType", "auditRef", "finding"):
            o[k] = ""
    if o["basis"] != "PPM 초과":
        for k in ("ppmFrom", "ppmTo", "ppmVal", "ppmTarget", "ppmDetail"):
            o[k] = ""
    if o["basis"] == "불량":
        del o["basis"]                        # v6: 지우면 Object.assign 이 예전 값을 그대로 둠
    evals = f.evals
    if (o["validity"] == "적정" and not (old and old.get("validity") == "적정") and not info and not o["replyDate"]
            and not any(R.eval_done(e) and R.eval_verdict(db, e) == "승인" for e in evals)):
        return _err("대책서 회신일을 먼저 입력하세요 — 회신 없이 ‘적정’으로 승인할 수 없습니다", "r")
    if o["verifyResult"] == "유효" and not (old and old.get("verifyResult") == "유효"):
        done = [e for e in evals if R.eval_done(e)]
        valid = (R.eval_verdict(db, done[-1]) == "승인") if done else o["validity"] == "적정"
        if not info and not valid:
            return _err("대책서가 승인(적정)되지 않아 ‘유효’로 종결할 수 없습니다 — 먼저 대책서를 평가·승인하세요", "c")
        m = vf_valid_msg(f.vlots, 0 if info else num(S.get("verifyLots")))
        if m:
            return _err(m, "c")
        if not o["verifyDate"]:
            o["verifyDate"] = today
    if o["repeatOf"] and o["no"] and o["repeatOf"] == o["no"]:
        return _err("재발 이전 NCR 번호에 자기 번호를 넣을 수 없습니다", "a")
    notes = []
    if o["concession"] == "특채 승인" and not f.docs.get("concDocs"):
        notes.append("특채 승인 문서가 첨부되지 않았습니다 — ④ 검증·종결 탭에서 첨부할 수 있습니다")
    if is_sys_basis(o) and not o["supplierId"]:
        return _err("감사·PPM 근거 NCR은 협력사를 선택하세요", "a")
    # 기록 만들기
    if nid:
        n = next(x for x in colls["ncrs"] if x.get("id") == nid)
        n.update(o)
    else:
        n = {"id": new_id or uid(), **o}
        colls["ncrs"].append(n)
    if not truthy(n.get("no")):
        n["no"] = gen_ncr_no(db, n["issueDate"], colls["ncrs"])
    for i in (n.get("defectIds") or []):
        if i not in f.links:
            d = dmap.get(i)
            if d and d.get("ncrId") == n["id"]:
                d["ncrId"] = ""
                touch(d)
    for i in f.links:
        d = dmap.get(i)
        if d and d.get("ncrId") != n["id"]:
            d["ncrId"] = n["id"]
            touch(d)
    n["logs"] = [{k: v for k, v in x.items() if k not in ("_new", "_dirty")} for x in logs]      # v6 tlCommit
    n["defectIds"] = list(f.links)
    n["stock"] = [x for x in f.stock if truthy(x.get("loc")) or truthy(x.get("stocked")) or truthy(x.get("ng"))]
    for k in ("concDocs", "noticeDocs", "replyDocs"):
        if f.docs.get(k):
            n[k] = list(f.docs[k])
        else:
            n.pop(k, None)
    n["contain"] = K.ct_clean(f.contain)
    n["vlots"] = vlots_out(f.vlots)
    n["photoExcl"] = list(f.excl)
    n["evals"] = [{**e, "score": R.eval_score(e), "verdict": R.eval_verdict(db, e)} for e in evals]
    le = latest_eval(db, n)
    if le:
        pv, nv = o["validity"], ("적정" if le["verdict"] == "승인" else "보완요청")
        if pv and pv != nv:
            notes.insert(0, f"대책서 평가 결과({le['verdict']})에 따라 타당성을 ‘{nv}’(으)로 맞췄습니다")
        n["validity"] = nv
        n["evalScore"] = le["score"]
        n["evalVerdict"] = le["verdict"]
    else:
        n.pop("evalScore", None)
        n.pop("evalVerdict", None)
    rp = n.get("resubPending")
    if truthy(rp) and (n.get("validity") == "적정" or (le and or_(le.get("id"), "") != or_((rp or {}).get("evalId"), ""))):
        del n["resubPending"]
    if n.get("validity") == "적정":
        # 평가일로 정해진 승인일은 평가일을 고치면 따라감 (v6.1 은 처음 값이 남음)
        was = latest_eval(db, old) if old else None
        moved = (was and le and was.get("id") == le.get("id") and truthy(le.get("date")) and le["date"] != was.get("date")
                 and n.get("approvedDate") == was.get("date"))
        if moved or not truthy(n.get("approvedDate")):
            n["approvedDate"] = or_((le and le["verdict"] == "승인" and le.get("date")) or "", n.get("replyDate"), today)
    else:
        n.pop("approvedDate", None)
    auto = verify_due_auto(db, n)
    prev_auto = or_(n.get("_vdAuto"), add_days(n.get("issueDate"), S.get("verifyDays")))
    if n.get("reqType") == "단순 통보" and not truthy(n.get("verifyDate")):
        n["verifyDue"] = ""
    elif not truthy(n.get("verifyDue")) or n.get("verifyDue") == prev_auto:
        n["verifyDue"] = auto
    n["_vdAuto"] = auto
    _cz_sync_ncr(colls, n, touch)
    touch(n)
    _after_save(db, colls, today, now)
    n = next(x for x in colls["ncrs"] if x.get("id") == n["id"])
    msg = f"{n['no']} 저장됨 (상태: {R.ncr_label(n)})"
    follow = None
    if not was_closed and R.ncr_status(n) == "종결":
        a, follow = _after_close(db, colls, n)
        if a:
            notes.append(a)
    return Saved(changes=_changed(db, colls), record=n, message=msg, notes=notes, nid=n["id"], follow=follow)


def relinked(db: Db, nid: str, changes: list) -> list[tuple[str, str]]:
    """저장할 묶음에서 이 NCR 에 새로 잇거나 푸는 불량 [("defects", id)]."""
    was = db.stored.get("defects", {})
    return [(c, i) for c, i, d in changes if c == "defects" and d is not None
            and (d.get("ncrId") == nid) != ((was.get(i) or {}).get("ncrId") == nid)]


def _cz_sync_ncr(colls: dict, n: dict, touch) -> None:
    """v6 czSyncNcr — 연결 불량이 RCA 사건에 묶여 있으면 사건에도 이 NCR 을 연결."""
    cases = {c.get("id"): c for c in colls.get("cases", [])}
    if truthy(n.get("caseId")) and n["caseId"] in cases:
        return
    dmap = {d.get("id"): d for d in colls["defects"]}
    c = next((cases[d["caseId"]] for d in (dmap.get(i) for i in (n.get("defectIds") or []))
              if d and truthy(d.get("caseId")) and d["caseId"] in cases), None)
    if c and not truthy(c.get("NcrId")):
        c["NcrId"] = n["id"]
        n["caseId"] = c["id"]
        c.pop("_ncrSt", None)
        touch(c)


def _after_close(db: Db, colls: dict, n: dict) -> tuple[str, tuple | None]:
    """v6 ncrAfterClose — 연결 불량이 아직 안 끝났으면 그것을 ('불량 열기'), 다 끝났고 그 불량이 나온 이슈의 후속 건이 모두 끝났으면
    이슈 종결을 안내 ('이슈 종결')."""
    ds = [d for d in colls["defects"] if d.get("ncrId") == n["id"] or d.get("id") in (n.get("defectIds") or [])]
    view = _Scratch(db, colls=colls)
    od = next((d for d in ds if not R.is_done(view, d)), None)
    if od:
        return f"{n['no']} 종결 · 불량 {def_label(od)} 은 아직 ‘{R.def_stage(view, od)['label']}’", ("defect", od.get("id"), "불량 열기")
    from .issue_form import issue_after_close
    a = issue_after_close(db, colls, n)
    if a:
        return a["message"], ("issue", a["iid"], a["label"])
    return "", None
