"""기록 묶음(Db) — qis.db 의 records 를 v6 화면이 읽는 모양으로 바꿔 담는다 (v6 core/01-util.js 의 migrate).

v6 은 데이터를 읽을 때마다 migrate 로 설정 기본값을 채우고 예전 형식 기록을 고친다.
규칙의 결과가 같으려면 파이썬도 같은 정리를 먼저 해야 한다. 정리는 메모리에서만 하고 파일에는 쓰지 않는다.
"""
from __future__ import annotations

import copy
import pickle
import re
import time
from datetime import date

from .js import add_days, is_finite_number, js_str, js_string, js_trim, number, num, or_, truthy

COLLS = ["suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections",
         "saudits", "sapicks"]          # 협력사 심사 · 점검 대상 선정 (v6.1 에 없음 — qis/domain/supaudit.py · supcheck.py)

DEFAULT_SETTINGS: dict = {
    "defectTypes": ["치수", "외관(스크래치)", "외관(찍힘/변형)", "이물", "녹/부식", "기능불량", "소음/NVH", "오삽/혼입", "누락/결품",
                    "포장불량", "기타"],
    "sources": ["수입검사", "공정", "출하검사", "고객(클레임)"],
    "inspCycles": {},
    "dispositions": ["반품", "선별", "재작업", "특채", "폐기"],
    "owners": [],
    "ncrRepeat": 3, "ncrQty": 50, "repeatWindow": 90, "requestDays": 2, "replyDays": 7, "verifyDays": 21, "approveDays": 3,
    "rcaT3": 45, "rcaT2": 30, "rcaT1": 20, "rcaT0": 10, "verifyLots": 3, "shareNoMaster": 1, "farDays": 5, "ntfDays": 30,
    "laborRate": 30000,
    "fx": {"USD": 1400, "EUR": 1610, "CNY": 195, "JPY": 9.3, "MXN": 75, "INR": 16.5, "VND": 0.055},
    "fxDate": "",
    "gradeA": 100, "gradeB": 500, "gradeC": 1000, "photoMax": 1600, "photoQ": 80, "ppmJoint": 1, "photoOrig": 0,
    "company": "", "dept": "", "logo": "", "ncrFormat": "NCR-{YY}{MM}-{SEQ3}", "issuerPhone": "", "issuerEmail": "",
    "approver": "", "signs": {},
    "evalPass": 80, "evalCond": 60, "sevA": 12, "sevB": 8, "reply8D": 7, "replySimple": 5, "d3Days": 1, "escCount": 2,
    "ppmScar": 1000, "ppmScarMonths": 3, "kpi": {},
    "impactMap": {"치수": 3, "외관(스크래치)": 1, "외관(찍힘/변형)": 2, "이물": 2, "녹/부식": 2, "기능불량": 3, "소음/NVH": 3,
                  "오삽/혼입": 3, "누락/결품": 3, "포장불량": 1, "기타": 2},
}


