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


@pytest.mark.parametrize("mode", ["warn", "enforce", "off"])
def test_write_same_as_v6(tmp_path, mode):
    p = base_db(tmp_path / mode)
    w = Writer(p.parent, rules_mode=mode, user_name=G["user"], backup=False, today=G["today"])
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


def test_user_create_and_rename_same_as_v6(tmp_path):
    """사용자 줄이 없는 DB: 처음 연 이름으로 만들고, 다른 이름으로 열면 이름을 바꾸고 이력에 남김 (v6 ensure_local_user)."""
    p = base_db(tmp_path / "u")
    c = sqlite3.connect(str(p))
    c.execute("DELETE FROM users")
    c.commit()
    c.close()
    for n in G["users"]["names"]:
        Writer(p.parent, user_name=n, backup=False).close()
    got, want = dump(p), G["users"]["state"]
    errs: list[str] = []
    for k in ("users", "audit", "seq"):
        _cmp(f"표 {k}", want[k], got[k], errs)
    assert not errs, "\n".join(errs)


def test_safety_copy_once(tmp_path):
    p = base_db(tmp_path / "d")
    w = Writer(p.parent, user_name=G["user"])
    assert w.last_backup is None                                 # 열기만 해서는 사본을 만들지 않음 (쓴 것이 없음)
    w.save("defects", "dz1", {"id": "dz1", "date": "2026-11-01", "qty": 1})
    w.save("defects", "dz2", {"id": "dz2", "date": "2026-11-02", "qty": 2})
    w.close()
    copies = list((tmp_path / "d" / "backup" / "db").glob("py_qis_*.sqlite"))
    assert len(copies) == 1                                       # 세션에서 처음 쓸 때 한 번만
    assert not list((tmp_path / "d" / "backup" / "db").glob("qis_*"))   # v6 의 날짜별 백업 이름과 섞이지 않음
    c = sqlite3.connect(str(copies[0]))
    assert c.execute("SELECT COUNT(*) FROM records WHERE id='dz1'").fetchone()[0] == 0   # 저장 전 상태
    c.close()
    c = sqlite3.connect(str(p))
    acts = [r[0] for r in c.execute("SELECT action FROM audit ORDER BY id DESC LIMIT 3")]
    c.close()
    assert acts == ["create", "create", "backup"]


def test_safety_copy_before_rename_and_rebuild(tmp_path):
    """이름 바꾸기 · 관계형 표 다시 만들기도 쓰기 — 그 전에 사본을 만듦."""
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='0' WHERE k='rel'")
    c.commit()
    c.close()
    w = Writer(p.parent, user_name="다른 이름")
    assert w.last_backup is not None
    c = sqlite3.connect(str(w.last_backup))
    assert c.execute("SELECT v FROM meta WHERE k='rel'").fetchone()[0] == "0"           # 다시 만들기 전
    assert c.execute("SELECT name FROM users WHERE username='local'").fetchone()[0] == G["user"]   # 이름 바꾸기 전
    c.close()
    w.save("defects", "dz1", {"id": "dz1", "date": "2026-11-01"})
    w.close()
    assert len(list((tmp_path / "d" / "backup" / "db").glob("py_qis_*.sqlite"))) == 1


def test_safety_copies_pruned_and_tmp_removed(tmp_path):
    import qis.write.writer as W
    p = base_db(tmp_path / "d")
    d = tmp_path / "d" / "backup" / "db"
    d.mkdir(parents=True)
    for i in range(12):
        (d / f"py_qis_20260101_0000{i:02d}.sqlite").write_bytes(b"x")
    (d / "qis_20260101_0200.sqlite").write_bytes(b"v6")              # v6 의 백업은 건드리지 않음
    w = Writer(p.parent, user_name=G["user"])
    w.save("defects", "dz1", {"id": "dz1", "date": "2026-11-01"})
    w.close()
    mine = sorted(d.glob("py_qis_*.sqlite"))
    assert len(mine) == W.KEEP_SAFETY and mine[-1] == w.last_backup and (d / "qis_20260101_0200.sqlite").exists()

    class Boom(Exception):
        pass

    def fail(self, *a, **k):
        raise Boom()
    w2 = Writer(p.parent, user_name=G["user"])
    w2.db.conn = _Wrap(w2.db.conn, fail)
    with pytest.raises(Boom):
        w2.save("defects", "dz2", {"id": "dz2", "date": "2026-11-01"})
    assert not list(d.glob("*.tmp"))                                  # 실패해도 임시 파일을 남기지 않음
    w2.db.conn = w2.db.conn.inner
    w2.close()


