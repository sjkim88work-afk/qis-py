"""묶음에서 다른 기록과의 연결이 바뀌는 기록 — 함께 쓰기 (공유 폴더 · 서버) 에서 말없이 빠지면 안 되는 것.

저장할 묶음에는 읽을 때 정리 · 동기화된 다른 기록도 들어간다 (v6 과 같음). 그런 기록은 남이 먼저 고쳐 거부돼도 새로 읽으면 다시 맞춰지므로
알리지 않는다. 연결은 다르다: 불량의 ncrId 와 NCR 의 defectIds 중 한쪽만 저장되면 없는 기록을 가리킨 채 남고, 읽을 때 고쳐지지 않는다.
그래서 연결이 바뀌는 기록은 주된 기록과 함께 저장되거나 모두 거부된다 (save_changes).
NCR 의 FAR 원본 (far.src) 은 저장할 때마다 다시 맞추는 값이라 여기에 넣지 않음.
"""
from __future__ import annotations

from .js import truthy
from .model import _SUP_KEYS, Db

LINKS = ("ncrId", "NcrId", "defectId", "defectIds", "DefectIds", "caseId", "CaseId", "caseIds", "ParentCaseId",
         "issueId", "IssueId", "qrqcId", "rcvId", "PartId", *_SUP_KEYS)


def _links(d: dict) -> dict:
    """{칸: 가리키는 번호들} — 빈 칸은 없는 것과 같고, 목록의 차례는 보지 않음."""
    out = {}
    for k in LINKS:
        v = d.get(k)
        ids = {str(x) for x in (v if isinstance(v, list) else [v]) if truthy(x)}
        if ids:
            out[k] = ids
    return out


def relinked(db: Db, changes: list) -> list[tuple[str, str]]:
    """changes [(coll, id, data 또는 None=삭제)] 중 메모리의 기록과 연결이 다른 것 [(coll, id)].
    지우기도 넣음 (남은 기록이 지운 기록을 가리키게 됨) — 읽을 때 합쳐서 뺀 협력사 (read_drops) 는 정리라서 뺌."""
    drops = set(db.read_drops)
    return [(c, i) for c, i, d in changes if c != "doc" and
            ((c, i) not in drops if d is None else _links(d) != _links(db.by_id(c, i) or {}))]
