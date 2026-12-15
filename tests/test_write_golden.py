"""저장 시험 — v6.1 이 같은 저장을 했을 때와 결과가 같은지 (tests/golden/write_v61.json).

기준 DB(write_base.sql)는 v6.1 이 만들고 시험 데이터를 넣은 것. 그 사본에 같은 변경을 이 프로그램의 Writer 로 저장하고,
저장 결과(성공 · 거부 · 판 · 알림)와 마지막 DB 상태(기록 · 이전 판 · 변경 이력 · 관계형 표)를 v6.1 의 것과 비교한다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from qis.write import WriteError, Writer
from write_dump import SCRIPT, dump

GOLD = Path(__file__).parent / "golden"
G = json.loads((GOLD / "write_v61.json").read_text(encoding="utf-8"))
BASE_SQL = (GOLD / "write_base.sql").read_text(encoding="utf-8")


def base_db(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "qis.db"
    c = sqlite3.connect(str(p))
    c.executescript(BASE_SQL)
    c.close()
    return p


def _cmp(kind, want, got, errs):
    if json.loads(json.dumps(want, ensure_ascii=False)) != json.loads(json.dumps(got, ensure_ascii=False)):
        errs.append(f"{kind}:\n  v6 = {json.dumps(want, ensure_ascii=False)[:600]}\n  py = {json.dumps(got, ensure_ascii=False)[:600]}")


@pytest.mark.parametrize("mode", ["warn", "enforce"])
def test_write_same_as_v6(tmp_path, mode):
    p = base_db(tmp_path / mode)
    w = Writer(p, rules_mode=mode, user_name=G["user"], backup=False)
    errs: list[str] = []
    for i, (step, want) in enumerate(zip(SCRIPT, G["modes"][mode]["steps"])):
        r = w.sync(step)
        _cmp(f"단계 {i} 결과", want, {"seq": r["seq"], "results": r["results"], "warnings": r["warnings"]}, errs)
    w.close()
    got, want = dump(p), G["modes"][mode]["state"]
    for k in want:
        if k == "records":   # 기록이 많아 한 줄씩 비교
            wm = {(r["coll"], r["id"]): r for r in want[k]}
            gm = {(r["coll"], r["id"]): r for r in got[k]}
            assert set(wm) == set(gm), f"기록 목록이 다름: {set(wm) ^ set(gm)}"
            for key in wm:
                _cmp(f"기록 {key}", wm[key], gm[key], errs)
        else:
            _cmp(f"표 {k}", want[k], got[k], errs)
    assert not errs, f"{len(errs)}곳 다름:\n" + "\n".join(errs[:15])


def test_safety_copy_once(tmp_path):
    p = base_db(tmp_path / "d")
    w = Writer(p, user_name=G["user"])
    w.save("defects", "dz1", {"id": "dz1", "date": "2026-11-01", "qty": 1})
    w.save("defects", "dz2", {"id": "dz2", "date": "2026-11-02", "qty": 2})
    w.close()
    copies = list((tmp_path / "d" / "backup" / "db").glob("qis_*_py.sqlite"))
    assert len(copies) == 1                                       # 세션에서 처음 저장할 때 한 번만
    c = sqlite3.connect(str(copies[0]))
    assert c.execute("SELECT COUNT(*) FROM records WHERE id='dz1'").fetchone()[0] == 0   # 저장 전 상태
    c.close()
    c = sqlite3.connect(str(p))
    acts = [r[0] for r in c.execute("SELECT action FROM audit ORDER BY id DESC LIMIT 3")]
    c.close()
    assert acts == ["create", "create", "backup"]


def test_refuses_other_schema(tmp_path):
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='3' WHERE k='schema'")
    c.commit()
    c.close()
    with pytest.raises(WriteError, match="스키마 3"):
        Writer(p)


def test_refuses_db_without_v6_tables(data_dir):
    with pytest.raises(WriteError, match="v6.1 을 한 번 실행"):
        Writer(data_dir / "qis.db")


def test_rebuilds_relational_when_version_differs(tmp_path):
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='0' WHERE k='rel'")
    c.execute("DELETE FROM defects")
    c.commit()
    c.close()
    Writer(p, user_name=G["user"], backup=False).close()
    c = sqlite3.connect(str(p))
    assert c.execute("SELECT v FROM meta WHERE k='rel'").fetchone()[0] == "1"
    assert c.execute("SELECT COUNT(*) FROM defects").fetchone()[0] == 5
    c.close()


def test_rules_mode_from_qis_json(tmp_path):
    p = base_db(tmp_path / "d")
    (tmp_path / "d" / "qis.json").write_text(json.dumps({"rules_mode": "enforce"}), encoding="utf-8")
    w = Writer(p, user_name=G["user"], backup=False)
    r = w.save("defects", "dz1", {"id": "dz1", "date": ""})
    w.close()
    assert w.rules_mode == "enforce" and not r["ok"] and r["message"] == "발생일을 입력하세요"


def test_db_put_keeps_memory_in_step(tmp_path):
    from qis.domain import Db, rules as R
    p = base_db(tmp_path / "d")
    recs = []
    c = sqlite3.connect(str(p))
    for coll, rid, data in c.execute("SELECT coll,id,data FROM records WHERE deleted=0"):
        recs.append({"coll": coll, "id": rid, "data": json.loads(data)})
    c.close()
    db = Db.from_records(recs, today="2026-12-15")
    before = R.sev_of(db, db.by_id("defects", "d4"))["score"]
    db.put("defects", {"id": "dz9", "date": "2026-10-03", "supplierId": "s3", "type": "치수", "qty": 1, "partNo": "QP-10299"})
    assert db.by_id("defects", "dz9")["photos"] == []             # 읽을 때와 같은 정리
    assert R.sev_of(db, db.by_id("defects", "dz9"))["rp"]["n"] >= 2  # 반복 계산에 새 기록이 들어감
    db.remove("defects", "dz9")
    assert db.by_id("defects", "dz9") is None and R.sev_of(db, db.by_id("defects", "d4"))["score"] == before
    db.put("doc", {"company": "시험"}, "settings")
    assert db.settings["company"] == "시험" and db.settings["sevA"] == 12
