"""설정 화면 (6단계-사1) — v6.1 22-settings-backup.js 의 renderData (옵션 탭 여덟) · setS · setFx · setImpact.

화면은 v6 이 그리는 것과 같은 나무로 돌려줌: 탭 → 칸 묶음 (제목) → 줄 (제목 · 설명 — v6 의 innerHTML 그대로) → 칸 (요소 나무:
태그 · 속성 몇 개 · 보이는 값 · 고른 항목). 화면 (qis/ui/pages/settings.py) 은 이 나무를 Qt 칸으로 바꿔 그림.
칸을 바꾸면 그 칸의 onchange 글 (v6 과 같은 글) 로 할 일을 찾아 설정 사본을 만든다 (apply). 저장은 화면이 save_changes 로 함 —
거부되면 qis.db · 메모리 모두 그대로.
"""
from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass, field

from . import logs as G
from . import rules as R
from .defect_form import _after_save, _changed, _html_date, _html_num, _work_copy, now_iso
from .issue import ISS_SYS
from .js import js_str, js_trim, num, number, truthy
from .master import CURS
from .model import Db
from .ncr_form import gen_doc_no, gen_ncr_no
from .qrqc import QQ_SYS
from .rca_new import case_no

NAV = [("옵션", [("general", "일반"), ("brand", "로고 · 서명"), ("defect", "불량 관리"), ("sev", "심각도 평가"), ("ncr", "NCR · 통보서"),
                ("docno", "문서번호"), ("eval", "대책서 평가"), ("sup", "협력사 등급")]),
       ("데이터", [("backup", "데이터 · 백업")])]
TABS = [k for _, items in NAV for k, _ in items]
TITLE = {k: l for _, items in NAV for k, l in items}
HELP = "설정은 값을 바꾸면 바로 저장됩니다."
CUR_L = {"KRW": "원 (KRW)", "USD": "미국 달러 (USD)", "EUR": "유로 (EUR)", "CNY": "중국 위안 (CNY)", "JPY": "일본 엔 (JPY)",
         "MXN": "멕시코 페소 (MXN)", "INR": "인도 루피 (INR)", "VND": "베트남 동 (VND)"}
IMPACT_L = ["외관 경미", "외관 주요·조립성", "기능 저하", "안전·법규·기능 상실"]
# v6 DOCNO (records/03-judgement.js): 칸 · 초기화 칸 · 기본 형식 · 이름
DOCNO = {"ncr": ("NCR", "ncrFormat", "ncrReset", "NCR-{YY}{MM}-{SEQ3}"), "rca": ("RCA", "rcaFormat", "rcaReset", "RCA-{YYYY}{MM}{DD}-{SEQ4}"),
         "i8d": ("사내 8D", "i8dFormat", "i8dReset", "I8D-{YYYY}{MM}{DD}-{SEQ4}"), "iss": ("이슈", "issFormat", "issReset", "ISS-{YY}{MM}-{SEQ3}"),
         "qrqc": ("신속대응", "qrqcFormat", "qrqcReset", "QRQC-{YY}-{MM}-{SEQ2}")}
DOC_RESETS = [("auto", "형식에 따름"), ("year", "매년"), ("month", "매월"), ("day", "매일"), ("none", "초기화 안 함")]
DOC_SYMBOLS = ("<code>{YYYY}</code>=2026 · <code>{YYY}</code>=026 · <code>{YY}</code>=26 · <code>{MM}</code>=월 · <code>{DD}</code>=일 · "
               "<code>{SEQ3}</code>=일련번호 3자리(001), <code>{SEQ4}</code>=4자리(0001)<br>오른쪽 선택은 <b>일련번호를 1부터 다시 시작하는 기준</b>입니다. "
               "‘형식에 따름’은 형식에 든 가장 작은 날짜 단위(일 › 월 › 연)가 바뀔 때 다시 시작합니다.<br>형식을 바꿔도 <b>이미 발행된 번호는 그대로</b>이고, "
               "새로 만드는 문서부터 적용됩니다.")
MUST = '<span class="bg bad">필수</span>'
FILE_ACCEPT = "image/png,image/jpeg,image/svg+xml,image/gif,image/webp"

MSG_NUM = "숫자를 입력하세요 — 이전 값으로 되돌립니다"
MSG_LIST = "최소 1개 항목이 필요합니다"
MSG_FX = "숫자를 입력하세요"