def normalize_settings(raw) -> dict:
    """설정 = 기본값 위에 저장값. 모양이 틀린 값은 기본값으로 (v6 migrate 와 같은 규칙)."""
    out = copy.deepcopy(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        out.update(copy.deepcopy(raw))
    for k, dv in DEFAULT_SETTINGS.items():
        v = out.get(k)
        if isinstance(dv, list):
            out[k] = [js_string(x) for x in v if x is not None and x != ""] if isinstance(v, list) else copy.deepcopy(dv)
        elif isinstance(dv, dict):
            if not isinstance(v, dict):
                out[k] = copy.deepcopy(dv)
        elif isinstance(dv, (int, float)) and not isinstance(dv, bool):
            if v == "" or v is None or not is_finite_number(v) or isinstance(v, (dict,)):
                out[k] = dv
    if truthy(out.get("logo")) and not is_img_url(out["logo"]):      # v6 migrate: 그림 주소가 아닌 로고 · 서명은 뺌
        out["logo"] = ""
    out["signs"] = {k: v for k, v in out["signs"].items() if is_img_url(v)}
    return out


_IMG_URL = re.compile(r"data:image/(png|jpe?g|gif|webp|bmp);base64,[A-Za-z0-9+/=\s]+")


def is_img_url(u) -> bool:
    """v6 isImgURL — 로고 · 서명으로 쓸 수 있는 그림 주소 (SVG 는 아님)."""
    return isinstance(u, str) and _IMG_URL.fullmatch(u) is not None


_W = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"     # JS \s
_CODE_NAME = re.compile(f"\\[?([A-Za-z0-9-]{{2,}})\\]?[{_W}]*[:：][{_W}]*([^\\n\\r\\u2028\\u2029]+)")
_SUP_KEYS = ("supplierId", "SupplierId", "causeSupplierId")


def merge_code_suppliers(colls: dict) -> list:
    """v6 migrate: 이름이 '코드: 이름' 으로 잘못 들어간 (코드 없는) 협력사 → 같은 코드의 협력사가 있으면 그쪽으로 합치고
    (모든 기록의 협력사 칸을 바꾸고 이 협력사는 뺌), 없으면 코드와 이름으로 나눔. 메모리에서만 — 뺀 협력사 id 를 돌려줌."""
    sups = colls.get("suppliers") or []
    drop: dict = {}
    for sp in sups:
        m = None if truthy(sp.get("code")) else _CODE_NAME.fullmatch(js_trim(js_string(or_(sp.get("name"), ""))))
        if not m:
            continue
        real = next((x for x in sups if x is not sp and truthy(x.get("code")) and js_string(x.get("code")) == m[1]), None)
        if real is not None:
            drop[sp.get("id")] = real.get("id")
        else:
            sp["code"] = m[1]
            sp["name"] = js_trim(m[2])
    if not drop:
        return []
    for c in COLLS:
        for o in colls.get(c) or []:
            if not isinstance(o, dict):
                continue
            for k in _SUP_KEYS:
                v = o.get(k)
                if isinstance(v, (str, int, float)) and not isinstance(v, bool) and v in drop:
                    o[k] = drop[v]
    colls["suppliers"] = [x for x in sups if x.get("id") not in drop]
    return list(drop)


def sup_referenced(stored: dict, sid) -> bool:
    """저장된 기록 (db.stored) 중 협력사 sid 를 가리키는 것이 있는지 (합친 협력사를 지워도 되는지 — 다 옮겨 저장된 뒤에만)."""
    for c in COLLS:
        if c == "suppliers":
            continue
        for o in (stored.get(c) or {}).values():
            if isinstance(o, dict) and any(o.get(k) == sid for k in _SUP_KEYS):
                return True
    return False


def type_days(t, S: dict) -> int:
    """대책서 회신 기한 일수 (v6 typeDays)."""
    if t == "간이 대책서":
        return or_(num(S.get("replySimple")), 5)
    return or_(num(S.get("reply8D")), num(S.get("replyDays")), 7)


def _migrate_ncr(n: dict, S: dict) -> None:
    if n.get("reqType") == "통보만 (회신 불요)":
        n["reqType"] = "단순 통보"
    if "notifyDate" not in n:
        n["notifyDate"] = or_(n.get("requestDate"), n.get("issueDate"), "")
    if (n.get("reqType") != "단순 통보" and not truthy(n.get("requestDate")) and truthy(n.get("issueDate"))
            and not truthy(n.get("replyDate")) and not truthy(n.get("verifyDate"))):
        n["requestDate"] = n["issueDate"]
        if not truthy(n.get("dueDate")):
            n["dueDate"] = add_days(n["issueDate"], type_days(n.get("reqType"), S))


LEGACY_COST = [("c_sort", "선별"), ("c_rework", "재작업"), ("c_scrap", "폐기"), ("c_logistics", "물류/운송"), ("c_claim", "고객클레임"),
               ("c_other", "기타")]


def _migrate_costs(x: dict) -> None:
    """v6 migrateCosts — 예전 비용 칸(c_sort …) → costs 목록, 예전 회수액(recovered) → claim."""
    if not isinstance(x.get("costs"), list):
        x["costs"] = []
        for k, cat in LEGACY_COST:
            v = num(x.get(k))
            if v > 0:
                from .defect_form import uid
                basis = f"{js_str(x['hours'])}h × 인건비" if k in ("c_sort", "c_rework") and num(x.get("hours")) else ""
                x["costs"].append({"id": uid(), "date": or_(x.get("date"), ""), "cat": cat, "amt": v, "basis": basis, "memo": "이전 입력분"})
    for k, _ in LEGACY_COST:
        x.pop(k, None)
    if not truthy(x.get("claim")) and num(x.get("recovered")) > 0:
        r = num(x["recovered"])
        x["claim"] = {"reqDate": or_(x.get("date"), ""), "reqAmt": r, "recvDate": or_(x.get("date"), ""), "recvAmt": r,
                      "method": "입금", "memo": "이전 입력분"}
    x.pop("recovered", None)


_LOT_DATE = re.compile(r"^(\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}|20\d{6})$")


def parse_date_any(s: str) -> str | None:
    """v6 parseDateAny 중 LOT 글자에 쓰는 부분: 'YYYY.M.D' · 'YYYY-MM-DD' · 'YYYYMMDD' → 'YYYY-MM-DD' (없는 날짜면 None)."""
    m = re.match(r"^(\d{4})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})", s) or re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if not m:
        return None
    y, mo, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, dd).isoformat()
    except ValueError:
        return None


