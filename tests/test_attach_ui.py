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
from qis.ui.pages import issue_form as UI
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


GOLD = Path(__file__).parent / "golden"


def _seed(kind: str):
    """화면마다 쓰는 시험 기록 (다른 화면 시험과 같은 데이터) — (기록, 첨부 저장소에 미리 둘 파일)."""
    if kind == "issue":
        return json.loads((GOLD / "issueform_v61.json").read_text(encoding="utf-8"))["base"], {}
    if kind == "qrqc":
        return json.loads((GOLD / "qrqc_v61.json").read_text(encoding="utf-8"))["base"], {}
    if kind == "insp":
        g = json.loads((GOLD / "insp_v61.json").read_text(encoding="utf-8"))
        return next(s for s in g["sets"] if s["name"] == "검사")["records"], g["files"]
    if kind == "ncr":
        from test_ncr_ui import NCRS
        return [{"coll": "ncrs", "id": n["id"], "data": n} for n in NCRS], {}
    return [], {}


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch, request):
    data = tmp_path / "data"
    base_db(data)
    recs, files = _seed(getattr(request, "param", ""))
    if recs:
        w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
        r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in recs])
        assert all(x.get("ok") for x in r["results"])
        w0.close()
    for fid, rec in files.items():
        p = data / "files" / fid[:2] / f"{fid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    db.data_dir = data
    w = Writer(data, today=TODAY, backup=False)
    boxes, asked, opened, saved_as = [], [], [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    ans = {"confirm": True, "pick": [], "save_as": ""}
    monkeypatch.setitem(UI.UI_ASK, "confirm", lambda title, body: ans["confirm"])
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
    assert AB._PASTE.on and AB._PASTE.boxes == [b]
    host.close()
    assert not AB._PASTE.on and not AB._PASTE.boxes                     # 보이는 상자가 없으면 앱 이벤트 거르개를 뗌
    AB.AttachBox(db, [], mode="photo", paste="window")
    assert not AB._PASTE.on                                               # 보이지 않는 상자는 걸지 않음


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


def _pdf(tmp_path, name="통보서.pdf", body=b"%PDF-1.4 test") -> Path:
    p = tmp_path / name
    p.write_bytes(body)
    return p


DOC_KEYS = ["id", "kind", "name", "mime", "size", "data", "thumb", "createdAt"]       # v6 attDocRec (isNew 뺀 모양)


# ---------------------------------------------------------------- 이슈 사진
@pytest.mark.parametrize("env", ["issue"], indirect=True)
def test_issue_photos_and_copy_to_defect(env):
    from qis.domain import issue_form as IF
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    f = UI.IssueFormDialog(db, w, "u1")
    env["ans"]["pick"] = [str(png(tmp, "현장.png"))]
    assert f.photos.pick() == 1 and f.save()
    ids = _rec(data, "issues", "u1")["photos"]
    p = _file(data, ids[0])
    assert len(ids) == 1 and p["defectId"] == "u1" and p["name"] == "현장.png"           # v6 saveIssue — defectId 칸에 이슈 번호
    assert list(p) == ["id", "defectId", "name", "caption", "data", "thumb", "createdAt", "updatedAt"]
    dlg = UI.IssueDialog(db, w, "u1")
    assert dlg.ph_box.ids() == ids and not dlg.ph_box.editable
    # 이슈 → 불량 등록: 사진을 새 번호로 복사 (같은 그림, 다른 파일)
    d = UF.DefectForm(db, w, None, preset=IF.defect_preset(db, "u1"), issue_id="u1")
    it = d.photos.items
    assert len(it) == 1 and it[0]["id"] != ids[0] and it[0]["isNew"] and it[0]["data"] == p["data"] and it[0]["name"] == "현장.png"
    ro = UI.IssueFormDialog(db, None, "u1")
    assert not ro.photos.editable and not ro.photos.findChildren(AB.QPushButton)


# ---------------------------------------------------------------- NCR 첨부 · 통보서 사진
@pytest.mark.parametrize("env", ["ncr"], indirect=True)
def test_ncr_docs_dates_conc_and_photo_pick(env):
    from qis.ui.pages import ncr_form as UN
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    # 연결 불량 (d4) 에 사진 둘 — 통보서 사진 고르기에 나옴
    d = UF.DefectForm(db, w, "d4")
    env["ans"]["pick"] = [str(png(tmp, "a.png")), str(png(tmp, "b.png"))]
    d.photos.pick()
    assert d.save()
    phs = _rec(data, "defects", "d4")["photos"]
    seen = []
    dlg = UN.NcrDialog(db, w, "z1", notify=seen.append)
    assert dlg.picker is not None and list(dlg.picker.boxes) == phs
    dlg.picker.boxes[phs[1]].setChecked(False)
    assert dlg.f.excl == [phs[1]] and dlg.f.other
    # 대책서 파일 → 회신일이 비어 있으면 오늘
    env["ans"]["pick"] = [str(_pdf(tmp, "8D.pdf"))]
    assert dlg.docbox["replyDocs"].pick() == 1
    assert dlg.f.values["replyDate"] == TODAY and seen[-1] == "대책서 회신일을 오늘로 넣었습니다 — 실제 받은 날짜로 고칠 수 있습니다"
    # 특채: '없음' 이면 숨김, '특채 승인' 인데 문서가 없으면 경고
    dlg.show()
    dlg.set("concession", "없음")
    assert dlg.conc_wrap.isHidden()
    dlg.set("concession", "특채 승인")
    assert not dlg.conc_wrap.isHidden() and "승인 문서가 없습니다" in dlg.docbox["concDocs"].extra.text()
    env["ans"]["pick"] = [str(_pdf(tmp, "승인.pdf", b"%PDF-1.4 ok"))]
    assert dlg.docbox["concDocs"].pick() == 1
    assert dlg.docbox["concDocs"].extra.text() == ""
    a0 = _a0(data)
    assert dlg.save()
    n = _rec(data, "ncrs", "z1")
    assert n["photoExcl"] == [phs[1]] and n["replyDate"] == TODAY and len(n["replyDocs"]) == 1 and len(n["concDocs"]) == 1
    rd = _file(data, n["replyDocs"][0])
    assert list(rd) == DOC_KEYS and (rd["kind"], rd["name"], rd["mime"], rd["thumb"]) == ("doc", "8D.pdf", "application/pdf", "")
    assert rd["data"] == "data:application/pdf;base64," + __import__("base64").b64encode(b"%PDF-1.4 test").decode()
    assert [a[2] for a in _audit(data, a0) if a[0] == "file.add"] == [n["concDocs"][0], n["replyDocs"][0]]     # v6 concCommit → dkCommit
    assert {r[0]: r[4] for r in _files_rows(data)}[n["replyDocs"][0]] == "doc"
    # 빼기 → 저장하면 휴지통으로 · 기록에서 열쇠가 빠짐 (v6 — 비면 쓰지 않음)
    dlg = UN.NcrDialog(db, w, "z1")
    assert dlg.docbox["replyDocs"].remove(0)
    assert dlg.save()
    fid = n["replyDocs"][0]
    assert not _rec(data, "ncrs", "z1").get("replyDocs") and list((data / "files" / "_trash").glob(f"{fid}_*.json"))
    # 통보서 파일 → 통보일이 비어 있으면 오늘 (z2)
    seen.clear()
    dlg = UN.NcrDialog(db, w, "z2", notify=seen.append)
    env["ans"]["pick"] = [str(_pdf(tmp, "통보.pdf"))]
    dlg.docbox["noticeDocs"].pick()
    assert dlg.f.values["notifyDate"] == TODAY and seen[-1].startswith("통보일을 오늘로 넣었습니다")
    # 보기 전용
    ro = UN.NcrDialog(db, None, "z1", readonly_reason="시험")
    assert all(not b.editable for b in ro.docbox.values()) and all(not c.isEnabled() for c in ro.picker.boxes.values())


# ---------------------------------------------------------------- 진행 기록 증빙
def test_log_evidence_add_edit(env):
    from qis.ui.pages import logbook as UL
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    did = _defect(db)["id"]
    dlg = UL.LogDialog(db, w, did)
    dlg._act("add")
    assert dlg.ev is not None and dlg.ev.paste_scope is dlg.form
    env["ans"]["pick"] = [str(_pdf(tmp, "성적서.pdf")), str(png(tmp, "현장.png"))]
    assert dlg.ev.pick() == 2
    dlg.e_text.setPlainText("성적서 받음")
    assert dlg.commit()
    lg = _rec(data, "defects", did)["logs"][-1]
    assert lg["text"] == "성적서 받음" and len(lg["photos"]) == 2
    a, b = (_file(data, i) for i in lg["photos"])
    assert list(a) == DOC_KEYS and a["name"] == "성적서.pdf"
    assert list(b) == ["id", "name", "caption", "data", "thumb", "createdAt"] and b["name"] == "현장.png"   # v6 attImgRec (isNew 뺌)
    # 고른 기록의 증빙은 표 아래에
    i = len(dlg.book.own) - 1
    dlg.select_own(i)
    assert dlg._sel_box is not None and dlg._sel_box.ids() == lg["photos"]
    # 수정 — 하나 빼고 하나 더함. 뺀 파일은 지우지 않음 (v6 과 같음 — 이력이 씀)
    dlg._act("edit")
    assert dlg.ev.ids() == lg["photos"]
    dlg.ev.remove(0)
    env["ans"]["pick"] = [str(_pdf(tmp, "추가.pdf"))]
    dlg.ev.pick()
    dlg.e_reason.setText("증빙 바꿈")
    assert dlg.commit()
    lg2 = _rec(data, "defects", did)["logs"][-1]
    assert lg2["photos"][0] == lg["photos"][1] and len(lg2["photos"]) == 2 and lg2["hist"][-1]["photos"] == lg["photos"]
    assert (data / "files" / lg["photos"][0][:2] / f"{lg['photos'][0]}.json").exists()
    assert _file(data, lg2["photos"][1])["name"] == "추가.pdf"
    ro = UL.LogDialog(db, None, did, readonly_reason="시험")
    assert ro.ev is None


@pytest.mark.parametrize("env", ["ncr"], indirect=True)
def test_log_evidence_new_ncr_waits_for_save(env):
    from qis.ui.pages import ncr_form as UN
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    dlg = UN.NcrDialog(db, w, None)
    dlg.set("supplierId", "s3")
    dlg.set("basis", "기타")
    lw = dlg.logw
    assert lw.deferred and lw.mode == ("add",)
    lw.e_text.setPlainText("현장 확인")
    env["ans"]["pick"] = [str(png(tmp, "현장.png"))]
    lw.ev.pick()
    t0 = tree(data / "files")
    assert lw.commit() and tree(data / "files") == t0                        # 새 건 — 창을 저장할 때 함께
    # 둘째 기록 (증빙 있음) 을 붙였다가 지움 → 그 증빙은 저장하지 않음
    lw._act("add")
    lw.e_text.setPlainText("지울 기록")
    env["ans"]["pick"] = [str(_pdf(tmp, "버림.pdf"))]
    lw.ev.pick()
    gone = lw.ev.ids()[0]
    assert lw.commit()
    lw.select_own(len(lw.book.own) - 1)
    lw._act("del")
    assert [x["text"] for x in lw.book.own] == ["현장 확인"]
    # 쓰던 기록 (증빙만) 도 창 저장에 함께
    lw._act("add")
    env["ans"]["pick"] = [str(_pdf(tmp, "메일.pdf"))]
    lw.ev.pick()
    lw.e_text.setPlainText("메일 회신")
    dlg.set("supplierId", "s3")
    assert dlg.save()
    logs = _rec(data, "ncrs", dlg.saved_id)["logs"]
    assert [x["text"] for x in logs] == ["현장 확인", "메일 회신"]
    names = [_file(data, x["photos"][0])["name"] for x in logs]
    assert names == ["현장.png", "메일.pdf"] and "isNew" not in _file(data, logs[0]["photos"][0])
    assert not (data / "files" / gone[:2] / f"{gone}.json").exists() and gone not in {r[0] for r in _files_rows(data)}


# ---------------------------------------------------------------- 신속대응 항목 첨부
@pytest.mark.parametrize("env", ["qrqc"], indirect=True)
def test_qrqc_item_files(env):
    from qis.ui.pages import qrqc_form as UQ
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    dlg = UQ.QrqcDialog(db, w, "w3", crit="cont")
    env["ans"]["pick"] = [str(_pdf(tmp, "봉쇄.pdf")), str(png(tmp, "현장.png"))]
    assert dlg.ed_files.pick() == 2 and dlg.draft.dirty and len(dlg.draft.photos) == 2
    assert dlg.crit_save()
    ids = _rec(data, "qrqcs", "w3")["crit"]["cont"]["photos"]
    a, b = (_file(data, i) for i in ids)
    assert list(a) == [*DOC_KEYS, "isNew", "defectId"] and a["isNew"] is True and a["defectId"] == "w3"    # v6 qqAddFiles 모양 그대로
    assert list(b) == ["id", "name", "caption", "data", "thumb", "createdAt", "isNew", "defectId"]
    # 빼기 → 항목 저장 때 휴지통으로
    dlg = UQ.QrqcDialog(db, w, "w3", crit="cont")
    assert dlg.ed_files.ids() == ids and dlg.ed_files.remove(0)
    assert dlg.crit_save()
    assert _rec(data, "qrqcs", "w3")["crit"]["cont"]["photos"] == ids[1:] and list((data / "files" / "_trash").glob(f"{ids[0]}_*.json"))
    ro = UQ.QrqcDialog(db, None, "w3", readonly_reason="시험", crit="cont")
    assert ro.ed_files is None or not ro.ed_files.editable


# ---------------------------------------------------------------- 정기검사 성적서 · 첨부
@pytest.mark.parametrize("env", ["insp"], indirect=True)
def test_insp_boxes_and_history_links(env):
    from qis.domain import insp as IN
    from qis.ui.pages import insp as UP
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    dlg = UP.InspFormDialog(db, w, "x3")
    k0, k1 = (k for k, _ in IN.INSP_ITEMS[:2])
    keep = dlg.boxes[""].ids()
    assert keep == ["fA6", "fA9"]
    env["ans"]["pick"] = [str(_pdf(tmp, "기타.pdf"))]
    dlg.boxes[""].pick()
    env["ans"]["pick"] = [str(_pdf(tmp, "성적서1.pdf"))]
    dlg.boxes[k1].pick()
    env["ans"]["pick"] = [str(_pdf(tmp, "성적서0.pdf"))]
    dlg.boxes[k0].pick()
    assert dlg.boxes[""].remove(0)                                            # 있던 첨부 빼기
    a0 = _a0(data)
    assert dlg.save()
    r = _rec(data, "inspections", "x3")
    assert r["reportDocs"][0] == "fA9" and len(r["reportDocs"]) == 2
    f0, f1 = r["items"][k0]["certDocs"][0], r["items"][k1]["certDocs"][0]
    assert _file(data, f0)["isNew"] is True and list(_file(data, f0)) == [*DOC_KEYS, "isNew"]    # v6 saveInsp — 고른 그대로
    adds = [a[2] for a in _audit(data, a0) if a[0] == "file.add"]
    assert adds == [f0, f1, r["reportDocs"][1]]                              # 항목 순서 → 기타
    assert list((data / "files" / "_trash").glob("fA6_*.json"))           # 시험 파일은 files 표에 없어 이력은 없음 (v6 delete_many 와 같음)
    # 이력 표의 이름 → 열기
    h = UP.HistoryDialog(db, w, r["partNo"])
    row = next(i for i in range(h.table.rowCount()) if isinstance(h.table.cellWidget(i, 4), AB.QLabel)
               and "성적서0.pdf" in h.table.cellWidget(i, 4).text())
    h.table.cellWidget(row, 4).linkActivated.emit(f0)
    assert env["opened"][-1].name == "성적서0.pdf"
    ro = UP.InspFormDialog(db, None, "x3")
    assert all(not b.editable for b in ro.boxes.values())


# ---------------------------------------------------------------- FAR 요청서 사진 고르기
def test_far_photo_picker(env):
    from qis.ui.pages import inv as UV
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    d = UF.DefectForm(db, w, "d5")
    env["ans"]["pick"] = [str(png(tmp, f"{i}.png")) for i in range(7)]
    d.photos.pick()
    assert d.save()
    phs = _rec(data, "defects", "d5")["photos"]
    dlg = UV.InvDialog(db, w, "d5", stage="req")
    assert list(dlg.picker.boxes) == phs and dlg.picker.note.text() == "선택 7장 — 앞의 6장만 출력됩니다"
    dlg.picker.boxes[phs[0]].setChecked(False)
    assert dlg.picker.note.text() == "선택 6장" and dlg.f.photo_excl == [phs[0]]
    assert dlg.save()
    assert _rec(data, "defects", "d5")["inv"]["photoExcl"] == [phs[0]]
    ro = UV.InvDialog(db, None, "d5", readonly_reason="시험")
    assert all(not c.isEnabled() for c in ro.picker.boxes.values()) and ro.picker.excl == [phs[0]]


# ---------------------------------------------------------------- 저장 묶음의 경계 (검토 의견)
class _FailCommit:
    """COMMIT 만 실패하는 연결 (디스크 가득 등) — 나머지는 진짜 연결로."""

    def __init__(self, real):
        self.real = real

    def execute(self, sql, *a):
        if sql.strip().upper() == "COMMIT":
            raise sqlite3.OperationalError("database or disk is full")
        return self.real.execute(sql, *a)

    def __getattr__(self, k):
        return getattr(self.real, k)


def test_commit_failure_undoes_files(env, monkeypatch):
    db, w, data, tmp = env["db"], env["writer"], env["data"], env["tmp"]
    rid = _defect(db)["id"]
    f = UF.DefectForm(db, w, rid)
    env["ans"]["pick"] = [str(png(tmp))]
    f.photos.pick()
    assert f.save()                                                   # 사진 하나 저장해 둠 (설명 고침 → 바뀐 내용 되돌림도 봄)
    keep = _rec(data, "defects", rid)["photos"][0]
    f = UF.DefectForm(db, w, rid)
    f.photos.set_caption(0, "고침")
    f.photos.pick()                                                   # 새 사진
    h0, t0 = dbhash(data / "qis.db"), tree(data / "files")
    monkeypatch.setattr(w.db, "conn", _FailCommit(w.db.conn))
    with pytest.raises(sqlite3.OperationalError):
        f.save()
    monkeypatch.undo()
    assert not w.db.conn.in_transaction
    assert dbhash(data / "qis.db") == h0 and tree(data / "files") == t0   # 새 파일 지움 · 고친 사진은 예전 내용 · 보관본 없음
    assert _file(data, keep).get("caption") == ""


def _doc(fid: str, body: bytes = b"ABC") -> dict:
    import base64
    return {"id": fid, "kind": "doc", "name": f"{fid}.pdf", "mime": "application/pdf", "size": len(body),
            "data": "data:application/pdf;base64," + base64.b64encode(body).decode(), "thumb": "", "createdAt": "2026-12-15T00:00:00.000Z"}


def test_staged_write_failure_undoes_earlier_files(tmp_path, monkeypatch):
    from qis.write import attach as WA
    root = tmp_path / "files"
    WA.Staged(root, WA.FileOps(put=[_doc("old1")])).write(30)
    t0 = tree(root)
    calls = []
    real = WA._write_atomic

    def flaky(p, body, suffix=".tmp"):
        calls.append(p.name)
        if len(calls) == 3:                                           # 셋째 파일에서 디스크 오류
            raise OSError("디스크 가득")
        return real(p, body, suffix)
    monkeypatch.setattr(WA, "_write_atomic", flaky)
    ops = WA.FileOps(put=[_doc("new1"), _doc("old1", b"XYZ"), _doc("new2")], replace={"old1"})
    with pytest.raises(OSError):
        WA.Staged(root, ops).write(30)
    monkeypatch.setattr(WA, "_write_atomic", real)
    assert tree(root) == t0                                           # 첫 새 파일은 지움 · 바꾼 파일은 예전 내용 · 보관본도 지움
    assert calls[:3] == ["new1.json", "old1.json", "new2.json"]


def test_staged_trash_checks_ids_and_skips_puts(tmp_path):
    from qis.write import attach as WA
    root = tmp_path / "files"
    WA.Staged(root, WA.FileOps(put=[_doc("keep1"), _doc("gone1")])).write(30)
    bad = ["../x", "a/b", "_x", "점1"]                                # 모양이 틀린 id — 그 자리에 파일이 있어도 건드리지 않음
    for fid in bad:
        q = WA.path_of(root, fid)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text("{}", encoding="utf-8")
    st = WA.Staged(root, WA.FileOps(put=[_doc("keep1")], drop=["keep1", "gone1", *bad, "", 7, "없는것1"])).write(30)
    st.trash()
    assert WA.path_of(root, "keep1").exists()                         # 다시 넣는 첨부는 휴지통으로 옮기지 않음
    assert not WA.path_of(root, "gone1").exists() and [p.name.split("_")[0] for p in (root / "_trash").iterdir()] == ["gone1"]
    assert all(WA.path_of(root, fid).exists() for fid in bad) and st.trash_failed == []


def test_owner_refused_saves_no_owner_and_no_files(env):
    """주인 기록 둘 중 하나가 거부되면 다른 주인도 저장하지 않음 — 저장된 기록이 지운 첨부를 가리키지 않게."""
    from qis.write import attach as WA
    w, data = env["writer"], env["data"]
    t0 = tree(data / "files")
    ch = [{"coll": "defects", "id": "dx1", "data": {"id": "dx1", "photos": ["ph1"]}},
          {"coll": "issues", "id": "ix1", "data": {"id": "다른번호"}},            # 번호가 맞지 않아 거부
          {"coll": "parts", "id": "px1", "data": {"id": "px1"}}]                    # 주인이 아닌 기록은 따로 저장
    r = w.sync(ch, files=WA.FileOps(put=[_doc("ph1")]), owners=[("defects", "dx1"), ("issues", "ix1")])
    res = {x["coll"]: x for x in r["results"]}
    assert r["files"]["saved"] is False
    assert not res["defects"]["ok"] and res["defects"]["error"] == "linked" and not res["issues"]["ok"] and res["parts"]["ok"]
    assert _rec(data, "defects", "dx1") is None and tree(data / "files") == t0


def test_drop_of_reput_file_keeps_files_row(env):
    from qis.write import attach as WA
    w, data = env["writer"], env["data"]
    assert w.sync([], files=WA.FileOps(put=[_doc("keep1")]))["files"]["saved"]
    assert w.sync([], files=WA.FileOps(put=[_doc("keep1")], drop=["keep1"]))["files"]["saved"]
    con = sqlite3.connect(data / "qis.db")
    assert con.execute("SELECT deleted FROM files WHERE id='keep1'").fetchone()[0] == 0
    con.close()
    assert WA.path_of(data / "files", "keep1").exists()
