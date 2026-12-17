"""조회 API /api/v1 (qis/api_v1.py) — v6.1 과 같은 결과인지, 읽기만 하는지, 이 PC 에서만 열리는지.

기준값 golden/api_v1.json 은 v6.1 (qis-desktop) 의 qis/query.py 로 기준 DB(golden/write_base.sql)를 읽은 것
(만들기: tools/make_api_golden.py).
"""
from __future__ import annotations

import http.client
import json
import sqlite3
from pathlib import Path

import pytest

from qis.api_v1 import ApiServer, NotFound, Query, port_of, route

GOLD = Path(__file__).parent / "golden"
G = json.loads((GOLD / "api_v1.json").read_text(encoding="utf-8"))


def base_db(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "qis.db"
    c = sqlite3.connect(p)
    c.executescript((GOLD / "write_base.sql").read_text(encoding="utf-8"))
    c.close()
    return p


def ro(p: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


@pytest.mark.parametrize("name", sorted(G))
def test_same_as_v61(tmp_path, name):
    case = G[name]
    con = ro(base_db(tmp_path))
    q = Query(con)
    try:
        if "ok" in case:
            assert getattr(q, case["meth"])(case["arg"]) == case["ok"]
        elif "not_found" in case:
            with pytest.raises(NotFound, match=case["not_found"]):
                getattr(q, case["meth"])(case["arg"])
        else:
            with pytest.raises(ValueError) as e:
                getattr(q, case["meth"])(case["arg"])
            assert str(e.value) == case["invalid"]
    finally:
        con.close()


def test_route(tmp_path):
    con = ro(base_db(tmp_path))
    q = Query(con)
    assert route(q, "/api/v1", {})["api"] == "v1"
    assert route(q, "/api/v1/", {})["api"] == "v1"
    assert route(q, "/api/v1/suppliers/ppm", {}) == G["ppm"]["ok"]
    assert route(q, "/api/v1/ncrs/n2", {}) == G["ncr_n2"]["ok"]
    assert route(q, "/api/v1/defects", {"limit": "2", "offset": "1"}) == G["defects_page"]["ok"]
    assert route(q, "/api/v1/nothing", {}) is None
    assert route(q, "/api/v2/defects", {}) is None
    assert route(q, "/api/v1/defects/d3/x", {}) is None
    con.close()


def test_port_of(tmp_path):
    assert port_of(tmp_path) == 8080
    (tmp_path / "qis.json").write_text('{"port": 8123}', encoding="utf-8")
    assert port_of(tmp_path) == 8123
    (tmp_path / "qis.json").write_text('{"port": "abc"}', encoding="utf-8")
    assert port_of(tmp_path) == 8080
    (tmp_path / "qis.json").write_text('{"port": 70000}', encoding="utf-8")
    assert port_of(tmp_path) == 8080


@pytest.fixture()
def server(tmp_path):
    p = base_db(tmp_path / "data")
    s = ApiServer(p, port=0)
    assert s.start(), s.error
    yield s
    s.stop()


def call(s: ApiServer, path: str, method: str = "GET", host: str | None = None):
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=10)
    c.putrequest(method, path, skip_host=host is not None)
    if host is not None:
        c.putheader("Host", host)
    c.endheaders()
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, (json.loads(body) if body else None)


def test_http(server):
    st, b = call(server, "/api/v1")
    assert st == 200 and b["name"] == "QIS" and "/api/v1/defects" in b["endpoints"]
    st, b = call(server, "/api/v1/suppliers/ppm?from=2026-10&to=2026-10")
    assert st == 200 and b == G["ppm_range"]["ok"]
    st, b = call(server, "/api/v1/defects?q=hinge")
    assert st == 200 and b == G["defects_q"]["ok"]
    st, b = call(server, "/api/v1/ncrs?req_type=8D%20%EB%B3%B4%EA%B3%A0%EC%84%9C")
    assert st == 200 and b == G["ncrs_req"]["ok"]
    st, b = call(server, "/api/v1/defects/d3")
    assert st == 200 and b == G["defect_d3"]["ok"]


def test_http_errors(server):
    st, b = call(server, "/api/v1/defects?from=2026-13-01")
    assert st == 400 and b == {"error": "invalid", "message": G["defects_bad_date"]["invalid"]}
    st, b = call(server, "/api/v1/ncrs/zz")
    assert st == 404 and b["error"] == "not_found"
    st, b = call(server, "/api/v1/nothing")
    assert st == 404 and b["error"] == "not_found"
    st, b = call(server, "/api/v1/defects", method="POST")
    assert st == 405
    st, b = call(server, "/api/v1/defects/d1", method="DELETE")
    assert st == 405


def test_host_header(server):
    assert call(server, "/api/v1", host=f"localhost:{server.port}")[0] == 200
    assert call(server, "/api/v1", host=f"127.0.0.1:{server.port}")[0] == 200
    st, b = call(server, "/api/v1", host="evil.example:8080")
    assert st == 403 and b["error"] == "forbidden"


def test_read_only(server):
    """API 가 DB 를 바꾸지 않음 — 파일을 읽기 전용으로 연다."""
    before = server.db_path.read_bytes()
    for path in ("/api/v1/defects", "/api/v1/ncrs/n1", "/api/v1/suppliers/s1", "/api/v1/receipts"):
        assert call(server, path)[0] == 200
    assert server.db_path.read_bytes() == before


def test_sees_new_saves(tmp_path):
    """화면에서 저장한 불량이 바로 API 에 나옴 (관계형 표를 저장 때 맞추고, API 는 요청마다 새로 읽음)."""
    from qis.write import Writer
    p = base_db(tmp_path / "data")
    s = ApiServer(p, port=0)
    assert s.start(), s.error
    w = Writer(p.parent, rules_mode="warn", user_name="시험자", backup=False, today="2026-11-20")
    try:
        assert call(s, "/api/v1/defects")[1]["total"] == 5
        w.sync([{"coll": "defects", "id": "dx1", "data": {
            "id": "dx1", "date": "2026-11-20", "source": "공정", "partNo": "QP-10299", "partName": "SPRING CLIP",
            "supplierId": "s3", "type": "치수", "qty": 5, "inspQty": 100, "resp": "협력사", "owner": "홍길동"}}])
        st, b = call(s, "/api/v1/defects?from=2026-11-01")
        assert st == 200 and b["total"] == 1 and b["items"][0]["id"] == "dx1" and b["items"][0]["supplier_name"] == "대성스프링"
    finally:
        w.close()
        s.stop()


def test_port_busy(server):
    """포트가 차 있으면 열지 않고 까닭을 남김 (프로그램은 그대로 돈다)."""
    s2 = ApiServer(server.db_path, port=server.port)
    assert not s2.start()
    assert "조회 API" in s2.error


def test_missing_tables(tmp_path, data_dir):
    """관계형 표가 없는 DB — 503 으로 알림 (멈추지 않음)."""
    s = ApiServer(data_dir / "qis.db", port=0)
    assert s.start()
    try:
        st, b = call(s, "/api/v1/defects")
        assert st == 503 and b["error"] == "unavailable"
    finally:
        s.stop()
