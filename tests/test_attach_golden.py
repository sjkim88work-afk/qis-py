"""첨부 (7단계-가) — v6.1 골든 (tools/make_attach_golden.py) 과 비교.

1. 기록 (qis/attach.py ↔ v6 attImgRec · attDocRec 을 크롬에서 돌린 결과):
   - 키 순서 · name · caption · isNew · 문서의 kind · mime · size · data (내용 그대로) 가 같음. id 는 v6 uid 모양, createdAt 은 ISO.
   - 줄인 사진 · 작은 그림: 크기 (긴 변 · 반올림 · EXIF 방향) 가 같고, 평균 픽셀 차이가 작음 (사진 1.5/255 · 작은 그림 4/255 미만 — 크롬 canvas 와
     Qt 의 줄이는 방식이 달라 바이트는 다름. 줄이지 않는 그림은 JPEG 픽셀이 같음). 용량은 v6 의 1.05배 이하.
   - '원본 그대로' 는 data 가 글자까지 같음. 열 수 없는 그림 · 빈 파일 · 한도 넘음은 같은 안내.
2. 저장소 (qis/write/attach.py ↔ v6 files.py put_many · delete_many): 단계마다 files 표 · 새 변경 이력 · files/ 가 같음.
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from test_write_golden import base_db

from qis import attach as A
from qis.write import Writer
from qis.write.attach import AttachRefused, FileOps

GOLD = json.loads((Path(__file__).parent / "golden" / "attach_v61.json").read_text(encoding="utf-8"))
CASES = {c["case"]: c for c in GOLD["cases"]}
UID = re.compile(r"^[0-9a-z]{8}[0-9a-z]{1,7}$")
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


def _img(u: str) -> QImage:
    img = QImage()
    assert img.loadFromData(base64.b64decode(u.split(",", 1)[1]))
    return img.convertToFormat(QImage.Format_RGB32)


def _diff(a: QImage, b: QImage) -> float:
    """두 그림의 평균 픽셀 차이 (0~255, 채널 평균)."""
    assert (a.width(), a.height()) == (b.width(), b.height())
    pa, pb = bytes(a.constBits()), bytes(b.constBits())
    return sum(abs(x - y) for x, y in zip(pa, pb)) / len(pa) * 4 / 3


def _src(c) -> A.Source:
    return A.Source.from_bytes(c["name"], base64.b64decode(c["b64"]), c["type"])


def test_tool_inputs_match(qapp):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import make_attach_golden as MG
    assert [(c["case"], base64.b64encode(c["b64"]).decode()) for c in MG.inputs()] == [(c["case"], c["b64"]) for c in GOLD["cases"]]
    assert MG.steps() == GOLD["steps"]


@pytest.mark.parametrize("case", [c["case"] for c in GOLD["cases"] if c["fn"] == "img"])
def test_img_rec_same_as_v6(qapp, case):
    c = CASES[case]
    S = {"photoMax": 1600, "photoQ": 80, "photoOrig": 0, **(c.get("S") or {})}
    if c["err"]:
        with pytest.raises(A.AttachError) as ei:
            A.img_rec(_src(c), S)
        assert str(ei.value) == c["err"]
        return
    rec, notes = A.img_rec(_src(c), S)
    want = c["rec"]
    assert list(rec) == c["keys"] and notes == c["toasts"]
    assert {k: rec[k] for k in ("name", "caption", "isNew")} == {k: want[k] for k in ("name", "caption", "isNew")}
    assert UID.match(rec["id"]) and ISO.match(rec["createdAt"])
    if case.startswith("orig_"):
        assert rec["data"] == want["data"]                          # 원본 그대로 — 글자까지 같음
    else:
        assert rec["data"].startswith("data:image/jpeg;base64,") and A.is_img_url(rec["data"])
        assert _diff(_img(rec["data"]), _img(want["data"])) < 1.5, case        # 같은 크기 (줄이지 않음) 면 거의 0
        assert len(rec["data"]) <= len(want["data"]) * 1.05, case               # 크롬처럼 허프만 표를 맞춰 씀 (크롬은 색 정보 632자를 더 넣음)
    assert _diff(_img(rec["thumb"]), _img(want["thumb"])) < 4, case


@pytest.mark.parametrize("case", [c["case"] for c in GOLD["cases"] if c["fn"] == "doc"])
def test_doc_rec_same_as_v6(qapp, case):
    c = CASES[case]
    if not c["rec"]:
        with pytest.raises(A.AttachError) as ei:
            A.doc_rec(_src(c), c.get("mb") or 20)
        assert [str(ei.value)] == c["toasts"]
        return
    rec = A.doc_rec(_src(c), c.get("mb") or 20)
    assert list(rec) == c["keys"]
    assert {k: v for k, v in rec.items() if k not in ("id", "createdAt")} == {k: v for k, v in c["rec"].items() if k not in ("id", "createdAt")}
    assert UID.match(rec["id"]) and ISO.match(rec["createdAt"])


def test_doc_rec_from_path_checks_size_before_reading(tmp_path, monkeypatch):
    p = tmp_path / "큰.pdf"
    p.write_bytes(b"x" * 2048)
    monkeypatch.setattr(A.Source, "read", lambda self, limit=None: pytest.fail("읽으면 안 됨"))
    with pytest.raises(A.AttachError, match="0.001MB를 넘는 파일은 첨부할 수 없습니다"):
        A.doc_rec(A.Source.from_path(p), 0.001)


def test_file_rec_routes_by_type(qapp, tmp_path):
    c = CASES["png_alpha"]
    p = tmp_path / "a.png"
    p.write_bytes(base64.b64decode(c["b64"]))
    r, _ = A.file_rec(A.Source.from_path(p), {})
    assert "kind" not in r and r["data"].startswith("data:image/jpeg")
    q = tmp_path / "a.xlsx"
    q.write_bytes(b"PK\x03\x04")
    r, _ = A.file_rec(A.Source.from_path(q), {})
    assert r["kind"] == "doc" and r["mime"] == A.MIME[".xlsx"] and r["size"] == 4


def test_orig_too_big_is_shrunk_with_note(qapp, monkeypatch):
    monkeypatch.setattr(A, "PHOTO_ORIG_MAX", 100)
    rec, notes = A.img_rec(_src(CASES["orig_png"]), {"photoOrig": 1})
    assert rec["data"].startswith("data:image/jpeg") and notes == ["'원본.png' 은(는) 원본이 너무 커서 (20MB 초과) 줄여서 저장합니다"]


def test_img_limits(qapp, monkeypatch, tmp_path):
    c = CASES["png_alpha"]
    monkeypatch.setattr(A, "IMG_MAX_PIXELS", 100)
    with pytest.raises(A.AttachError, match="5천만 화소"):
        A.img_rec(_src(c), {})
    monkeypatch.setattr(A, "IMG_MAX_FILE", 10)
    with pytest.raises(A.AttachError, match="너무 큽니다"):
        A.img_rec(_src(c), {})
    svg = A.Source.from_bytes("a.svg", b"<svg xmlns='http://www.w3.org/2000/svg' width='4' height='4'/>")
    monkeypatch.setattr(A, "IMG_MAX_FILE", 1 << 26)
    with pytest.raises(A.AttachError, match="열 수 없습니다"):
        A.img_rec(svg, {})


# ---------------------------------------------------------------- 저장소
def _state(w, data: Path, a0: int):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import make_attach_golden as MG
    files = [dict(r) for r in w.db.q("SELECT id,name,mime,size,kind,deleted,created_by,deleted_by FROM files ORDER BY id")]
    audit = [[r["action"], r["coll"], r["rec_id"], r["label"], json.loads(r["detail"]) if r["detail"] else None]
             for r in w.db.q("SELECT * FROM audit WHERE id>? ORDER BY id", (a0,))]
    return files, audit, MG.disk(data / "files")


def test_store_same_as_v6(tmp_path):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    c.execute("DELETE FROM files")
    c.commit()
    c.close()
    w = Writer(data, user_name="관리자", backup=False)
    try:
        for st, want in zip(GOLD["steps"], GOLD["store"]):
            a0 = w.db.q1("SELECT COALESCE(MAX(id),0) n FROM audit")["n"]
            w.cfg["max_file_mb"] = st.get("mb", 30.0)
            ops = FileOps(put=st["put"], replace={r.get("id") for r in st["put"]}) if "put" in st else FileOps(drop=st["del"])
            err = ""
            try:
                r = w.sync([], files=ops)
                assert r["files"] == {"saved": True, "trash_failed": []}
            except AttachRefused as e:
                err = str(e)
            files, audit, disk = _state(w, data, a0)
            assert err == want["err"]
            assert files == want["files"] and audit == want["audit"] and disk == want["disk"], st
    finally:
        w.close()
