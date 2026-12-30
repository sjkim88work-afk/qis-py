"""협력사 심사 계획서 · 계획 대비 실적 출력 (v6.1 에 없음 — 2026-12-30 사용자 요청) — A4 가로, 결재란 (작성 · 검토 · 승인) 포함.

결재란은 비워 둔다 (서명을 자동으로 넣지 않음). 세는 것은 qis/domain/supaudit.py, PDF 로 바꾸는 일은 화면 쪽 (qis/ui/report_pdf.py).
"""
from __future__ import annotations

from . import supaudit as SA
from .model import Db
from .ncr_print import esc, logo_head, nl

MARGIN_MM = 10
CSS = """@page{size:A4 landscape;margin:10mm}
*{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{margin:0;font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:9.5pt;color:#000}
.top{display:flex;align-items:flex-end;gap:16px;margin-bottom:10px}.top h1{flex:1;font-size:19pt;margin:0}.top .sub{font-size:10pt;font-weight:normal;color:#444;margin-top:4px}
table{border-collapse:collapse;width:100%}th,td{border:1px solid #777;padding:4px 5px;text-align:center;vertical-align:middle}
th{background:#eef1f4;font-weight:bold}thead{display:table-header-group}tr{break-inside:avoid}
.sign{width:auto}.sign td,.sign th{width:25mm}.sign .v{width:8mm}.sign .s{height:15mm}.sign .n{height:6mm;font-size:8.5pt;color:#444}
.m{table-layout:fixed}.m .sup{width:34mm;text-align:left;font-weight:bold}.m .k{width:13mm}.m .t{width:15mm}.m td{height:7.5mm;font-size:8.5pt;white-space:pre-line}
.m tbody{break-inside:avoid}.l td.w{text-align:left;width:26%}.ok{color:#0a7a3d;font-weight:bold}.bad{color:#b42318;font-weight:bold}
h2{font-size:11.5pt;margin:14px 0 5px;break-after:avoid}.key{font-size:8.5pt;color:#444;margin:5px 0 0}.no{padding:20px;text-align:center;border:1px solid #777}"""


def _sign(db: Db) -> str:
    who = ["", "", esc(db.settings.get("approver") or "")]
    return ('<table class="sign"><tr><th class="v" rowspan="3">결<br>재</th><th>작성</th><th>검토</th><th>승인</th></tr>'
            '<tr><td class="s"></td><td class="s"></td><td class="s"></td></tr><tr>' + "".join(f'<td class="n">{x}</td>' for x in who) + "</tr></table>")


def _matrix(db: Db, y: str, real: bool) -> str:
    def cells(by: dict, txt) -> str:
        return "".join("<td>" + "\n".join(txt(a) for a in by.get(m, [])) + "</td>" for m in range(1, 13))

    def mark(a: dict) -> str:
        return f'<span class="{"ok" if a.get("doneDate") else "bad"}">{esc(SA.real_txt(a, y))}</span>'
    out = []
    for r in SA.year_rows(db, y):
        plan = cells(r.plan, lambda a: esc(SA.plan_txt(a, y)))
        if real:
            out.append(f'<tbody><tr><td class="sup" rowspan="2">{esc(r.name)}</td><td>계획</td>{plan}<td>{len(r.items)}</td>'
                       f'<td rowspan="2">{SA.rate(r.done, len(r.items))}</td></tr><tr><td>실적</td>{cells(r.real, mark)}<td>{r.done}</td></tr></tbody>')
        else:
            out.append(f'<tbody><tr><td class="sup">{esc(r.name)}</td>{plan}<td>{len(r.items)}</td></tr></tbody>')
    head = ('<th class="sup" style="text-align:center">협력사</th>' + ('<th class="k">구분</th>' if real else "") + "".join(f"<th>{m}월</th>" for m in range(1, 13))
            + '<th class="t">합계</th>' + ('<th class="t">실시율</th>' if real else ""))
    return f'<table class="m"><thead><tr>{head}</tr></thead>{"".join(out)}</table>'


def _list(db: Db, y: str, real: bool) -> str:
    rows = []
    for i, a in enumerate(SA.year_audits(db, y), 1):
        base = [str(i), a.get("no"), SA.sup_name(db, a), a.get("kind"), a.get("scope"), SA.product(a), SA.base_day(a)]
        if real:
            fs = SA.findings(a)
            st = SA.state(db, a)
            tail = "".join(f"<td>{esc(x)}</td>" for x in (a.get("planDate") if a.get("planDate0") else "", a.get("doneDate"), a.get("result"),
                                                         f"{len(fs) - len(SA.open_findings(a))} / {len(fs)}" if fs else "",
                                                         "있음" if a.get("reportDocs") else "없음" if a.get("doneDate") else ""))
            tail += f'<td class="{"bad" if st.cls == "bad" else ""}">{esc(st.t)}</td>'
        else:
            tail = f'<td>{esc(a.get("auditor"))}</td><td class="w">{nl(a.get("note"))}</td>'
        rows.append("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in base) + tail + "</tr>")
    cols = ["No.", "심사 번호", "협력사", "심사 종류", "심사 대상", "대표 제품", "계획일"]
    cols += ["바꾼 계획일", "실시일", "결과", "지적 종결 / 전체", "보고서", "상태"] if real else ["심사자", "메모"]
    return '<table class="l"><thead><tr>' + "".join(f"<th>{c}</th>" for c in cols) + f'</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def year_html(db: Db, y: str, real: bool = False) -> dict:
    """real: 계획 대비 실적 (아니면 계획서). 돌려줌: {html, fname, margin_mm, landscape}."""
    k = SA.year_sum(db, y)
    title = f"{y}년 협력사 심사 " + ("계획 대비 실적" if real else "계획서")
    sups = len(SA.year_rows(db, y))
    sub = (f"계획 {k['plan']}건 · 실시 {k['done']}건 (실시율 {k['rate']}) · 계획한 달 안에 실시 {k['intime']}건 · 지연 {k['late']}건 · 지적 종결 {k['closed']} / {k['find']}건"
           if real else f"협력사 {sups}곳 · 심사 {k['plan']}건")
    key = "○ 계획 · ● 실시 · 숫자는 날짜 · → 결재 뒤에 바꾼 계획일" if real else "○ 계획 · 숫자는 날짜 · → 결재 뒤에 바꾼 계획일"
    body = (f'{_matrix(db, y, real)}<p class="key">{key}</p><h2>심사 목록</h2>{_list(db, y, real)}' if k["plan"]
            else '<div class="no">이 해의 심사 계획이 없습니다.</div>')
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{esc(title)}</title><style>{CSS}</style></head><body>{logo_head(db)}'
            f'<div class="top"><h1>{esc(title)}<div class="sub">{esc(sub)} · {"기준일" if real else "작성일"} {db.today}</div></h1>{_sign(db)}</div>{body}</body></html>')
    return {"html": html, "fname": title.replace(" ", "_") + ".html", "margin_mm": MARGIN_MM, "landscape": True}
