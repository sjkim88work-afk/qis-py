"""설정 › 데이터 · 백업 › 변경 이력 (v6.1 관리 화면 '변경 이력' 탭, qis/web/admin.html renderAudit — offscreen).

- 최근 것부터 · 동작 · 종류 이름 · 수정은 '항목: 전 → 후' · 등록은 'N개 항목'.
- 거르기 (종류 · 동작 · 검색 · 기간) · 대상을 누르면 그 기록 1건만 · 초기화 · 200줄씩 더 보기 · CSV (v6 auditCsv 모양).
- audit 표가 없는 DB 는 '이력이 없습니다'.
"""
from __future__ import annotations

import csv
import json
import sqlite3

import pytest

from qis.domain import audit as AU
from qis.ui.pages import audit_dlg as AD


def _db(tmp_path, n_extra=0):
    p = tmp_path / "qis.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id INTEGER, username TEXT, name TEXT,"
              " action TEXT NOT NULL, coll TEXT, rec_id TEXT, label TEXT, detail TEXT, ip TEXT)")
    rows = [
        ("2026-12-10T01:00:00.000Z", "create", "defects", "d1", "불량 P-100", {"changes": {"date": [None, "2026-12-10"], "qty": [None, 3]}}),
        ("2026-12-11T01:00:00.000Z", "update", "defects", "d1", "불량 P-100", {"changes": {"qty": [3, 5], "memo": ["", "다시 확인"]}}),
        ("2026-12-12T01:00:00.000Z", "update", "ncrs", "n1", "NCR-2026-001", {"changes": {"stage": ["접수", "원인분석"]}}),
        ("2026-12-13T01:00:00.000Z", "delete", "defects", "d2", "불량 P-200", {"changes": {"qty": [1, None]}}),
        ("2026-12-14T01:00:00.000Z", "backup", None, None, "qis_20261214.sqlite", {"db": "qis_20261214.sqlite", "files_copied": 2}),
    ]
    rows += [(f"2026-12-15T01:{i // 60:02d}:{i % 60:02d}.000Z", "update", "parts", f"p{i}", f"부품 {i}", {"changes": {"name": ["a", "b"]}})
             for i in range(n_extra)]
    for ts, act, coll, rid, label, d in rows:
        c.execute("INSERT INTO audit(ts,username,name,action,coll,rec_id,label,detail) VALUES(?,?,?,?,?,?,?,?)",
                  (ts, "local", "나", act, coll, rid, label, json.dumps(d, ensure_ascii=False)))
    c.commit()
    c.close()
    return p


@pytest.fixture
def dlg(tmp_path, qapp):
    d = AD.AuditDialog(_db(tmp_path))
    yield d
    d.close()


def _col(d, c):
    t = d.table
    return [t.item(r, c).text() for r in range(t.rowCount())]


def test_lists_newest_first_with_names(dlg):
    assert [x["action"] for x in dlg.items] == ["backup", "delete", "update", "update", "create"]
    assert _col(dlg, 3) == ["", "불량", "NCR", "불량", "불량"]
    assert "수정" in dlg.table.item(2, 2).data(AD.HTML_ROLE)
    h = dlg.table.item(3, 5).data(AD.HTML_ROLE)              # 불량 수정: 항목: 전 → 후
    assert "<b>qty</b>" in h and ">3</s>" in h and ">5</span>" in h and "(없음)" in h
    assert "2개 항목" in dlg.table.item(4, 5).data(AD.HTML_ROLE)
    assert "삭제 전 내용은 이전 버전에 보관" in dlg.table.item(1, 5).data(AD.HTML_ROLE)
    assert "qis_20261214.sqlite · 첨부 2개 복사" in dlg.table.item(0, 5).data(AD.HTML_ROLE)
    assert not dlg.b_more.isVisible() and dlg.count.text() == "5줄"


def test_filters_and_one_record(dlg):
    dlg.coll.setCurrentIndex(dlg.coll.findData("defects"))
    dlg.search()
    assert [x["rec_id"] for x in dlg.items] == ["d2", "d1", "d1"]
    dlg.act.setCurrentIndex(dlg.act.findData("update"))
    dlg.search()
    assert [x["rec_id"] for x in dlg.items] == ["d1"]
    dlg.reset()
    dlg.q.setText("ncr-2026")                                  # 대소문자 없이 · 대상 · 내용 · 이름에서
    dlg.search()
    assert [x["rec_id"] for x in dlg.items] == ["n1"]
    dlg.reset()
    dlg.d_from.set_iso("2026-12-11")
    dlg.d_to.set_iso("2026-12-12")
    dlg.search()
    assert [x["rec_id"] for x in dlg.items] == ["n1", "d1"]
    dlg.reset()
    dlg._clicked(4, 4)                                         # 대상 (불량 P-100) 을 누름 → 그 기록 1건의 이력만
    assert [x["action"] for x in dlg.items] == ["update", "create"] and not dlg.one.isHidden()
    dlg.clear_one()                                            # ✕: 그 기록만 풀고 종류 (불량) 는 그대로 (v6 A.f.id='')
    assert [x["rec_id"] for x in dlg.items] == ["d2", "d1", "d1"] and dlg.one.isHidden()


def test_more_and_csv(tmp_path, qapp, monkeypatch):
    d = AD.AuditDialog(_db(tmp_path, n_extra=AU.PAGE))
    assert len(d.items) == AU.PAGE and d.more and not d.b_more.isHidden()
    d.load(more=True)
    assert len(d.items) == AU.PAGE + 5 and not d.more and d.b_more.isHidden()
    out = tmp_path / "이력.csv"
    monkeypatch.setattr(AD, "PICK_SAVE", [lambda *a: str(out)])
    assert d.save_csv() == str(out)
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw
    rows = list(csv.reader(out.open(encoding="utf-8-sig")))
    assert rows[0] == AU.HEAD and len(rows) == AU.PAGE + 6
    last = rows[-1]
    assert last[2:] == ["등록", "불량", "불량 P-100", '{"changes":{"date":[null,"2026-12-10"],"qty":[null,3]}}']
    upd = rows[-2]
    assert upd[2:] == ["수정", "불량", "불량 P-100", "qty: 3 → 5 / memo:  → 다시 확인"]
    d.close()


def test_no_audit_table(tmp_path, qapp):
    p = tmp_path / "qis.db"
    sqlite3.connect(p).close()
    d = AD.AuditDialog(p)
    assert d.items == [] and d.table.item(0, 0).text() == "이력이 없습니다"
    d.close()
