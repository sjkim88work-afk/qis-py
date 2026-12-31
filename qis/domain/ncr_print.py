"""NCR 통보서 · 8D 보고서 출력 — v6.1 이 만드는 HTML 을 글자 그대로 만든다.

v6.1: notice/10-ncr-notice.js printNotice, ncr/17f-ncr-save.js print8D, report/07-print.js REPORT_HEAD · REPORT_BAR · reportFrame,
그리고 그 안에서 쓰는 logoHead · ctPrintHTML · vfLotsPrint. 결과가 v6.1 과 같은지는 tests/test_print_golden.py (HTML 글자 비교).
첨부(사진 · 통보서 · 대책서 파일)는 photos(ids) 로 받는다 — v6 photoGetMany 와 같이 id 순서대로, 없는 것은 뺌 (qis/files.py).
PDF 로 바꾸는 일은 화면 쪽 (qis/ui/report_pdf.py).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Callable

from .. import i18n
from . import contain as K
from . import rules as R
from .defect_form import _part_by_no
from .ica import vlot_verdict
from .js import js_round, js_str, js_trim, num, truthy
from .model import Db
from .ncr_actions import contact
from .ncr_form import D8, STOCK_DEF, default_req, desc_tpl_defect, esc_level, fmt_qty_txt, is_sys_basis, ncr_due
from .ncr_list import REQ_TYPES

Photos = Callable[[list], list]

REPORT_HEAD = ("<style>@page{size:A4;margin:11mm}.rbar{position:sticky;top:0;background:#0B4F4D;color:#fff;padding:8px 12px;display:flex;gap:8px;"
               "align-items:center;margin:-24px -24px 16px;font-family:'Malgun Gothic',sans-serif;font-size:13px}.rbar button{font:inherit;padding:5px 12px;"
               "border-radius:5px;border:0;cursor:pointer}.rbar .pp{background:#fff;color:#0B4F4D;font-weight:bold}@media print{.rbar{display:none}}</style></head>")
REPORT_CLOSE = "try{var a=window.pywebview&&window.pywebview.api;if(a&&a.close_report){a.close_report()}else{window.close()}}catch(e){window.close()}"
REPORT_BAR = ('<div class="rbar"><span style="flex:1">인쇄 미리보기 — 인쇄 창에서 ‘대상: PDF로 저장’을 고르면 PDF 파일로 저장됩니다.</span>'
              '<button class="pp" onclick="window.print()">인쇄 / PDF 저장</button><button onclick="' + REPORT_CLOSE + '">닫기</button></div>'
              "<script>window.addEventListener('load',function(){setTimeout(function(){try{window.print()}catch(e){}},400)})</script>")
NOTICE_MARGIN_MM = 8           # 통보서: @page{size:A4;margin:8mm} (REPORT_HEAD 의 @page 는 뺌)
REPORT_MARGIN_MM = 11          # 8D 등: REPORT_HEAD 의 @page{size:A4;margin:11mm}
BLANK_TPL_MSG = "불량 내용 서술이 작성 양식 그대로라 비워서 출력합니다 — NCR 창에서 내용을 쓰세요"
_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}


# ---------------- 영문 병기 (2026-12-29, 사용자 요청 — v6.1 에 없음) ----------------
BILINGUAL = True               # 골든 시험 (v6.1 과 글자 비교) 에서만 끔
LABEL_EN = {                   # 8D 보고서의 항목 이름
    "출력일": "Printed", "협력사": "Supplier", "발행일": "Issue date", "품번": "Part no.", "품명": "Part name", "제목": "Title", "발행 근거": "Basis of issue",
    "대책 요청일": "Request date", "회신 기한 / 회신일": "Reply due / Replied", "유효성 기한": "Verification due", "검증일 / 결과": "Verified / Result",
    "상태": "Status", "담당": "Owner", "발송한 통보서 파일": "Notice files sent", "협력사 대책서 파일": "Supplier report files",
    "D3 봉쇄 기한 / 회신일": "D3 containment due / Replied", "클린 포인트": "Clean point", "특채": "Concession", "협력사 평가 감점": "Supplier penalty",
    "재고 위치": "Stock location", "대상 (EA)": "Target", "선별 (EA)": "Sorted", "불량 (EA)": "Defective", "처리": "Disposition", "완료일": "Completed",
    "검증 LOT": "Verified lot", "입고일": "Received", "검사 (EA)": "Inspected", "판정": "Judgment",
    "D1 팀 구성": "Team", "D2 문제 기술 (5W2H)": "Problem description", "D3 임시조치 (봉쇄)": "Containment action",
    "D4 근본원인 (발생원인 / 유출원인)": "Root cause (occurrence / escape)", "D5 영구대책 선정": "Permanent corrective action",
    "D6 영구대책 실행 및 효과 확인": "Implementation and effect check", "D7 재발방지 (표준화 · FMEA/CP 반영)": "Recurrence prevention (standards · FMEA/CP)",
    "D8 종결 및 팀 치하": "Closure and team recognition",
    "항목": "Item", "배점": "Weight", "평가": "Rating", "점수": "Score", "의견": "Comment", "종합 의견": "Overall comment",
    "발생일": "Occurred", "발생처": "Found at", "부품": "Part", "유형": "Type", "수량": "Qty", "납품일자": "Delivered", "내용": "Description",
    "조사 · 진행 경과": "Investigation and progress", "일자": "Date", "구분": "Category", "불량 사진": "Defect photos",
}
EN_CSS = "th{word-break:keep-all}.en{font-size:9px;font-weight:normal;color:#444}"


@lru_cache(maxsize=1)
def _dict() -> dict[str, str]:
    """정해진 값 (상태 · 판정 · 불량 유형 …) 의 영문 — 화면과 같은 사전. 화면 언어와 상관없이 씀."""
    return json.loads(i18n._dict_path().read_text(encoding="utf-8"))


def _lab(ko: str, sep: str = "<br>") -> str:
    """항목 이름 — 한국어 아래에 작은 영문."""
    return f'{ko}{sep}<span class="en">{LABEL_EN[ko]}</span>' if BILINGUAL else ko


def _val(v) -> str:
    """정해진 값 — 사전에 있으면 '선별 (Sort)'. 사용자가 만든 값이나 쓴 글은 그대로."""
    e = _dict().get(v) if BILINGUAL and isinstance(v, str) else None
    return esc(v) + (f" ({esc(e)})" if e and e != v else "")


def _ths(*names: str) -> str:
    return "<tr>" + "".join(f"<th>{_lab(x)}</th>" for x in names) + "</tr>"


def _ths_ko(*names: str) -> str:
    return "<tr>" + "".join(f"<th>{x}</th>" for x in names) + "</tr>"


def _t(ko: str, en: str) -> str:
    """문장 조각 — 병기할 때만 en 을 씀."""
    return en if BILINGUAL else ko


def esc(v) -> str:
    """v6 esc — String(s ?? '') 의 HTML 글자."""
    return re.sub(r"[&<>\"']", lambda m: _ESC[m.group(0)], "" if v is None else js_str(v))


def nl(v) -> str:
    return esc(v).replace("\n", "<br>")


def _u16(t: str) -> int:
    """JavaScript 글자 길이 (UTF-16)."""
    return len(t.encode("utf-16-le")) // 2


def _s(v) -> str:
    """String(x || '')."""
    return js_str(v) if truthy(v) else ""


def _js_replace(s: str, old: str, new: str) -> str:
    """String.prototype.replace(글자, 글자) — 처음 한 곳만."""
    return s.replace(old, new, 1)


def report_frame(html: str) -> str:
    return _js_replace(_js_replace(html, "</head>", REPORT_HEAD), "<body>", "<body>" + REPORT_BAR)


def _sup(db: Db, sid):
    return next((x for x in db.c["suppliers"] if x.get("id") == sid), None) if truthy(sid) else None


def _defects(db: Db, n: dict) -> list[dict]:
    out = []
    for i in n.get("defectIds") or []:
        d = next((x for x in db.c["defects"] if x.get("id") == i), None)
        if d:
            out.append(d)
    return out


def logo_head(db: Db, en: bool = False) -> str:
    S = db.settings
    if not (truthy(S.get("logo")) or truthy(S.get("company"))):
        return ""
    return ('<div style="display:flex;align-items:center;gap:12px;border-bottom:2px solid #0B4F4D;padding-bottom:8px;margin-bottom:12px">'
            + (f'<img src="{esc(S.get("logo"))}" style="max-height:44px;max-width:180px;object-fit:contain">' if truthy(S.get("logo")) else "")
            + f'<div style="flex:1"><b style="font-size:15px">{esc(S.get("company"))}</b><br><span style="font-size:11px;color:#555">{esc(S.get("dept"))}</span></div>\n'
            f'        <div style="font-size:11px;color:#555">{_lab("출력일", " ") if en else "출력일"} {db.today}</div></div>')


def ct_print_html(rows) -> str:
    r = K.ct_clean(rows)
    if not r:
        return ""
    return ("<table class=\"sm\">" + _ths("재고 위치", "대상 (EA)", "선별 (EA)", "불량 (EA)", "처리", "완료일")
            + "".join(f"<tr><td>{_val(x['loc'])}</td><td>{esc(x['target'])}</td><td>{esc(x['sorted'])}</td><td>{esc(x['ng'])}</td><td>{_val(x['act'])}</td>"
                      f"<td>{esc(x['done'])}</td></tr>" for x in r) + "</table>")


def vf_lots_print(rows, en: bool = True) -> str:
    """en=False: 한국어만 (사내 대책서)."""
    rows = rows if isinstance(rows, list) else []
    if not rows:
        return ""
    return ("<table class=\"sm\">" + (_ths if en else _ths_ko)("검증 LOT", "입고일", "검사 (EA)", "불량 (EA)", "판정")
            + "".join(f"<tr><td>{esc(r.get('lot'))}</td><td>{esc(r.get('date'))}</td><td>{esc(r.get('insp'))}</td><td>{esc(r.get('ng'))}</td>"
                      f"<td>{_val(vlot_verdict(r)) if en else esc(vlot_verdict(r))}</td></tr>" for r in rows) + "</table>")


# ---------------- 부적합 통보서 (printNotice) ----------------
NOTICE_CSS = """  @page{size:A4;margin:8mm}
  *{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  body{margin:0;font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:10pt;color:#000}
  @media screen{body{margin:24px;background:#e9ebef}.pg{background:#fff;box-shadow:0 2px 10px rgba(0,0,0,.2)}}
  .pg{width:194mm;height:280mm;margin:0 auto;border:2px solid #000;display:flex;flex-direction:column;overflow:hidden}
  table{border-collapse:collapse;width:100%;table-layout:fixed}td{padding:0 6px;vertical-align:middle}
  .hd td{border-bottom:1.5px solid #000;height:20mm}.hd .lg{width:31%;border-right:1px solid #000;text-align:center}.hd .lg img{max-width:100%;max-height:17mm;object-fit:contain}
  .hd .tt{text-align:center;padding:0 2px}.hd .en{color:#e8141b;font-size:12.5pt;font-weight:bold;white-space:nowrap}.hd .ko{font-size:13pt;font-weight:bold;letter-spacing:6px;margin-top:6px}
  .hd .dt{width:21%;border-left:1px solid #000;white-space:nowrap;font-size:9.5pt}.hd .dt span{margin-left:10px}
  .inf td{height:7mm;border-bottom:1px solid #9a9a9a;font-size:10pt;white-space:nowrap;overflow:hidden}.inf .k{width:17%}.inf .v{width:33%}.inf .k2{width:14%}.inf .v2{width:36%}.inf .mid{border-right:1px solid #000}.inf .nm{font-size:9pt;overflow:visible}
  .inf tr:last-child td{border-bottom:1px solid #000}
  .sg{height:6mm;vertical-align:middle;margin:0 1mm 0 1px;max-width:12mm;object-fit:contain}
  .mn th{background:#bfbfbf;font-weight:normal;height:11mm;border:1px solid #fff;border-top:0;border-left:0;font-size:10pt;line-height:1.25}
  .mn td{height:14mm;text-align:center;border-right:1px solid #ccc;border-bottom:1.5px solid #000;font-size:10.5pt;line-height:1.3}
  .mn .cl{max-height:22mm;overflow:hidden}.mn .cl.sm{font-size:8.5pt;line-height:1.25}
  .mn .no{color:#e8141b;text-decoration:underline}.mn .q,.mn .ac{color:#e8141b}.mn .sp{color:#1f2fe0}
  .dd{flex:1;min-height:0;display:flex;flex-direction:column;padding:2mm 1.5mm 2mm;border-bottom:1.5px solid #000}
  .dd .t{font-weight:bold;text-decoration:underline;font-size:10.5pt;margin-bottom:1.5mm}
  .dd .ds{font-size:9.5pt;line-height:1.5;margin:0 0 2mm;padding:0 1mm;white-space:normal;max-height:40mm;overflow:hidden}
  .ph{flex:1;min-height:0;display:grid;grid-template-columns:repeat(%COLS%,1fr);grid-auto-rows:minmax(0,1fr);gap:2mm}
  .ph figure{margin:0;min-height:0;display:flex;flex-direction:column}.ph img{flex:1;min-height:0;width:100%;object-fit:contain;object-position:center top}
  .ph figcaption{font-size:8pt;text-align:center;color:#333}
  .nop{flex:1;display:flex;align-items:center;justify-content:center;color:#888;border:1px dashed #bbb}
  .iv td{border:1px solid #000;height:9mm;text-align:center}.iv tr:first-child td{border-top:0}.iv td:first-child{border-left:0}.iv td:last-child{border-right:0}
  .iv .sit{text-align:left;width:31%;vertical-align:middle;line-height:1.35}.iv .dg{position:relative;padding:0}.iv .dg svg{position:absolute;inset:0;width:100%;height:100%}
  .iv .blu{color:#1f2fe0}.iv .red{color:#e8141b}
  .rm td{border-top:1.5px solid #000;height:17mm}.rm .k{width:11%;font-size:10pt;line-height:1.25;padding:0 6px;border-right:1px solid #000;white-space:nowrap;text-align:center}.rm .v{color:#e8141b;font-size:11pt;line-height:1.55;padding:2mm 6px}
  .cq td{border-top:1px solid #000;height:20mm}.cq .k{width:42%;border-right:1px solid #000;line-height:1.4;font-size:9.5pt;white-space:normal;word-break:keep-all;overflow-wrap:anywhere;padding:1.5mm 6px}.cq .v{font-size:9pt;color:#333;line-height:1.5}
  """


NOTICE_EN_CSS = "  .rl{display:inline-block;font-size:6.5pt;line-height:1.1;text-align:center;vertical-align:middle}.hd .dt{line-height:1.4}\n  "
ROLE_EN = {"작성": "Prepared", "승인": "Approved"}
WATCH_KO = "2. 다음 입고 LOT에서 재발 여부 확인 예정"
WATCH_EN = "2. We will check the next received lots for recurrence (다음 입고 LOT에서 재발 여부 확인 예정)"


def notice_html(db: Db, nid: str, photos: Photos) -> dict | None:
    """돌려줌: {html, fname, toast} — v6 printNotice 가 reportShow 에 넘기는 것과 같음. 없는 NCR 이면 None."""
    n0 = next((x for x in db.c["ncrs"] if x.get("id") == nid), None)
    if not n0:
        return None
    blank = js_trim(_s(n0.get("defectDesc"))) == js_trim(desc_tpl_defect())
    n = {**n0, "defectDesc": ""} if blank else n0
    S = db.settings
    sp = _sup(db, n.get("supplierId"))
    part = _part_by_no(db, n.get("partNo")) if "partNo" in n else None
    ds = _defects(db, n)
    excl = set(n.get("photoExcl") or [])
    try:
        phs = [p for p in photos([x for d in ds for x in (d.get("photos") or [])]) if p.get("id") not in excl][:9]
    except OSError:                    # 서버에서 받지 못함 — 사진 · 첨부가 빠진 출력을 만들지 않음
        raise
    except Exception:
        phs = []
    att = contact(db, n) if sp else None
    due = ncr_due(db, n)
    remark = js_trim(_s(n.get("requirements"))) or default_req(n.get("reqType") or REQ_TYPES[0], due, n.get("far"), n.get("siteAudit") == "요청", esc_level(ds))
    if BILINGUAL:
        remark = remark.replace(WATCH_KO, WATCH_EN)          # 자동으로 넣는 글 중 한국어로만 된 줄 (이미 저장된 NCR 도 출력할 때 병기)
    project = n.get("project") or n.get("model") or (part or {}).get("model") or (ds[0].get("model") if ds else None) or ""
    stock = n.get("stock") if truthy(n.get("stock")) and len(n["stock"]) else [{"loc": x} for x in STOCK_DEF]
    inv = []
    for r in stock:
        st = r["stocked"] if r.get("stocked") is not None else (r["qty"] if r.get("qty") is not None else "")
        x = {"loc": r.get("loc") or "", "st": st, "ng": r["ng"] if r.get("ng") is not None else ""}
        if truthy(x["loc"]) or truthy(x["st"]) or truthy(x["ng"]):
            inv.append(x)
    sg = S.get("signs") or {}

    def signer(role, name):
        lab = f'<span class="rl">{ROLE_EN[role]}<br>({role})</span>' if BILINGUAL else role
        return f"{lab} {esc(name)}" + (f'<img class="sg" src="{sg[name]}">' if truthy(sg.get(name)) else "") if truthy(name) else ""

    def v(x):
        return f": {x or ''}"
    L = [("Company", esc((sp or {}).get("name"))), ("Department", esc(n.get("supDept") or "Quality")),
         ("Name", esc(n.get("supAttn") or (att or {}).get("name") or "")), ("Date Issued", esc(n.get("issueDate"))),
         ("Incoming Date", esc(n.get("recvDate"))), ("Lot. No.", esc(n.get("lotNo"))), ("Lot. Size.", esc(fmt_qty_txt(n.get("lotQty"))))]
    Rr = [("Company", esc(S.get("company"))), ("Department", esc(S.get("dept") or "Quality")),
          ("Name", f"{signer('작성', n.get('owner'))}&nbsp;&nbsp;{signer('승인', S.get('approver'))}"), ("Project", esc(project)),
          ("Part Name", esc(n.get("partName"))), ("Part No.", esc(n.get("partNo"))), ("", "")]
    cols = 1 if len(phs) <= 1 else 2 if len(phs) == 2 else 3
    desc = js_trim(_s(n.get("defectDesc")))
    spec, act = _s(n.get("spec")), _s(n.get("actual") or n.get("title"))
    basis = n.get("basis")
    rt = n.get("reqType")
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{esc(n.get("no"))} Non-conformance Report</title><style>\n'
            + NOTICE_CSS.replace("%COLS%", str(cols)) + (NOTICE_EN_CSS if BILINGUAL else "") + '</style></head><body><div class="pg">\n'
            + '  <table class="hd"><tr><td class="lg">' + (f'<img src="{S["logo"]}">' if truthy(S.get("logo")) else f'<b style="font-size:15pt">{esc(S.get("company"))}</b>')
            + '</td>\n    <td class="tt"><div class="en">Non-conformance Report (External)</div><div class="ko">부적합 통보서</div></td>\n'
            f'    <td class="dt">{_t("발행일:", "Issue Date<br>(발행일) :")}<span>{esc(n.get("issueDate"))}</span></td></tr></table>\n'
            '  <table class="inf"><colgroup><col style="width:17%"><col style="width:33%"><col style="width:14%"><col style="width:36%"></colgroup>'
            + "".join(f'<tr><td class="k">{l[0]}</td><td class="v mid">{v(l[1]) if l[0] else ""}</td><td class="k k2">{Rr[k][0]}</td>\n'
                      f'        <td class="v v2{" nm" if Rr[k][0] == "Name" else ""}">{v(Rr[k][1]) if Rr[k][0] else ""}</td></tr>' for k, l in enumerate(L))
            + '</table>\n'
            "  <table class=\"mn\"><tr><th>NCR No.<br>(부적합 통지 번호)</th><th>Defect Q'ty / Sample Size</th><th>Specification<br>(도면사양)</th><th>Actual<br>(실 제)</th></tr>\n"
            f'    <tr><td class="no">{esc(n.get("no"))}</td><td class="q">{esc(n.get("defectQtyText") or "")}</td><td class="sp"><div class="cl'
            f'{" sm" if _u16(spec) > 40 else ""}">{nl(n.get("spec")) or "Specification<br>(도면사양)"}</div></td><td class="ac"><div class="cl'
            f'{" sm" if _u16(act) > 40 else ""}">{nl(n.get("actual") or n.get("title"))}</div></td></tr></table>\n'
            '  <div class="dd"><div class="t">Defect Description'
            + (" — Process Audit Finding (공정 감사 지적)" if basis == "공정 감사" else " — PPM Target Exceeded (PPM 목표 초과)" if basis == "PPM 초과" else "")
            + "</div>" + (f'<div class="ds">{nl(desc)}</div>' if desc else "") + "\n    "
            + (('<div class="ph">' + "".join(f'<figure><img src="{p.get("data")}">'
                                             + (f"<figcaption>{esc(p.get('caption'))}</figcaption>" if truthy(p.get("caption")) else "") + "</figure>" for p in phs)
                + "</div>") if phs else
               ("" if (desc or is_sys_basis(n)) else '<div class="nop">(' + _t("", "No photo / ") + '사진 없음 — 불량 기록에 사진을 첨부하면 이 영역에 들어갑니다)</div>'))
            + "</div>\n"
            f'  <table class="iv"><tr><td class="sit" rowspan="{len(inv) + 2}">Supplied part Situation<br>(공급품 현황) :'
            + (f'<div style="margin-top:2mm;font-size:9pt">{nl(n.get("supplySit"))}</div>' if truthy(n.get("supplySit")) else "")
            + '</td><td colspan="3">Inventory Check<br>재 고 현 황</td></tr>\n'
            '    <tr><td class="dg"><svg preserveAspectRatio="none" viewBox="0 0 100 100"><line x1="0" y1="0" x2="100" y2="100" stroke="#000" stroke-width="1" vector-effect="non-scaling-stroke"/></svg></td>\n'
            '      <td>Quantity Stocked<br>(재고보유수량)</td><td>Check Quality<br>(확인된 불량수량)</td></tr>\n    '
            + "".join(f'<tr><td>{esc(r["loc"])}</td><td class="blu">{esc(r["st"]) or "-"}</td><td class="red">{esc(r["ng"]) or "-"}</td></tr>' for r in inv)
            + "</table>\n"
            f'  <table class="rm"><tr><td class="k">Remark</td><td class="v">{nl(remark)}</td></tr></table>\n'
            f'  <table class="cq"><tr><td class="k">Contact SQE ( {esc(n.get("owner") or "")} )<br>'
            + ("Corrective action report must be filed<br>(간이 대책서 작성)" if rt == "간이 대책서" else
               "For information only<br>(단순 통보 · 회신 불요)" if rt == "단순 통보" else "8-D report must be filed<br>(8-D 보고서와 병력 작성)")
            + '</td><td class="v">'
            + "<br>".join(x for x in (truthy(S.get("issuerPhone")) and "Tel. " + esc(S.get("issuerPhone")),
                                      truthy(S.get("issuerEmail")) and "E-mail. " + esc(S.get("issuerEmail"))) if x)
            + "</td></tr></table>\n  </div></body></html>")
    html = _js_replace(html, "</head>", re.sub(r"@page\{[^}]*\}", "", REPORT_HEAD, count=1))
    html = _js_replace(html, "<body>", "<body>" + REPORT_BAR)
    return {"html": html, "fname": f"NCR_{js_str(n.get('no'))}.html", "toast": BLANK_TPL_MSG if blank else "", "margin_mm": NOTICE_MARGIN_MM}


# ---------------- 8D 보고서 (print8D) ----------------
EIGHTD_CSS = ("body{font-family:'Malgun Gothic',sans-serif;font-size:12px;margin:24px;color:#111}table{width:100%;border-collapse:collapse;margin-bottom:12px}"
              "td,th{border:1px solid #555;padding:6px;vertical-align:top}th{background:#eef1f5;width:17%;text-align:left}h1{font-size:18px;margin:0 0 12px}"
              ".sm td,.sm th{font-size:11px;width:auto}.pg{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.pg figure{margin:0;border:1px solid #999;"
              "padding:4px;break-inside:avoid}.pg img{width:100%;max-height:220px;object-fit:contain}.pg figcaption{font-size:11px;text-align:center;margin-top:3px}")


def _eval_tables(db: Db, n: dict) -> str:
    evs = n.get("evals") or []
    out = []
    for i, e in enumerate(evs):
        if not R.eval_done(e):
            continue
        rows = []
        for it in R.ev_items(e):
            v = e["sc"][it["k"]]
            lv = next((x for x in R.EV_LV if x[0] == v), ("", "", ""))
            cm = e.get("cm") if isinstance(e.get("cm"), dict) else {}
            rows.append(f"<tr><td>{_val_t(it['t'])}</td><td>{it['w']}</td><td>{_val(lv[2])}</td><td>{_round_js(v, it['w'])}</td><td>{esc(cm.get(it['k']))}</td></tr>")
        out.append('<table class="sm" style="break-inside:avoid"><tr>\n'
                   f'        <th colspan="5" style="background:#dde4ef">{_t(f"대책서 평가 {i + 1}차", f"대책서 평가 {i + 1}차 (Evaluation, round {i + 1})")} — {esc(e.get("date"))} · {_t("평가자", "평가자 (By)")} {esc(e.get("by"))} · '
                   f'<b>{R.eval_score(e)}{_t("점", "점 (pt)")} / {_val(R.eval_verdict(db, e))}</b></th></tr>\n'
                   "    " + _ths("항목", "배점", "평가", "점수", "의견") + "\n    "
                   + "".join(rows) + "\n    "
                   + (f'<tr><th>{_lab("종합 의견")}</th><td colspan="4">{esc(e.get("note"))}</td></tr>' if truthy(e.get("note")) else "") + "</table>")
    return "".join(out)


def _val_t(ko: str) -> str:
    """평가 항목 — 'D4 근본원인' 아래에 작은 영문 (번호는 한 번만)."""
    e = _dict().get(ko) if BILINGUAL else None
    return ko + (f'<br><span class="en">{esc(re.sub("^D[1-8] ", "", e))}</span>' if e else "")


def _round_js(v, w) -> str:
    return js_str(js_round(v * w)) if isinstance(v, (int, float)) and not isinstance(v, bool) else "NaN"


def eightd_html(db: Db, nid: str, photos: Photos) -> dict | None:
    n = next((x for x in db.c["ncrs"] if x.get("id") == nid), None)
    if not n:
        return None
    ds = _defects(db, n)
    try:
        phs = photos([x for d in ds for x in (d.get("photos") or [])])
    except OSError:                    # 서버에서 받지 못함 — 사진 · 첨부가 빠진 출력을 만들지 않음
        raise
    except Exception:
        phs = []
    try:
        rds = photos(n.get("replyDocs") or [])
        nds = photos(n.get("noticeDocs") or [])
    except OSError:                    # 서버에서 받지 못함 — 사진 · 첨부가 빠진 출력을 만들지 않음
        raise
    except Exception:
        rds, nds = [], []
    sp = _sup(db, n.get("supplierId"))
    basis = n.get("basis")
    rej = R.ncr_rejects(db, n)
    pen = n.get("penalty", ...)
    logs = sorted([*(n.get("logs") or []), *({**lg, "dd": d} for d in ds for lg in (d.get("logs") or []))], key=lambda x: x.get("date") or "")
    body = (f'{logo_head(db, en=True)}<h1>8D Report — {esc(n.get("no"))}</h1>\n'
            f'  <table><tr><th>{_lab("협력사")}</th><td>{esc((sp or {}).get("name") or "")}</td><th>{_lab("발행일")}</th><td>{esc(n.get("issueDate"))}</td></tr>\n'
            f'  <tr><th>{_lab("품번")}</th><td>{esc(n.get("partNo"))}</td><th>{_lab("품명")}</th><td>{esc(n.get("partName"))}</td></tr>\n'
            f'  <tr><th>{_lab("제목")}</th><td colspan="3">{esc(n.get("title"))}</td></tr>'
            + (f'<tr><th>{_lab("발행 근거")}</th><td colspan="3">{_val("공정 감사")} — {esc(n.get("auditDate"))} {_val(n.get("auditType"))} {esc(n.get("auditRef"))}'
               + ("<br>" + esc(n.get("finding")) if truthy(n.get("finding")) else "") + "</td></tr>" if basis == "공정 감사" else "")
            + (f'<tr><th>{_lab("발행 근거")}</th><td colspan="3">{_t("PPM 초과", "PPM 초과 (PPM target exceeded)")} — {esc(n.get("ppmFrom"))}~{esc(n.get("ppmTo"))} {_t("실적", "실적 (Actual)")} {esc(n.get("ppmVal"))} PPM / {_t("목표", "목표 (Target)")} '
               f'{esc(n.get("ppmTarget"))} PPM</td></tr>' if basis == "PPM 초과" else "")
            + (f'<tr><th>{_lab("발행 근거")}</th><td colspan="3">{_val("기타")}</td></tr>' if basis == "기타" else "") + "\n"
            f'  <tr><th>{_lab("대책 요청일")}</th><td>{esc(n.get("requestDate"))}</td><th>{_lab("회신 기한 / 회신일")}</th><td>{esc(n.get("dueDate"))} / {esc(n.get("replyDate"))}</td></tr>\n'
            f'  <tr><th>{_lab("유효성 기한")}</th><td>{esc(n.get("verifyDue"))}</td><th>{_lab("검증일 / 결과")}</th><td>{esc(n.get("verifyDate"))} / {_val(n.get("verifyResult"))}</td></tr>\n'
            f'  <tr><th>{_lab("상태")}</th><td>{_val(R.ncr_label(n))}{f" · 보완요청·반려 {rej}회" + _t("", f" (Revision requested · rejected: {rej})") if rej else ""}</td><th>{_lab("담당")}</th><td>{esc(n.get("owner"))}</td></tr>'
            + (f'<tr><th>{_lab("발송한 통보서 파일")}</th><td colspan="3">{" · ".join(esc(r.get("name")) for r in nds)}</td></tr>' if nds else "")
            + (f'<tr><th>{_lab("협력사 대책서 파일")}</th><td colspan="3">{" · ".join(esc(r.get("name")) for r in rds)}</td></tr>' if rds else "")
            + (f'<tr><th>{_lab("D3 봉쇄 기한 / 회신일")}</th><td>{esc(n.get("d3Due"))} / {esc(n.get("d3Date"))}</td><th>{_lab("클린 포인트")}</th><td>{esc(n.get("cleanPoint"))}'
               + ("<br>" + esc(n.get("cleanMark")) if truthy(n.get("cleanMark")) else "") + "</td></tr>" if n.get("reqType") != "단순 통보" else "")
            + (f'<tr><th>{_lab("특채")}</th><td colspan="3">{_val(n.get("concession"))}'
               + (f' · 첨부 문서 {len(n["concDocs"])}건' + _t("", f' (Attached: {len(n["concDocs"])})') if len(n.get("concDocs") or []) else "") + "</td></tr>"
               if truthy(n.get("concession")) and n.get("concession") != "없음" else "")
            + (f'<tr><th>{_lab("협력사 평가 감점")}</th><td colspan="3">{esc(pen)}{_t("점", "점 (pt)")}</td></tr>' if pen is not ... and pen != "" else "")
            + "</table>" + ct_print_html(n.get("contain")) + vf_lots_print(n.get("vlots")) + "\n"
            "  <table>" + "".join(f'<tr><th>{_lab(lab)}</th><td style="height:48px">{nl(n.get(k))}</td></tr>' for k, lab in D8) + "</table>\n  "
            + _eval_tables(db, n) + "\n  "
            + ((f'<table class="sm"><tr><th>{_lab("발생일")}</th><th>{_lab("발생처")}</th><th>{_lab("부품")}</th><th>{_lab("유형")}</th><th>{_lab("수량")}</th><th>{_lab("납품일자")}</th><th>{_lab("내용")}</th></tr>'
                + "".join(f'<tr><td>{esc(d.get("date"))}</td><td>{_val(d.get("source"))}</td><td>{esc(d.get("partNo"))} {esc(d.get("partName"))}</td>\n'
                          f'                <td>{_val(d.get("type"))}</td><td>{js_str(num(d.get("qty")))}</td><td>{esc(d.get("delivDate") or d.get("lot"))}</td>'
                          f'<td>{nl(d.get("desc"))}</td></tr>' for d in ds) + "</table>") if ds else "")
            + "\n  "
            + (('<table class="sm"><tr><th colspan="3" style="background:#dde4ef">' + _lab("조사 · 진행 경과", " ") + f'</th></tr><tr><th>{_lab("일자")}</th><th>{_lab("구분")}</th><th>{_lab("내용")}</th></tr>'
                + "".join(f'<tr><td style="white-space:nowrap">{esc(lg.get("date"))}</td><td style="white-space:nowrap">{_val(lg.get("kind"))}</td>'
                          f'<td>{nl(lg.get("text"))}</td></tr>' for lg in logs) + "</table>") if logs else "")
            + "\n  "
            + (('<h3 style="font-size:14px">' + _lab("불량 사진", " ") + '</h3><div class="pg">'
                + "".join(_fig(ds, p) for p in phs) + "</div>") if phs else "")
            + "\n  </body></html>")
    html = report_frame(f'<!doctype html><html><head><meta charset="utf-8"><title>{esc(n.get("no"))} 8D</title><style>{EIGHTD_CSS}{EN_CSS if BILINGUAL else ""}</style></head><body>\n  ' + body)
    return {"html": html, "fname": f"8D_{js_str(n.get('no'))}.html", "toast": "", "margin_mm": REPORT_MARGIN_MM}


def _fig(ds: list[dict], p: dict) -> str:
    d = next((x for x in ds if x.get("id") == p.get("defectId")), None) or {}
    return (f'<figure><img src="{p.get("data")}"><figcaption>{esc(d.get("date") or "")} {esc(d.get("partName") or d.get("partNo") or "")}'
            + (" · " + esc(p.get("caption")) if truthy(p.get("caption")) else "") + "</figcaption></figure>")
