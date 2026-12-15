"""저장 골든 시험의 공용 부분 — DB 상태 꺼내기 · 바꿀 내용(스크립트).

시각(updated_at · saved_at · ts)과 audit 의 id 는 실행마다 다르므로 뺀다. 나머지는 모두 비교한다.
"""
from __future__ import annotations

import json
import sqlite3

REL_TABLES = ("suppliers", "parts", "ncrs", "defects", "receipts")


def dump(path) -> dict:
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    q = lambda sql: [dict(r) for r in con.execute(sql).fetchall()]  # noqa: E731
    out = {
        "seq": con.execute("SELECT v FROM meta WHERE k='seq'").fetchone()[0],
        "rel": con.execute("SELECT v FROM meta WHERE k='rel'").fetchone()[0],
        "records": q("SELECT coll,id,rev,seq,data,deleted,updated_by FROM records ORDER BY coll,id"),
        "versions": q("SELECT coll,id,rev,data,saved_by FROM record_versions ORDER BY coll,id,rev"),
        "audit": q("SELECT user_id,username,name,action,coll,rec_id,label,detail FROM audit ORDER BY id"),
        "users": q("SELECT id,username,name FROM users ORDER BY id"),
        "ncr_defects": q("SELECT * FROM ncr_defects ORDER BY ncr_id, defect_ref"),
    }
    for t in REL_TABLES:
        rows = q(f"SELECT * FROM {t} ORDER BY id")
        for r in rows:
            r.pop("updated_at", None)
        out[t] = rows
    for r in out["audit"]:
        if r["action"] == "backup":         # 사본 파일 이름 · 시각은 실행마다 다름
            r["label"] = r["detail"] = None
    con.close()
    return json.loads(json.dumps(out, ensure_ascii=False))


def _d(i, **kw):
    base = {"id": "dx1", "date": "2026-11-20", "source": "공정", "partNo": "QP-10299", "partName": "SPRING CLIP",
            "supplierId": "s3", "type": "치수", "qty": 5, "inspQty": 100, "resp": "협력사", "owner": "홍길동"}
    return {**base, "id": i, **kw}


TODAY = "2026-12-15"          # 규칙의 '오늘' (v6 · 이 프로그램 모두 이 날로 고정해 돌림)


def _ny(i):
    return {"id": i, "no": "NCR-RST-1", "issueDate": "2026-11-23", "supplierId": "s1", "reqType": "8D 보고서", "title": i}


