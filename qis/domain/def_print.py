"""불량에서 뽑는 출력 — FAR 요청서 (협력사로 보냄) · 사내 대책서. v6.1 이 만드는 HTML 을 글자 그대로 만든다.

v6.1: defect/15d-ica.js printFar · printIca. 결과가 v6.1 과 같은지는 tests/test_def_print_golden.py (HTML 글자 비교).
FAR 요청서는 협력사로 보내므로 한글 · 영문 병기 (사용자 요청 2026-12-30, v6.1 에 없음 — NCR 통보서처럼 ncr_print.BILINGUAL 로 켬, 골든 시험에서만 끔).
사용자가 쓴 글 (불량 현상 · 조치 메모 · 품명) 은 옮기지 않고 그대로. 사내 대책서는 한국어만.
첨부는 photos(ids) 로 받음 (ncr_print.py 와 같음). PDF 로 바꾸는 일은 화면 쪽 (qis/ui/pages/ncr_print.py save_report).
"""
from __future__ import annotations

import re

from . import contain as K
from . import ncr_print as NP
from . import rules as R
from .far import rounds
from .js import add_biz, js_str, locale_num, num, or_, truthy
from .master import primary_of
from .model import Db
from .ncr_form import D8, lot_of
from .ncr_print import REPORT_MARGIN_MM, Photos, _sup, _t, _val, esc, logo_head, nl, report_frame, vf_lots_print
from .progress import def_label

FAR_PH_MAX = 6          # FAR 요청서에 들어가는 사진 수
ICA_PH_MAX = 4
SIMPLE = {"d4": "원인 (발생 · 유출)", "d5": "대책 내용", "d6": "적용일 · 효과 확인"}
FAR_EN = {                     # FAR 요청서의 항목 이름
    "수신": "To", "발신": "From", "요청일": "Request date", "회신 기한": "Reply due", "발생일 / 발생처": "Occurred / Found at",
    "발견 품목 (완성품)": "Affected product", "대상 부품 (추정)": "Suspected part", "불량 유형 / 수량": "Defect type / Qty", "LOT / 납품일자": "Lot / Delivery date",
    "불량 현상": "Defect description", "당사 임시조치": "Containment at our site", "요청 목적": "Purpose of request", "요청 분석 항목": "Requested analysis",
    "불량 샘플": "Defect samples", "요청 사항": "Requests", "불량 사진": "Defect photos",
}
# b:has(+.pg) = '불량 사진' 제목 — 사진이 다음 쪽으로 넘어가면 제목도 함께 (제목만 앞 쪽 끝에 남던 것)
FAR_RE_EN = {"재요청 사유": "Reason for re-request", "지난 회신": "Previous reply"}       # 재요청서에만 나오는 이름
FAR_EN_CSS = "b:has(+.pg){display:block;break-after:avoid;margin-bottom:4px}th,td{padding:4px 8px}.req{margin:6px 0}.sig{margin-top:8px}th{word-break:keep-all}.en{font-size:10px;font-weight:normal;color:#444}.req .en,.ntc .en{display:block}.ntc .en{color:#7a1414}"
_SUM = [("대상 ", "대상 (Target) "), ("선별 ", "선별 (Sorted) "), ("불량 ", "불량 (NG) "), ("남음 ", "남음 (Left) ")]
FAR_CSS = """
  body{font-family:'Malgun Gothic',sans-serif;font-size:12px;margin:24px;color:#111}h1{font-size:19px;margin:6px 0 2px;text-align:center;letter-spacing:2px}
  .sub{text-align:center;color:#555;margin-bottom:14px}table{width:100%;border-collapse:collapse;margin-bottom:12px}th,td{border:1px solid #555;padding:6px 8px;vertical-align:top;text-align:left}
  th{background:#eef1f6;width:22%;font-weight:600}.two td{width:28%}.req li{margin:4px 0;line-height:1.5}.ntc{border:1.5px solid #b42318;color:#7a1414;padding:8px 10px;margin:10px 0;line-height:1.5}
  .pg{display:grid;grid-template-columns:1fr 1fr;gap:8px}.pg figure{margin:0;border:1px solid #ccc;padding:4px;break-inside:avoid}.pg img{width:100%;max-height:62mm;object-fit:contain}.pg figcaption{font-size:10.5px;color:#444;text-align:center}
  .sig{margin-top:18px;display:flex;justify-content:space-between;color:#333}"""
