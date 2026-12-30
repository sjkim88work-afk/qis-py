"""A3 보고서 · 이력 출력 · '전체 이력 · A3 보고서' 단추 시험 (offscreen).

진행 현황 오른쪽 칸의 'A3 보고서' (건이 종결된 뒤에만 — 아니면 이유) · '이력 출력' 이 v6 과 같은 HTML 을 PDF 로 저장하는지 (A3 가로 · A4),
NCR 창 · 불량 진행 창의 '전체 이력 · A3 보고서' 가 창을 닫고 진행 현황에서 그 건을 여는지 (고치던 내용이 있으면 먼저 물음).
HTML 이 v6.1 과 같은지는 tests/test_a3_golden.py.
"""
from __future__ import annotations

import json
from datetime import timezone

import pytest
from PySide6.QtWidgets import QDialog

from qis.domain import Db
from qis.domain import a3 as A
from qis.domain import dash_report as DR
from qis.domain import prog as PG
from qis.ui import nav
from qis.ui.main_window import MainWindow
from qis.ui.pages import ncr_form as UF
from qis.ui.pages import ncr_print as UP
from qis.ui.pages import prog as UPG
from qis.ui.pages.logbook import LogDialog
from qis.ui.report_pdf import pdf_info
from test_a3_golden import GOLD, SETS
from test_dash_ui import boxes, env  # noqa: F401  (시험 준비를 같이 씀)


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)


@pytest.fixture
def opened(monkeypatch):
    """주 창 대신 '진행 현황에서 열기' 를 적어 둠."""
    out = []
    monkeypatch.setattr(nav, "PROG_OPEN", [lambda k, i: out.append((k, i))])
    return out


def _db(tmp_path):
    db = Db.from_records(SETS["기본"]["records"], today=GOLD["today"], now=GOLD["now"])
    for f in GOLD["files"]:
        p = tmp_path / "files" / f["id"][:2] / f"{f['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    db.data_dir = tmp_path
    return db


def _size(path):
    from PySide6.QtPdf import QPdfDocument
    d = QPdfDocument()
    d.load(str(path))
    s = d.pagePointSize(0)
    d.close()
    return round(s.width()), round(s.height())


def _pick(db, ready: bool, photos=False):
    for c in PG.P.prog_cases(db) + PG.prog_done_cases(db):
        B = PG.prog_bundle(db, c["kind"], c["id"])
        if (A.a3_ready(db, B) == "") != ready:
            continue
        if photos and not any(d.get("photos") for d in A.a3_ctx(db, A.a3_kind(c["kind"]), c["id"])["ds"]):
            continue
        return c
    raise AssertionError("골든에 맞는 건이 없음")


def test_a3_button_and_pdf(qapp, tmp_path, monkeypatch):
    db = _db(tmp_path)
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: pytest.fail("종결 전에는 묻지 않아야 함"))
    p = UPG.ProgPage(db)                       # 보기 전용이어도 출력은 됨
    c = _pick(db, False)
    p.open_case(c["kind"], c["id"])
    why = A.a3_ready(db, PG.prog_bundle(db, c["kind"], c["id"]))
    assert not p.h_a3.isEnabled() and p.h_a3.toolTip() == why and p.h_a3_why.text() == why and p.h_a3_why.isVisibleTo(p)
    assert p.a3_report() is None               # 종결 전에는 만들지 않음
    c = _pick(db, True, photos=True)
    p.open_case(c["kind"], c["id"])
    assert p.h_a3.isEnabled() and p.h_a3.toolTip() == "경영진 보고용 한 장 (A3 가로)" and not p.h_a3_why.isVisibleTo(p)
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: False)
    want = A.a3_html(db, A.a3_kind(c["kind"]), c["id"], lambda ids: [])
    p.h_a3.click()                             # 미리보기 창이 열림 (저장할 곳은 아직 묻지 않음)
    pv = p._a3
    assert pv is not None and pv.isVisible() and asked == []
    assert pv.wait_ready()
    assert pv.save()
    pv.close()
    assert asked == [want["fname"][:-5] + ".pdf"]
    out = tmp_path / asked[0]
    assert _size(out) == (1191, 842)           # A3 가로 (v6 @page{size:A3 landscape})
    i = pdf_info(out)
    assert "배경 · 문제" in i["text"] and "대책 (Countermeasures)" in i["text"] and "인쇄 / PDF 저장" not in i["text"]
    assert p.status_msg.text().startswith("PDF 로 저장했습니다")