# 한 단계 = 한 번의 저장 묶음 (v6 화면이 한 번에 보내는 변경 목록)
SCRIPT: list[list[dict]] = [
    [{"coll": "defects", "id": "dx1", "data": _d("dx1")}],                                         # 새 불량
    [{"coll": "defects", "id": "dx1", "data": _d("dx1", qty=8, resp="공동", inv={"share": 50})}],   # 고침
    [{"coll": "defects", "id": "dx1", "data": _d("dx1", qty=8, resp="공동", inv={"share": 50}, updatedAt="x")}],  # 바뀐 것 없음
    [{"coll": "defects", "id": "dx1", "data": _d("dx1", qty="abc", inspQty=2)}],                    # 수량 글자 · 검사 수량 초과
    [{"coll": "defects", "id": "dx1", "data": _d("dx1", qty=1, inspQty=2)}],
    [{"coll": "defects", "id": "dx1", "data": None}],                                               # 지움
    [{"coll": "defects", "id": "dx1", "data": None}],                                               # 이미 지움
    [{"coll": "defects", "id": "dx1", "data": _d("dx1", qty=3)}],                                   # 되살림
    [{"coll": "defects", "id": "dx2", "data": _d("dx2", date="")}],                                 # 발생일 없음
    [{"coll": "ncrs", "id": "nx1", "data": {"id": "nx1", "no": "QNCN-2026-001", "issueDate": "2026-11-20", "supplierId": "s3",
                                            "reqType": "8D 보고서", "defectIds": ["dx1", "d4", "d999"], "title": "중복 번호"}}],
    [{"coll": "ncrs", "id": "nx1", "data": {"id": "nx1", "no": "QNCN-2026-001", "issueDate": "2026-11-20", "supplierId": "s3",
                                            "reqType": "8D 보고서", "defectIds": ["dx1", "d4", "d999"], "title": "제목만 고침"}}],
    [{"coll": "ncrs", "id": "nx2", "data": {"id": "nx2", "no": "NCR-2611-001", "issueDate": "2026-11-21", "replyDate": "2026-11-19",
                                            "verifyDate": "2026-11-18", "supplierId": "s1", "reqType": "간이 대책서"}}],
    [{"coll": "ncrs", "id": "nx3", "data": {"id": "nx3", "no": "NCR-2611-001", "issueDate": "2026-11-22", "basis": "PPM 초과"}}],
    [{"coll": "suppliers", "id": "sx1", "data": {"id": "sx1", "name": "새협력사", "code": "NX"}},
     {"coll": "suppliers", "id": "sx2", "data": {"id": "sx2", "name": "대성스프링", "code": "DS"}},
     {"coll": "defects", "id": "dx3", "data": _d("dx3", supplierId="sx1", partNo="QP-NEW")}],
    [{"coll": "parts", "id": "p1", "data": {"id": "p1", "partNo": "QP-10299-A", "name": "SPRING CLIP", "supplierId": "s3", "model": "C/O"}}],
    [{"coll": "parts", "id": "px1", "data": {"id": "px1", "partNo": "QP-10299", "name": "다시 쓴 품번", "supplierId": "sx1"}}],
    [{"coll": "receipts", "id": f"rx{i}", "data": {"id": f"rx{i}", "supplierId": "s1", "month": m, "qty": q}}
     for i, (m, q) in enumerate([("2026-13", 10), ("2026-1", "x"), ("2026-11", -5), ("bad", "1,200"), ("2026-11", 100)])],
    [{"coll": "ncrs", "id": "ny1", "data": _ny("ny1")}],                                           # 지운 뒤 같은 번호를 다른 기록이 씀
    [{"coll": "ncrs", "id": "ny1", "data": None}],
    [{"coll": "ncrs", "id": "ny2", "data": _ny("ny2")}],
    [{"coll": "ncrs", "id": "ny1", "data": _ny("ny1")}],                                           # 되살림 — 번호 겹침
    [{"coll": "defects", "id": "dbig", "data": _d("dbig", desc="a" * (5 * 1048576 + 10))}],         # 5MB 넘음
    [{"coll": "defects", "id": "a" * 80, "data": _d("a" * 80)},                                     # 번호 80자는 됨
     {"coll": "defects", "id": "b" * 81, "data": _d("b" * 81)}],                                    # 81자는 안 됨
    [{"coll": "defects", "id": "dfut1", "data": _d("dfut1", date="2026-12-20")},                    # 오늘(12-15) 뒤 — 하루까지는 허용
     {"coll": "defects", "id": "dfut2", "data": _d("dfut2", date="2026-12-16")}],
    [{"coll": "doc", "id": "settings", "data": {"owners": ["홍길동"], "company": "시험 회사", "sevA": 11}}],
    [{"coll": "doc", "id": "bom", "data": {"updatedAt": "2026-11-01", "fg": {}, "rows": [{"fgNo": "F1", "partNo": "QP-10299"}]}}],
    [{"coll": "doc", "id": "bom", "data": {"updatedAt": "2026-11-02", "fg": {}, "rows": []}}],
    [{"coll": "nope", "id": "z1", "data": {"id": "z1"}},
     {"coll": "defects", "id": "bad id", "data": {"id": "bad id"}},
     {"coll": "defects", "id": "dx4", "data": ["list"]},
     {"coll": "defects", "id": "dx5", "data": _d("other")},
     {"coll": "doc", "id": "theme", "data": {}}],
    [{"coll": "defects", "id": "d1", "data": None}, {"coll": "ncrs", "id": "n2", "data": None}],     # 기존 기록 지움 (관계형 표)
    [{"coll": "issues", "id": "ix1", "data": {"id": "ix1", "no": "ISS-2611-001", "title": "이슈", "at": "2026-11-20T01:00:00Z",
                                              "note": "가" * 400}}],
    [{"coll": "issues", "id": "ix2", "data": {"id": "ix2", "no": "ISS-2611-001", "title": "이슈 2", "at": "2026-11-21T01:00:00Z"}}],
]
