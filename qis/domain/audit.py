"""변경 이력 (v6.1 관리 화면 /admin '변경 이력' 탭 — qis/web/admin.html renderAudit · store.audit_list).

audit 표는 저장 (qis.write) 이 모든 등록 · 수정 · 삭제 때 씀. 여기서는 읽기만 함 (이력은 고치거나 지울 수 없음).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from ..shared import ROLES, STATES

ACT = {"create": "등록", "update": "수정", "delete": "삭제", "restore": "복원", "file.add": "첨부 추가", "file.delete": "첨부 삭제",
       "login": "로그인", "login.fail": "로그인 실패", "logout": "로그아웃", "user.create": "사용자 추가", "user.update": "사용자 변경",
       "user.reset_password": "비밀번호 초기화", "user.change_password": "비밀번호 변경", "backup": "백업", "backup.restore": "백업에서 되살리기", "export": "내보내기",
       "import": "가져오기", "telegram": "텔레그램 요약 전송", "telegram.update": "알림 설정 변경"}
COLL = {"defects": "불량", "ncrs": "NCR", "suppliers": "협력사", "parts": "부품", "receipts": "입고", "reviews": "월간 검토",
        "issues": "이슈", "qrqcs": "신속대응", "inspections": "정기검사", "saudits": "협력사 심사", "sapicks": "점검 대상 선정", "cases": "RCA", "actions": "RCA 조치", "doc": "설정·BOM",
        "files": "첨부", "users": "사용자", "photos": "사진·첨부", "photos_meta_only": "사진 정보만(내용 없음)"}
PAGE = 200                      # 한 번에 읽는 줄 (v6 limit 200 · '더 보기')
HEAD = ["시각", "사용자", "동작", "종류", "대상", "변경 내용"]


def empty_filter() -> dict:
    return {"coll": "", "action": "", "q": "", "from": "", "to": "", "id": ""}


def rows(q, f: dict, before_id: int = 0, limit: int = PAGE) -> list[dict]:
    """v6 store.audit_list 와 같은 조건 · 순서 (최근 것부터). q(sql, args) → 줄 목록 — qis.db 와 서버 DB 가 같은 SQL 을 씀."""
    w, a = [], []
    for col, k in (("coll", "coll"), ("rec_id", "id"), ("action", "action")):
        if f.get(k):
            w.append(f"{col}=?")
            a.append(f[k])
    if f.get("q"):
        w.append("(lower(label) LIKE lower(?) OR lower(detail) LIKE lower(?) OR lower(name) LIKE lower(?))")
        a += [f"%{f['q']}%"] * 3
    if f.get("from"):
        w.append("ts>=?")
        a.append(f["from"])
    if f.get("to"):
        w.append("ts<?")
        a.append(f["to"] + "T99")
    if before_id:
        w.append("id<?")
        a.append(int(before_id))
    sql = "SELECT * FROM audit" + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY id DESC LIMIT ?"
    out = []
    for r in q(sql, (*a, min(int(limit), 1000))):
        d = dict(r)
        try:
            d["detail"] = json.loads(r["detail"]) if r["detail"] else None
        except ValueError:
            d["detail"] = r["detail"]
        out.append(d)
    return out


def query(db_path: Path, f: dict, before_id: int = 0, limit: int = PAGE) -> list[dict]:
    """qis.db 파일의 변경 이력. audit 표가 없는 DB 는 빈 목록."""
    con = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return rows(lambda sql, args: con.execute(sql, args).fetchall(), f, before_id, limit)
    except sqlite3.OperationalError:          # audit 표가 없음 (아주 옛 DB)
        return []
    finally:
        con.close()


def fmt(t) -> str:
    """v6 fmt: 이 PC 시각 'YYYY-MM-DD HH:MM:SS'. 읽을 수 없으면 그대로."""
    if not t:
        return ""
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(t)


USER = {"name": "이름", "role": "권한", "state": "상태"}
WORDS = {"role": ROLES, "state": STATES}


def _user(d: dict) -> str:
    """사용자를 추가 · 변경한 내용을 화면의 말로 — '권한: 작성자 → 조회'. {항목: 값 또는 [전, 후]}."""
    def word(k, v) -> str:
        t = _txt(v)
        return WORDS.get(k, {}).get(t, t)
    return " · ".join(f"{USER.get(k, k)}: " + " → ".join(word(k, x) for x in (v if isinstance(v, list) else [v])) for k, v in d.items())


def _txt(v) -> str:
    if v is None or v == "":
        return ""
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)


def changes(it: dict) -> list[tuple[str, str, str]] | str:
    """변경 내용: 수정이면 [(항목, 전, 후)] (12개까지, 넘으면 마지막에 ('…', '외 N개', '')), 아니면 한 줄 글 (v6 changes)."""
    d = it.get("detail")
    if not d:
        return ""
    act = it.get("action")
    if isinstance(d, dict) and isinstance(d.get("changes"), dict):
        ks = list(d["changes"])
        if act in ("create", "restore"):
            return f"{len(ks)}개 항목"
        if act == "delete":
            return "삭제 전 내용은 이전 버전에 보관"
        out = []
        for k in ks[:12]:
            ab = d["changes"][k]
            a, b = (ab[0], ab[1]) if isinstance(ab, list) and len(ab) == 2 else (None, ab)
            out.append((k, _txt(a), _txt(b)))
        if len(ks) > 12:
            out.append(("…", f"외 {len(ks) - 12}개", ""))
        return out
    if act in ("user.create", "user.update") and isinstance(d, dict):
        return _user(d)
    if act == "backup" and isinstance(d, dict):
        return f"{d.get('db') or ''} · 첨부 {d.get('files_copied') or 0}개 복사"
    return _txt(d)[:200]


def csv_rows(items: list[dict]) -> list[list[str]]:
    """v6 auditCsv 의 줄 (머리 포함)."""
    rows = [HEAD]
    for it in items:
        d = it.get("detail")
        if isinstance(d, dict) and isinstance(d.get("changes"), dict) and it.get("action") == "update":
            ch = " / ".join(f"{k}: {_txt(v[0]) if isinstance(v, list) else ''} → {_txt(v[1]) if isinstance(v, list) else _txt(v)}"
                            for k, v in d["changes"].items())
        elif isinstance(d, dict) and it.get("action") in ("user.create", "user.update"):
            ch = _user(d)
        else:
            ch = json.dumps(d, ensure_ascii=False, separators=(",", ":")) if d else ""
        rows.append([fmt(it.get("ts")), it.get("name") or it.get("username") or "", ACT.get(it.get("action"), it.get("action") or ""),
                     COLL.get(it.get("coll") or "", it.get("coll") or ""), it.get("label") or "", ch])
    return rows