# ---- 나무 만들기 ----
def h(v) -> str:
    """v6 esc(v) 를 브라우저가 읽고 다시 쓴 글 (innerHTML): & < > 만 바뀜 (따옴표는 그대로)."""
    t = "" if v is None else js_str(v)
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\xa0", "&nbsp;")


def E(tag: str, a: dict | None = None, k: list | None = None, v: str | None = None, o: list | None = None) -> dict:
    n = {"tag": tag, "a": dict(a or {})}
    if tag in ("input", "textarea", "select"):
        n["v"] = v
    if tag == "select":
        n["o"] = o
    elif tag != "textarea":
        n["k"] = list(k or [])
    return n


def sv(t: str, d: str | None, c: list, blk=False) -> dict:
    return {"blk": bool(blk), "t": t, "d": d if d else None, "c": c}


def sg(hd: str | None, rows: list) -> dict:
    return {"h": hd if hd else None, "rows": rows}


def _val(v) -> str:
    """`${esc(v)}` 를 value 에 넣은 글 (없으면 빈 글)."""
    return "" if v is None else js_str(v)


def _one_line(t: str) -> str:
    return t.replace("\r", "").replace("\n", "")


def select(on: str, opts: list[tuple[str, str]], cur, title: str | None = None) -> dict:
    """고른 항목이 없으면 브라우저처럼 첫 항목."""
    sel = [v == cur for v, _ in opts]
    if not any(sel) and sel:
        sel[0] = True
    a = {"onchange": on}
    if title is not None:
        a["title"] = title
    return E("select", a, v=next(v for (v, _), s in zip(opts, sel) if s), o=[[v, t, s] for (v, t), s in zip(opts, sel)])


def unit(u: str) -> dict:
    return E("span", {"class": "muted"}, [u])


def s_num(S: dict, k: str, u: str | None, mn=None, mx=None) -> list:
    a = {"class": "snum", "type": "number"}
    if mn is not None:
        a["min"] = js_str(mn)
    if mx is not None:
        a["max"] = js_str(mx)
    a["onchange"] = f"setS('{k}',this.value,'num',this)"
    out = [E("input", a, v=_html_num(_val(S.get(k))))]
    return out + ([unit(u)] if u else [])


def s_txt(S: dict, k: str, ph: str | None = None) -> list:
    return [E("input", {"class": "stxt", "placeholder": ph or "", "onchange": f"setS('{k}',this.value,'str')"}, v=_one_line(_val(S.get(k))))]


def s_list(S: dict, k: str, ph: str | None = None) -> list:
    xs = S.get(k) if isinstance(S.get(k), list) else []
    return [E("textarea", {"class": "slist", "placeholder": ph or "", "onchange": f"setS('{k}',this.value,'list')"},
              v="\n".join(_val(x) for x in xs).replace("\r\n", "\n").replace("\r", "\n"))]


def _file(on: str, accept: str) -> dict:
    return E("input", {"type": "file", "onchange": on, "accept": accept, "style": "display:none"}, v="")


def _jsq(v) -> str:
    """v6 jsq — onchange 글 안의 JSON 글 (속성을 읽은 뒤의 모양)."""
    return json.dumps("" if v is None else js_str(v), ensure_ascii=False)


# ---- 탭 ----
def _general(db: Db, S: dict) -> list:
    return [sg("회사 정보", [
        sv("회사명", "상단 바, 보고서, 부적합 통보서(Company)에 표시됩니다.", s_txt(S, "company", "예: 한빛오토")),
        sv("부서명", "보고서 머리글과 통보서 Department에 표시됩니다.", s_txt(S, "dept", "예: Quality")),
        sv("발행자 전화", "부적합 통보서 하단 연락처에 표시됩니다.", s_txt(S, "issuerPhone", "예: 031-000-0000")),
        sv("발행자 이메일", "부적합 통보서 하단 연락처에 표시됩니다.", s_txt(S, "issuerEmail", "예: qa@company.com"))]),
        sg("담당자", [sv("담당자 목록", "불량·NCR 담당자 선택 목록과 서명 등록 대상입니다. 한 줄에 한 명씩 입력합니다. 첫 번째 사람이 기본 담당자가 됩니다.",
                      s_list(S, "owners", "홍길동"), 1)])]


