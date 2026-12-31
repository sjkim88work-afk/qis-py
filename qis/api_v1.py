"""조회 API /api/v1 — v6.1 (qis-desktop) 의 qis/query.py · qis/routes/v1.py 와 같은 주소 · 같은 결과.

같은 PC 의 다른 프로그램(엑셀 · Power BI · Claude 데스크톱 앱의 QIS 확장)이 QIS 데이터를 읽는 통로.
· 읽기만 한다: DB 를 읽기 전용(mode=ro)으로 따로 연다. 저장은 화면으로만 (규칙 확인 · 변경 이력이 거기에 있음)
· 이 PC(127.0.0.1)에서만 연다. Host 머리글도 127.0.0.1 · localhost 만 받는다 (다른 사이트가 주소를 돌려 부르는 것을 막음)
· 포트: 데이터 폴더의 qis.json 의 port (v6.1 과 같은 파일 · 같은 열쇠), 없으면 8080
· 관계형 표(suppliers · parts · defects · ncrs · receipts · 보기 v_ncr · v_supplier_month)를 읽는다 —
  qis/write/relational.py 가 저장할 때마다 맞춰 둔다
· 지운 기록(deleted=1)은 빼고 돌려준다. 목록은 {items, total, limit, offset} — limit 기본 100, 최대 1000
· 조건은 정해진 것만 받는다 (열 이름을 요청에서 받아 SQL 에 넣지 않음). 모르는 조건 이름은 무시
오류: 400 {"error":"invalid"} · 404 {"error":"not_found"} · 503 {"error":"unavailable"} (관계형 표가 없는 DB 등)
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, unquote, urlsplit

from . import __version__
from .write.checks import MONTH_RE, is_date

MAX_LIMIT = 1000
DEFAULT_PORT = 8080

ENDPOINTS = {
    "/api/v1/suppliers": "협력사 목록 — q",
    "/api/v1/suppliers/ppm": "협력사 · 월별 입고수량 / 불량 / PPM — supplier_id, from, to (YYYY-MM)",
    "/api/v1/suppliers/{id}": "협력사 한 건 + 부품 · 불량 · NCR 건수",
    "/api/v1/parts": "부품 목록 — supplier_id, part_no, q",
    "/api/v1/defects": "불량 목록 — from, to (YYYY-MM-DD), supplier_id, part_no, ncr_id, resp, source, type, q",
    "/api/v1/defects/{id}": "불량 한 건 + 기록 원본(record)",
    "/api/v1/ncrs": "NCR 목록 — from, to (발행일), supplier_id, part_no, no, basis, req_type, validity, verify_result, q",
    "/api/v1/ncrs/{id}": "NCR 한 건 + 연결 불량(defects) + 기록 원본(record)",
    "/api/v1/receipts": "입고 목록 — from, to (YYYY-MM), supplier_id, part_no, kind",
}


class NotFound(Exception):
    pass


def _page(p: dict) -> tuple[int, int]:
    try:
        limit, offset = int(p.get("limit") or 100), int(p.get("offset") or 0)
    except (TypeError, ValueError):
        raise ValueError("limit · offset 은 숫자여야 합니다") from None
    if not (1 <= limit <= MAX_LIMIT) or offset < 0:
        raise ValueError(f"limit 은 1~{MAX_LIMIT}, offset 은 0 이상이어야 합니다")
    return limit, offset


def _date(p: dict, k: str):
    v = p.get(k)
    if v and not is_date(v):
        raise ValueError(f"{k} 는 YYYY-MM-DD 형식이어야 합니다")
    return v or None


def _month(p: dict, k: str):
    v = p.get(k)
    if v and not MONTH_RE.match(v):
        raise ValueError(f"{k} 는 YYYY-MM 형식이어야 합니다")
    return v or None


class Where:
    def __init__(self, first: str):
        self.w, self.a = [first], []

    def eq(self, col: str, v):
        if v not in (None, ""):
            self.w.append(f"{col}=?")
            self.a.append(v)

    def rng(self, col: str, lo, hi):
        if lo:
            self.w.append(f"{col}>=?")
            self.a.append(lo)
        if hi:
            self.w.append(f"{col}<=?")
            self.a.append(hi)

    def like(self, cols: tuple, q):
        if q:
            self.w.append("(" + " OR ".join(f"lower({c}) LIKE lower(?)" for c in cols) + ")")
            self.a += [f"%{q}%"] * len(cols)

    @property
    def sql(self) -> str:
        return " WHERE " + " AND ".join(self.w)


SUP = "s.code AS supplier_code, s.name AS supplier_name"


def _clean(r) -> dict:
    d = dict(r)
    d.pop("deleted", None)
    return d


class Query:
    """v6.1 qis/query.py 의 Query 와 같은 SQL. con: 읽기 전용 sqlite3 연결 (row_factory=sqlite3.Row), 서버에서는 PostgresDB.read_tx() 의 c.
    빈 값의 자리 (NULLS …) 는 SQLite 의 순서 — PostgreSQL 은 반대라 적어 둠."""

    def __init__(self, con):
        self.con = con

    def q(self, sql: str, args=()):
        return self.con.execute(sql, tuple(args)).fetchall()

    def q1(self, sql: str, args=()):
        return self.con.execute(sql, tuple(args)).fetchone()

    def _list(self, select: str, frm: str, wh: Where, order: str, p: dict) -> dict:
        limit, offset = _page(p)
        total = self.q1(f"SELECT COUNT(*) n FROM {frm}{wh.sql}", wh.a)["n"]
        rows = self.q(f"SELECT {select} FROM {frm}{wh.sql} ORDER BY {order} LIMIT ? OFFSET ?", (*wh.a, limit, offset))
        return {"items": [_clean(r) for r in rows], "total": total, "limit": limit, "offset": offset}

    def _record(self, coll: str, rid: str):
        r = self.q1("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid))
        return json.loads(r["data"]) if r and r["data"] else None

    # ---- 협력사 ----
    def suppliers(self, p: dict) -> dict:
        wh = Where("t.deleted=0")
        wh.like(("t.name", "t.code"), p.get("q"))
        return self._list("t.*", "suppliers t", wh, "t.name ASC NULLS FIRST, t.id", p)

    def supplier(self, rid: str) -> dict:
        r = self.q1("SELECT * FROM suppliers WHERE id=? AND deleted=0", (rid,))
        if not r:
            raise NotFound("없는 협력사입니다")
        out = _clean(r)
        out["counts"] = {t: self.q1(f"SELECT COUNT(*) n FROM {t} WHERE supplier_id=? AND deleted=0", (rid,))["n"]
                         for t in ("parts", "defects", "ncrs")}
        return out

    def supplier_ppm(self, p: dict) -> dict:
        """협력사 · 월별 입고수량 / 불량 / PPM (보기 v_supplier_month — 화면의 협력사 품질 표와 같은 기준)."""
        wh = Where("1=1")
        wh.eq("supplier_id", p.get("supplier_id"))
        wh.rng("month", _month(p, "from"), _month(p, "to"))
        return self._list("*", "v_supplier_month", wh, "month DESC NULLS LAST, supplier_name ASC NULLS FIRST, supplier_id", p)

    # ---- 부품 ----
    def parts(self, p: dict) -> dict:
        wh = Where("t.deleted=0")
        wh.eq("t.supplier_id", p.get("supplier_id"))
        wh.eq("t.part_no", p.get("part_no"))
        wh.like(("t.part_no", "t.name"), p.get("q"))
        return self._list(f"t.*, {SUP}", "parts t LEFT JOIN suppliers s ON s.id=t.supplier_id", wh, "t.part_no ASC NULLS FIRST, t.id", p)

    # ---- 불량 ----
    def defects(self, p: dict) -> dict:
        wh = Where("t.deleted=0")
        wh.rng("t.date", _date(p, "from"), _date(p, "to"))
        for k in ("supplier_id", "part_no", "ncr_id", "resp", "source", "type"):
            wh.eq("t." + k, p.get(k))
        wh.like(("t.part_no", "t.part_name", "t.type", "t.lot"), p.get("q"))
        return self._list(f"t.*, {SUP}, n.no AS ncr_no",
                          "defects t LEFT JOIN suppliers s ON s.id=t.supplier_id LEFT JOIN ncrs n ON n.id=t.ncr_id",
                          wh, "t.date DESC NULLS LAST, t.id", p)

    def defect(self, rid: str) -> dict:
        r = self.q1(f"SELECT t.*, {SUP}, n.no AS ncr_no FROM defects t LEFT JOIN suppliers s ON s.id=t.supplier_id "
                    "LEFT JOIN ncrs n ON n.id=t.ncr_id WHERE t.id=? AND t.deleted=0", (rid,))
        if not r:
            raise NotFound("없는 불량 기록입니다")
        return {**_clean(r), "record": self._record("defects", rid)}

    # ---- NCR ----
    def ncrs(self, p: dict) -> dict:
        wh = Where("t.deleted=0")
        wh.rng("t.issue_date", _date(p, "from"), _date(p, "to"))
        for k in ("supplier_id", "part_no", "no", "basis", "req_type", "validity", "verify_result"):
            wh.eq("t." + k, p.get(k))
        wh.like(("t.no", "t.title", "t.part_no", "t.part_name"), p.get("q"))
        return self._list("t.*", "v_ncr t", wh, "t.issue_date DESC NULLS LAST, t.no ASC NULLS FIRST, t.id", p)

    def ncr(self, rid: str) -> dict:
        r = self.q1("SELECT * FROM v_ncr WHERE id=? AND deleted=0", (rid,))
        if not r:
            raise NotFound("없는 NCR입니다")
        ds = self.q("SELECT d.id, d.date, d.part_no, d.part_name, d.type, d.qty, d.resp FROM ncr_defects x "
                    "JOIN defects d ON d.id=x.defect_id WHERE x.ncr_id=? AND d.deleted=0 ORDER BY d.date ASC NULLS FIRST, d.id", (rid,))
        return {**_clean(r), "defects": [dict(d) for d in ds], "record": self._record("ncrs", rid)}

    # ---- 입고 ----
    def receipts(self, p: dict) -> dict:
        wh = Where("t.deleted=0")
        wh.rng("t.month", _month(p, "from"), _month(p, "to"))
        for k in ("supplier_id", "part_no", "kind"):
            wh.eq("t." + k, p.get(k))
        return self._list(f"t.*, {SUP}", "receipts t LEFT JOIN suppliers s ON s.id=t.supplier_id", wh,
                          "t.month DESC NULLS LAST, t.date DESC NULLS LAST, t.id", p)


def index() -> dict:
    return {"name": "QIS", "version": __version__, "api": "v1", "endpoints": ENDPOINTS,
            "paging": "limit (기본 100, 최대 1000) · offset"}


def route(q: Query, path: str, p: dict):
    """주소 → 결과 (dict). 없는 주소는 None. 형식 오류는 ValueError, 없는 기록은 NotFound."""
    path = path.rstrip("/") or "/"
    if path == "/api/v1":
        return index()
    if not path.startswith("/api/v1/"):
        return None
    parts = [unquote(x) for x in path[len("/api/v1/"):].split("/")]
    lists = {"suppliers": q.suppliers, "parts": q.parts, "defects": q.defects, "ncrs": q.ncrs, "receipts": q.receipts}
    ones = {"suppliers": q.supplier, "defects": q.defect, "ncrs": q.ncr}
    if len(parts) == 1 and parts[0] in lists:
        return lists[parts[0]](p)
    if parts == ["suppliers", "ppm"]:
        return q.supplier_ppm(p)
    if len(parts) == 2 and parts[0] in ones and parts[1]:
        return ones[parts[0]](parts[1])
    return None


def port_of(data_dir: Path) -> int:
    """qis.json 의 port (v6.1 설정과 같은 열쇠). 없거나 틀리면 8080."""
    from .paths import ConfigError, read_qis_json
    try:
        v = int(str(read_qis_json(data_dir).get("port") or DEFAULT_PORT).strip())
    except (ConfigError, ValueError, TypeError):
        return DEFAULT_PORT
    return v if 1 <= v <= 65535 else DEFAULT_PORT


ALLOWED_HOSTS = ("127.0.0.1", "localhost")


def _connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


class _Handler(BaseHTTPRequestHandler):
    server_version = "QIS"
    sys_version = ""
    db_path: Path = Path()
    fetch: Callable[[str, dict], tuple[int, dict]] | None = None

    def log_message(self, *a):      # 화면 프로그램 — 콘솔에 접속 기록을 쓰지 않음
        pass

    def _send(self, code: int, body: dict, head_only: bool = False) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _host_ok(self) -> bool:
        h = (self.headers.get("Host") or "").strip().lower()
        if h.startswith("["):
            h = h[1:h.find("]")] if "]" in h else h
        else:
            h = h.rsplit(":", 1)[0] if ":" in h else h
        return h in ALLOWED_HOSTS

    def do_GET(self, head_only: bool = False):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden", "message": "이 PC(127.0.0.1)에서만 읽을 수 있습니다"}, head_only)
        u = urlsplit(self.path)
        p = dict(parse_qsl(u.query, keep_blank_values=True))
        if self.fetch is not None:
            if u.path.rstrip("/") != "/api/v1" and not u.path.startswith("/api/v1/") or {".", ".."} & set(unquote(u.path).split("/")):
                return self._send(404, {"error": "not_found", "message": "없는 주소입니다"}, head_only)      # 로그인한 권한으로 다른 주소를 부르지 못하게
            return self._send(*self.fetch(u.path, p), head_only)
        try:
            con = _connect(self.db_path)
        except sqlite3.Error as e:
            return self._send(503, {"error": "unavailable", "message": f"QIS 데이터를 열 수 없습니다 ({e})"}, head_only)
        try:
            out = route(Query(con), u.path, p)
        except NotFound as e:
            return self._send(404, {"error": "not_found", "message": str(e)}, head_only)
        except ValueError as e:
            return self._send(400, {"error": "invalid", "message": str(e)}, head_only)
        except sqlite3.Error as e:
            return self._send(503, {"error": "unavailable", "message": f"QIS 데이터를 읽을 수 없습니다 ({e})"}, head_only)
        finally:
            con.close()
        if out is None:
            return self._send(404, {"error": "not_found", "message": "없는 주소입니다"}, head_only)
        self._send(200, out, head_only)

    def do_HEAD(self):
        self.do_GET(head_only=True)

    def _refuse(self):
        self._send(405, {"error": "method_not_allowed", "message": "읽기 전용입니다 (GET 만)"})

    do_POST = do_PUT = do_PATCH = do_DELETE = _refuse


class _Server(ThreadingHTTPServer):
    # 윈도우의 SO_REUSEADDR 는 다른 프로그램이 쓰는 포트에도 붙게 함 → 윈도우에서는 끔 (포트가 차 있으면 열지 않음)
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


class ApiServer:
    """/api/v1 을 뒤에서 여는 작은 서버. start() 가 실패하면 (포트를 다른 프로그램이 씀 등) error 에 까닭이 남고 프로그램은 그대로 돈다."""

    def __init__(self, db_path: Path, port: int = DEFAULT_PORT, host: str = "127.0.0.1",
                 fetch: Callable[[str, dict], tuple[int, dict]] | None = None):
        """fetch: (주소, 조건) → (상태, 답). 있으면 DB 대신 이 함수에 물음 (서버에 로그인한 권한으로) — 요청마다 다른 스레드에서 부름."""
        self.db_path, self.port, self.host, self.fetch = Path(db_path), int(port), host, fetch
        self.httpd: _Server | None = None
        self.thread: threading.Thread | None = None
        self.error = ""

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/api/v1"

    def start(self) -> bool:
        handler = type("Handler", (_Handler,), {"db_path": self.db_path, "fetch": staticmethod(self.fetch) if self.fetch else None})
        try:
            self.httpd = _Server((self.host, self.port), handler)
        except OSError as e:
            self.error = f"조회 API 를 열지 못했습니다 ({self.host}:{self.port}) — {e}"
            return False
        self.port = self.httpd.server_address[1]          # port=0 (시험) 이면 실제로 받은 포트
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="qis-api-v1", daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
