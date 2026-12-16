"""첨부 (7단계-가) — 공용 첨부 상자 (qis/ui/attach_box.py) · 저장 (qis/write/attach.py) · 화면마다 붙이기 · 빼기 · 열기 (offscreen, 실제 qis.db).

- 상자: 파일 선택 · 끌어다 놓기 · 붙여넣기 (그림 · 파일, 글자는 칸에 그대로) · 사진만 받는 칸 · 빼기 (사진은 물음) · 설명 · 보기 전용 · 열기
  (그림은 크게 보기, PDF 는 임시 폴더에서 열기, 실행 파일 · 매크로 문서는 저장 창).
- 저장 (데이터 안전): 파일 먼저 → 한 묶음 (files 표 · 이력 → 기록). 기록이 거부 · 중간 실패 · 같은 번호 다른 내용이면
  qis.db 해시 · files/ (보관본까지) · 메모리 모두 처음 그대로. 뺀 첨부는 _trash 로 (못 옮기면 알림).
- 화면: 불량 사진 (저장 모양 · 설명 고침 → _versions · 빼기 → _trash · 이슈 사진 복사) …
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDropEvent, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox, QVBoxLayout, QWidget
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui import attach_box as AB
from qis.ui.pages import defect_form as UF
from qis.write import Writer

TODAY = "2026-12-15"


def dbhash(p: Path) -> str:
    c = sqlite3.connect(str(p))
    tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    rows = [(t, sorted(map(repr, c.execute(f'SELECT * FROM "{t}"').fetchall()))) for t in tabs]
    c.close()
    return hashlib.sha1(repr(rows).encode()).hexdigest()


def tree(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(Path(d).rglob("*")) if p.is_file()} if Path(d).exists() else {}


def png(tmp_path, name="사진.png", w=40, h=30, color=0xFF3366CC) -> Path:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(color)
    p = tmp_path / name
    img.save(str(p), "PNG")
    return p


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    db.data_dir = data
    w = Writer(data, today=TODAY, backup=False)
    boxes, asked, opened, saved_as = [], [], [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    ans = {"confirm": True, "pick": [], "save_as": ""}
    monkeypatch.setitem(AB.UI, "pick", lambda parent, title, flt: ans["pick"])
    monkeypatch.setitem(AB.UI, "confirm", lambda parent, title, body: asked.append((title, body)) or ans["confirm"])
    monkeypatch.setitem(AB.UI, "open_url", lambda p: opened.append(Path(p)))
    monkeypatch.setitem(AB.UI, "save_as", lambda parent, name: saved_as.append(name) or ans["save_as"])
    monkeypatch.setitem(AB.UI, "lightbox", lambda parent, recs, i: opened.append(("lightbox", [r["id"] for r in recs], i)))
    yield {"data": data, "store": store, "db": db, "writer": w, "boxes": boxes, "asked": asked, "ans": ans, "opened": opened,
           "saved_as": saved_as, "tmp": tmp_path}
    w.close()
    store.close()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _file(data, fid) -> dict:
    return json.loads((data / "files" / fid[:2] / f"{fid}.json").read_text(encoding="utf-8"))


def _files_rows(data) -> list:
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT id,name,mime,size,kind,deleted FROM files ORDER BY id").fetchall()
    c.close()
    return r


def _audit(data, a0=0) -> list:
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT action,coll,rec_id FROM audit WHERE id>? ORDER BY id", (a0,)).fetchall()
    c.close()
    return r


def _a0(data) -> int:
    c = sqlite3.connect(str(data / "qis.db"))
    n = c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
    c.close()
    return n


def _defect(db):
    return next(d for d in db.defects if not d.get("photos"))


# ---------------------------------------------------------------- 상자
def _host(box) -> tuple[QWidget, QLineEdit]:
    w = QWidget()
    v = QVBoxLayout(w)
    e = QLineEdit()
    v.addWidget(e)
    v.addWidget(box)
    w.show()
    return w, e


def test_box_pick_drop_paste_remove(env):
    db, tmp = env["db"], env["tmp"]
    seen = []
    b = AB.AttachBox(db, [], mode="photo", paste="window", notify=seen.append)
    host, edit = _host(b)
    env["ans"]["pick"] = [str(png(tmp))]
    assert b.pick() == 1 and len(b.items) == 1 and b.items[0]["name"] == "사진.png" and b.items[0]["isNew"]
    assert b.items[0]["data"].startswith("data:image/jpeg;base64,")
    # 끌어다 놓기 — 그림이 아닌 파일은 사진 칸이 받지 않음
    doc = tmp / "a.pdf"
    doc.write_bytes(b"%PDF-1.4")
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(doc))])
    b.dropEvent(QDropEvent(QPoint(1, 1), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert len(b.items) == 1 and seen[-1] == "이미지 파일만 첨부할 수 있습니다"
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(png(tmp, "끌어옴.png")))])
    b.dropEvent(QDropEvent(QPoint(1, 1), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert [r["name"] for r in b.items] == ["사진.png", "끌어옴.png"]
    # 붙여넣기 — 클립보드의 그림은 'image.png' 로. 글자만 있으면 칸에 그대로 붙음
    QGuiApplication.clipboard().setText("글자")
    edit.setFocus()
    QTest.keyClick(edit, Qt.Key_V, Qt.ControlModifier)
    assert edit.text() == "글자" and len(b.items) == 2
    img = QImage(20, 10, QImage.Format_RGB32)
    img.fill(0xFF00AA00)
    QGuiApplication.clipboard().setImage(img)
    QTest.keyClick(edit, Qt.Key_V, Qt.ControlModifier)
    assert [r["name"] for r in b.items][-1] == "image.png" and seen[-1] == "사진 1장 붙여넣음" and edit.text() == "글자"
    # 설명 · 빼기 (v6 removePhoto — 새 사진도 묻고 (아래 글 없음), 빼도 removed 에 들지 않음)
    b.set_caption(0, "불량부위")
    assert b.items[0]["caption"] == "불량부위" and not b.dirty
    assert b.remove(2) and env["asked"] == [("사진을 삭제할까요?", "image.png")] and not b.removed and len(b.items) == 2
    host.close()


def test_box_existing_remove_asks_and_readonly(env):
    db, data = env["db"], env["data"]
    (data / "files" / "ph").mkdir(parents=True)
    (data / "files" / "ph" / "ph1.json").write_text(json.dumps({"id": "ph1", "name": "옛.png", "caption": "앞",
                                                               "data": "data:image/png;base64,iVBORw0KGgo="}), encoding="utf-8")
    b = AB.AttachBox(db, ["ph1", "없는것"], mode="photo", confirm_remove="저장을 눌러야 삭제됩니다")
    assert [r["id"] for r in b.items] == ["ph1", "없는것"] and b.items[1]["_missing"]
    env["ans"]["confirm"] = False
    assert not b.remove(0) and b.ids() == ["ph1", "없는것"]
    assert env["asked"][-1] == ("사진을 삭제할까요?", "앞\n\n저장을 눌러야 삭제됩니다")
    env["ans"]["confirm"] = True
    b.set_caption(0, "고침")
    assert b.dirty == {"ph1"} and len(b.dirty_recs()) == 1
    assert b.remove(0) and b.removed == ["ph1"] and not b.dirty
    assert b.remove(0) and b.removed == ["ph1"] and b.ids() == []          # 없는 첨부는 뺄 파일이 없음
    ro = AB.AttachBox(db, ["ph1"], mode="photo", editable=False, paste="window")
    env["ans"]["pick"] = [str(png(env["tmp"]))]
    assert ro.add_sources([AB.A.Source.from_path(png(env["tmp"]))]) == 0 and not ro.remove(0) and ro.ids() == ["ph1"]
    assert not ro.findChildren(AB.QPushButton)                            # 추가 · 삭제 단추 없음
    assert all(not e.isEnabled() for e in ro.findChildren(QLineEdit))


def test_box_open(env):
    db, tmp, opened = env["db"], env["tmp"], env["opened"]
    b = AB.AttachBox(db, [], mode="chip")
    env["ans"]["pick"] = [str(png(tmp)), str(tmp / "x.pdf"), str(tmp / "run.exe"), str(tmp / "m.xlsm")]
    (tmp / "x.pdf").write_bytes(b"%PDF-1.4 x")
    (tmp / "run.exe").write_bytes(b"MZ\x90\x00")
    (tmp / "m.xlsm").write_bytes(b"PK\x03\x04")
    assert b.pick() == 4
    assert [AB.A.is_doc(r) for r in b.items] == [False, True, True, True]
    b.open(0)
    assert opened[-1] == ("lightbox", [b.items[0]["id"]], 0)
    b.open(1)
    assert opened[-1].name == "x.pdf" and opened[-1].read_bytes() == b"%PDF-1.4 x" and opened[-1].parent.name == "QIS_열어보기"
    n = len(opened)
    env["ans"]["save_as"] = str(tmp / "받음.exe")
    b.open(2)
    assert len(opened) == n and env["saved_as"][-1] == "run.exe" and (tmp / "받음.exe").read_bytes() == b"MZ\x90\x00"
    b.open(3)
    assert len(opened) == n and env["saved_as"][-1] == "m.xlsm"           # 매크로 문서도 바로 열지 않음


# ---------------------------------------------------------------- 불량 사진
def test_defect_photos_add_caption_remove(env):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    d0 = _defect(db)
    rid = d0["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp, "a.png")), str(png(tmp, "b.jpg", color=0xFF00FF00))]
    assert f.photos.pick() == 2
    f.photos.set_caption(0, "불량부위")
    a0 = _a0(data)
    assert f.save()
    ids = _rec(data, "defects", rid)["photos"]
    assert len(ids) == 2 and db.by_id("defects", rid)["photos"] == ids
    p = _file(data, ids[0])
    assert list(p) == ["id", "defectId", "name", "caption", "data", "thumb", "createdAt", "updatedAt"]
    assert p["defectId"] == rid and p["caption"] == "불량부위" and p["name"] == "a.png" and AB.A.is_img_url(p["data"])
    rows = {r[0]: r for r in _files_rows(data)}
    assert rows[ids[0]][1:] == ("a.png", "", len(p["data"]) * 3 // 4, "photo", 0)
    acts = _audit(data, a0)
    assert [a[0] for a in acts[:2]] == ["file.add", "file.add"] and ("update", "defects", rid) in acts[2:]   # v6 순서: 첨부 → 기록
    # 설명 고치기 → 이전 내용은 _versions, file.replace
    f = UF.DefectForm(db, w, rid)
    f.photos.set_caption(1, "라벨")
    a0 = _a0(data)
    assert f.save()
    assert _file(data, ids[1])["caption"] == "라벨" and len(list((data / "files" / "_versions").glob(f"{ids[1]}_*.json"))) == 1
    assert ("file.replace", "files", ids[1]) in _audit(data, a0)
    # 빼기 → _trash · file.delete · 기록에서 빠짐
    f = UF.DefectForm(db, w, rid)
    assert f.photos.remove(0)
    a0 = _a0(data)
    assert f.save()
    assert _rec(data, "defects", rid)["photos"] == [ids[1]]
    assert not (data / "files" / ids[0][:2] / f"{ids[0]}.json").exists() and list((data / "files" / "_trash").glob(f"{ids[0]}_*.json"))
    acts = _audit(data, a0)
    assert acts[0] == ("file.delete", "files", ids[0]) and ("update", "defects", rid) in acts[1:]
    assert {r[0]: r[5] for r in _files_rows(data)}[ids[0]] == 1


def _refuse_defects(w, monkeypatch):
    orig = w._apply

    def apply(c, user, ch):
        if ch.get("coll") == "defects":
            raise ValueError("시험: 거부")
        return orig(c, user, ch)
    monkeypatch.setattr(w, "_apply", apply)


def test_defect_photos_refused_save_changes_nothing(env, monkeypatch):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    assert f.save()                                                   # 먼저 사진 하나를 저장해 둠 (빼기 · 설명 고침도 봄)
    keep = _rec(data, "defects", rid)["photos"][0]
    f = UF.DefectForm(db, w, rid)
    f.photos.pick()
    f.photos.set_caption(0, "고침")
    env["ans"]["confirm"] = True
    h0, t0, mem = dbhash(data / "qis.db"), tree(data / "files"), json.dumps(db.by_id("defects", rid), ensure_ascii=False)
    _refuse_defects(w, monkeypatch)
    assert not f.save() and env["boxes"][-1][1] == "저장하지 못했습니다" and "시험: 거부" in env["boxes"][-1][2]
    assert dbhash(data / "qis.db") == h0 and tree(data / "files") == t0
    assert json.dumps(db.by_id("defects", rid), ensure_ascii=False) == mem and f.photos.has_changes()
    f2 = UF.DefectForm(db, w, rid)
    assert f2.photos.remove(0) and f2.photos.removed == [keep]
    assert not f2.save() and tree(data / "files") == t0 and dbhash(data / "qis.db") == h0


@pytest.mark.parametrize("where", ["rel", "audit"])
def test_defect_photos_crash_rolls_back(env, monkeypatch, where):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    h0, t0 = dbhash(data / "qis.db"), tree(data / "files")
    if where == "rel":
        monkeypatch.setattr(w.rel, "apply", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("시험: 중간 실패")))
    else:
        orig = w.db.audit
        monkeypatch.setattr(w.db, "audit", lambda c, **k: (_ for _ in ()).throw(RuntimeError("시험")) if k.get("action") == "file.add" else orig(c, **k))
    with pytest.raises(RuntimeError):
        f.save()
    assert dbhash(data / "qis.db") == h0 and tree(data / "files") == t0


def test_same_id_other_content_refused(env):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    fid = f.photos.items[0]["id"]
    p = data / "files" / fid[:2] / f"{fid}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"id":"남의 것"}', encoding="utf-8")
    h0, t0 = dbhash(data / "qis.db"), tree(data / "files")
    assert not f.save() and "덮어쓰지 않음" in env["boxes"][-1][2]
    assert dbhash(data / "qis.db") == h0 and tree(data / "files") == t0


def test_too_big_refused(env):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    w.cfg["max_file_mb"] = 0.0001
    h0, t0 = dbhash(data / "qis.db"), tree(data / "files")
    assert not f.save() and env["boxes"][-1][2] == "첨부가 너무 큽니다 (최대 0.0001MB): 사진.png"
    assert dbhash(data / "qis.db") == h0 and tree(data / "files") == t0


def test_trash_failure_is_reported(env, monkeypatch):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    assert f.save()
    fid = _rec(data, "defects", rid)["photos"][0]
    f = UF.DefectForm(db, w, rid)
    f.photos.remove(0)
    import shutil
    monkeypatch.setattr(shutil, "move", lambda *a: (_ for _ in ()).throw(OSError("잠김")))
    notes = []
    f.notify = notes.append
    assert f.save()
    assert _rec(data, "defects", rid)["photos"] == [] and (data / "files" / fid[:2] / f"{fid}.json").exists()
    assert "휴지통(_trash)으로 옮기지 못해" in " ".join(notes + [b[2] for b in env["boxes"]])


def test_defect_readonly_has_no_attach_controls(env):
    db = env["db"]
    d = next(x for x in db.defects)
    f = UF.DefectForm(db, None, d["id"])
    assert not f.photos.editable and not f.photos.findChildren(AB.QPushButton)