def sign_names(S: dict) -> list[str]:
    """서명 대상: 담당자 + 승인자 (빈 이름 · 겹침 빼고, 처음 나온 순서)."""
    out = []
    for x in list(S.get("owners") or []) + [S.get("approver")]:
        if truthy(x) and x not in out:
            out.append(x)
    return out


def _brand(db: Db, S: dict) -> list:
    logo = S.get("logo")
    prev = [E("img", {"style": "max-width:180px;max-height:60px", "src": _val(logo), "alt": "로고"})] if truthy(logo) else \
        [E("span", {"class": "muted"}, ["로고 없음"])]
    side = [E("label", {"class": "b p", "style": "cursor:pointer;text-align:center"}, ["파일 선택", _file("setLogo(this.files[0]);this.value=''", FILE_ACCEPT)])]
    if truthy(logo):
        side.append(E("button", {"class": "b d", "onclick": "clearLogo()"}, ["삭제"]))
    logo_c = [E("div", {"class": "logoprev", "style": "width:200px;height:70px"}, prev), E("div", {"style": "display:flex;flex-direction:column;gap:6px"}, side)]
    signs = S.get("signs") if isinstance(S.get("signs"), dict) else {}
    rows = [sv("승인자 이름", "부적합 통보서 Name 칸의 ‘승인’에 표시됩니다. 작성자는 NCR 담당자입니다.", s_txt(S, "approver", "예: 홍길동"))]
    names = sign_names(S)
    for nm in names:
        tag = '<span class="bg inf">승인자</span>' if nm == S.get("approver") else '<span class="bg mut">작성자</span>'
        sig = signs.get(js_str(nm))
        box = [E("img", {"src": js_str(sig)})] if truthy(sig) else [E("span", {"class": "muted", "style": "font-size:11px"}, ["서명 없음"])]
        c = [E("span", {"class": "sigbox"}, box),
             E("label", {"class": "b", "style": "cursor:pointer"}, ["서명 선택", _file(f"setSign({_jsq(nm)},this.files[0]);this.value=''", "image/*")])]
        if truthy(sig):
            c.append(E("button", {"class": "b d", "onclick": f"clearSign({_jsq(nm)})"}, ["삭제"]))
        rows.append(sv(f"{h(nm)} {tag}", "흰 종이에 서명 → 사진·스캔 → 올리기. 흰 배경은 자동으로 투명 처리됩니다.", c))
    if not names:
        rows.append(sv("서명 대상 없음", "‘일반’에서 담당자 목록이나 위 승인자 이름을 먼저 입력하세요.", []))
    return [sg("로고", [sv("회사 로고", "PNG(투명 배경)·SVG 권장. 상단 바, 주간·월간 보고서, 부적합 통보서, 8D 보고서에 표시됩니다.", logo_c)]),
            sg("통보서 결재", rows)]


