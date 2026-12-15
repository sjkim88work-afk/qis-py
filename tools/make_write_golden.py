"""v6.1 이 실제로 저장한 결과로 저장 골든 만들기 — qis-desktop 저장소가 있어야 함 (CI 에서는 돌리지 않음).

  python tools/make_write_golden.py /경로/qis-desktop

1. v6.1 로 새 DB 를 만들고 시험 데이터(tests/fixtures/sample_v6.json)를 v6 저장으로 넣음 → tests/golden/write_base.sql
2. 그 DB 사본에 tests/write_dump.SCRIPT 를 v6.1 Store.sync 로 차례로 저장 (warn · enforce 두 방식)
3. 각 저장 결과와 마지막 DB 상태 → tests/golden/write_v61.json
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import write_dump  # noqa: E402

USER = "시험자"
RUN = r"""
import json, sys
from datetime import date
import qis.rules.checks as _ck
class _FixedDate(date):
    @classmethod
    def today(cls):
        return date.fromisoformat(%r)
_ck.date = _FixedDate          # 규칙의 '오늘' 고정 (미래 날짜 규칙)
from qis.config import load_config
from qis.db import open_db
from qis.auth import ensure_local_user
from qis.store import Store
data_dir, mode, script = sys.argv[1], sys.argv[2], json.loads(sys.stdin.read())
cfg = load_config(data_dir)
cfg.rules_mode = mode if mode != "users" else "warn"
db = open_db(cfg)
out = []
if mode == "users":            # 사용자 줄 만들기 · 이름 바꾸기
    for n in script:
        ensure_local_user(db, n)
else:
    u = ensure_local_user(db, %r)
    st = Store(db, cfg)
    for step in script:
        r = st.sync(u, None, step)
        out.append({"seq": r["seq"], "results": r["results"], "warnings": r["warnings"]})
db.checkpoint()
db.close()
print(json.dumps(out, ensure_ascii=False))
""" % (write_dump.TODAY, USER)
USER_NAMES = ["첫사람", "둘째사람", "", "둘째사람"]


def v6(desk: Path, data_dir: Path, mode: str, script: list) -> list:
    env = {**os.environ, "PYTHONPATH": str(desk)}
    r = subprocess.run([sys.executable, "-c", RUN, str(data_dir), mode], input=json.dumps(script, ensure_ascii=False),
                       capture_output=True, text=True, env=env, cwd=str(desk))
    if r.returncode:
        raise SystemExit(r.stderr)
    return json.loads(r.stdout)


def main(desktop: str) -> int:
    desk = Path(desktop).resolve()
    fx = json.loads((ROOT / "tests" / "fixtures" / "sample_v6.json").read_text(encoding="utf-8"))
    load = [{"coll": r["coll"], "id": r["id"], "data": r["data"]} for r in fx["records"]]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        v6(desk, base, "off", [load])
        con = sqlite3.connect(str(base / "qis.db"))
        sql = "\n".join(con.iterdump())
        con.close()
        (ROOT / "tests" / "golden" / "write_base.sql").write_text(sql + "\n", encoding="utf-8")
        modes = {}
        for mode in ("warn", "enforce", "off"):
            d = Path(tmp) / mode
            d.mkdir()
            c = sqlite3.connect(str(d / "qis.db"))
            c.executescript(sql)
            c.close()
            steps = v6(desk, d, mode, write_dump.SCRIPT)
            modes[mode] = {"steps": steps, "state": write_dump.dump(d / "qis.db")}
        ud = Path(tmp) / "users"
        ud.mkdir()
        c = sqlite3.connect(str(ud / "qis.db"))
        c.executescript(sql)
        c.execute("DELETE FROM users")
        c.commit()
        c.close()
        v6(desk, ud, "users", USER_NAMES)
        users = {"names": USER_NAMES, "state": write_dump.dump(ud / "qis.db")}
    rev = subprocess.run(["git", "-C", str(desk), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dst = ROOT / "tests" / "golden" / "write_v61.json"
    dst.write_text(json.dumps({"source": f"qis-desktop {rev}", "user": USER, "today": write_dump.TODAY, "modes": modes,
                               "users": users}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"썼습니다: {dst} — " + ", ".join(f"{m}: 단계 {len(v['steps'])} · 기록 {len(v['state']['records'])} · 이력 {len(v['state']['audit'])}"
                                        for m, v in modes.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