def test_a3_preview_edit_and_photos(qapp, tmp_path, monkeypatch):
    """미리보기: 사진을 고르고 (사진 자료 칸) 글을 고친 뒤 저장하면 PDF 에 고친 글이 들어감. 고친 내용은 기록에 저장되지 않음."""
    from qis.ui.pages import a3_prev as AP
    db = _db(tmp_path)
    p = UPG.ProgPage(db)
    c = _pick(db, True, photos=True)
    p.open_case(c["kind"], c["id"])
    before = json.dumps(db.defects, ensure_ascii=False, sort_keys=True)
    pv = p.a3_report()
    assert pv.wait_ready()
    items = pv.items
    assert items and all(x["src"].startswith("data:image/") for x in items)
    assert pv.pick == A.a3_default_pick(items) and pv.ph.count() == len(items)
    shown = json.loads(pv.js("JSON.stringify([...document.querySelectorAll('#a3ph figure:not(.off)')].map(f=>f.dataset.pid))"))
    assert shown == pv.pick and pv.js("document.querySelectorAll('.ph').length") == 0      # 2 현상 칸의 작은 사진 줄은 빠짐
    assert pv.js("document.querySelectorAll('.bar').length") == 0                       # v6 인쇄 막대는 이 창의 단추가 대신함
    pv.set_picked([])                                    # 사진을 모두 빼면 칸도 숨김
    qapp.processEvents()
    assert pv.js("document.getElementById('a3ph').classList.contains('off')") is True
    pv.set_picked([items[-1]["id"]])
    assert pv.pick == [items[-1]["id"]]
    assert pv.js("document.getElementById('a3ph').classList.contains('off')") is False
    pv.js("document.querySelector('h1').textContent='고친 제목 ABC'; 1")
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: str(tmp_path / "a3.pdf"))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: False)
    out = pv.save()
    assert out and "고친 제목 ABC" in pdf_info(out)["text"] and _size(out) == (1191, 842)
    assert json.dumps(db.defects, ensure_ascii=False, sort_keys=True) == before
    pv.close()
    assert p._a3 is None
    assert AP.SIZES


def test_a3_with_photos_html():
    items = [{"id": "x1", "src": "data:image/png;base64,AA", "caption": "구멍 <위치>", "where": "불량 사진"},
             {"id": "x2", "src": "data:image/png;base64,BB", "caption": "", "where": "NCR 기록 11-02"}]
    base = '<html><style>a{}</style><div class="sx"><div class="sb"><div class="ph"><img src="q"></div></div></div>\n  </div><div class="col">\n</html>'
    h = A.a3_with_photos(base, items, ["x2"], "large")
    assert '<div class="ph">' not in h and 'id="a3ph"' in h and "--ph:80mm" in h
    assert h.index('id="a3ph"') < h.index('<div class="col">')
    assert 'data-pid="x1" class="off"' in h and 'data-pid="x2" class=""' in h and "구멍 &lt;위치&gt;" in h
    assert 'class="sx off" id="a3ph"' in A.a3_with_photos(base, items, [])
    assert A.a3_default_pick(items) == ["x1"] and A.a3_default_pick(items[1:]) == ["x2"]


def test_a3_no_defect_toast(qapp, tmp_path, monkeypatch):
    """정기검사 건 등 불량 기록이 없으면 v6 처럼 안내만."""
    db = _db(tmp_path)
    p = UPG.ProgPage(db)
    insp = next((c for c in PG.P.prog_cases(db) if c["kind"] == "insp" and not A.a3_ready(db, PG.prog_bundle(db, "insp", c["id"]))), None)
    if insp is None:
        pytest.skip("준비된 정기검사 건 없음")
    p.open_case("insp", insp["id"])
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: pytest.fail("묻지 않아야 함"))
    assert p.a3_report() is None and p.status_msg.text() == A.NO_DEF


def test_hist_print_pdf(qapp, tmp_path, monkeypatch):
    db = _db(tmp_path)
    p = UPG.ProgPage(db)
    c = _pick(db, True)
    p.open_case(c["kind"], c["id"])
    p.f = PG.replace(p.f, hauto=False)
    p.refresh()
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: False)
    r = A.hist_print_html(db, p.lst.sel, p.f)
    assert A.prog_hist_html(db, p.lst.sel, p.f) in r["html"] and '<body class="pgprint">' in r["html"]
    p.h_print.click()
    out = tmp_path / asked[0]
    assert asked[0] == r["fname"][:-5] + ".pdf" and _size(out) == (595, 842)        # A4 세로 (v6 화면 CSS @page)
    t = pdf_info(out)["text"]
    assert "전체 이력" in t and "일자" in t and "기록자" in t
    assert "자동 기록 포함" not in t and "A3 보고서" not in t and "닫기" not in t      # 보기 단추 · 화면 단추는 인쇄에서 빠짐 (v6 pgprint · noprint)


