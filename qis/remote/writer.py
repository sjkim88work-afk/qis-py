"""서버에 저장 — qis.write.Writer 의 sync 자리. 규칙 · 권한 · 번호는 서버가 봄.

저장 하나 = 번호 (request_id) 하나 = 바이트 한 벌. 보낸 뒤 답을 받지 못하면 같은 바이트를 한 번 더 보내고, 그래도 모르면 Unconfirmed —
보낸 것을 남겨 두었다가 같은 내용을 다시 저장하면 같은 번호로 보냄 (두 건이 되지 않게).
저장마다 읽은 DB 의 번호 (db_id) 를 함께 보냄: 서버의 DB 가 그사이 다른 것으로 바뀌었으면 (되살림) 서버가 거부함.
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from typing import NamedTuple

from ..files import FILE_ID_RE
from ..write.docno import NUMBERED
from ..write.writer import COLL_NAME, diff
from .client import T_BAD, T_DOWN, T_OTHER, Client, NeedLogin, Offline, Refused, RemoteError, encode

BODY_MAX, CHANGES_MAX = 100 * 2 ** 20, 1000             # 서버의 한도 (qis_server/routes.py) — 넘으면 통째로 거부됨
BIG = 64 * 1024                         # 이보다 크면 로그인 · 연결을 먼저 확인 — 거부하는 서버는 본문을 받지 않고 끊어 그 답을 읽지 못할 수 있음
STAMPS = ("createdAt", "updatedAt")     # 저장을 누를 때마다 새로 찍는 시각 — 같은 내용인지 볼 때 뺌
T_NOT_SAVED = "서버에 연결할 수 없습니다 — 저장하지 않았습니다. 네트워크와 서버를 확인하고 다시 저장하세요"
T_BUSY = "서버에 요청이 몰려 저장하지 않았습니다 — 잠시 뒤 다시 저장하세요"
T_CROWD = "서버에 요청이 몰려 있습니다"
T_UNSURE = "저장됐는지 확인하지 못했습니다. 입력한 내용을 그대로 두고, 연결된 뒤 다시 저장하세요"
T_MAYBE = ("앞서 보낸 저장이 이미 들어갔을 수 있습니다. 덮어쓰지 않도록 이번에는 저장하지 않았습니다.\n"
           "입력한 내용을 복사해 두고, 창을 닫은 뒤 다시 열어 저장된 내용을 확인하세요.")


class Unconfirmed(Offline):
    """저장됐는지 모름."""


class _Request:
    """보낸 (보낼) 저장. parts: 본문의 조각들 — 첨부마다 한 조각이라 큰 본문을 두 벌 들고 있지 않음."""

    def __init__(self, changes: list, files, owners, guard, db_id: str):
        if len(changes) > CHANGES_MAX:
            raise Refused("too_large", f"한 번에 저장할 수 있는 기록은 1,000건까지입니다 (지금 {len(changes)}건) — 저장하지 않았습니다. 나눠서 저장하세요")
        self.changes = changes
        self.parts, self.size = [], 0
        self._add(encode({"request_id": uuid.uuid4().hex, "changes": changes, "owners": _pairs(owners), "guard": _pairs(guard), "db": db_id or None})[:-1] + b',"files":')
        if not files:
            return self._add(b"null}")
        ids = [i for i in files.drop if _is_id(i)], sorted(i for i in files.replace if _is_id(i))     # 모양이 틀린 id 는 없는 첨부
        self._add(encode(dict(zip(("drop", "replace"), ids)))[:-1] + b',"put":[')
        for k, r in enumerate(files.put):
            if not isinstance(r, dict) or not _is_id(r.get("id")):
                raise Refused("attach_refused", "첨부 형식이 올바르지 않습니다")
            self._add((b"," if k else b"") + encode(r))
        self._add(b"]}}")

    def _add(self, part: bytes) -> None:
        self.size += len(part)
        if self.size > BODY_MAX:
            raise Refused("too_large", f"한 번에 저장할 수 있는 크기 ({BODY_MAX // 2 ** 20}MB) 를 넘어 저장하지 않았습니다 — 첨부를 나눠서 저장하세요")
        self.parts.append(part)

    @property
    def revs(self) -> dict:
        return {(ch["coll"], ch["id"]): ch["rev"] for ch in self.changes}


class _Kept(NamedTuple):
    """저장됐는지 모르는 저장. request: 보낸 그대로 (첨부까지 최대 100MB) — 새로 읽은 뒤에는 놓음 (None)."""
    digest: bytes
    request: _Request | None
    revs: dict


class RemoteWriter:
    rules_mode = "warn"                 # 규칙은 서버가 봄 (서버의 QIS_SERVER_RULES) — 화면이 묻는 자리만 맞춤

    def __init__(self, client: Client, user: dict):
        """user: 로그인한 사용자 (client.user). 이 사용자로만 저장함."""
        self.client, self.user = client, user
        self._kept: _Kept | None = None
        self._one = threading.Lock()                            # 저장은 한 번에 하나 (뒤에서 하는 검토 의견의 저장과 겹치지 않게)
        self._doubt: dict[tuple, int] = {}                      # 저장됐는지 모르는 기록 → 그때 보낸 rev
        self._db_id = ""                                        # 위의 둘이 어느 DB 의 일인지

    def close(self) -> None:
        self._kept = None

    def _of(self, db_id: str) -> None:
        """서버의 DB 가 다른 것으로 바뀌었으면 저장됐는지 모르던 것을 버림 — 옛 DB 의 일."""
        if db_id != self._db_id:
            self._kept, self._doubt, self._db_id = None, {}, db_id

    def seen(self, revs: dict, db_id: str = "") -> None:
        """서버에서 새로 읽음 (revs: 지금의 판) — 저장됐는지 모르던 것을 정리하고 보낸 본문을 놓음.
        보이지 않으면 아직 하는 중일 수도 있으므로 내용의 해시는 남김: 같은 내용을 다시 저장하면 결과를 견주어 봄."""
        self._of(db_id)
        k = self._kept
        if k:
            self._kept = None if any(revs.get(key, 0) > rev for key, rev in k.revs.items()) else k._replace(request=None)
        self._doubt = {key: rev for key, rev in self._doubt.items() if revs.get(key, 0) <= rev}

    def sync(self, changes: list, files=None, owners=None, guard=None, db_id: str = "") -> dict:
        """Writer.sync 와 같은 인자 · 결과 (changes 에 rev 가 있어야 함). db_id: changes 를 만들 때 본 DB (Db.db_id). 저장하지 못하면 RemoteError, 저장됐는지 모르면 Unconfirmed.
        오래 걸릴 수 있음: 한 번에 보내기 + READ_SAVE, 다시 보내면 그 두 배."""
        return self.client.run(lambda: self._sync(changes, files, owners, guard, db_id), "save")

    def _sync(self, changes: list, files, owners, guard, db_id: str) -> dict:
        with self._one:
            return self._sync_one(changes, files, owners, guard, db_id)

    def _sync_one(self, changes: list, files, owners, guard, db_id: str) -> dict:
        if (self.client.user or {}).get("id") != self.user["id"]:
            raise NeedLogin(T_OTHER)
        self._of(db_id)
        again = self._kept is not None and self._kept.digest == _digest(changes, files, owners, guard)
        req = again and self._kept.request or _Request(changes, files, owners, guard, db_id)
        unsure = again                                          # 앞서 보낸 것의 결과를 모름
        for last in (False, True):
            try:
                out = self._send(req)
                break
            except RemoteError as e:
                if isinstance(e, Refused) and e.code == "other_db":        # 지금 DB 에는 앞서 보낸 것도 들어가지 않음
                    self._kept, self._doubt = None, {}
                    raise
                unsure = unsure or e.unsure
                if e.unsure and not last:
                    continue
                if unsure:
                    self._kept = _Kept(_digest(changes, files, owners, guard), req, req.revs)
                    self._doubt.update(req.revs)
                    why = T_CROWD if isinstance(e, Refused) and e.code == "busy" else e       # busy 의 '저장하지 않았습니다' 는 다시 보낸 것의 일
                    raise Unconfirmed(f"서버에 연결할 수 없습니다 — {T_UNSURE}" if isinstance(e, Offline) else f"{why}\n{T_UNSURE}") from None
                if type(e) is Offline and str(e) == T_DOWN:
                    raise Offline(T_NOT_SAVED) from None
                if isinstance(e, Refused) and e.code == "busy":
                    raise Refused("busy", T_BUSY) from None
                raise
        if unsure:
            self._doubt.update(req.revs)
            if _went_in(req.changes, out["results"]):
                out = _as_saved(req.changes, out)
        self._settle(req, out["results"])
        return out

    def _send(self, req: _Request) -> dict:
        if req.size > BIG:
            try:
                self.client.get("/api/seq")
            except RemoteError as e:
                e.unsure = False                                # 저장은 아직 보내지 않음
                raise
        out = self.client.ask("POST", "/api/sync", req.parts)
        rs = out.get("results")
        if not isinstance(rs, list) or len(rs) != len(req.changes) or not all(isinstance(r, dict) and type(r.get("rev")) is int for r in rs) \
                or not all(type(out.get(k)) is int for k in ("seq", "seq0")):
            raise Refused("bad_answer", T_BAD, unsure=True)
        return out

    def _settle(self, req: _Request, results: list) -> None:
        """답을 받은 뒤: 결과를 모르던 기록을 정리하고, 그 기록의 충돌은 다른 사람 탓으로 적지 않음 (먼저 보낸 내 저장일 수 있음)."""
        if self._kept and self._kept.revs.keys() & req.revs.keys():
            self._kept = None
        for ch, r in zip(req.changes, results):
            key, rev = (ch["coll"], ch["id"]), ch["rev"]
            if key not in self._doubt:
                continue
            if r.get("ok") or rev > self._doubt[key] or r["rev"] == rev:       # 저장됨 · 그 뒤에 새로 읽음 · 그대로 있음 (들어가지 않았음)
                del self._doubt[key]
            elif r.get("error") == "conflict":
                r["message"] = T_MAYBE


def _is_id(v) -> bool:
    return isinstance(v, str) and FILE_ID_RE.fullmatch(v) is not None


def _pairs(keys) -> list | None:
    return None if keys is None else [list(k) for k in keys]


def _digest(changes: list, files, owners, guard) -> bytes:
    """저장의 내용 (누를 때마다 새로 찍는 시각은 뺌)."""
    def plain(d):
        return {k: v for k, v in d.items() if k not in STAMPS} if isinstance(d, dict) else d
    h = hashlib.sha256(encode([[{**ch, "data": plain(ch.get("data"))} for ch in changes], _pairs(owners), _pairs(guard)]))
    if files:
        h.update(encode([[i for i in files.drop if _is_id(i)], sorted(i for i in files.replace if _is_id(i))]))
        for r in files.put:
            h.update(encode(plain(r)))
    return h.digest()


def _went_in(changes: list, results: list) -> bool:
    """다시 보낸 저장이 거부됐지만 사실은 처음 것이 저장돼 있는지. 처음 저장이 새 기록의 번호를 바꾸면 다시 보낸 것과 내용이 달라져
    서버가 '다른 사람이 먼저 고침' 으로 답함. 모든 기록이 이 저장이 만들었을 그대로일 때만 참 — 하나라도 다르면 진짜 충돌."""
    renumbered = False
    for ch, r in zip(changes, results):
        if r.get("ok"):
            continue
        if r.get("error") not in ("conflict", "linked"):
            return False
        new = json.loads(encode(ch["data"]))
        got = r.get("data")
        if r["rev"] == ch["rev"] and (new is None) == (got is None) and not diff(got, new):
            continue                                            # 바뀔 것이 없던 기록
        if r["rev"] != ch["rev"] + 1:
            return False
        if new == got:
            continue
        if r["error"] != "conflict" or ch["rev"] or ch["coll"] not in NUMBERED or not new or not got or {**new, "no": got.get("no")} != got:
            return False
        renumbered = True
    return renumbered


def _as_saved(changes: list, out: dict) -> dict:
    """_went_in 인 답 → 저장된 답 (서버의 rev · 내용 · 번호)."""
    notes = [f"{COLL_NAME[c['coll']]} 번호 {c['data'].get('no')} 은(는) 이미 쓰인 번호입니다 — {r['data'].get('no')} (으)로 바꿔 저장했습니다"
             for c, r in zip(changes, out["results"]) if not r.get("ok") and c["data"] and c["data"].get("no") != r["data"].get("no")]
    results = [{k: r.get(k) for k in ("coll", "id", "rev", "data")} | {"ok": True} for r in out["results"]]
    return {**out, "results": results, "warnings": [*(out.get("warnings") or []), *notes],
            **({"files": {"saved": True, "trash_failed": []}} if "files" in out else {})}
