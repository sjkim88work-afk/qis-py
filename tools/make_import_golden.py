"""JSON 백업 가져오기 골든 (6단계-사2b) — v6.1 의 파이썬 코드 (store.py import_with_photos · files.py put_many) 를 빈 DB 에 그대로 돌린 결과.

  python tools/make_import_golden.py /경로/qis-desktop

백업은 여기서 만듦 (BACKUP): golden_data 기록 + 이상한 항목 (dict 아님 · id 없음 · 틀린 id · 겹친 id · 숫자 id) + BOM + 모르는 키 +
사진 (내용 있음 · 정보만 · 회색 자리표시 · id 없음 · dict 아님) + 이미 files/ 에 다른 내용으로 있는 사진 하나.
결과: 건수 · 기록 (seq 순서 · rev · deleted · data) · files 표 · 새 변경 이력 (action · coll · rec_id · label · detail) · files/ 의 파일.
결과: tests/golden/import_v61.json
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402

PH = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAkCAIAAABAJy5dAAAANElEQVR42u3OQQkAAAgEsOvf0I9Pc1hDYbAAS/WcEiEhISEhISEhISEhISEhISEhIaFPoQXCU6TAPfWPWAAAAABJRU5ErkJggg=="
PRE = {"ph_old": {"id": "ph_old", "name": "예전.png", "data": "data:image/png;base64,QUJD"}}      # 미리 files/ 에 있는 (다른 내용)


def backup() -> dict:
    recs = golden_data.make(seed=11, n_def=12, n_ncr=5, n_case=3)
    out: dict = {}
    for r in recs:
        if r["coll"] == "doc":
            out[r["id"]] = r["data"]
        else:
            out.setdefault(r["coll"], []).append(r["data"])
    out["defects"] += ["문자열", None, {"no": "id 없음"}, {"id": "공백 있는 id"}, {"id": 7}, {"id": out["defects"][0]["id"], "dup": 1}]
    out["suppliers"] = out.get("suppliers", []) + [{"id": "s:x.1", "name": "콜론 · 점 id"}]
    out["bom"] = {"updatedAt": "2026-12-01", "rows": [{"fgNo": "A", "partNo": "B", "qty": 2}], "fg": {}}
    out["foo"] = [{"id": "f1"}]
    out["meta"] = {"version": 1}
    out["photos"] = [
        {"id": "ph1", "name": "사진1.png", "mime": "image/png", "data": "data:image/png;base64,iVBORw0KGgo=", "defectId": "x"},
        {"id": "ph2", "name": "정보만.jpg", "kind": "photo"},
        {"id": "ph3", "name": "자리표시.png", "data": PH},
        {"id": "doc1", "name": "통보서.pdf", "kind": "doc", "mime": "application/pdf", "data": "data:application/pdf;base64,JVBERi0=", "size": 1234},
        {"id": "ph_old", "name": "바뀐.png", "data": "data:image/png;base64,REVG"},
        {"name": "id 없음"}, "문자열",
    ]
    return out


V6 = r"""
import json, sys
from pathlib import Path
from qis.config import load_config
from qis.db import opened
from qis.store import Store
from qis.files import Files
from qis.auth import ensure_local_user
data, src = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
cfg = load_config(data)
with opened(cfg) as db:
    user = ensure_local_user(db, "관리자")
    a0 = db.q1("SELECT COALESCE(MAX(id),0) n FROM audit")["n"]
    cnt = Store(db, cfg).import_with_photos(Files(db, cfg), user, src)
    recs = [[r["coll"], r["id"], r["rev"], r["deleted"], json.loads(r["data"])] for r in db.q("SELECT * FROM records ORDER BY seq")]
    files = [dict(r) for r in db.q("SELECT id,name,mime,size,kind,deleted FROM files ORDER BY id")]
    audit = [[r["action"], r["coll"], r["rec_id"], r["label"], json.loads(r["detail"]) if r["detail"] else None]
             for r in db.q("SELECT * FROM audit WHERE id>? ORDER BY id", (a0,))]
print(json.dumps({"cnt": cnt, "records": recs, "files": files, "audit": audit}, ensure_ascii=False))
"""


def disk(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            k = str(p.relative_to(root)).replace("\\", "/")
            out["_versions/*" if k.startswith("_versions/") else k] = p.read_text(encoding="utf-8")
    return out


def seed_files(data: Path) -> None:
    for fid, rec in PRE.items():
        p = data / "files" / fid[:2] / f"{fid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(v6: str) -> int:
    b = backup()
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        data.mkdir()
        seed_files(data)
        src = Path(tmp) / "b.json"
        src.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, "-c", V6, str(data), str(src)], cwd=v6, capture_output=True, text=True, check=True)
        out = json.loads(r.stdout)
        out["disk"] = disk(data / "files")
    dst = ROOT / "tests" / "golden" / "import_v61.json"
    dst.write_text(json.dumps({"source": golden_data.source(Path(v6)), "backup": b, "pre": PRE, "out": out}, ensure_ascii=False, indent=0),
                   encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — 건수 {out['cnt']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/home/user/qis-desktop"))
