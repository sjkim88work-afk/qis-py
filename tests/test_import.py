"""JSON 백업 가져오기 (6단계-사2b) — qis/write/importer.py · 설정 › 데이터 · 백업 '가져오기: 개인판 HTML 백업 (JSON)'.

- v6 골든 (tools/make_import_golden.py, v6.1 store.import_with_photos 를 빈 DB 에 돌림): 건수 · 기록 (순서 · 판 · 내용) · files 표 ·
  새 변경 이력 · files/ 의 파일이 같음 (이상한 항목 · 겹친 id · 정보만 있는 사진 · 이미 있던 다른 내용의 사진 포함).
- 거부 (JSON 아님 · 모양 틀림 · 기록이 있는데 바꾸기 아님 · 첨부 id · 첨부 크기 · 바꾸기 전 사본 실패) 면 qis.db (모든 표) · files/ 모두 그대로.
- 중간에 실패하면 (관계형 표 · 첨부 쓰기) DB 는 ROLLBACK, 이미 쓴 첨부는 되돌림.
- 바꾸기: 사본을 만든 뒤 지금 기록은 '지움' (이전 판 보관) · 백업 내용으로. 화면 · 메모리도 새 기록으로.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from test_write_golden import base_db

from qis import backup as B
from qis.write import Writer
from qis.write import importer as IM
from qis.domain.model import Db
from qis.db import Store
from qis.paths import db_path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_import_golden as MG  # noqa: E402

GOLD = json.loads((Path(__file__).parent / "golden" / "import_v61.json").read_text(encoding="utf-8"))


def dbhash(p: Path) -> str:
    """모든 표의 모든 줄 (WAL 포함)."""
    c = sqlite3.connect(str(p))
    tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    rows = [(t, sorted(map(repr, c.execute(f'SELECT * FROM "{t}"').fetchall()))) for t in tabs]
    c.close()
    return hashlib.sha1(repr(rows).encode()).hexdigest()


def tree(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()} if Path(d).exists() else {}


def empty(tmp_path) -> Path:
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    MG.seed_files(data)
    return data


def full(tmp_path) -> Path:
    data = tmp_path / "data"
    base_db(data)
    MG.seed_files(data)
    return data


def test_tool_backup_matches():
    assert json.loads(json.dumps(MG.backup(), ensure_ascii=False)) == GOLD["backup"] and GOLD["pre"] == MG.PRE


def test_same_as_v6(tmp_path):
    data = empty(tmp_path)
    w = Writer(data, backup=False)
    try:
        a0 = w.db.q1("SELECT COALESCE(MAX(id),0) n FROM audit")["n"]
        res = IM.import_backup(w, json.loads(json.dumps(GOLD["backup"])))
        g = GOLD["out"]
        assert res == {"imported": g["cnt"], "kept": ""}
        recs = [[r["coll"], r["id"], r["rev"], r["deleted"], json.loads(r["data"])] for r in w.db.q("SELECT * FROM records ORDER BY seq")]
        assert recs == g["records"]
        assert [dict(r) for r in w.db.q("SELECT id,name,mime,size,kind,deleted FROM files ORDER BY id")] == g["files"]
        audit = [[r["action"], r["coll"], r["rec_id"], r["label"], json.loads(r["detail"]) if r["detail"] else None]
                 for r in w.db.q("SELECT * FROM audit WHERE id>? ORDER BY id", (a0,))]
        assert audit == g["audit"]
        assert MG.disk(data / "files") == g["disk"]
        stored = {r["id"]: json.loads(r["data"]) for r in w.db.q("SELECT id,data FROM records WHERE coll='doc'")}
        assert stored["bom"] == GOLD["backup"]["bom"]
        assert w.db.q1("SELECT COUNT(*) n FROM defects")["n"] == g["cnt"]["defects"]        # 관계형 표도 다시 만듦
    finally:
        w.close()


def test_preview_counts():
    assert IM.preview(GOLD["backup"]) == {k: v for k, v in GOLD["out"]["cnt"].items() if not k.startswith("photos")}


@pytest.mark.parametrize("kind", ["notjson", "list", "nodefects", "settingslist", "exists", "badphoto", "bigphoto", "backupfail"])
def test_refused_changes_nothing(tmp_path, monkeypatch, kind):
    data = full(tmp_path) if kind in ("exists", "backupfail") else empty(tmp_path)
    w = Writer(data, backup=False)
    try:
        h0, f0 = dbhash(data / "qis.db"), tree(data / "files")
        b = json.loads(json.dumps(GOLD["backup"]))
        f = tmp_path / "b.json"
        replace = False
        if kind == "notjson":
            f.write_text("{ 깨진", encoding="utf-8")
        elif kind == "list":
            f.write_text("[]", encoding="utf-8")
        elif kind == "nodefects":
            del b["defects"]
        elif kind == "settingslist":
            b["settings"] = []
        elif kind == "badphoto":
            b["photos"].append({"id": "../밖", "data": "data:image/png;base64,AAAA"})
        elif kind == "bigphoto":
            w.cfg["max_file_mb"] = 0.00001
        elif kind == "backupfail":
            replace = True
            monkeypatch.setattr(B, "_integrity", lambda con: "손상 (시험)")
        if kind not in ("notjson", "list"):
            f.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        with pytest.raises((IM.ImportRefused, B.BackupError)) as ei:
            IM.import_backup(w, IM.read_json(f), replace=replace)
        if kind in ("notjson", "list", "nodefects", "settingslist"):
            assert str(ei.value).startswith(IM.FORMAT_MSG)
        if kind == "exists":
            assert str(ei.value) == "이미 기록이 있습니다"
        if kind == "badphoto":
            assert str(ei.value) == "첨부 형식이 올바르지 않습니다"
        if kind == "bigphoto":
            assert str(ei.value).startswith("첨부가 너무 큽니다 (최대 1e-05MB): ")
        assert dbhash(data / "qis.db") == h0 and tree(data / "files") == f0
    finally:
        w.close()


def _deep(n):
    v: list = []
    for _ in range(n):
        v = [v]
    return v


@pytest.mark.parametrize("depth", [65, 500, 100000])
@pytest.mark.parametrize("replace", [False, True])
def test_too_deep_refused(tmp_path, depth, replace):
    """너무 깊이 겹친 JSON (settings 의 목록 · 기록 안) 은 거부 — qis.db · files/ 그대로, 프로그램은 그대로 켜짐."""
    data = full(tmp_path) if replace else empty(tmp_path)
    w = Writer(data, backup=False)
    try:
        h0, f0 = dbhash(data / "qis.db"), tree(data / "files")
        f = tmp_path / "b.json"
        text = json.dumps(GOLD["backup"], ensure_ascii=False)
        x = "[" * depth + "]" * depth
        f.write_text(text[:-1] + ', "settings": {"owners": ' + x + "}}", encoding="utf-8")
        with pytest.raises(IM.ImportRefused) as ei:
            IM.import_backup(w, IM.read_json(f), replace=replace)
        assert str(ei.value).startswith(IM.FORMAT_MSG) and "깊이" in str(ei.value)
        b = json.loads(json.dumps(GOLD["backup"]))
        b["defects"][0]["deep"] = _deep(min(depth, 300))          # 기록 안 (read_json 을 거치지 않고 넘겨도)
        with pytest.raises(IM.ImportRefused, match="깊이"):
            IM.import_backup(w, b, replace=replace)
        assert dbhash(data / "qis.db") == h0 and tree(data / "files") == f0
    finally:
        w.close()
    store = Store(db_path(data))
    try:
        Db.from_store(store)                                      # 켤 때와 같은 길로 읽힘
    finally:
        store.close()
    assert IM.too_deep(_deep(63)) is False and IM.too_deep(_deep(64)) is True          # _deep(n) = n+1 단계


def test_unreadable_import_rolls_back(tmp_path, monkeypatch):
    """넣은 기록을 프로그램이 읽지 못하면 (Db.from_records 실패) 가져오지 않음 — 묶음 ROLLBACK, 첨부도 쓰지 않음."""
    data = full(tmp_path)
    w = Writer(data, backup=False)
    try:
        h0, f0 = dbhash(data / "qis.db"), tree(data / "files")
        import qis.domain.model as M
        real = M.Db.from_records

        def boom(recs, *a, **k):
            if any(r["coll"] == "defects" and r["id"] == GOLD["backup"]["defects"][0]["id"] for r in recs):
                raise RecursionError("시험")
            return real(recs, *a, **k)
        monkeypatch.setattr(M.Db, "from_records", staticmethod(boom))
        with pytest.raises(IM.ImportRefused, match="프로그램이 읽지 못합니다"):
            IM.import_backup(w, json.loads(json.dumps(GOLD["backup"])), replace=True)
        assert dbhash(data / "qis.db") == h0 and tree(data / "files") == f0
    finally:
        w.close()


@pytest.mark.parametrize("where", ["rebuild", "file2", "audit"])
def test_crash_rolls_back_db_and_files(tmp_path, monkeypatch, where):
    data = full(tmp_path)
    w = Writer(data, backup=False)
    try:
        h0, f0 = dbhash(data / "qis.db"), tree(data / "files")
        if where == "rebuild":
            monkeypatch.setattr(w.rel, "rebuild", lambda c: (_ for _ in ()).throw(RuntimeError("시험")))
        if where == "file2":
            real = os.replace
            n = {"i": 0}

            def rep(a, b):
                if str(b).endswith(".json") and "files" in str(b) and "_versions" not in str(b):
                    n["i"] += 1
                    if n["i"] == 5:                         # 넷째 (ph_old — 예전 내용을 바꿈) 까지 쓴 뒤
                        raise OSError("디스크 꽉 참 (시험)")
                return real(a, b)
            monkeypatch.setattr(os, "replace", rep)
        if where == "audit":
            real_audit = w.db.audit

            def audit(c, **k):
                if k.get("action") == "file.add" and k.get("rec_id") == "ph3":
                    raise RuntimeError("시험")
                return real_audit(c, **k)
            monkeypatch.setattr(w.db, "audit", audit)
        bk0 = tree(data / "backup")
        with pytest.raises((RuntimeError, OSError)):
            IM.import_backup(w, json.loads(json.dumps(GOLD["backup"])), replace=True)
        assert dbhash(data / "qis.db") == h0
        assert tree(data / "files") == f0                          # 새 첨부 · 보관본은 지우고 바뀐 첨부는 예전 내용으로
        assert len(tree(data / "backup")) > len(bk0)                # 바꾸기 전 사본은 남음 (해롭지 않음)
    finally:
        w.close()


def test_replace(tmp_path):
    data = full(tmp_path)
    w = Writer(data, backup=False)
    try:
        before = {(r["coll"], r["id"]): r["rev"] for r in w.db.q("SELECT coll,id,rev FROM records WHERE deleted=0")}
        res = IM.import_backup(w, json.loads(json.dumps(GOLD["backup"])), replace=True)
        kept = Path(res["kept"])
        assert kept.name.endswith("_import.sqlite") and kept.exists()
        assert {(r["coll"], r["id"]) for r in w.db.q("SELECT coll,id FROM records WHERE deleted=0")} == \
            {(c, i) for c, i, _, d, _ in GOLD["out"]["records"] if not d}
        for (coll, rid), rev in before.items():                     # 지금 기록은 지움 + 이전 판 보관
            r = w.db.q1("SELECT deleted,rev FROM records WHERE coll=? AND id=?", (coll, rid))
            assert w.db.q1("SELECT 1 FROM record_versions WHERE coll=? AND id=? AND rev=?", (coll, rid, rev))
            assert r["rev"] == rev + (1 if r["deleted"] else 2)        # 백업에도 있는 id: 지움 (+1) → 되살림 (+1) — v6 put
        assert ("doc", "settings") in before
        assert B.check(kept)["records"] == {k: v for k, v in {"defects": 5, "doc": 1, "ncrs": 2, "parts": 1, "receipts": 3, "suppliers": 3}.items()}
        assert json.loads(w.db.get_meta("last_backup"))["db"] == kept.name       # 마지막 백업 = 바꾸기 전 사본
        acts = [r["action"] for r in w.db.q("SELECT action FROM audit ORDER BY id")]
        assert "reset" in acts and acts.count("import") == 1 and acts[acts.index("reset") - 1] == "backup"
    finally:
        w.close()


def test_photo_same_and_restored(tmp_path):
    """v6 put_many: 같은 내용 · 살아 있음 → 할 일 없음 (쓰기 · 이력 없음). 목록에서 '지움' 이었던 첨부 → 되살림 (file.restore)."""
    data = empty(tmp_path)
    ph = {p["id"]: p for p in GOLD["backup"]["photos"] if isinstance(p, dict) and p.get("id")}
    c = sqlite3.connect(str(data / "qis.db"))
    for fid, dele in (("ph1", 0), ("doc1", 1)):
        f = data / "files" / fid[:2] / f"{fid}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(ph[fid], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        c.execute("INSERT INTO files(id,name,mime,size,kind,created_at,created_by,deleted) VALUES(?,?,?,?,?,?,?,?)",
                  (fid, "예전", "", 1, "photo", "2020-01-01", "x", dele))
    c.commit()
    c.close()
    os.utime(data / "files" / "ph" / "ph1.json", (1, 1))
    w = Writer(data, backup=False)
    try:
        a0 = w.db.q1("SELECT COALESCE(MAX(id),0) n FROM audit")["n"]
        b = json.loads(json.dumps(GOLD["backup"]))
        b["bom"] = ["목록은 무시"]                                     # v6: bom 은 객체일 때만
        IM.import_backup(w, b)
        assert (data / "files" / "ph" / "ph1.json").stat().st_mtime == 1          # 다시 쓰지 않음
        assert dict(w.db.q1("SELECT name,deleted FROM files WHERE id='ph1'")) == {"name": "예전", "deleted": 0}
        assert dict(w.db.q1("SELECT name,size,deleted FROM files WHERE id='doc1'")) == {"name": "통보서.pdf", "size": 1234, "deleted": 0}
        acts = {(r["action"], r["rec_id"]) for r in w.db.q("SELECT action,rec_id FROM audit WHERE id>? AND coll='files'", (a0,))}
        assert ("file.restore", "doc1") in acts and not any(fid == "ph1" for _, fid in acts)
        assert ("file.add", "doc1") not in acts
        vers = data / "files" / "_versions"
        assert not list(vers.glob("ph1_*")) and not list(vers.glob("doc1_*"))       # 같은 내용 — 보관본 없음
        assert w.db.q1("SELECT 1 FROM records WHERE coll='doc' AND id='bom'") is None
    finally:
        w.close()


# ---------------------------------------------------------------- 화면
from qis.db import Store  # noqa: E402
from qis.paths import db_path  # noqa: E402
from qis.ui.main_window import MainWindow  # noqa: E402
from qis.ui.pages import data_tab as DT  # noqa: E402


@pytest.fixture
def win(tmp_path, qapp, monkeypatch):
    boxes = []
    for k in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda parent, title, text, *a, k=k: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = full(tmp_path)
    w = Writer(data, backup=False)
    store = Store(db_path(data))
    m = MainWindow(store, w, data_dir=data)
    m.boxes, m.data = boxes, data
    yield m
    m.close()
    w.close()
    store.close()


def _pane(m):
    m.go("data")
    page = m.stack.currentWidget()
    page.go_tab("backup")
    return page.pane


def test_ui_import_replace(win, tmp_path, monkeypatch):
    f = tmp_path / "QIS_최신백업.json"
    f.write_text(json.dumps(GOLD["backup"], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(f)])
    asks = []
    monkeypatch.setattr(DT, "ASK", [lambda parent, title, text: asks.append((title, text)) or True])
    db0 = win.db
    p = _pane(win)
    assert p.btn["json"].isEnabled()
    p.btn["json"].click()
    assert asks[0][0] == "QIS — 가져오기" and asks[0][1].startswith("QIS_최신백업.json\n\n이미 기록이 있습니다.")
    kind, _, msg = win.boxes[-1]
    assert kind == "information" and msg.startswith("가져왔습니다: suppliers 6, parts 30, defects 13") and "이전 DB 보관: " in msg
    assert "photos 3, photos_meta_only 2" in msg
    assert win.db is not db0 and len(win.db.c["defects"]) == 13
    assert all(getattr(win.stack.widget(i), "db", win.db) is win.db for i in win.index.values())


def test_ui_import_cancel_and_bad(win, tmp_path, monkeypatch):
    h0 = dbhash(win.data / "qis.db")
    f = tmp_path / "x.json"
    f.write_text("[1,2]", encoding="utf-8")
    pick = [str(f)]
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: pick[0]])
    monkeypatch.setattr(DT, "ASK", [lambda *a: False])
    p = _pane(win)
    p.btn["json"].click()
    assert win.boxes[-1][2].startswith("하지 못했습니다: QIS 백업 형식이 아닙니다")
    f.write_text(json.dumps(GOLD["backup"], ensure_ascii=False), encoding="utf-8")
    n = len(win.boxes)
    p.btn["json"].click()                                          # 바꿀까요? → 아니오
    pick[0] = ""
    p.btn["json"].click()
    assert len(win.boxes) == n and dbhash(win.data / "qis.db") == h0


def test_ui_readonly(tmp_path, qapp):
    data = full(tmp_path)
    store = Store(db_path(data))
    try:
        m = MainWindow(store, None, "보기 전용 (시험)", data_dir=data)
        p = _pane(m)
        assert not p.btn["json"].isEnabled()
        p.import_json()
        m.close()
    finally:
        store.close()


def test_ui_unexpected_error_shows_message(win, tmp_path, monkeypatch):
    f = tmp_path / "x.json"
    f.write_text(json.dumps(GOLD["backup"], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(f)])
    monkeypatch.setattr(DT, "ASK", [lambda *a: True])
    monkeypatch.setattr(IM, "has_records", lambda w: (_ for _ in ()).throw(RecursionError("시험")))
    p = _pane(win)
    p.btn["json"].click()
    assert win.boxes[-1][0] == "warning" and win.boxes[-1][2].startswith("하지 못했습니다: RecursionError: 시험")