def _migrate_defect(x: dict) -> None:
    lot = x.get("lot")
    if not truthy(x.get("delivDate")) and truthy(lot) and _LOT_DATE.match(js_trim(js_str(lot))):
        p = parse_date_any(js_trim(js_str(lot)))
        if p:
            x["delivDate"] = p                 # 예전에 LOT 칸에 적은 날짜 → 납품일자 (v6 migrate)
    if not isinstance(x.get("photos"), list):
        x["photos"] = []
    _migrate_costs(x)
    # 이전 통합본(원인 부품 칸 · 불량 FAR · 귀책 확정 기록) → 발견 품목 + 원인 품번 · 귀책 조사 구조
    if truthy(x.get("causePartNo")):
        if not truthy(x.get("fgNo")) and not truthy(x.get("fgName")):
            x["fgNo"] = or_(x.get("partNo"), "")
            x["fgName"] = or_(x.get("partName"), "")
        x["partNo"] = x["causePartNo"]
        x["partName"] = or_(x.get("causePartName"), "")
        x["supplierId"] = or_(x.get("causeSupplierId"), x.get("supplierId"), "")
    for k in ("causePartNo", "causePartName", "causeSupplierId"):
        x.pop(k, None)
    f = x.get("far")
    if isinstance(f, dict) and truthy(f.get("reqDate")):
        iv = x["inv"] = x.get("inv") if truthy(x.get("inv")) else {}
        iv["farReq"] = or_(iv.get("farReq"), f["reqDate"])
        iv["farDue"] = or_(iv.get("farDue"), f.get("due"), "")
        iv["farRecv"] = or_(iv.get("farRecv"), f.get("replyDate"), "")
        iv["sample"] = or_(iv.get("sample"), " · ".join(str(v) for v in (f.get("sampleQty"), f.get("shipRef")) if truthy(v)))
        iv["farResult"] = or_(iv.get("farResult"), " — ".join(str(v) for v in (f.get("verdict"), f.get("summary")) if truthy(v)))
    x.pop("far", None)
    hist = x.get("respHist") or []
    h = hist[-1] if isinstance(hist, list) and hist else None
    if h and not (truthy(x.get("inv")) and truthy(x["inv"].get("verdict"))):
        iv = x["inv"] = x.get("inv") if truthy(x.get("inv")) else {}
        iv["verdict"] = {"협력사": "협력사", "사내": "사내", "공동": "공동"}.get(h.get("to"), "")
        if iv["verdict"]:
            iv["verdictDate"] = h.get("date")
            iv["basis"] = h.get("basis")


def normalize_bom(b) -> dict:
    """BOM 문서 = {updatedAt, fg:{제품품번:{…}}, rows:[…]} (v6 migrate 와 같은 정리)."""
    if not isinstance(b, dict) or not isinstance(b.get("rows"), list):
        b = {"updatedAt": "", "rows": []}
    if not isinstance(b.get("fg"), dict):
        b["fg"] = {}
    return b


_CLK = [-10.0, ""]


def _clock() -> str:
    """이 PC 의 오늘 (시험에서 바꿔 끼움). 1초 동안은 앞서 읽은 값 — 계산 한 번에 수십만 번 불려 시계를 읽는 데만 1초 가까이 걸렸음."""
    t = time.monotonic()
    if t - _CLK[0] > 1.0:
        _CLK[:] = [t, date.today().isoformat()]
    return _CLK[1]


