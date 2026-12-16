"""삭제 뒤 10초 '되돌리기' (v6 offerUndo · doUndo) — 실제 qis.db 에서.

- 되돌리면 지운 기록과 함께 바뀐 기록이 지우기 전 내용 그대로 (qis.db · 메모리).
- 그 사이에 다시 바뀐 기록이 있으면 덮어쓰지 않고 거부 (qis.db 그대로).
- 주 창: 아래 줄에 안내 · '되돌리기', 10초 뒤 사라짐 · 다른 DB 로 바꾸면 사라짐. 보기 전용이면 내놓지 않음.
- 여러 번 나눠 저장하는 삭제 (협력사) 도 한 번에 되돌림.
"""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui import undo as U
from qis.ui.pages import defect_form as UF
from qis.ui.pages import issue_form as IF
from qis.write import Writer

TODAY = "2026-12-15"


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    w = Writer(data, today=TODAY, backup=False)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    monkeypatch.setattr(UF.DeleteDialog, "exec", lambda self: (self.chk.setChecked(True), QDialog.Accepted)[1])
    IF.UI_ASK["confirm"] = lambda t, b: True
    U.LAST.clear()
    yield {"data": data, "store": store, "db": db, "writer": w, "boxes": boxes}
    IF.UI_ASK.pop("confirm", None)
    U.LAST.clear()
    w.close()
    store.close()


def _recs(data) -> dict:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, deleted, data FROM records").fetchall()
    c.close()
    return {(k, i): (d, json.loads(x)) for k, i, d, x in rows}


def _live(data) -> dict:
    return {k: v[1] for k, v in _recs(data).items() if not v[0]}


def _del_defect_with_ncr(env):
    f = UF.DefectForm(env["db"], env["writer"], "d3")
    orig = UF.DeleteDialog.del_ncr
    UF.DeleteDialog.del_ncr = lambda self: True
    try:
        assert f.delete()
    finally:
        UF.DeleteDialog.del_ncr = orig


def test_undo_defect_delete_restores_records(env):
    db, data = env["db"], env["data"]
    before = _live(data)
    _del_defect_with_ncr(env)
    assert ("defects", "d3") not in _live(data) and ("ncrs", "n1") not in _live(data)
    u = U.LAST[0]
    assert u.msg == "불량 기록 1건을 삭제했습니다 (연결 문서 1건 포함)" and {(k, i) for k, i, _b, _a in u.items} >= {("defects", "d3"), ("ncrs", "n1")}
    assert u.run() == (True, "")
    assert _live(data) == before                                       # 지우기 전 내용 그대로
    assert db.by_id("defects", "d3") and db.by_id("ncrs", "n1")["defectIds"] == ["d3"]
    assert db.stored["defects"]["d3"] == before[("defects", "d3")]


def test_undo_refused_when_changed_since(env):
    db, w, data = env["db"], env["writer"], env["data"]
    f = UF.DefectForm(db, w, "d3")
    assert f.delete()                                                  # NCR 은 남기고 연결만 해제 (기본)
    u = U.LAST[0]
    n1 = dict(db.stored["ncrs"]["n1"], title="그 뒤에 고침")
    assert UF.save_changes(db, w, [("ncrs", "n1", n1)])[0]
    snap = _recs(data)
    ok, err = u.run()
    assert not ok and err.startswith(U.STALE) and "NCR n1" in err
    assert _recs(data) == snap and db.by_id("defects", "d3") is None


def test_readonly_offers_nothing(env):
    t = U.Track(env["db"], None)
    assert t.offer("x") is None and U.LAST == []


def test_main_window_bar(env):
    from qis.ui.main_window import MainWindow
    data = env["data"]
    mw = MainWindow(env["store"], env["writer"], data_dir=data)
    bar = mw.undo_bar
    assert U.BARS == [bar] and bar.isHidden() and bar.timer.interval() == U.UNDO_MS == 10000
    before = _live(data)
    f = UF.DefectForm(mw.db, env["writer"], "d3")
    assert f.delete()
    assert not bar.isHidden() and bar.label.text().startswith("불량 기록 1건을 삭제했습니다") and bar.timer.isActive()
    bar.btn.click()                                                    # 되돌리기
    assert _live(data) == before and mw.db.by_id("defects", "d3")
    assert bar.label.text() == "되돌렸습니다" and bar.btn.isHidden() and bar.u is None
    bar.timer.timeout.emit()
    assert bar.isHidden()
    f = UF.DefectForm(mw.db, env["writer"], "d3")                     # 10초가 지나면 사라지고 되돌릴 수 없음
    assert f.delete()
    bar.timer.timeout.emit()
    assert bar.isHidden() and U.LAST == [] and not bar.undo() and ("defects", "d3") not in _live(data)
    f = UF.DefectForm(mw.db, env["writer"], "d1")                     # 다른 DB 로 바꾸면 옛 되돌리기는 버림
    assert f.delete() and not bar.isHidden()
    mw._install_db(Db.from_store(env["store"], today=TODAY))
    assert bar.isHidden() and bar.u is None and U.LAST == []
    mw.close()
    assert U.BARS == []