ICA_CSS = ("body{font-family:'Malgun Gothic',sans-serif;font-size:12px;margin:24px;color:#111}table{width:100%;border-collapse:collapse;margin-bottom:12px}"
           "td,th{border:1px solid #555;padding:6px;vertical-align:top;text-align:left}th{background:#eef1f6;width:20%}h1{font-size:18px;margin:6px 0 10px}"
           ".pg{display:grid;grid-template-columns:1fr 1fr;gap:8px}.pg img{width:100%;max-height:60mm;object-fit:contain}figure{margin:0}")


def inv_photo_ids(d: dict) -> list:
    """불량 사진 + 취소되지 않은 진행 기록의 사진 (겹치면 한 번) — v6 invPhotoIds.
    FAR 로 주고받은 메일의 첨부 (x.far) 는 뺌 — 협력사가 보낸 그림이 요청서에 저절로 들어가지 않게."""
    return list(dict.fromkeys([*(d.get("photos") or []),
                               *(p for x in (d.get("logs") or []) if not truthy(x.get("void")) and not truthy(x.get("far")) for p in (x.get("photos") or []))]))


def _get(photos: Photos, ids: list, n: int) -> list:
    try:
        return photos(ids)[:n]
    except OSError:                    # 서버에서 받지 못함 — 사진이 빠진 출력을 만들지 않음
        raise
    except Exception:
        return []


def _j(*parts) -> str:
    return " · ".join(js_str(x) for x in parts if truthy(x))


def _lab(ko: str, sep: str = "<br>") -> str:
    return ko + _t("", f'{sep}<span class="en">{FAR_EN.get(ko) or FAR_RE_EN[ko]}</span>')


def _two(ko: str, en: str) -> str:
    """요청 문장: 한국어 아래에 영문 한 줄."""
    return ko + _t("", f'<span class="en">{en}</span>')


def _contain(db: Db, d: dict) -> str:
    """임시조치: 표 요약 줄의 이름만 병기하고 메모는 그대로."""
    t = K.def_contain_text(db, d)
    head = K.ct_sum_text(K.def_contain(db, d)["rows"])
    if not NP.BILINGUAL or not head:
        return t
    en = head
    for a, b in _SUM:
        en = en.replace(a, b)
    return en + t[len(head):]


def _last_reply(r: dict) -> str:
    """재요청서의 '지난 회신' — 회신일과 협력사가 회신한 요약. 당사 검토 의견 · 비고는 넣지 않음 (내부용)."""
    if not truthy(r.get("recv")):
        return _t("회신 없음", "회신 없음 (No reply)") + f" · {esc(r.get('due'))}"
    return esc(r["recv"]) + (f"<br>{nl(r['result'])}" if truthy(r.get("result")) else "")


