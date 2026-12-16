"""JSON 백업 가져오기 (6단계-사2b) — v6.1 store.py import_backup · import_with_photos · files.py put_many · desktop/core.py import_json_backup.

Writer 의 연결 · 묶음 (BEGIN IMMEDIATE … COMMIT) 으로 쓴다:
  1. 먼저 모두 검사 — 백업 모양 (defects 목록 · settings 객체), 기록이 이미 있는데 바꾸기가 아니면 거부, 첨부 id · 크기.
     하나라도 틀리면 아무것도 쓰지 않음.
  2. 바꾸기면 지금 DB 의 백업 사본을 먼저 만듦 (qis/backup.py run, 이유 import) — 사본을 못 만들면 멈춤.
  3. 한 묶음 안에서: (바꾸기면) 살아 있는 기록을 모두 '지움' 으로 (이전 판 보관 — v6 clear_all) → 기록 넣기 (v6 put — 같은 id 면 되살리고 판 +1) →
     관계형 표 다시 만들기 → 변경 이력 → 첨부 (files/ 에 임시 파일 → os.replace, 바뀐 첨부는 _versions 에 보관).
     중간에 실패하면 DB 는 ROLLBACK, 이미 쓴 첨부 파일은 되돌림 (새 파일은 지우고 바뀐 파일은 예전 내용으로).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from .writer import COLLS, ID_RE, now

FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
PH_IMG_HEAD = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAkCAIAAABAJy5d"
DATA_URL_RE = re.compile(r"^data:[\w.+-]+/[\w.+-]+(;[^,;]*)*;base64,[A-Za-z0-9+/]")
FORMAT_MSG = "QIS 백업 형식이 아닙니다 (QIS_최신백업.json · QIS_data.json 같은 파일을 고르세요)"


class ImportRefused(ValueError):
    pass


def has_body(rec) -> bool:
    """v6 files.has_body — 실제 내용 (data URL) 이 있는 첨부인지 (사진 정보만 있는 기록은 False)."""
    d = rec.get("data") if isinstance(rec, dict) else None
    return isinstance(d, str) and not d.startswith(PH_IMG_HEAD) and bool(DATA_URL_RE.match(d[:300]))


def read_json(path: Path) -> dict:
    """파일 → 백업 (v6 import_json_backup 의 검사)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except RecursionError as e:                        # 너무 깊이 겹친 JSON
        raise ImportRefused(f"{FORMAT_MSG} — {DEPTH_MSG}") from e
    except Exception as e:  # noqa: BLE001 — 읽지 못하면 모두 '형식이 아닙니다'
        raise ImportRefused(f"{FORMAT_MSG} — {e}") from e
    check_shape(data)
    return data


MAX_DEPTH = 64
DEPTH_MSG = f"항목이 너무 깊이 겹쳐 있습니다 (최대 {MAX_DEPTH}단계)"


def too_deep(v, limit: int = MAX_DEPTH) -> bool:
    """목록 · 객체가 limit 단계보다 깊이 겹쳤는지 (되부름 없이 셈 — 아주 깊어도 멈추지 않음)."""
    stack = [(v, 1)]
    while stack:
        x, d = stack.pop()
        if isinstance(x, (dict, list)):
            if d > limit:
                return True
            stack.extend((y, d + 1) for y in (x.values() if isinstance(x, dict) else x))
    return False


def check_shape(data) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("defects"), list) or not isinstance(data.get("settings"), dict):
        raise ImportRefused(FORMAT_MSG)
    if too_deep(data):
        raise ImportRefused(f"{FORMAT_MSG} — {DEPTH_MSG}")


def has_records(writer) -> bool:
    return writer.db.q1("SELECT COUNT(*) n FROM records WHERE deleted=0")["n"] > 0


def preview(data: dict) -> dict:
    """확인 창에 보일 건수 (v6 put 과 같은 거르기 — dict · 맞는 id · 겹치지 않는 것)."""
    out = {}
    for coll in COLLS:
        seen = set()
        for r in data.get(coll) or []:
            if isinstance(r, dict) and isinstance(r.get("id"), str) and ID_RE.match(r["id"]):
                seen.add(r["id"])
        out[coll] = len(seen)
    return out