def test_undo_supplier_delete_in_parts(env):
    """협력사 삭제는 참조 기록 비우기 · 월별 입고수량 · 협력사를 나눠 저장 — 되돌리기는 모두 원래대로."""
    from qis.ui.pages import master as UM
    data = env["data"]
    before = _live(data)
    refs = {k for k, v in before.items() if k[0] != "suppliers" and v.get("supplierId") == "s3"}
    assert refs                                                        # 협력사 칸을 비우는 기록이 있는 협력사
    page = UM.MasterPage(env["db"], env["writer"], "")
    assert page.del_sup("s3")
    after = _live(data)
    assert ("suppliers", "s3") not in after and all(after.get(k, {}).get("supplierId") != "s3" for k in refs)
    assert U.LAST[0].run() == (True, "")
    assert _live(data) == before
    assert env["db"].by_id("suppliers", "s3") and all(env["db"].by_id(k, i)["supplierId"] == "s3" for k, i in refs)


def test_undo_bom_clear_and_logo(env):
    """설정 · BOM 문서도 되돌림 (v6 'BOM 전체 삭제' · '로고를 삭제했습니다')."""
    from qis.domain import bom as B
    db, w = env["db"], env["writer"]
    bom = {"updatedAt": "2026-12-01T00:00:00.000Z", "rows": [{"fgNo": "FG-1", "fgName": "완성품", "seq": 1, "partNo": "QP-10299", "qty": 2}],
           "fg": {}}
    assert UF.save_changes(db, w, [("doc", "bom", bom)])[0]
    b0 = json.loads(json.dumps(db.bom))
    t = U.Track(db, w)
    assert t.save(B.bom_clear(db))[0] and db.bom["rows"] == []
    assert t.offer("BOM 전체 삭제").run() == (True, "")
    assert json.loads(json.dumps(db.bom)) == b0 and _live(env["data"])[("doc", "bom")]["rows"] == bom["rows"]


def test_undo_keeps_read_time_cleanup_in_memory(env):
    """검토 (6단계-자): 삭제 묶음에 읽을 때의 정리 ('코드: 이름' 협력사 나누기) 가 함께 저장됐어도, 되돌린 뒤 메모리는 정리된 값
    (전에는 저장된 옛 이름 'ZQ-77: 잘못된 이름' 이 다시 프로그램을 열 때까지 보였음). qis.db 는 지우기 전 그대로, 정리는 다음 저장 때 다시."""
    data = env["data"]
    assert all(x.get("ok") for x in env["writer"].sync([{"coll": "suppliers", "id": "sx", "data": {"id": "sx", "name": "ZQ-77: 잘못된 이름"}}])["results"])
    db = Db.from_store(env["store"], today=TODAY)
    env["db"] = db
    sx = next(s for s in db.c["suppliers"] if s["id"] == "sx")
    assert (sx.get("code"), sx.get("name")) == ("ZQ-77", "잘못된 이름")
    before = _live(data)
    pos = [s["id"] for s in db.c["suppliers"]]
    _del_defect_with_ncr(env)
    assert _live(data)[("suppliers", "sx")]["code"] == "ZQ-77"                  # 삭제 묶음에 정리가 함께 저장됨 (v6 과 같음)
    assert U.LAST[0].run() == (True, "")
    assert _live(data) == before                                              # qis.db 는 지우기 전 그대로
    sx = next(s for s in db.c["suppliers"] if s["id"] == "sx")
    assert (sx.get("code"), sx.get("name")) == ("ZQ-77", "잘못된 이름")           # 메모리는 정리된 값 그대로
    assert [s["id"] for s in db.c["suppliers"]] == pos                        # 자리도 그대로
    assert ("suppliers", "sx") in {(k, i) for k, i, _d in UF.F.changed(db)}  # 다음 저장 때 다시 정리를 저장
