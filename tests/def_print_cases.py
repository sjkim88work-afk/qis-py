"""FAR 요청서 · 사내 대책서 출력 장면 — tools/make_def_print_golden.py (v6.1 화면의 printFar · printIca) 와 tests/test_def_print_golden.py 가 함께 씀.

op: ["far" · "ica", 불량 id]. 시험 데이터 = form · ica · inv · costlog 골든의 기록 + 아래 EXTRA (사진 · 뺀 사진 · 모든 칸).
"""
from print_cases import NOW, PNG, SET, TODAY  # noqa: F401

FIX = ("sample_v6.json", "form_extra.json", "costlog_extra.json", "ica_extra.json", "inv_extra.json")
PH = [f"fp{i}aaaa" for i in range(1, 9)]
FILES = [{"id": i, "name": f"{i}.png", "caption": "" if n % 2 else f"사진 <{n}>", "data": PNG, "createdAt": NOW} for n, i in enumerate(PH)]
EXTRA = [
    {"coll": "defects", "id": "fp1", "data": {
        "id": "fp1", "date": "2026-12-03", "source": "고객(클레임)", "fgNo": "FG-1/가", "fgName": "MODULE <LH>", "fgQty": 1200, "partNo": "QP-10299",
        "partName": "SPRING & CLIP", "supplierId": "s3", "delivDate": "2026-11-20", "type": "치수", "qty": 1234, "inspQty": 5000, "owner": "홍길동",
        "desc": "첫 줄\n둘째 <줄>", "containment": "적색 라벨", "contain": [{"loc": "당사 재고", "target": "100", "sorted": "50", "ng": "2", "act": "선별", "done": ""}],
        "resp": "미정", "photos": PH[:6], "logs": [{"id": "l1", "date": "2026-12-04", "text": "확인", "photos": [PH[5], PH[6]]},
                                                 {"id": "l2", "date": "2026-12-05", "text": "취소", "void": True, "photos": [PH[7]]}],
        "inv": {"farReq": "2026-12-04", "farDue": "2026-12-11", "farPurpose": "원인 분석", "farItems": ["치수 측정", "재질 분석"], "sample": "5개",
                "farShipDate": "2026-12-05", "farShipRef": "택배 123", "costNotice": True, "photoExcl": [PH[1]]}}},
    {"coll": "defects", "id": "fp2", "data": {"id": "fp2", "date": "2026-12-04", "source": "공정", "type": "외관", "qty": 1, "resp": "미정", "fgNo": "FG 2"}},
    {"coll": "defects", "id": "fp3", "data": {
        "id": "fp3", "date": "2026-12-01", "source": "공정", "partNo": "QP-10299", "partName": "SPRING", "fgName": "ASSY", "fgQty": 1500, "type": "치수", "qty": 3000,
        "resp": "사내", "owner": "홍길동", "desc": "현상\n두 줄", "photos": PH[:6],
        "inv": {"verdict": "사내", "verdictDate": "2026-12-02", "basis": "지그 마모", "rca": "지그\n마모"},
        "ica": {"level": "8D", "d1": "팀", "d2": "문제", "d3": "봉쇄", "d4": "원인 <b>", "d5": "대책", "d6": "실행", "d7": "재발", "d8": "종결", "due": "2026-12-10",
                "doneDate": "2026-12-08", "verifyDue": "2026-12-29", "verifyDate": "2026-12-14", "verifyResult": "유효",
                "docs": {"pfmea": {"st": "done", "rev": "Rev.7", "date": "2026-12-08"}}, "docNA": "변경 없음",
                "vlots": [{"lot": "L1", "date": "2026-12-10", "insp": "100", "ng": "0"}, {"lot": "L2", "date": "2026-12-11", "insp": "100", "ng": "3"}]}}},
]
CASES = [{"name": f"{k} — {i}{' 회사 설정' if s else ''}", "op": [k, i], **({"settings": s} if s else {})} for k, i, s in [
    ("far", "fp1", None), ("far", "fp1", SET), ("far", "fp2", None), ("far", "d7", None), ("far", "d8", SET), ("far", "k4", None), ("far", "d16", None),
    ("ica", "fp3", None), ("ica", "fp3", SET), ("ica", "fp2", None), ("ica", "i2", None), ("ica", "i3", None), ("ica", "i4", SET), ("ica", "d10", None)]]