def test_ncr_window_opens_progress(env, opened, monkeypatch):
    db, w = env["db"], env["writer"]
    nid = db.ncrs[0]["id"]
    d = UF.NcrDialog(db, w, nid, mode="issue")
    assert d.b_hist.isVisibleTo(d) and d.b_hist.text() == "전체 이력 · A3 보고서"
    d.set_mode("reply")
    assert not d.b_hist.isVisibleTo(d)                  # 협력사 회신 화면은 입력만 (v6)
    d.set_mode("verify")
    assert d.b_hist.isVisibleTo(d)
    closed = []
    monkeypatch.setattr(d, "reject", lambda: closed.append(1))
    monkeypatch.setattr(d, "dirty_now", lambda: True)
    monkeypatch.setattr(nav, "LEAVE_ASK", lambda parent: False)     # 고치던 내용 — 계속 고치기
    d.b_hist.click()
    assert opened == [] and closed == []
    monkeypatch.setattr(nav, "LEAVE_ASK", lambda parent: True)
    d.b_hist.click()
    assert opened == [("ncr", nid)] and closed == [1]
    new = UF.NcrDialog(db, w, None)
    assert not new.b_hist.isVisibleTo(new)              # 새 NCR 은 없음
    monkeypatch.setattr(nav, "PROG_OPEN", [])
    assert not UF.NcrDialog(db, w, nid, mode="issue").b_hist.isVisibleTo(d)      # 주 창이 없으면 단추 없음


def test_defect_log_opens_progress(env, opened, monkeypatch):
    db, w = env["db"], env["writer"]
    did = db.defects[0]["id"]
    d = LogDialog(db, w, did)
    assert d.b_hist.isVisibleTo(d)
    d._act("add")
    d.e_text.setPlainText("쓰던 기록")
    asks = []
    monkeypatch.setattr(nav, "LEAVE_ASK", lambda parent: asks.append(1) and False)
    d.b_hist.click()
    assert asks == [1] and opened == []
    d.e_text.setPlainText("")
    d.b_hist.click()                                    # 쓰던 것이 없으면 묻지 않음
    assert asks == [1] and opened == [("defect", did)] and d.result() == QDialog.Accepted
    n = LogDialog(db, w, db.ncrs[0]["id"], kind="ncr")
    assert not n.b_hist.isVisibleTo(n)                  # NCR 진행 기록 (NCR 창 안) 에는 없음


def test_inner_window_says_where_progress_went(env, opened):
    """안쪽 창에서 누르면 그 창만 닫히고 바깥 창이 남음 — 진행 현황이 가려지므로 알림 (바깥 창이 없으면 알리지 않음)."""
    db, w, boxes = env["db"], env["writer"], env["boxes"]
    did = db.defects[0]["id"]
    outer = QDialog()
    outer.setModal(True)
    outer.show()
    try:
        d = LogDialog(db, w, did, parent=outer)
        boxes.clear()
        d.b_hist.click()
        assert opened == [("defect", did)] and d.result() == QDialog.Accepted
        assert boxes == [("information", "전체 이력", nav.OUTER_NOTE)] and "이 창을 닫으면 보입니다" in nav.OUTER_NOTE
    finally:
        outer.close()
    boxes.clear()
    LogDialog(db, w, did).b_hist.click()
    assert opened[1:] == [("defect", did)] and boxes == []
    nav.PROG_OPEN.clear()                               # 주 창이 없으면 열지도 알리지도 않음
    outer.show()
    try:
        assert not nav.leave_and_open(outer, "defect", did, False, lambda: None) and boxes == []
    finally:
        outer.close()


def test_main_window_prog_open(env):
    mw = MainWindow(env["store"], env["writer"])
    nid = mw.db.ncrs[0]["id"]
    assert nav.prog_open("ncr", nid)
    prog = mw.page("prog")
    assert mw.current == "fu" and prog.f.sel == ("ncr", nid) and prog.win.isVisible()    # 화면은 그대로, 전체 이력 창만 뜸 (진행 현황 메뉴 없음)
    mw.close()
    assert not nav.available()                          # 닫은 뒤에는 창에 단추가 나오지 않음