TBANDS = ["오전", "오후", "야간"]


def _t(v) -> str:
    return js_str(v) if truthy(v) else ""


# ---- 예전 형식 기록 (이슈) → 공통 구조 (v6 logNorm · issNorm) ----
def log_norm(l):
    if not isinstance(l, dict) or "date" in l:      # v6: l.date !== undefined (null 도 '있음')
        return l
    at = _t(l.get("at"))
    rest = {k: v for k, v in l.items() if k not in ("who", "rec", "edits", "at")}
    o = {**rest, "date": at[:10], "time": at[11:16], "band": "" if len(at) > 10 else (l.get("band") if l.get("band") in TBANDS else ""),
         "party": or_(l.get("who"), ""), "method": "", "result": "", "photos": l["photos"] if isinstance(l.get("photos"), list) else [],
         "at": or_(l.get("rec"), at if len(at) > 10 else "")}
    edits = l.get("edits")
    if isinstance(edits, list) and edits:
        hist = []
        for e in edits:
            pv = e.get("prev") if truthy(e.get("prev")) else {}
            pa = _t(pv.get("at"))
            hist.append({"at": or_(e.get("at"), ""), "by": or_(e.get("by"), ""), "reason": or_(e.get("reason"), ""), "date": pa[:10],
                         "time": pa[11:16], "band": "" if len(pa) > 10 else or_(pv.get("band"), ""), "kind": or_(pv.get("kind"), l.get("kind")),
                         "party": or_(pv.get("who"), ""), "method": "", "text": or_(pv.get("text"), ""), "result": "", "photos": []})
        o["hist"] = hist
    if l.get("kind") in ("분류", "종결", "다시 열기"):
        o["sys"] = True
    return o



def _jcopy(x):
    """JSON 기록의 깊은 복사 — copy.deepcopy 보다 몇 배 빠름 (큰 DB 를 여는 시간). 안 되는 값이면 deepcopy."""
    try:
        return pickle.loads(pickle.dumps(x, pickle.HIGHEST_PROTOCOL))
    except Exception:  # noqa: BLE001
        return copy.deepcopy(x)


