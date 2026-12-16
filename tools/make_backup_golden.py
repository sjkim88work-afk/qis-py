"""백업 · 복원 골든 (6단계-사2a) — v6.1 의 파이썬 코드 (qis/store.py export · db/sqlite.py inspect_file · restore.check) 가
같은 DB 에서 내는 결과를 적는다 (qis-desktop v6.1.0 필요, 크롬 필요 없음).

  python tools/make_backup_golden.py /경로/qis-desktop

DB 는 시험과 같은 방법으로 만든다 (tests/golden/write_base.sql + 아래 EXTRA — 지운 기록 · BOM · 모르는 묶음 · 섞인 순서).
또 이 프로그램이 만든 백업 파일 (qis/backup.py run) 을 v6 의 restore.check 가 받아들이는지 적는다.
결과: tests/golden/backup_v61.json
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE_SQL = (ROOT / "tests" / "golden" / "write_base.sql").read_text(encoding="utf-8")

# (coll, id, rev, seq, data, deleted) — 기본 DB 에 더하는 줄 (rowid 순서 = export 순서)
EXTRA = [
    ("defects", "dx_del", 2, 16, {"id": "dx_del", "status": "접수", "note": "지운 불량"}, 1),
    ("doc", "bom", 1, 17, {"updatedAt": "2026-12-01", "rows": [{"fg": "A", "child": "B", "qty": 2}], "fg": {}}, 0),
    ("suppliers", "sx_new", 1, 18, {"id": "sx_new", "name": "새 협력사 <&>", "grade": "B"}, 0),
    ("foo", "f1", 1, 19, {"id": "f1"}, 0),
    ("issues", "ix1", 3, 20, {"id": "ix1", "no": "ISS-1", "title": "이슈 \"하나\"", "n": 5.0}, 0),
    ("defects", "dx2", 1, 21, {"id": "dx2", "status": "완료", "qty": 3}, 0),
]
CASES = ["base", "extra"]


def make(folder: Path, case: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "qis.db"
    c = sqlite3.connect(str(p))
    c.executescript(BASE_SQL)
    if case == "extra":
        for coll, rid, rev, seq, data, deleted in EXTRA:
            c.execute("INSERT INTO records(coll,id,rev,seq,data,deleted) VALUES(?,?,?,?,?,?)",
                      (coll, rid, rev, seq, json.dumps(data, ensure_ascii=False), deleted))
        c.execute("UPDATE meta SET v='21' WHERE k='seq'")
    c.commit()
    c.close()
    return p


V6 = r"""
import json, sys
from pathlib import Path
from qis.config import load_config
from qis.db import SqliteDB, opened
from qis.store import Store
from qis.restore import check
data, ours = Path(sys.argv[1]), Path(sys.argv[2])
info = SqliteDB.inspect_file(data / "qis.db")
cfg = load_config(data)
with opened(cfg) as db:
    ex = Store(db, cfg).export()
ex["meta"]["saved"] = ""
ck = check(cfg, ours)
print(json.dumps({"inspect": info, "export": ex, "check_ours": ck}, ensure_ascii=False))
"""


def main(v6: str) -> None:
    from qis import backup as B
    from qis.write import Writer
    out = {"cases": {}}
    with tempfile.TemporaryDirectory() as tmp:
        for case in CASES:
            a = make(Path(tmp) / case / "py", case)
            w = Writer(a.parent, backup=False)              # 이 프로그램의 백업 파일 하나 (v6 이 받아들이는지)
            info = B.run(w, "manual")
            w.close()
            ours = Path(info["dir"]) / "db" / info["db"]
            b = make(Path(tmp) / case / "v6", case)
            r = subprocess.run([sys.executable, "-c", V6, str(b.parent), str(ours)], cwd=v6, capture_output=True, text=True, check=True)
            out["cases"][case] = json.loads(r.stdout)
        shutil.rmtree(tmp, ignore_errors=True)
    out["extra"] = [list(x) for x in EXTRA]
    dest = ROOT / "tests" / "golden" / "backup_v61.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(dest, dest.stat().st_size)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/home/user/qis-desktop")