def _photo_bodies(photos, max_mb: float) -> list[tuple[dict, str]]:
    """v6 import_with_photos → put_many 의 검사 (id 가 있는 것만, id 모양 · 크기). 틀리면 ImportRefused."""
    if not isinstance(photos, list):
        return []
    lim = max_mb * 1048576
    out = []
    for r in photos:
        if not (isinstance(r, dict) and r.get("id")):
            continue
        if not isinstance(r.get("id"), str) or not FILE_ID_RE.match(r["id"]):
            raise ImportRefused("첨부 형식이 올바르지 않습니다")
        body = json.dumps(r, ensure_ascii=False, separators=(",", ":"))
        if len(body.encode()) > lim:
            raise ImportRefused(f"첨부가 너무 큽니다 (최대 {max_mb:g}MB): {r.get('name') or r['id']}")
        out.append((r, body))
    return out


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")  # noqa: DTZ005 — 이 PC 의 시각 (v6 과 같음)


def import_backup(writer, data: dict, replace: bool = False) -> dict:
    """백업 (dict) 을 가져옴. 돌려줌: {imported: 건수, kept: 바꾸기 전 백업 파일 ('' 면 없음)}. 거부 · 실패하면 qis.db · files/ 그대로."""
    check_shape(data)
    data = dict(data)
    photos = data.pop("photos", None)
    bodies = _photo_bodies(photos, float(writer.cfg.get("max_file_mb", 30.0)))
    live = has_records(writer)
    if live and not replace:
        raise ImportRefused("이미 기록이 있습니다")
    kept = ""
    if live:
        from .. import backup as B
        info = B.run(writer, "import", note=False)         # 바꾸기 전 사본 (못 만들면 여기서 멈춤). 이력은 아래 묶음 안에서 씀
        kept = str(Path(info["dir"]) / "db" / info["db"])
    db, user = writer.db, writer.user
    t = now()
    cnt: dict = {}
    undo: list[tuple[Path, bytes | None]] = []
    files_root = writer.data_dir / "files"
    try:
        with db.tx() as c:
            if kept:                                       # 바꾸기 전 사본 기록 (B.run 이 쓰는 것과 같음 — 가져오기와 함께 남거나 함께 없던 일)
                c.execute("INSERT INTO meta(k,v) VALUES('last_backup',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                          (json.dumps(info, ensure_ascii=False),))
                db.audit(c, user=user, action="backup", label=Path(kept).name, detail=info)
            if live:                                       # v6 clear_all — 내용 · 이전 판은 남기고 '지움' 으로
                rows = c.execute("SELECT coll,id,rev,data FROM records WHERE deleted=0").fetchall()
                gone: dict = {}
                for r in rows:
                    c.execute("INSERT INTO record_versions(coll,id,rev,data,saved_at,saved_by) "
                              "SELECT ?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM record_versions WHERE coll=? AND id=? AND rev=?)",
                              (r["coll"], r["id"], r["rev"], r["data"], t, user["name"], r["coll"], r["id"], r["rev"]))
                    c.execute("UPDATE records SET deleted=1, rev=rev+1, seq=?, updated_at=?, updated_by=? WHERE coll=? AND id=?",
                              (db.next_seq(c), t, user["name"], r["coll"], r["id"]))
                    gone[r["coll"]] = gone.get(r["coll"], 0) + 1
                db.audit(c, user=user, action="reset", label="모든 기록 비우기", detail=gone)

            def put(coll, rid, rec):
                seq = db.next_seq(c)
                js = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
                old = c.execute("SELECT rev FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
                if old:
                    c.execute("UPDATE records SET rev=?, seq=?, data=?, deleted=0, updated_at=?, updated_by=? WHERE coll=? AND id=?",
                              (old["rev"] + 1, seq, js, t, user["name"], coll, rid))
                else:
                    c.execute("INSERT INTO records(coll,id,rev,seq,data,deleted,updated_at,updated_by) VALUES(?,?,1,?,?,0,?,?)",
                              (coll, rid, seq, js, t, user["name"]))
            for coll in COLLS:
                seen = set()
                for r in data.get(coll) or []:
                    if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not ID_RE.match(r["id"]) or r["id"] in seen:
                        continue
                    seen.add(r["id"])
                    put(coll, r["id"], r)
                cnt[coll] = len(seen)
            put("doc", "settings", data["settings"])
            if isinstance(data.get("bom"), dict):
                put("doc", "bom", data["bom"])
            writer.rel.rebuild(c)
            _trial_load(c)                                 # 넣은 기록을 프로그램이 읽을 수 있는지 (못 읽으면 ROLLBACK — 켜지지 않는 DB 를 만들지 않음)
            db.audit(c, user=user, action="import", label="QIS 백업 가져오기", detail=cnt)
            for r, body in bodies:
                _put_file(c, db, user, files_root, r, body, undo)
    except BaseException:
        _undo(undo)
        raise
    if isinstance(photos, list):
        ok = [p for p in photos if isinstance(p, dict) and p.get("id")]
        cnt["photos"] = sum(1 for p in ok if has_body(p))
        if len(ok) != cnt["photos"]:
            cnt["photos_meta_only"] = len(ok) - cnt["photos"]
    return {"imported": cnt, "kept": kept}


def _trial_load(c) -> None:
    """화면이 다시 읽는 길 (Store.records → Db.from_records) 을 묶음 안에서 미리 돌려 봄."""
    from ..domain.model import Db
    recs = []
    for coll in COLLS:
        for r in c.execute("SELECT id,data FROM records WHERE coll=? AND deleted=0 ORDER BY seq", (coll,)):
            if r["data"]:
                recs.append({"coll": coll, "id": r["id"], "data": json.loads(r["data"])})
    for rid in ("settings", "bom"):
        r = c.execute("SELECT data FROM records WHERE coll='doc' AND id=? AND deleted=0", (rid,)).fetchone()
        if r and r["data"]:
            recs.append({"coll": "doc", "id": rid, "data": json.loads(r["data"])})
    try:
        Db.from_records(recs)
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 가져오지 않음
        raise ImportRefused(f"가져온 기록을 프로그램이 읽지 못합니다 — 가져오지 않았습니다 ({type(e).__name__}: {e})") from e


def _put_file(c, db, user, root: Path, r: dict, body: str, undo: list) -> None:
    """v6 Files.put_many 의 한 건 (같은 내용이면 할 일 없음, 바뀌면 _versions 에 보관)."""
    fid = r["id"]
    p = root / fid[:2] / f"{fid}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = c.execute("SELECT name,deleted FROM files WHERE id=?", (fid,)).fetchone()
    replaced = False
    prev = p.read_bytes() if p.exists() else None
    if prev is not None:
        if prev.decode("utf-8", "replace") == body and old and not old["deleted"]:
            return
        if prev.decode("utf-8", "replace") != body:
            v = root / "_versions"
            v.mkdir(parents=True, exist_ok=True)
            vp = v / f"{fid}_{_stamp()}.json"
            undo.append((vp, None))                        # 실패하면 보관본도 지움 (files/ 를 그대로)
            vp.write_bytes(prev)
            replaced = True
    undo.append((p, prev))
    tmp = p.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)
    size = int(r.get("size") or len(r.get("data") or "") * 3 // 4)
    c.execute("""INSERT INTO files(id,name,mime,size,kind,created_at,created_by,deleted) VALUES(?,?,?,?,?,?,?,0)
                 ON CONFLICT(id) DO UPDATE SET name=excluded.name, mime=excluded.mime, size=excluded.size, deleted=0""",
              (fid, r.get("name") or "", r.get("mime") or r.get("type") or "", size, r.get("kind") or "photo", now(), user["name"]))
    label = r.get("name") or ("사진" if (r.get("kind") or "photo") != "doc" else fid)
    if not old:
        db.audit(c, user=user, action="file.add", coll="files", rec_id=fid, label=label, detail={"size": size, "kind": r.get("kind") or "photo"})
    elif old["deleted"]:
        db.audit(c, user=user, action="file.restore", coll="files", rec_id=fid, label=label, detail={"size": size})
    elif replaced:
        db.audit(c, user=user, action="file.replace", coll="files", rec_id=fid, label=label, detail={"size": size, "kept": "_versions"})


def _undo(undo: list) -> None:
    """실패했을 때 쓴 첨부를 되돌림 — 새 파일은 지우고, 바뀐 파일은 예전 내용으로 (임시 파일 → os.replace)."""
    for p, prev in reversed(undo):
        try:
            if prev is None:
                p.unlink(missing_ok=True)
            else:
                t = p.with_suffix(".undo")
                t.write_bytes(prev)
                os.replace(t, p)
        except OSError:
            pass