def _defect(db: Db, S: dict) -> list:
    orig = bool(num(S.get("photoOrig")))
    cost = [sv("시간당 인건비", "작업시간 × 인건비로 선별비·재작업비를 자동 계산합니다.", s_num(S, "laborRate", "원", 0)),
            sv("사진 저장 방식", "‘원본 그대로’ 는 사진을 줄이지 않고 저장합니다. 확대해도 선명하지만 한 장이 3~8MB 가 될 수 있습니다. 바꾼 뒤에 넣는 사진부터 적용됩니다.",
               [select("setS('photoOrig',this.value,'num');render()", [("0", "줄여서 저장"), ("1", "원본 그대로")], "1" if orig else "0")])]
    if not orig:
        cost += [sv("사진 최대 크기", "첨부 사진의 긴 변을 이 크기로 줄여서 저장합니다.", s_num(S, "photoMax", "px", 400, 4000)),
                 sv("사진 압축 품질", "낮을수록 용량이 작아집니다. 70~85 권장.", s_num(S, "photoQ", "%", 30, 95))]
    fx = S.get("fx") if isinstance(S.get("fx"), dict) else {}
    how = ("해외 부품은 단가를 <b>협력사 통화 그대로</b> 저장하고, 비용 · 구상 · COPQ에서는 아래 환율로 <b>원화로 바꿔</b> 계산합니다. "
           "이미 입력한 비용은 그때 금액 그대로이고, 새로 넣는 비용부터 바뀐 환율이 쓰입니다.")
    how += (f"<br>환율 기준일: <b>{h(S.get('fxDate'))}</b>" if truthy(S.get("fxDate"))
            else '<br><b style="color:var(--warn)">기본값은 예시입니다 — 회사 기준 환율로 바꾸세요.</b>')
    fx_rows = [sv("사용 방법", how, [], 1)]
    for c in CURS[1:]:
        fx_rows.append(sv(f"1 {c}", CUR_L[c], [E("input", {"class": "snum", "type": "number", "min": "0", "step": "any", "onchange": f"setFx('{c}',this.value)"},
                                               v=_html_num(_val(fx.get(c)))), unit("원")]))
    fx_rows.append(sv("환율 기준일", "회사 기준 환율을 적용한 날짜 (기록용)",
                      [E("input", {"class": "stxt", "type": "date", "onchange": "setS('fxDate',this.value,'str')"},
                         v=_html_date(js_str(S.get("fxDate")) if truthy(S.get("fxDate")) else ""))]))
    return [sg("분류 항목", [
        sv("불량유형", "불량 등록 시 선택 목록입니다. 한 줄에 하나씩 입력합니다. 새 유형의 기본 영향도는 ‘심각도 평가’에서 정하세요.", s_list(S, "defectTypes"), 1),
        sv("발생처", "이름에 ‘고객’이 들어가면 외부실패·심각도 A(고객 클레임)로, ‘공정’은 유출 단계 2점, ‘출하’는 3점으로 분류됩니다.", s_list(S, "sources"), 1),
        sv("처리 방법", "반품·선별·재작업·특채·폐기 등. ‘폐기’는 비용 자동계산에서 수량×단가로 계산됩니다.", s_list(S, "dispositions"), 1)]),
        sg("비용 · 사진", cost), sg("환율 (부품 단가 → 원화)", fx_rows)]


def _sev(db: Db, S: dict) -> list:
    imp = []
    for t in S.get("defectTypes") or []:
        cur = R.impact_auto(db, t)
        imp.append(sv(h(t), "", [select(f"setImpact({_jsq(t)},this.value)", [(str(i + 1), f"{i + 1} · {lb}") for i, lb in enumerate(IMPACT_L)],
                                        js_str(cur))]))
    return [sg("판정 기준", [
        sv("A등급 기준 → 8D 보고서", "영향도·유출 단계·발생 범위·반복성 합계(4~16점)가 이 점수 이상이면 A입니다.", s_num(S, "sevA", "점 이상", 4, 16)),
        sv("B등급 기준 → 간이 대책서", "이 점수 이상이고 A 기준 미만이면 B, 그 미만은 C(단순 통보)입니다.", s_num(S, "sevB", "점 이상", 4, 16)),
        sv("강제 A 조건", "특별특성(CC/SC), 고객 클레임, 대책 후 재발, 영향도 4(안전·법규)는 점수와 관계없이 A입니다.", [E("span", {"class": "bg bad"}, ["고정 규칙"])])]),
        sg("자동 산정 기준", [
            sv("반복 판정 기간", "같은 협력사·같은 유형 불량을 이 기간 안에서 셉니다.", s_num(S, "repeatWindow", "일", 7, 365)),
            sv("반복성 3점 기준", "기간 내 이 횟수 이상이면 반복성 3점(3회 이상)입니다.", s_num(S, "ncrRepeat", "회", 2, 10)),
            sv("발생 범위 ‘LOT 전체’ 기준", "불량 수량이 이 값 이상이거나 입고(로트)수량의 10% 이상이면 발생 범위 3점입니다.", s_num(S, "ncrQty", "개", 1))]),
        sg("불량유형별 기본 영향도", imp)]