def far_html(db: Db, did: str, photos: Photos) -> dict | None:
    """FAR 요청서. 돌려줌: {html, fname, margin_mm}. 없는 불량이면 None."""
    d = db.by_id("defects", did)
    if not d:
        return None
    S = db.settings
    iv = d["inv"] if truthy(d.get("inv")) else {}
    sp = _sup(db, d.get("supplierId"))
    att = primary_of(sp) if sp else None
    excl = set(iv.get("photoExcl") or [])
    phs = _get(photos, [i for i in inv_photo_ids(d) if i not in excl], FAR_PH_MAX)
    due = or_(iv.get("farDue"), add_biz(or_(iv.get("farReq"), db.today), or_(num(S.get("farDays")), 5)))

    rds = rounds(iv)
    again = len(rds) - 1                  # 재요청 횟수 (v6.1 에 없음 — far.rounds). 있으면 재요청서로 나옴
    asked = rds[-1]["req"] if again else iv.get("farReq")

    def row(k, v):
        return f"<tr><th>{_lab(k)}</th><td>{v or '-'}</td></tr>"
    fg = truthy(d.get("fgNo")) or truthy(d.get("fgName"))
    fgq = d.get("fgQty")
    part = truthy(d.get("partNo")) or truthy(d.get("partName"))
    sample = _j(iv.get("sample"), _t("발송 ", "발송 (Shipped) ") + js_str(iv["farShipDate"]) if truthy(iv.get("farShipDate")) else "", iv.get("farShipRef"))
    html = report_frame(
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>FAR 요청 — {esc(def_label(d))}</title><style>{FAR_CSS}{_t("", FAR_EN_CSS)}</style></head><body>\n'
        f'  {logo_head(db, en=True)}<h1>불량 원인 분석 {"재요청서" if again else "요청서"}</h1><div class="sub">Failure Analysis Report (FAR) {f"Re-request No. {again}" if again else "Request"}</div>\n'
        f'  <table class="two"><tr><th>{_lab("수신")}</th><td>{esc(or_((sp or {}).get("name"), "-"))}{" · " + esc(att.get("name")) if att else ""}</td>\n'
        f'    <th>{_lab("발신")}</th><td>{esc(S.get("company"))} {esc(S.get("dept"))} · {esc(or_(d.get("owner"), ""))}</td></tr>\n'
        f'  <tr><th>{_lab("요청일")}</th><td>{esc(or_(asked, db.today))}</td><th>{_lab("회신 기한")}</th><td><b style="color:#b42318">{esc(due)}</b></td></tr></table>\n'
        + (f'  <table>{row("재요청 사유", nl(rds[-1]["why"]))}{row("지난 회신", _last_reply(rds[-2]))}</table>\n' if again else "") +
        f'  <table>{row("발생일 / 발생처", f"{esc(d.get("date"))} / {_val(d.get("source"))}")}\n  '
        + (row("발견 품목 (완성품)", f"{esc(d.get('fgNo'))} {esc(d.get('fgName'))}" + (f" · {locale_num(num(fgq))} EA" if fgq not in ("", None) else "")) if fg else "")
        + f'\n  {row("대상 부품 (추정)", f"{esc(d.get("partNo"))} {esc(d.get("partName"))}" if part else _t("조사 중", "조사 중 (Under investigation)"))}\n  '
        + row("불량 유형 / 수량", f"{_val(d.get('type'))} / {locale_num(num(d.get('qty')))} EA"
              + (f" (로트 {locale_num(num(d['inspQty']))} EA 중" + _t(")", f" · of {locale_num(num(d['inspQty']))} EA lot)") if truthy(d.get("inspQty")) else ""))
        + f'\n  {row("LOT / 납품일자", esc(lot_of(d)))}\n  {row("불량 현상", nl(d.get("desc")))}\n  {row("당사 임시조치", nl(_contain(db, d)))}\n  '
        + (row("요청 목적", _val(iv["farPurpose"])) if truthy(iv.get("farPurpose")) else "") + "\n  "
        + (row("요청 분석 항목", " / ".join(_val(x) for x in iv["farItems"])) if truthy(iv.get("farItems")) and len(iv["farItems"]) else "") + "\n  "
        + (row("불량 샘플", esc(sample)) if sample else "")
        + f'</table>\n  <b>{_lab("요청 사항", " ")}</b><ol class="req">\n'
        + "    <li>" + _two(f"불량 원인 분석 보고서(FAR)를 <b>{esc(due)}</b>까지 회신 바랍니다 — 발생 원인 · 유출 원인, 분석 근거(측정 데이터 · 시험 결과 · 사진) 포함.",
                           f"Please send the failure analysis report (FAR) by <b>{esc(due)}</b>. Include the occurrence cause, the escape cause and the evidence "
                           "(measurement data, test results, photos).") + "</li>\n"
        + "    <li>" + _two("동일 LOT 및 의심 LOT의 재고(사내 · 운송 중)를 즉시 확인 · 격리하고 결과를 함께 회신 바랍니다.",
                           "Check and isolate the stock of the same lot and suspected lots at once (in-house and in transit), and include the result in your reply.") + "</li>\n"
        + "    <li>" + _two("분석 방법 · 조건과 측정 데이터 원본을 첨부하고, 분석 후 시료 반환 여부를 알려 주시기 바랍니다.",
                           "Attach the analysis method, the conditions and the original measurement data, and tell us if you will return the samples after the analysis.") + "</li>\n"
        + "    <li>" + _two("분석 결과 귀사 부품의 문제로 확인될 경우, 별도 부적합 통보(NCR)에 따라 대책서를 요청드립니다.",
                           "If the analysis confirms a problem in your part, we will request a corrective action report through a separate NCR.") + "</li></ol>\n  "
        + ('<div class="ntc">' + _two(
            "※ 본 건의 원인이 귀사 부품으로 확인될 경우, 선별 · 재작업 · 폐기 · 물류 등 당사에 발생한 비용을 청구할 수 있음을 알려드립니다. "
            "비용 내역은 원인 확정 후 별도 통보드립니다.",
            "If the cause is confirmed to be your part, we may charge you for the costs incurred at our site, such as sorting, rework, scrap and logistics. "
            "We will send the cost details separately after the cause is confirmed.") + "</div>" if truthy(iv.get("costNotice")) else "") + "\n  "
        + (f'<b>{_lab("불량 사진", " ")}</b><div class="pg">' + "".join(
            f'<figure><img src="{p.get("data")}">' + (f"<figcaption>{esc(p.get('caption'))}</figcaption>" if truthy(p.get("caption")) else "") + "</figure>"
            for p in phs) + "</div>" if phs else "")
        + f'\n  <div class="sig"><span>{esc("Tel. " + js_str(S["issuerPhone"]) if truthy(S.get("issuerPhone")) else "")} '
        + f'{esc("E-mail. " + js_str(S["issuerEmail"]) if truthy(S.get("issuerEmail")) else "")}</span>'
        f'<span>{esc(S.get("company"))} {_t("품질 담당", "품질 담당 (Quality)")} {esc(or_(d.get("owner"), ""))}</span></div>\n  </body></html>')
    no = re.sub(r"[^0-9A-Za-z_가-힣-]", "", js_str(or_(d.get("partNo"), d.get("fgNo"), "")))
    return {"html": html, "fname": f"FAR요청_{js_str(d.get('date'))}_{no}.html", "margin_mm": REPORT_MARGIN_MM}


