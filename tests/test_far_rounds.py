"""FAR 재요청 · 회신 첨부 · 메일 기록 (사용자 요청 2026-12-30, v6.1 에 없음) — 규칙과 창."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMessageBox

from qis.domain import Db, def_print as P, far as F, followup as FU, inv as V, logs as G, progress as PG, rules as R
from qis.ui import attach_box as AB
from qis.ui.pages import inv as UI
from test_inv_ui import TODAY, _rec, env  # noqa: F401

NOW = "2026-12-15T01:00:00.000Z"
INV = {"farReq": "2026-12-01", "farDue": "2026-12-08", "farRecv": "2026-12-09", "farVerdict": "귀책 불인정", "farReview": "재분석 요청",
       "farResult": "치수 이상 없음", "farNote": "원본 없음", "farDocs": ["a1"]}
RE = {"date": "2026-12-10", "due": "2026-12-14", "why": "성적서 원본 누락", "docs": ["r1"]}


def _db(ncr: bool = False) -> Db:
    d = {"id": "d1", "date": "2026-11-30", "partNo": "P1", "type": "치수", "qty": 1, "resp": "미정", "supplierId": "s1", "photos": [], "logs": [], "inv": dict(INV)}
    recs = [{"coll": "suppliers", "id": "s1", "data": {"id": "s1", "name": "대성"}}, {"coll": "defects", "id": "d1", "data": d}]
    if ncr:
        d["ncrId"] = "n1"
        recs.append({"coll": "ncrs", "id": "n1", "data": {"id": "n1", "no": "N-1", "supplierId": "s1", "issueDate": "2026-12-09", "defectIds": ["d1"],
                                                            "far": F.far_from_inv(d)}})
    return Db.from_records(recs, today=TODAY, now=NOW)


def _apply(db: Db, b) -> None:
    assert not b.error, b.error
    for c, i, data in b.changes:
        db.c[c] = [data if x.get("id") == i else x for x in db.c[c]]
    db.__dict__.update(Db.from_records([{"coll": c, "id": x["id"], "data": x} for c in ("suppliers", "defects", "ncrs") for x in db.c[c]],
                                       today=TODAY, now=NOW).__dict__)


def _re(db: Db, **kw):
    return V.save_inv(db, V.open_inv(db, "d1"), now=NOW, re={**RE, **kw})


def test_rerequest_opens_new_round():
    db = _db()
    _apply(db, _re(db))
    iv = db.by_id("defects", "d1")["inv"]
    assert (iv["farReq"], iv["farReReq"], iv["farDue"], iv["farRecv"], iv["farResult"], iv["farDocs"]) == ("2026-12-01", "2026-12-10", "2026-12-14", "", "", [])
    old, cur = F.rounds(iv)
    assert (old["due"], old["recv"], old["result"], old["docs"], old["review"]) == ("2026-12-08", "2026-12-09", "치수 이상 없음", ["a1"], "재분석 요청")
    assert (cur["why"], cur["reqDocs"]) == ("성적서 원본 누락", ["r1"])
    d = db.by_id("defects", "d1")
    assert R.inv_info(db, d)["label"] == "FAR 재회신 지연 D+1"
    row = next(r for r in FU.rows(db) if r.id == "d1")
    assert row.late and row.due == "2026-12-14" and "FAR 재요청 1회" in row.detail
    ev = [(e["date"], e["text"]) for e in G.auto_events(db, d, None) if e["text"].startswith("FAR")]
    assert ev == [("2026-12-01", "FAR 요청 — 회신 기한 2026-12-08"), ("2026-12-09", "FAR 회신 접수 (기한 초과)"),
                  ("2026-12-10", "FAR 재요청 1차 — 회신 기한 2026-12-14 · 성적서 원본 누락")]
    assert "2026-12-10" in PG._auto_dates(db, d, None)


def test_rerequest_is_not_undone_by_ncr_mirror():
    """NCR 에 비춘 지난 회신이 비운 칸에 다시 들어오지 않음 — 저장을 여러 번 해도."""
    db = _db(ncr=True)
    _apply(db, _re(db))
    _apply(db, V.save_inv(db, V.open_inv(db, "d1"), now=NOW))
    n, iv = db.by_id("ncrs", "n1"), db.by_id("defects", "d1")["inv"]
    assert iv["farRecv"] == "" and iv["farResult"] == "" and n["far"]["replyDate"] == "" and n["far"]["due"] == "2026-12-14"
    assert R.far_state(db, n) == "지연"
    assert any(e["text"].endswith("회신 기한 2026-12-08") and e["src"] == "NCR" for e in G.auto_events(db, None, n))


def test_second_rerequest_and_undo():
    db = _db()
    _apply(db, _re(db))
    _apply(db, _re(db, date="2026-12-15", due="2026-12-20", why="또 누락", docs=[]))
    iv = db.by_id("defects", "d1")["inv"]
    assert F.re_count(iv) == 2 and [r["why"] for r in F.rounds(iv)] == ["", "성적서 원본 누락", "또 누락"]
    for _ in range(2):
        _apply(db, V.save_inv(db, V.open_inv(db, "d1"), now=NOW, undo_re=True))
    iv = db.by_id("defects", "d1")["inv"]
    assert {k: iv[k] for k in INV} == INV and "farRounds" not in iv and "farReReq" not in iv
    assert V.save_inv(db, V.open_inv(db, "d1"), now=NOW, undo_re=True).error


@pytest.mark.parametrize("kw,msg", [({"why": " "}, "재요청 사유를 입력하세요"), ({"date": ""}, "재요청일을 입력하세요"), ({"due": ""}, "회신 기한을 입력하세요"),
                                    ({"due": "2026-12-09"}, "회신 기한이 재요청일보다 빠릅니다"),
                                    ({"date": "2026-12-08"}, "재요청일이 지난 요청일이나 회신일보다 빠릅니다")])
def test_rerequest_checks(kw, msg):
    assert _re(_db(), **kw).error == msg


def test_blocked_after_verdict_or_before_request():
    db = _db()
    f = V.open_inv(db, "d1")
    f.values["verdict"] = "협력사"
    assert "귀책 판정" in V.re_block(db, "d1", f)
    f.values.update(verdict="", farReq="")
    assert "FAR 요청일이 없습니다" in V.re_block(db, "d1", f)


def test_print_rerequest():
    db = _db()
    assert "재요청" not in P.far_html(db, "d1", lambda ids: [])["html"]
    _apply(db, _re(db))
    h = P.far_html(db, "d1", lambda ids: [])["html"]
    assert all(x in h for x in ("불량 원인 분석 재요청서", "Re-request No. 1", "성적서 원본 누락", "2026-12-10", "2026-12-14", "치수 이상 없음"))
    assert "원본 없음" not in h                                  # 내부 비고는 나가지 않음


# ---- 창 ----
@pytest.fixture()
def far(env, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    n = iter(range(9))

    def pick(*_):
        p = tmp_path / f"회신{next(n)}.pdf"
        p.write_bytes(b"%PDF-1.4 " + p.name.encode())
        return [str(p)]
    monkeypatch.setitem(AB.UI, "pick", pick)
    env["db"].data_dir = env["data"]
    dlg = UI.InvDialog(env["db"], env["writer"], "d5", stage="req")
    dlg.w["farReq"].set_iso("2026-12-01")
    assert dlg.save()
    return env


def _file(data, fid):
    return (data / "files" / fid[:2] / f"{fid}.json").exists()


def test_window_reply_files_then_rerequest(far):
    db, w, data = far["db"], far["writer"], far["data"]
    dlg = UI.InvDialog(db, w, "d5", stage="reply")
    dlg.docs.pick()
    assert dlg.w["farRecv"].iso() == TODAY                      # 붙이면 회신일은 오늘
    dlg.w["farResult"].setPlainText("이상 없음")
    re = dlg.ask_again()
    assert re.due.iso() == "2026-12-22"
    assert not re.save() and far["boxes"][-1][2] == "재요청 사유를 입력하세요"
    re.why.setPlainText("원본 누락")
    re.docs.pick()
    assert re.save()
    iv = _rec(data, "d5")["inv"]
    a, b = iv["farRounds"][0]["docs"][0], iv["farReDocs"][0]
    assert iv["farRounds"][0]["result"] == "이상 없음" and iv["farRecv"] == "" and _file(data, a) and _file(data, b)
    assert dlg.w["farResult"].toPlainText() == "" and dlg.docs.ids() == [] and [x.ids() for x in dlg.old_boxes] == [[b], [a]]
    assert not any(r.get("_missing") for x in dlg.old_boxes for r in x.items)
    assert not dlg.b_undo.isHidden() and not dlg.b_reprint.isHidden()
    assert dlg.undo_again()
    iv = _rec(data, "d5")["inv"]
    assert iv["farDocs"] == [a] and iv["farRecv"] == TODAY and "farRounds" not in iv and _file(data, a) and not _file(data, b)
    dlg.reject()
    assert dlg.result() == UI.QDialog.Accepted                  # 저장한 것이 있으니 목록을 다시 그림


def test_window_mail_log(far):
    """메일 기록은 불량의 진행 기록에 남고, FAR 창에서 쓰던 회신 내용은 지워지지 않음."""
    db, w, data = far["db"], far["writer"], far["data"]
    before = len(_rec(data, "d5").get("logs") or [])
    dlg = UI.InvDialog(db, w, "d5", stage="reply")
    dlg.w["farResult"].setPlainText("쓰던 회신")
    lw = dlg.logw
    lw.btn["add"].click()
    assert lw.e_kind.currentData() == "협력사 연락" and lw.e_method.currentData() == "메일"
    lw.e_text.setPlainText("성적서 원본 요청 메일 발송")
    lw.ev.pick()
    assert lw.commit()
    logs = _rec(data, "d5")["logs"]
    x = next(l for l in logs if l.get("far"))
    assert len(logs) == before + 1 and _file(data, x["photos"][0])
    assert [e["text"] for e in lw.rows if not e.get("auto")] == ["성적서 원본 요청 메일 발송"]
    assert all(e["text"].startswith("FAR ") for e in lw.rows if e.get("auto"))
    assert x["photos"][0] not in P.inv_photo_ids(_rec(data, "d5"))
    assert dlg.w["farResult"].toPlainText() == "쓰던 회신" and dlg.save()
    d = _rec(data, "d5")
    assert d["inv"]["farResult"] == "쓰던 회신" and len(d["logs"]) == before + 1


def test_window_readonly(far):
    dlg = UI.InvDialog(far["db"], None, "d5", stage="reply")
    assert not dlg.docs.editable and dlg.b_re.isHidden() and dlg.logw.btn["add"].isHidden()