def _ncr(db: Db, S: dict) -> list:
    tiers = []
    for t in ("T3", "T2", "T1", "T0"):
        tiers += [unit(f"TIER {t[1]}")] + s_num(S, "rca" + t, "일", 1, 365)
    return [sg("기한", [
        sv("8D 보고서 회신 기한", "대책 요청일(= NCR 발행일) + 일수가 회신 기한으로 자동 설정됩니다.", s_num(S, "reply8D", "일", 1, 60)),
        sv("간이 대책서 회신 기한", "대책 요청일 + 일수. 단순 통보는 회신 기한이 없습니다.", s_num(S, "replySimple", "일", 1, 60)),
        sv("D3 봉쇄 회신 기한", "대책 요청일 + 일수. 협력사가 대책서보다 먼저 선별·봉쇄 결과를 회신하는 기한입니다 (1일 = 24시간).", s_num(S, "d3Days", "일", 1, 7)),
        sv("대책서 승인 기한", "대책서 회신일 + 일수 안에 평가해 승인 또는 보완요청합니다. NCR 진행 막대에 기한으로 표시됩니다.", s_num(S, "approveDays", "일", 1, 30)),
        sv("유효성 검증 기한", "대책 승인일(사내 대책은 대책 완료일) + 일수 안에 대책 효과를 검증합니다. 단순 통보 NCR은 검증 없이 통보하면 종결합니다. 직접 고친 기한은 그대로 둡니다.",
           s_num(S, "verifyDays", "일", 1, 180)),
        sv("검증 합격 LOT 수", "유효성 검증 결과를 ‘유효’로 하려면 검증 LOT 표에 합격 LOT가 이 수 이상이고 불합격이 없어야 합니다. 0이면 확인하지 않습니다.",
           s_num(S, "verifyLots", "LOT", 0, 10))]),
        sg("RCA 목표 종결일", [sv("기준 일수 (TIER별)", "RCA 등록일 + 일수가 목표 종결일이 됩니다. RCA마다 기본 탭에서 직접 바꿀 수 있고, 지나면 ‘지연’으로 셉니다.", tiers)]),
        sg("귀책 조사 (FAR · RCA)", [
            sv("FAR 회신 기한", "FAR 요청일 + 영업일(토·일 제외)이 회신 기한으로 자동 설정됩니다. 불량의 귀책 조사와 NCR의 FAR에 함께 적용됩니다.", s_num(S, "farDays", "영업일", 1, 30)),
            sv("원인 불명 종결 검토 기한", "불량 등록일 + 일수가 지나도 귀책을 판정하지 못하면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’에 ‘원인 불명 검토’로 표시됩니다.", s_num(S, "ntfDays", "일", 7, 180))])]


def next_no(db: Db, k: str, case_seq=0) -> str:
    """v6 genDocNo(k, today()).no — 설정 › 문서번호의 '다음 발행 번호'."""
    d = db.today
    if k in ("rca", "i8d"):
        return case_no(db, k, d, db.c.get("cases", []), case_seq)[0]
    if k == "ncr":
        return gen_ncr_no(db, d)
    elif k == "iss":
        recs = [(x.get("no"), (js_str(x.get("at")) if truthy(x.get("at")) else "")[:10]) for x in db.c.get("issues", [])]
    else:
        recs = [(x.get("no"), (js_str(x.get("date")) if truthy(x.get("date")) else "")[:10]) for x in db.c.get("qrqcs", [])]
    return gen_doc_no(db, k, d, recs)


def _docno(db: Db, S: dict, case_seq=0) -> list:
    rows = []
    for k, (lb, key, rk, dflt) in DOCNO.items():
        r = S.get(rk) if truthy(S.get(rk)) else ("auto" if k in ("ncr", "iss", "qrqc") else "none")
        rows.append(sv(f"{lb} 번호", f"다음 발행 번호: <b>{h(next_no(db, k, case_seq))}</b>",
                       s_txt(S, key, dflt) + [select(f"setS('{rk}',this.value,'str')", DOC_RESETS, r, title="일련번호 초기화")]))
    return [sg("형식 기호", [sv("사용할 수 있는 기호", DOC_SYMBOLS, [], 1)]), sg("문서별 번호", rows)]


def _eval(db: Db, S: dict) -> list:
    out = [sg("판정 기준", [
        sv("승인 기준", "총점이 이 점수 이상이면 승인(대책 타당성 ‘적정’)입니다.", s_num(S, "evalPass", "점 이상", 0, 100)),
        sv("보완요청 기준", "이 점수 이상이고 승인 기준 미만이면 보완요청, 그 미만은 반려입니다. 필수 항목이 미흡이면 점수와 관계없이 반려입니다.",
           s_num(S, "evalCond", "점 이상", 0, 100)),
        sv("에스컬레이션 기준", "대책서 보완요청·반려와 유효성 검증 무효를 합친 횟수가 이 값 이상이면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’과 NCR 목록에 에스컬레이션으로 표시됩니다.",
           s_num(S, "escCount", "회 이상", 1, 10))])]
    for hd, items in (("8D 보고서 평가표", R.EVAL_ITEMS), ("간이 대책서 평가표", R.EVAL_SIMPLE)):
        out.append(sg(hd, [sv(f"{it['t']} {MUST if it.get('must') else ''}", " · ".join(h(x) for x in it["c"]),
                              [E("b", {}, [js_str(it["w"])]), unit("점")]) for it in items]))
    return out