class Db:
    """한 번 읽은 기록 묶음. 규칙 함수는 이 객체와 기록(dict)을 받는다.

    today: 규칙이 쓰는 '오늘' (시험에서 고정하려고 따로 둠).
    """

    data_dir = None                   # 데이터 폴더 (첨부 저장소 files/ — 출력의 사진 · 첨부 파일 이름). 화면(MainWindow)이 넣음
    trying = None                     # 마지막에 만든 저장 묶음 (qis/domain/again.py)
    read_no = 0                       # 새로 읽은 (또는 물어보니 바뀐 것이 없던) 횟수
    db_id = ""                        # 서버 DB 의 번호 (서버에 저장할 때만) — 다른 것이 되면 기록이 통째로 바뀐 것
    server_files = None               # 서버의 첨부 (qis.remote.RemoteFiles) — 있으면 data_dir 대신 씀

    def __init__(self, colls: dict[str, list[dict]], settings: dict, today: str | None = None, bom: dict | None = None,
                 stored: dict[str, dict] | None = None):
        self.c = colls
        self.settings = settings
        self.bom = normalize_bom(bom)
        self._today = today           # 시험에서만 고정. None 이면 부를 때마다 이 PC 의 오늘 (v6 today() 와 같음)
        self._by_id: dict[str, dict[str, dict]] = {}
        self._memo: dict[str, dict] = {}
        self.listeners: list = []     # 저장이 된 뒤 부를 함수 (화면: 메뉴 옆 숫자 다시 세기) — save_changes 가 saved() 로 부름
        # 저장된 내용 (v6 의 srvShadow) — 저장할 때 '바뀐 기록'은 이것과 비교한다.
        # 메모리(self.c)는 읽을 때 정리 · 동기화를 거친 값이라 저장된 내용과 다를 수 있음 (v6 도 같음 — 다음 저장 때 함께 저장)
        self.stored: dict[str, dict] = stored if stored is not None else {k: {x.get("id"): copy.deepcopy(x) for x in v} for k, v in colls.items()}
        self.read_drops: list[tuple[str, str]] = []
        # 함께 쓰기 (qis/shared.py): 읽었을 때의 기록 판 번호 · 저장 순번. None 이면 혼자 쓰기 — 확인하지 않음
        self.revs: dict[tuple[str, str], int] | None = None
        self.seq = 0
        self.on_conflict = None       # 다른 사람이 먼저 고친 기록이 있었을 때 부를 함수 (화면: 새로 읽기)

    # ---- 만들기 ----
    @classmethod
    def from_records(cls, records, today: str | None = None, now: str | None = None, sync: bool = True, lock: bool = True) -> "Db":
        """records = [{coll, id, data}, …] (Store.records 결과나 시험 데이터).
        v6 화면이 읽을 때 하는 일을 똑같이 함: migrate 정리 → lockSev → czSyncAll(FAR 맞춤 · RCA 동기화).
        lock=False: 읽기 전용 (저장할 수 없는 DB) — v6 의 읽기 전용처럼 등급 고정(lockSev)은 하지 않음.
        sync=False 면 정리만 (규칙 골든처럼 읽은 그대로 판정할 때). now: 동기화로 바뀐 기록의 updatedAt (시험에서 고정)."""
        colls: dict[str, list[dict]] = {k: [] for k in COLLS}
        raw: dict[str, dict] = {k: {} for k in COLLS}
        settings_raw = bom = None
        for r in records:
            coll, data = r["coll"], r["data"]
            if coll == "doc":
                if r.get("id") == "settings":
                    settings_raw = data
                elif r.get("id") == "bom":
                    bom = copy.deepcopy(data)
                continue
            if isinstance(data, dict):
                colls.setdefault(coll, []).append(_jcopy(data))
                raw.setdefault(coll, {}).setdefault(data.get("id"), _jcopy(data))
        S = normalize_settings(settings_raw)
        dropped = merge_code_suppliers(colls)
        for n in colls["ncrs"]:
            _migrate_ncr(n, S)
        for d in colls["defects"]:
            _migrate_defect(d)
        for i in colls["issues"]:               # 이슈 기록을 공통 기록 구조로 (v6 issNorm)
            if isinstance(i.get("logs"), list):
                i["logs"] = [log_norm(l) for l in i["logs"]]
        from .qrqc import qq_norm                 # 신속대응: Exit Criteria 9개 항목 · 기록을 공통 구조로 (v6 qqNorm)
        for r in colls["qrqcs"]:
            qq_norm(r)
        db = cls(colls, S, today, bom, stored=raw)
        db.read_drops = [("suppliers", i) for i in dropped]   # 읽을 때 합쳐서 뺀 협력사 — 다음 저장 때 지움 (v6 d.deleted · srvCollect)
        if sync:
            from .defect_form import _after_save, now_iso   # 순환 import 를 피하려고 여기서
            _after_save(db, db.c, db.today, now or now_iso(), lock=lock)
            db.changed()
        return db

    @classmethod
    def from_store(cls, store, today: str | None = None, now: str | None = None, lock: bool = True) -> "Db":
        """store: qis.db.Store 또는 서버의 것 (qis.remote.RemoteStore — 바뀐 것을 받아 오느라 기다리고, 받지 못하면 OSError)."""
        with store.snapshot():
            db = cls._read(store, today, now, lock)
            if store.shared:
                db.revs, db.seq, db.db_id = store.revs(), store.seq(), getattr(store, "db_id", "")
        db.server_files = getattr(store, "files", None)
        return db

    @classmethod
    def _read(cls, store, today, now, lock) -> "Db":
        recs = []
        for coll in COLLS:
            recs += [{"coll": coll, "id": x.get("id"), "data": x} for x in store.records(coll)]
        recs.append({"coll": "doc", "id": "settings", "data": store.settings()})
        bom = store.doc("bom")
        if bom is not None:
            recs.append({"coll": "doc", "id": "bom", "data": bom})
        return cls.from_records(recs, today, now, lock=lock)

    # ---- 찾기 ----
    @property
    def defects(self) -> list[dict]:
        return self.c["defects"]

    @property
    def ncrs(self) -> list[dict]:
        return self.c["ncrs"]

    def by_id(self, coll: str, rid) -> dict | None:
        """같은 id 가 둘이면 앞의 것 (v6 의 find 와 같음)."""
        m = self._by_id.get(coll)
        if m is None:
            m = {}
            for x in self.c.get(coll, []):
                m.setdefault(x.get("id"), x)
            self._by_id[coll] = m
        return m.get(rid)

    @property
    def today(self) -> str:
        """규칙이 쓰는 '오늘' — 자정이 지나면 바뀜 (켜 둔 채로 날이 바뀌어도 v6 과 같은 날짜로 판정 · 저장)."""
        return self._today or _clock()

    def now_min(self) -> str:
        """v6 nowMin — 지금 'YYYY-MM-DDTHH:MM'. 날짜는 today 와 같음 (시험에서 오늘을 고정하면 이것도 그 날짜 — 시계는 한 곳)."""
        from datetime import datetime
        from .again import clock
        return clock("min", lambda: f"{self.today}T{datetime.now().strftime('%H:%M')}")

    def memo(self, name: str) -> dict:
        """계산 결과 보관 (심각도 등). 기록을 바꾸면 changed() 를 불러 비운다. 날이 바뀌면 새로 계산."""
        day = self.today
        if self._memo.get("__day") != day:
            self._memo.clear()
            self._memo["__day"] = day
        return self._memo.setdefault(name, {})

    def put(self, coll: str, data: dict | None, rid: str | None = None) -> None:
        """저장한 기록을 메모리에도 반영 (data=None 이면 지움). 'doc' 은 settings · bom.
        새 기록에는 읽을 때와 같은 정리(설정 기본값 · 예전 형식)를 한다."""
        rid = rid if rid is not None else (data or {}).get("id")
        if coll == "doc":
            if rid == "settings":
                self.settings = normalize_settings(data)
            elif rid == "bom":
                self.bom = normalize_bom(copy.deepcopy(data))
            self.changed()
            return
        lst = self.c.setdefault(coll, [])
        i = next((k for k, x in enumerate(lst) if x.get("id") == rid), None)
        if data is None:
            self.stored.get(coll, {}).pop(rid, None)
        else:
            self.stored.setdefault(coll, {})[rid] = copy.deepcopy(data)
        if data is None:
            if i is not None:
                lst.pop(i)
        else:
            x = copy.deepcopy(data)
            if coll == "ncrs":
                _migrate_ncr(x, self.settings)
            elif coll == "defects":
                _migrate_defect(x)
            if i is not None:
                lst.pop(i)
            lst.append(x)   # 저장하면 seq 가 가장 커짐 → 다시 열 때(ORDER BY seq)와 같은 순서가 되도록 맨 뒤로
        self.changed()

    def mark_saved(self, coll: str, rid: str, data: dict) -> None:
        """저장했지만 바뀐 것이 없던 기록 — 저장된 내용만 맞춤 (메모리 순서는 그대로, v6 의 shadow 갱신과 같음)."""
        if coll != "doc":
            self.stored.setdefault(coll, {})[rid] = copy.deepcopy(data)

    def remove(self, coll: str, rid: str) -> None:
        self.put(coll, None, rid)

    def adopt(self, new: "Db") -> None:
        """새로 읽은 내용으로 바꿈 — 화면들이 쥔 이 객체는 그대로 (함께 쓰기: 다른 사람이 저장한 뒤)."""
        for k in ("c", "settings", "bom", "stored", "read_drops", "revs", "seq", "db_id"):
            setattr(self, k, getattr(new, k))
        self.read_no += 1
        self.changed()

    def changed(self) -> None:
        self._by_id.clear()
        self._memo.clear()

    def saved(self, colls: set | None = None) -> None:
        """기록이 저장된 뒤 (save_changes) — 등록된 함수를 저장된 묶음 이름들 (colls) 과 함께 부름. 메뉴 숫자 · 대시보드가 저장과 어긋나지 않게."""
        for f in list(self.listeners):
            f(set(colls or ()))

    @property
    def files(self):
        """첨부 읽기 — get(id) · get_many(ids). 서버에 연결할 수 없으면 OSError. 파일은 부를 때마다 새로 읽음 (바뀐 사진 설명이 보이게)."""
        from ..files import open_files
        return self.server_files or open_files(self.data_dir)

    def setting_num(self, k: str):
        return num(self.settings.get(k))


__all__ = ["Db", "DEFAULT_SETTINGS", "normalize_settings", "type_days", "number"]