def ica_html(db: Db, did: str, photos: Photos) -> dict | None:
    """사내 대책서 (8D · 간이 대책)."""
    d = db.by_id("defects", did)
    if not d:
        return None
    c = d["ica"] if truthy(d.get("ica")) else {}
    iv = d["inv"] if truthy(d.get("inv")) else {}
    lv = R.ica_level(db, d)
    simple = lv == "간이 대책"
    phs = _get(photos, d.get("photos") or [], ICA_PH_MAX)
    vi = R.ica_verify(db, d)
    fgq = d.get("fgQty")
    html = report_frame(
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>사내 대책서 — {esc(def_label(d))}</title><style>{ICA_CSS}</style></head><body>\n'
        f'  {logo_head(db)}<h1>사내 대책서 ({esc("8D" if lv == "8D" else "간이 대책")})</h1>\n'
        f'  <table><tr><th>발생일 / 발생처</th><td>{esc(d.get("date"))} / {esc(d.get("source"))}</td><th>담당</th><td>{esc(d.get("owner"))}</td></tr>\n  '
        + (f'<tr><th>발견 품목 (완성품)</th><td colspan="3">{esc(d.get("fgNo"))} {esc(d.get("fgName"))}'
           + (f" · {js_str(num(fgq))} EA" if truthy(fgq) else "") + "</td></tr>" if truthy(d.get("fgNo")) or truthy(d.get("fgName")) else "")
        + f'\n  <tr><th>원인 부품</th><td>{esc(d.get("partNo"))} {esc(d.get("partName"))}</td><th>불량유형 / 수량</th>'
        f'<td>{esc(d.get("type"))} / {locale_num(num(d.get("qty")))} EA</td></tr>\n'
        f'  <tr><th>불량 현상</th><td colspan="3">{nl(d.get("desc"))}</td></tr>\n  '
        + (f'<tr><th>귀책 판정</th><td colspan="3">{esc(iv["verdict"])} ({esc(iv.get("verdictDate"))})'
           + (" — " + esc(iv["basis"]) if truthy(iv.get("basis")) else "") + "</td></tr>" if truthy(iv.get("verdict")) else "") + "\n  "
        + (f'<tr><th>사내 RCA</th><td colspan="3">{nl(iv["rca"])}</td></tr>' if truthy(iv.get("rca")) else "")
        + f'\n  <tr><th>대책 기한 / 완료일</th><td>{esc(c.get("due"))} / {esc(c.get("doneDate"))}</td><th>유효성 검증</th>\n'
        f'    <td>{esc(c.get("verifyDue"))} / {esc(c.get("verifyDate"))} {esc(c.get("verifyResult"))}{f" ({esc(vi["label"])})" if vi else ""}</td></tr></table>\n'
        f'  {vf_lots_print(c.get("vlots"), en=False)}\n  <table>'
        + "".join(f'<tr><th>{SIMPLE[k] if simple else dict(D8)[k]}</th><td style="height:46px">{nl(c.get(k))}</td></tr>'
                  for k in (SIMPLE if simple else R.ICA_KEYS))
        + f'\n  <tr><th>표준화 문서</th><td>{esc(K.sd_text(K.sd_of(c), c.get("docNA")))}</td></tr></table>\n  '
        + ('<div class="pg">' + "".join(f'<figure><img src="{p.get("data")}"></figure>' for p in phs) + "</div>" if phs else "")
        + "\n  </body></html>")
    return {"html": html, "fname": f"사내대책서_{js_str(d.get('date'))}.html", "margin_mm": REPORT_MARGIN_MM}