def _sup(db: Db, S: dict) -> list:
    pj = S.get("ppmJoint")
    joint = bool(num(1 if pj is None else pj))
    return [sg("PPM 초과 SCAR 권고", [
        sv("권고 기준 PPM", "협력사·공동 귀책 불량 기준 월 PPM이 이 값을 넘으면 초과로 봅니다. 0이면 권고하지 않습니다.", s_num(S, "ppmScar", "PPM 초과", 0)),
        sv("연속 개월", "최근 완료된 달부터 이 개월 수만큼 연속으로 초과하면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’에 NCR(8D) 발행을 권고합니다.", s_num(S, "ppmScarMonths", "개월", 1, 12))]),
        sg("PPM 등급 기준", [
            sv("A등급", "협력사 귀책 불량수량 ÷ 입고수량 × 1,000,000 이 값 이하", s_num(S, "gradeA", "PPM 이하", 0)),
            sv("B등급", "", s_num(S, "gradeB", "PPM 이하", 0)),
            sv("C등급", "이 값을 넘으면 D등급입니다.", s_num(S, "gradeC", "PPM 이하", 0)),
            sv("공동 귀책 불량의 PPM 수량", "‘분담 비율만큼’ 은 불량 수량 × 협력사 분담 비율을 PPM 에 넣습니다 (비용 분담과 같은 기준). 분담 비율이 비어 있으면 전량을 넣습니다.",
               [select("setS('ppmJoint',this.value,'num');render()", [("1", "분담 비율만큼"), ("0", "전량")], "1" if joint else "0")])])]


PANES = {"general": _general, "brand": _brand, "defect": _defect, "sev": _sev, "ncr": _ncr, "eval": _eval, "sup": _sup}


def view(db: Db, tab: str | None, case_seq=0) -> dict:
    """v6 renderData — 탭 이름 · 왼쪽 목록 · 칸 묶음. 없는 탭이면 '일반' 을 그림 (제목은 빈 글 — v6 과 같음)."""
    tab = tab or "general"
    S = db.settings
    if tab == "docno":
        groups = _docno(db, S, case_seq)
    else:
        groups = PANES.get(tab, _general)(db, S)
    return {"title": TITLE.get(tab, ""), "nav": [[lb, "on" if k == tab else ""] for _, items in NAV for k, lb in items], "help": HELP, "groups": groups}


# ---- 바꾸기 ----
@dataclass
class Applied:
    changes: list = field(default_factory=list)
    toasts: list = field(default_factory=list)
    settings: dict | None = None          # 저장할 설정 (바꾸지 않으면 None)


def _jsnum(x):
    """JS 숫자를 JSON 에 쓴 모양 — 정수는 int."""
    if isinstance(x, float) and not math.isfinite(x):
        return None                       # JSON.stringify(NaN · Infinity) = null
    if isinstance(x, float) and x.is_integer() and abs(x) < 2 ** 53:
        return int(x)
    return x


def _finite(v) -> float | int | None:
    x = number(v)
    if x is None or isinstance(x, bool) or not math.isfinite(x):
        return None
    return x


def _bundle(db: Db, st: dict) -> list:
    """v6 setS 가 하는 lockSev (바꾸기 전 설정으로) 와 save() 의 동기화 — 함께 바뀐 기록 + 설정 문서."""
    colls = _work_copy(db)
    _after_save(db, colls, db.today, now_iso())
    out = _changed(db, colls)
    if st != db.settings:
        out.append(("doc", "settings", st))
    return out


def _warns(S: dict) -> list[str]:
    w = []
    if num(S.get("sevB")) >= num(S.get("sevA")):
        w.append("심각도 B 기준은 A 기준보다 작아야 합니다")
    if not (num(S.get("gradeA")) < num(S.get("gradeB")) < num(S.get("gradeC"))):
        w.append("PPM 등급은 A < B < C 순이어야 합니다")
    if num(S.get("evalCond")) >= num(S.get("evalPass")):
        w.append("보완요청 기준은 승인 기준보다 작아야 합니다")
    return w