class _Wrap:
    """연결의 backup 만 바꿔 실패를 흉내 냄."""

    def __init__(self, inner, backup):
        self.inner, self._b = inner, backup

    def backup(self, *a, **k):
        return self._b(self, *a, **k)

    def __getattr__(self, k):
        return getattr(self.inner, k)


def test_db_url_and_env_follow_v6_config(tmp_path, monkeypatch):
    """qis.json 의 db_url 로 DB 가 다른 폴더에 있어도 설정은 데이터 폴더의 qis.json 에서 읽음 + QIS_* 환경변수가 앞섬."""
    data = tmp_path / "data"
    data.mkdir()
    p = base_db(tmp_path / "elsewhere")
    (data / "qis.json").write_text(json.dumps({"db_url": f"sqlite:///{p}", "rules_mode": "enforce",
                                               "backup_dir": str(tmp_path / "bk")}), encoding="utf-8")
    w = Writer(data, user_name=G["user"], today=G["today"])
    assert w.db_path == p and w.rules_mode == "enforce"
    r = w.save("defects", "dz1", {"id": "dz1", "date": ""})
    assert not r["ok"] and r["message"] == "발생일을 입력하세요"
    w.close()
    assert len(list((tmp_path / "bk" / "db").glob("py_qis_*.sqlite"))) == 1
    monkeypatch.setenv("QIS_RULES_MODE", "off")
    monkeypatch.setenv("QIS_MAX_RECORD_MB", "0.0001")
    w = Writer(data, user_name=G["user"], backup=False)
    assert w.rules_mode == "off"
    assert w.save("defects", "dz2", {"id": "dz2", "date": ""})["ok"]
    r = w.save("defects", "dz3", {"id": "dz3", "date": "2026-11-01", "desc": "a" * 200})
    assert not r["ok"] and "최대 0.0001MB" in r["message"]
    w.close()
    rel = base_db(tmp_path / "data2")                                   # 상대 경로 db_url = 데이터 폴더 기준
    (tmp_path / "data3").mkdir()
    (tmp_path / "data3" / "qis.json").write_text(json.dumps({"db_url": "sqlite:///../data2/qis.db"}), encoding="utf-8")
    assert Writer(tmp_path / "data3", user_name=G["user"], backup=False).db_path.resolve() == rel.resolve()
    monkeypatch.setenv("QIS_DB_URL", f"sqlite:///{rel}")                 # 환경변수가 qis.json 보다 앞섬
    w = Writer(data, user_name=G["user"], backup=False)
    assert w.db_path == rel
    w.close()


def test_refuses_newer_relational_version(tmp_path):
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='2' WHERE k='rel'")
    c.commit()
    c.close()
    with pytest.raises(WriteError, match="더 새 판"):
        Writer(p.parent)
    c = sqlite3.connect(str(p))
    assert c.execute("SELECT v FROM meta WHERE k='rel'").fetchone()[0] == "2"   # 되돌리지 않음
    c.close()


def test_refuses_other_schema(tmp_path):
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='3' WHERE k='schema'")
    c.commit()
    c.close()
    with pytest.raises(WriteError, match="스키마 3"):
        Writer(p.parent)


def test_refuses_db_without_v6_tables(data_dir):
    with pytest.raises(WriteError, match="v6.1 을 한 번 실행"):
        Writer(data_dir)


def test_rebuilds_relational_when_version_differs(tmp_path):
    p = base_db(tmp_path / "d")
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v='0' WHERE k='rel'")
    c.execute("DELETE FROM defects")
    c.commit()
    c.close()
    Writer(p.parent, user_name=G["user"], backup=False).close()
    c = sqlite3.connect(str(p))
    assert c.execute("SELECT v FROM meta WHERE k='rel'").fetchone()[0] == "1"
    assert c.execute("SELECT COUNT(*) FROM defects").fetchone()[0] == 5
    c.close()


def test_rules_mode_from_qis_json(tmp_path):
    p = base_db(tmp_path / "d")
    (tmp_path / "d" / "qis.json").write_text(json.dumps({"rules_mode": "enforce"}), encoding="utf-8")
    w = Writer(p.parent, user_name=G["user"], backup=False)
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


@pytest.mark.parametrize("text,msg", [(json.dumps({"db_url": "D:/share/qis.db"}), "db_url 형식"),
                                      (json.dumps({"db_url": "postgres://x"}), "PostgreSQL"),
                                      ("{ 깨진", "형식이 올바르지 않습니다")])
def test_writer_bad_config_stops(tmp_path, text, msg):
    p = base_db(tmp_path / "d")
    (p.parent / "qis.json").write_text(text, encoding="utf-8")
    with pytest.raises(WriteError, match=msg):
        Writer(p.parent)