def set_s(db: Db, k: str, v, typ: str, mn=None, mx=None) -> Applied:
    """v6 setS — 칸 하나. typ: num (mn · mx 는 칸의 min · max — 넘으면 맞춤) · list (줄마다 하나, 빈 줄 · 겹침 뺌) · str (앞뒤 빈칸 뺌)."""
    st = copy.deepcopy(db.settings)
    toasts = []
    if typ == "num":
        x = _finite(v) if js_trim(js_str(v)) != "" else None
        if x is None:
            return Applied(toasts=[MSG_NUM])
        lo, hi = _finite(mn) if mn not in (None, "") else None, _finite(mx) if mx not in (None, "") else None
        if lo is not None and x < lo:
            x = lo
            toasts.append(f"최소값 {js_str(lo)}(으)로 맞췄습니다")
        if hi is not None and x > hi:
            x = hi
            toasts.append(f"최대값 {js_str(hi)}(으)로 맞췄습니다")
        st[k] = _jsnum(x)
    elif typ == "list":
        a = [js_trim(x) for x in re.split(r"\r?\n", js_str(v))]
        a = [x for x in a if x]
        if not a and k != "owners":
            return Applied(toasts=[MSG_LIST])
        st[k] = list(dict.fromkeys(a))
    else:
        st[k] = js_trim(js_str(v))
        dn = next((d for d in DOCNO.values() if d[1] == k), None)
        if dn and not st[k]:
            st[k] = dn[3]
    w = _warns(st)
    if w:
        toasts.append("확인 필요: " + " / ".join(w))
    return Applied(_bundle(db, st), toasts, st)


def set_fx(db: Db, c: str, v) -> Applied:
    """v6 setFx — 환율 하나. 빈 칸이면 지움 (그 통화는 환율 없음). 기준일이 없으면 오늘."""
    st = copy.deepcopy(db.settings)
    fx = dict(st.get("fx") or {}) if isinstance(st.get("fx"), dict) else {}
    if js_trim(js_str(v)) == "":
        fx.pop(c, None)
    else:
        x = _finite(v)
        if x is None or x < 0:
            return Applied(toasts=[MSG_FX])
        fx[c] = _jsnum(x)
    st["fx"] = fx
    if not truthy(st.get("fxDate")):
        st["fxDate"] = db.today
    return Applied(_bundle(db, st), [], st)


def set_impact(db: Db, t: str, v) -> Applied:
    """v6 setImpact — 불량유형의 기본 영향도."""
    st = copy.deepcopy(db.settings)
    m = dict(st.get("impactMap") or {}) if isinstance(st.get("impactMap"), dict) else {}
    x = number(v)
    m[t] = _jsnum(x) if x is not None else None       # +v 가 NaN 이면 JSON 에는 null
    st["impactMap"] = m
    return Applied(_bundle(db, st), [], st)


def _set_log_list(db: Db, which: str, kind: str, items: list[str]) -> Applied:
    st = copy.deepcopy(db.settings)
    m = dict(st.get("logLists") or {}) if isinstance(st.get("logLists"), dict) else {}
    m[G.list_key(which, kind)] = items
    st["logLists"] = m
    return Applied(_bundle(db, st), [], st)


def add_log_item(db: Db, which: str, kind: str, name: str) -> Applied:
    """진행 기록의 구분 · 방법 목록에 항목 더하기 (v6.1 에 없음). 자동 기록이 쓰는 이름은 쓸 수 없음 (사람이 쓴 기록이 자동 기록으로 보이지 않게)."""
    if not name:
        return Applied(toasts=["항목 이름을 입력하세요"])
    have = G.added(db, which, kind)
    if name in have or name in G.base_list(which, kind):
        return Applied(toasts=[f"이미 있는 항목입니다: {name}"])
    if which == "kind" and name in {*ISS_SYS, *QQ_SYS, "자동"}:
        return Applied(toasts=[f"자동 기록에 쓰는 이름이라 추가할 수 없습니다: {name}"])
    return _set_log_list(db, which, kind, [*have, name])


def del_log_item(db: Db, which: str, kind: str, name: str) -> Applied:
    """더한 항목 지우기 — 이미 쓴 기록은 그대로."""
    return _set_log_list(db, which, kind, [x for x in G.added(db, which, kind) if x != name])


def set_logo(db: Db, url: str) -> Applied:
    """v6 setLogo — 그림 (qis/ui/images.py logo_url 이 만든 PNG data URL) 을 로고로."""
    st = copy.deepcopy(db.settings)
    st["logo"] = url
    return Applied(_bundle(db, st), ["로고가 적용되었습니다"], st)


def clear_logo(db: Db) -> Applied:
    """v6 clearLogo (확인은 화면에서)."""
    st = copy.deepcopy(db.settings)
    st["logo"] = ""
    return Applied(_bundle(db, st), [], st)


def set_sign(db: Db, nm, url: str) -> Applied:
    """v6 setSign — 이름의 서명 (흰 배경을 지운 PNG data URL)."""
    st = copy.deepcopy(db.settings)
    g = dict(st.get("signs") or {}) if isinstance(st.get("signs"), dict) else {}
    g[js_str(nm)] = url
    st["signs"] = g
    return Applied(_bundle(db, st), [f"{js_str(nm)} 서명이 등록되었습니다 (흰 배경 자동 제거)"], st)


def clear_sign(db: Db, nm) -> Applied:
    """v6 clearSign (확인은 화면에서)."""
    st = copy.deepcopy(db.settings)
    g = dict(st.get("signs") or {}) if isinstance(st.get("signs"), dict) else {}
    g.pop(js_str(nm), None)
    st["signs"] = g
    return Applied(_bundle(db, st), [], st)


_ON_S = re.compile(r"^setS\('(\w+)',this\.value,'(num|str|list)'(,this)?\)(;render\(\))?$")
_ON_FX = re.compile(r"^setFx\('(\w+)',this\.value\)$")
_ON_IMP = re.compile(r'^setImpact\((".*"),this\.value\)$')


def apply(db: Db, node: dict, value) -> Applied | None:
    """칸 (view 의 나무 요소) 에 value 를 넣은 결과. 할 일이 없는 칸이면 None."""
    on = node.get("a", {}).get("onchange") or ""
    m = _ON_S.match(on)
    if m:
        el = bool(m.group(3))
        a = node["a"]
        return set_s(db, m.group(1), value, m.group(2), a.get("min") if el else None, a.get("max") if el else None)
    m = _ON_FX.match(on)
    if m:
        return set_fx(db, m.group(1), value)
    m = _ON_IMP.match(on)
    if m:
        return set_impact(db, json.loads(m.group(1)), value)
    return None


def find(v: dict, needle: str) -> dict | None:
    """화면에서 onchange 글에 needle 이 든 첫 칸 (시험 · 화면에서 씀)."""
    def walk(ns):
        for n in ns:
            if isinstance(n, dict):
                if needle in (n.get("a", {}).get("onchange") or ""):
                    return n
                r = walk(n.get("k") or [])
                if r:
                    return r
        return None
    for g in v["groups"]:
        for r in g["rows"]:
            x = walk(r["c"])
            if x:
                return x
    return None


_ON_LOGO = re.compile(r"^setLogo\(this\.files\[0\]\);this\.value=''$")
_ON_SIGN = re.compile(r"^setSign\((\".*\"),this\.files\[0\]\);this\.value=''$")
_ON_CLEAR_LOGO = re.compile(r"^clearLogo\(\)$")
_ON_CLEAR_SIGN = re.compile(r"^clearSign\((\".*\")\)$")


def file_action(on: str) -> tuple[str, str | None] | None:
    """파일 칸 · 삭제 단추의 할 일: ('logo', None) · ('sign', 이름) · ('clear_logo', None) · ('clear_sign', 이름). 모르면 None."""
    if _ON_LOGO.match(on or ""):
        return ("logo", None)
    m = _ON_SIGN.match(on or "")
    if m:
        return ("sign", json.loads(m.group(1)))
    if _ON_CLEAR_LOGO.match(on or ""):
        return ("clear_logo", None)
    m = _ON_CLEAR_SIGN.match(on or "")
    if m:
        return ("clear_sign", json.loads(m.group(1)))
    return None


def ask_text(kind: str, nm) -> tuple[str, str]:
    """삭제 확인 글 (v6 askConfirm 의 title · msg)."""
    if kind == "clear_logo":
        return "로고를 삭제할까요?", "상단 바와 출력물에서 로고가 빠집니다."
    return f"{js_str(nm)} 서명을 삭제할까요?", ""

