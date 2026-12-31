"""기록 저장 — v6.1 qis/store.py 의 쓰기(_apply · _rules · _duplicates)를 그대로 옮김.

두 프로그램(v6.1 · 이 프로그램)이 같은 qis.db 를 번갈아 쓰므로 저장 결과가 같아야 한다:
  records (rev · seq · deleted) · record_versions (이전 판) · audit (변경 이력) · 관계형 표 · 문서번호.
결과가 같은지는 tests/test_write_golden.py 가 v6.1 이 실제로 저장한 결과와 비교한다.

· 혼자 쓰는 프로그램이라 합치기는 없다 — 나중 저장이 이김
· 이 세션에서 처음 저장하기 전에 DB 사본을 backup/db 에 만든다 (qis_YYYYMMDD_HHMMSS_py.sqlite)
"""
from __future__ import annotations

import getpass
import json
import logging
import os
import re
import sqlite3
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from . import checks, docno
from .relational import REL_VERSION, Relational
from ..paths import DB_NAME, ConfigError, db_path as _db_path, read_qis_json

log = logging.getLogger("qis.writer")
COLLS = ("suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections", "saudits", "sapicks")
DOCS = ("settings", "bom")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
SKIP_DIFF = {"updatedAt", "_dirty"}
MODES = ("warn", "enforce", "off")
SOLO_USER = "local"
STOPPED = "사용이 중지된 계정입니다 — 관리자에게 말하세요"
NOBODY = {"id": None, "username": "", "name": "", "role": ""}      # load_user 가 찾지 못한 사용자

COLL_NAME = {"suppliers": "협력사", "parts": "부품", "defects": "불량", "ncrs": "NCR", "receipts": "입고",
             "reviews": "월간 검토", "cases": "RCA", "actions": "RCA 조치", "issues": "이슈", "qrqcs": "신속대응", "inspections": "정기검사",
             "saudits": "협력사 심사", "sapicks": "점검 대상 선정", "doc": "설정"}


class WriteError(Exception):
    """저장할 수 없는 DB (스키마 · 관계형 표가 맞지 않음)."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def label_of(coll: str, rid: str, d: dict | None) -> str:
    d = d or {}
    g = lambda *ks: " ".join(str(d.get(k) or "") for k in ks).strip()  # noqa: E731
    if coll == "doc":
        return {"settings": "설정", "bom": "BOM"}.get(rid, rid)
    if coll == "suppliers":
        return g("code", "name")
    if coll == "parts":
        return g("partNo", "name")
    if coll == "defects":
        return g("date", "partNo", "defectType") or g("date", "partNo")
    if coll == "ncrs":
        return g("no", "title")
    if coll == "receipts":
        return g("month", "date", "partNo")
    if coll == "reviews":
        return g("month")
    if coll == "cases":
        return g("CaseNo", "Title")
    if coll == "actions":
        return g("Title")
    if coll == "issues":
        return g("no", "title")
    if coll == "qrqcs":
        return g("no", "part")
    if coll == "inspections":
        return g("date", "partNo", "result")
    if coll == "saudits":
        return g("no", "supplierName")
    if coll == "sapicks":
        return g("year", "supplierName")
    return rid


def _short(v, n=300):
    if isinstance(v, (list, dict)):
        s = json.dumps(v, ensure_ascii=False)
        if len(s) <= n:
            return v
        return f"[목록 {len(v)}개]" if isinstance(v, list) else f"[항목 {len(v)}개]"
    if isinstance(v, str) and len(v) > n:
        if v.startswith("data:"):
            return f"[파일 {len(v) // 1365}KB]"
        return v[:n] + "…"
    return v


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def diff(old: dict | None, new: dict | None) -> dict:
    old, new = old or {}, new or {}
    out = {}
    for k in sorted(set(old) | set(new)):
        if k in SKIP_DIFF:
            continue
        a, b = old.get(k), new.get(k)
        if a != b and not (_empty(a) and _empty(b)):
            out[k] = [_short(a), _short(b)]
    return out


class _Conn:
    """v6 SqliteDB 와 같은 연결 설정 · 묶음 (relational.py 가 쓰는 q · q1 · tx · get_meta 포함)."""

    def __init__(self, path: Path, shared: bool = False):
        self.path = Path(path)
        if shared:
            from ..shared import open_rw
            self.conn = open_rw(self.path)
        else:
            self.conn = sqlite3.connect(str(self.path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        # WAL 은 여러 컴퓨터가 함께 쓸 수 없음 → 공유 폴더에서는 DELETE
        mode = self.conn.execute(f"PRAGMA journal_mode={'DELETE' if shared else 'WAL'}").fetchone()[0]
        if shared and mode != "delete":
            self.conn.close()
            raise WriteError(f"공유 폴더의 DB 를 함께 쓰는 방식으로 열 수 없습니다 (journal_mode={mode})")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def tx(self, *, recover: bool = False):
        """recover: 실패한 저장을 되돌리는 묶음 (서버의 DB 는 더 오래 기다림) — 여기서는 같음."""
        conn = self.conn

        class _Tx:
            def __enter__(self_):
                conn.execute("BEGIN IMMEDIATE")
                return conn

            def _rollback(self_):
                """묶음을 거둠. SQLite 가 이미 끝냈을 수 있음 (디스크 가득 등). 여기의 오류가 처음 까닭을 가리지 않게."""
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:
                        log.exception("ROLLBACK 실패")

            def __exit__(self_, et, e, tb):
                if et:
                    self_._rollback()
                    return False
                try:
                    conn.execute("COMMIT")
                except BaseException:                   # COMMIT 자체가 실패 (디스크 가득 등) — 묶음을 확실히 거두고 알림
                    self_._rollback()
                    raise
                return False
        return _Tx()

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def q1(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def get_meta(self, k):
        r = self.q1("SELECT v FROM meta WHERE k=?", (k,))
        return r["v"] if r else None

    def has_table(self, name: str) -> bool:
        return self.q1("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None

    def json_text(self, col: str, key: str) -> str:
        """JSON 열의 한 항목을 글자로 꺼내는 SQL (DB 마다 다름)."""
        if not col.replace("_", "").isalnum() or not key.replace("_", "").isalnum():
            raise ValueError("허용되지 않는 이름")
        return f"json_extract({col},'$.{key}')"

    def next_seq(self, c) -> int:
        s = int(c.execute("SELECT v FROM meta WHERE k='seq'").fetchone()["v"]) + 1
        c.execute("UPDATE meta SET v=? WHERE k='seq'", (str(s),))
        return s

    def seq(self) -> int:
        return int(self.get_meta("seq") or 0)

    def audit(self, c, *, user=None, action, coll=None, rec_id=None, label=None, detail=None):
        c.execute(
            "INSERT INTO audit(ts,user_id,username,name,action,coll,rec_id,label,detail) VALUES(?,?,?,?,?,?,?,?,?)",
            (now(), user["id"] if user else None, user["username"] if user else None, user["name"] if user else None,
             action, coll, rec_id, label, json.dumps(detail, ensure_ascii=False) if detail is not None else None))

    def close(self):
        self.conn.close()


# v6 config.Config 의 항목 중 저장에 쓰는 것 (기본값 · 형식이 v6 과 같아야 함)
CFG_DEFAULTS = {"db_url": "", "backup_dir": "", "max_record_mb": 5.0, "max_bom_mb": 60.0, "rules_mode": "warn",
                "backup_keep": 30, "backup_hour": 2, "max_file_mb": 30.0}
KEEP_SAFETY = 10        # 저장 전 사본 보관 개수 (이 프로그램이 만든 것만 셈)


def load_cfg(data_dir: Path) -> dict:
    """v6 config.load_config 와 같은 순서: 기본값 → 데이터 폴더의 qis.json → 환경변수 QIS_<항목 대문자>."""
    cfg = dict(CFG_DEFAULTS)
    for k, v in read_qis_json(data_dir).items():      # 읽을 수 없거나 형식이 틀리면 ConfigError (v6 과 같이 멈춤)
        if k in cfg:
            cfg[k] = v
    for k, dv in CFG_DEFAULTS.items():
        env = os.environ.get("QIS_" + k.upper())
        if env is not None:
            cfg[k] = type(dv)(env)
    return cfg


class Writer:
    UNIQUE = {"ncrs": ("no", "ncr.no.duplicate", "NCR 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "cases": ("CaseNo", "case.no.duplicate", "RCA 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "issues": ("no", "issue.no.duplicate", "이슈 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "qrqcs": ("no", "qrqc.no.duplicate", "신속대응 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "saudits": ("no", "saudit.no.duplicate", "협력사 심사 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "suppliers": ("name", "supplier.name.duplicate", "같은 이름의 협력사가 이미 있습니다 ({})"),
              "parts": ("partNo", "part.partNo.duplicate", "같은 품번이 이미 있습니다 ({})")}

    def __init__(self, data_dir, rules_mode: str | None = None, user_name: str | None = None, backup: bool = True,
                 today: str | None = None, account: str | None = None):
        """data_dir: 데이터 폴더 (qis.json 이 있는 곳). DB 파일은 v6 과 같은 규칙으로 정함 (qis.json · QIS_DB_URL 의 db_url).
        rules_mode 를 주지 않으면 qis.json · QIS_RULES_MODE 의 값 (기본 warn).
        account: 함께 쓰기 (qis/shared.py) — data_dir 은 공유 폴더, 이 PC 계정의 이름 · 권한으로 저장."""
        self.data_dir = Path(data_dir).resolve()
        self._args = (rules_mode, user_name)           # 다시 열 때 (reopen) 같은 값으로
        self.account = account
        self._load_user = None        # 저장할 때마다 지금의 사용자를 묻는 함수 (c) → dict. 혼자 쓰기는 없음
        try:
            self.cfg = load_cfg(self.data_dir)
            self.db_path = _db_path(self.data_dir) if account is None else self.data_dir / DB_NAME
        except ConfigError as e:
            raise WriteError(str(e)) from e
        if not self.db_path.exists():
            raise WriteError(f"DB 파일이 없습니다: {self.db_path}")
        if rules_mode is not None:
            self.cfg["rules_mode"] = rules_mode
        self.today = today            # 규칙의 '오늘' (시험에서만 고정)
        self.backup = backup
        self._backed_up = False
        self.last_backup: Path | None = None
        self.user: dict | None = None
        try:
            self.db = _Conn(self.db_path, shared=account is not None)
        except sqlite3.Error as e:
            if account is None:
                raise
            raise WriteError(f"공유 폴더의 DB 를 열 수 없습니다: {e}") from e
        try:
            db = self.db
            schema = int(db.get_meta("schema") or 0) if db.has_table("meta") else 0
            if schema != 4:
                raise WriteError(f"이 DB 는 스키마 {schema} 입니다. 저장하려면 스키마 4 가 필요합니다 — "
                                 "v6.1 을 한 번 실행해 DB 를 최신으로 바꾼 뒤 다시 여세요")
            if not all(db.has_table(t) for t in ("record_versions", "audit", "users", "suppliers", "defects", "ncr_defects")):
                raise WriteError("v6 관계형 표가 없는 DB 입니다 — v6.1 을 한 번 실행한 뒤 다시 여세요")
            rel = db.get_meta("rel")
            try:
                rel_n = int(rel) if rel is not None else 0
            except ValueError:
                rel_n = 0
            if rel_n > int(REL_VERSION):
                raise WriteError(f"이 DB 는 더 새 판의 QIS 가 만든 관계형 표(판 {rel})를 씁니다 — 이 프로그램을 새 판으로 바꾼 뒤 저장하세요")
            self.rel = Relational(db)
            if account is not None:
                from ..shared import member
                self._load_user = lambda c: member(c, account)
                self.user = self._load_user(db.conn)
                if not self.user:
                    raise WriteError(f"등록되지 않은 계정입니다: {account}")
                if rel != REL_VERSION:
                    self._safety_copy(self.user)
                self.rel.ensure()
                return
            name = (user_name or "").strip()
            u = db.q1("SELECT * FROM users WHERE lower(username)=lower(?)", (SOLO_USER,))
            will_write = rel != REL_VERSION or not u or (name and name != u["name"])
            if will_write:
                self._safety_copy(dict(u) if u else None)   # 무엇이든 쓰기 전에 사본
            self.rel.ensure()
            self.user = self._ensure_user(name)
        except BaseException:
            self.db.close()
            raise

    @classmethod
    def for_server(cls, db, data_dir, cfg: dict, load_user) -> "Writer":
        """서버용: 이미 연 DB (_Conn 과 같은 메서드) 로 저장. 요청마다 새로 만듦 — 만들 때는 DB 에 묻거나 쓰지 않음.
        load_user(c): 저장 묶음 안에서 지금의 사용자 {id, username, name, role, state}. 저장은 함께 쓰기와 같게 확인 (checked).
        안전 사본은 만들지 않고, DB 는 부른 쪽이 닫음."""
        w = cls.__new__(cls)
        w.data_dir = Path(data_dir).resolve()
        w.cfg = {**CFG_DEFAULTS, **cfg}
        w.account = w.today = w.user = w.last_backup = None
        w.backup = w._backed_up = False
        w._load_user = load_user
        w.db = db
        w.rel = Relational(db)
        return w

    @property
    def checked(self) -> bool:
        """저장할 때 rev · 권한을 확인하는지 (함께 쓰기 · 서버)."""
        return self._load_user is not None

    @property
    def _for_server(self) -> bool:
        return self.checked and self.account is None

    # ---- 사용자 (v6 auth.ensure_local_user) ----
    def _ensure_user(self, name: str) -> dict:
        db = self.db
        u = db.q1("SELECT * FROM users WHERE lower(username)=lower(?)", (SOLO_USER,))
        if not u:
            try:
                pc = getpass.getuser() or "사용자"
            except Exception:
                pc = "사용자"
            with db.tx() as c:
                c.execute("INSERT INTO users(username,name,created_at) VALUES(?,?,?)", (SOLO_USER, name or pc, now()))
        elif name and name != u["name"]:
            with db.tx() as c:
                c.execute("UPDATE users SET name=? WHERE id=?", (name, u["id"]))
                db.audit(c, user=u, action="user.update", coll="users", rec_id=str(u["id"]), label=f"{name} ({SOLO_USER})",
                         detail={"name": [u["name"], name]})
        return dict(db.q1("SELECT * FROM users WHERE lower(username)=lower(?)", (SOLO_USER,)))

    # ---- 저장 전 사본 ----
    @property
    def backup_root(self) -> Path:
        b = self.cfg.get("backup_dir") or ""
        return Path(b).resolve() if b else self.data_dir / "backup"

    def _safety_copy(self, user: dict | None = None) -> None:
        """이 세션에서 처음 쓰기 전에 한 번: backup/db/py_qis_YYYYMMDD_HHMMSS.sqlite.
        이름이 qis_ 로 시작하지 않아 v6 의 날짜별 백업 보관 개수에 섞이지 않는다. 이 프로그램의 사본은 최근 10개만 둠."""
        if not self.backup or self._backed_up:
            return
        d = self.backup_root / "db"
        d.mkdir(parents=True, exist_ok=True)
        if self.account is not None and any(d.glob(f"py_qis_{datetime.now().strftime('%Y%m%d')}_*.sqlite")):
            self._backed_up = True                      # 함께 쓰기: 여러 PC 가 저마다 만들어 옛 사본을 밀어내지 않게 하루 한 번
            return
        dest = d / f"py_qis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite"
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.tmp")          # 함께 쓰기: 두 PC 가 같은 초에 만들어도 섞이지 않게
        try:
            out = sqlite3.connect(str(tmp))
            try:
                self.db.conn.backup(out)
            finally:
                out.close()
            tmp.replace(dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        for old in sorted(d.glob("py_qis_*.sqlite"))[:-KEEP_SAFETY]:
            try:
                old.unlink()
            except OSError:
                pass
        info = {"at": now(), "reason": "py_first_write", "db": dest.name, "dir": str(self.backup_root)}
        with self.db.tx() as c:
            self.db.audit(c, user=user or self.user, action="backup", label=dest.name, detail=info)
        self._backed_up = True
        self.last_backup = dest

    # ---- 쓰기 ----
    @property
    def rules_mode(self) -> str:
        m = self.cfg.get("rules_mode", "warn")
        return m if m in MODES else "warn"

    def save(self, coll: str, rid: str, data: dict | None) -> dict:
        """기록 한 건 저장 (data=None 이면 삭제). 결과: {coll, id, ok, rev, [data], [error, message], warnings}."""
        r = self.sync([{"coll": coll, "id": rid, "data": data}])
        out = r["results"][0]
        out["warnings"] = r["warnings"]
        return out

    def delete(self, coll: str, rid: str) -> dict:
        return self.save(coll, rid, None)

    def sync(self, changes: list, files=None, owners=None, guard=None) -> dict:
        """guard (함께 쓰기 · 서버): 하나라도 거부되면 묶음 전체를 저장하지 않을 기록 [(coll, id)] (None 이면 모든 기록).
        files (qis.write.attach.FileOps): 기록과 함께 저장할 첨부. 한 묶음 (저장 잠금) 안에서 권한 · rev 확인 → 파일 → files 표 · 이력 → 기록.
        거부되면 묶음을 닫기 전에, DB 오류면 새 묶음에서 확인하고 파일도 되돌림. 뺀 파일은 저장된 뒤 짧은 둘째 묶음에서 _trash 로.
        owners: 첨부의 주인 기록 [(coll, id)] (None 이면 모든 기록) — 하나라도 거부되면 첨부도 주인 기록도 모두 저장하지 않음
        (파일 · 표 · 주인 기록 모두 처음 그대로 — 저장된 기록이 지운 첨부를 가리키지 않게). 주인이 아닌 기록은 따로 저장.
        저장할 수 없는 사용자의 첨부가 주인 기록의 거부로 걸러지지 않으면 AttachRefused (아무것도 저장하지 않음).
        결과의 seq: 이 저장까지의 순번. 결과의 files: {saved: 첨부를 저장했는지, trash_failed: _trash 로 옮기지 못한 id}."""
        self._safety_copy(self.user)
        results, warns, rule_warns = [], [], []
        st = None
        if files:
            from .attach import Staged, path_of
            st = Staged(self.files_root, files).prepare(float(self.cfg.get("max_file_mb", 30.0)))
        keep = refused = False

        def own_ok(rs: list) -> bool:
            return all(r.get("ok") for ch, r in zip(changes, rs) if owners is None or (ch.get("coll"), ch.get("id")) in owners)
        try:
            with self.db.tx() as c, st or nullcontext():        # st: 안에서 거부되면 잠금을 놓기 전에 파일을 되돌림
                if self.checked:
                    self.user = self._load_user(c) or {**(self.user or NOBODY), "state": "off"}     # 켜 둔 사이에 권한이 바뀌었을 수 있음
                    seq0 = self.db.seq()
                    bad = {(ch.get("coll"), ch.get("id")): why for ch in changes if (why := self._refuse(c, ch))}
                    if any(guard is None or k in guard for k in bad):
                        return {"seq": seq0, "seq0": seq0, "warnings": [], "results": [
                            self._reject(c, ch, *bad.get((ch.get("coll"), ch.get("id")), ("linked", "함께 저장할 기록이 거부되어 이 기록도 저장하지 않았습니다")))
                            for ch in changes], **({"files": {"saved": False, "trash_failed": []}} if st else {})}
                    refused = any(owners is None or k in owners for k in bad)     # 주인 기록이 거부될 것 → 첨부는 쓰지도 않음
                    if st and not refused:
                        self._may_attach()
                if st:
                    c.execute("SAVEPOINT att")
                results = self._with_files(c, st, changes) if st and not refused else self._run(c, changes)
                if st:
                    if refused and own_ok(results):         # 같은 기록을 이어 고친 묶음 — 차례로 저장하니 거부되지 않음
                        c.execute("ROLLBACK TO att")
                        results = self._with_files(c, st, changes)
                    if own_ok(results):
                        keep = True
                    else:                                   # 주인 기록 하나라도 거부됨 → 첨부 쪽 (files 표 · 이력) 도 없던 일로
                        c.execute("ROLLBACK TO att")       # 주인 기록은 모두 저장하지 않음 — 저장된 주인이 없는 첨부를 가리키지 않게
                        st.undo()
                        is_own = [owners is None or (ch.get("coll"), ch.get("id")) in owners for ch in changes]
                        rest = iter(self._run(c, [ch for ch, o in zip(changes, is_own) if not o]))
                        results = [(r if not r.get("ok") else self._reject(c, ch, "linked", "함께 저장할 기록이 거부되어 이 기록도 저장하지 않았습니다"))
                                   if o else next(rest) for ch, r, o in zip(changes, results, is_own)]
                    c.execute("RELEASE att")
                seq = self.db.seq()                         # COMMIT 뒤에 읽으면 그사이 다른 사람의 저장까지 읽은 것이 됨
        except BaseException:
            if st and st.written:                           # DB 오류 · COMMIT 실패 · 중단 (거부는 묶음 안에서 이미 되돌림)
                self._after_commit(st.undo_uncommitted, "실패한 저장의 첨부를 되돌리지 못함", recover=True)
            raise
        if st and keep and st.drops and not self._after_commit(st.trash, "뺀 첨부를 _trash 로 옮기지 못함"):
            st.trash_failed = [f for f in st.drops if path_of(self.files_root, f).exists()]
        for r in results:
            rule_warns += r.pop("_warn", [])
        warns += rule_warns[:3]
        if len(rule_warns) > 3:
            warns.append(f"규칙 확인 알림이 {len(rule_warns) - 3}건 더 있습니다 — 관리 › 변경 이력에서 확인하세요")
        out = {"seq": seq, "results": results, "warnings": warns}
        if self.checked:
            out["seq0"] = seq0
        if st:
            out["files"] = {"saved": keep, "trash_failed": st.trash_failed}
        return out

    def _with_files(self, c, st, changes: list) -> list:
        """첨부 파일 → files 표 · 이력 → 기록."""
        st.write(c=c)
        st.apply_db(c, self.db, self.user, now())
        return self._run(c, changes)

    def _after_commit(self, fn, fail: str, recover: bool = False) -> bool:
        """첨부 파일을 마저 정리하는 짧은 묶음 — 실패해도 로그만 남김 (저장의 결과는 이미 정해짐)."""
        try:
            with self.db.tx(recover=recover) as c:
                fn(c)
            return True
        except Exception:
            log.exception(fail)
            return False

    def _may_attach(self) -> None:
        """함께 쓰기 · 서버: 저장할 수 없는 사용자의 첨부는 기록 없이 (또는 주인 없이) 와도 거부."""
        from ..shared import denied
        from .attach import AttachRefused
        why = STOPPED if self.user.get("state") != "on" else denied(self.user, "files", "", None, None)
        if why:
            raise AttachRefused(why)

    def _refuse(self, c, ch) -> tuple[str, str] | None:
        """함께 쓰기 · 서버: 권한이 없거나, 읽은 뒤 다른 사람이 먼저 고친 기록이면 (코드, 글)."""
        from ..shared import denied
        coll, rid, new = ch.get("coll"), ch.get("id"), ch.get("data")
        if self.user.get("state") != "on":
            return "forbidden", STOPPED
        row = c.execute("SELECT rev,data,deleted,updated_by FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
        cur = json.loads(row["data"]) if row and row["data"] and not row["deleted"] else None
        if (cur is None and new is None) or (cur is not None and new is not None and not diff(cur, new)):
            return None                                   # 바뀔 것이 없음
        why = denied(self.user, coll, rid, cur, new)
        if why:
            return "forbidden", why
        if (row["rev"] if row else 0) != ch.get("rev", 0):
            if not row:                                   # 예전 백업으로 복원한 뒤 등
                return "conflict", "이 기록은 DB 에 없습니다. 저장하지 않았습니다.\n입력한 내용을 복사해 두고, 창을 닫은 뒤 다시 여세요."
            return "conflict", (f"{row['updated_by'] or '다른 사람'} 님이 이 기록을 먼저 고쳤습니다. 덮어쓰지 않도록 저장하지 않았습니다.\n"
                                "입력한 내용을 복사해 두고, 창을 닫은 뒤 다시 열어 고치세요.")
        return None

    @property
    def files_root(self) -> Path:
        """첨부 저장소 (v6 cfg.files_dir = 데이터 폴더/files)."""
        return self.data_dir / "files"

    def _run(self, c, changes: list) -> list:
        out = []
        for ch in changes:
            why = self._refuse(c, ch) if self.checked else None
            if why:
                out.append(self._reject(c, ch, *why))
                continue
            try:
                out.append(self._apply(c, self.user, ch))
            except ValueError as e:
                out.append(self._reject(c, ch, "invalid", str(e)))
        return out

    def _reject(self, c, ch, code, msg):
        coll, rid = ch.get("coll"), ch.get("id")
        row = c.execute("SELECT rev,data,deleted FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone() \
            if isinstance(coll, str) and isinstance(rid, str) else None
        return {"coll": coll, "id": rid, "ok": False, "error": code, "message": msg,
                "rev": row["rev"] if row else 0,
                "data": json.loads(row["data"]) if row and not row["deleted"] else None}

    def _apply(self, c, user, ch):
        coll, rid = ch.get("coll"), ch.get("id")
        if not ((coll in COLLS) or (coll == "doc" and rid in DOCS)) or not isinstance(rid, str) or not ID_RE.match(rid):
            raise ValueError("알 수 없는 기록입니다")
        new = ch.get("data")
        if new is not None and not isinstance(new, dict):
            raise ValueError("기록 형식이 올바르지 않습니다")
        if new is not None:
            raw = json.dumps(new, ensure_ascii=False, separators=(",", ":"))
            lim = self.cfg["max_bom_mb"] if (coll == "doc" and rid == "bom") else self.cfg["max_record_mb"]
            if len(raw.encode()) > float(lim) * 1048576:
                raise ValueError(f"기록이 너무 큽니다 (최대 {float(lim):g}MB)")
            if coll != "doc" and new.get("id") not in (None, rid):
                raise ValueError("기록 번호가 맞지 않습니다")
        row = c.execute("SELECT rev,data,deleted FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
        cur = json.loads(row["data"]) if row and row["data"] else None
        cur_deleted = bool(row and row["deleted"])

        if new is None:
            if not row or cur_deleted:
                return {"coll": coll, "id": rid, "ok": True, "rev": row["rev"] if row else 0}
            action, result = "delete", None
        elif not row:
            action, result = "create", new
        elif cur_deleted:
            action, result = "restore", new
        else:
            action, result = "update", new

        d = diff(cur if not cur_deleted else None, result)
        if action == "update" and not d:
            return {"coll": coll, "id": rid, "ok": True, "rev": row["rev"]}
        rule_codes, rule_warns, renumbered = [], [], False
        if result is not None and coll != "doc" and self.rules_mode != "off":
            result, rule_codes, rule_warns, renumbered = self._rules(c, coll, rid, None if cur_deleted else cur, result, action)
            d = diff(cur if not cur_deleted else None, result)
        rev = (row["rev"] + 1) if row else 1
        seq = self.db.next_seq(c)
        t = now()
        if row and row["data"] and not (coll == "doc" and rid == "bom"):
            c.execute("""INSERT INTO record_versions(coll,id,rev,data,saved_at,saved_by) VALUES(?,?,?,?,?,?)
                         ON CONFLICT(coll,id,rev) DO UPDATE SET data=excluded.data, saved_at=excluded.saved_at,
                         saved_by=excluded.saved_by""",
                      (coll, rid, row["rev"], row["data"], t, user["name"]))
        if result is None:
            c.execute("UPDATE records SET rev=?, seq=?, deleted=1, updated_at=?, updated_by=? WHERE coll=? AND id=?",
                      (rev, seq, t, user["name"], coll, rid))
        else:
            data = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            c.execute("""INSERT INTO records(coll,id,rev,seq,data,deleted,updated_at,updated_by) VALUES(?,?,?,?,?,0,?,?)
                         ON CONFLICT(coll,id) DO UPDATE SET rev=excluded.rev, seq=excluded.seq, data=excluded.data,
                         deleted=0, updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
                      (coll, rid, rev, seq, data, t, user["name"]))
        self.rel.apply(c, coll, rid, result if result is not None else cur, rev, result is None, t)
        detail = {"changes": d if not (coll == "doc" and rid == "bom") else
                  {"rows": [len((cur or {}).get("rows") or []), len((result or {}).get("rows") or [])]}}
        if rule_codes:
            detail["rules"] = rule_codes
        self.db.audit(c, user=user, action=action, coll=coll, rec_id=rid,
                      label=label_of(coll, rid, result or cur), detail=detail)
        out = {"coll": coll, "id": rid, "ok": True, "rev": rev}
        if renumbered:
            out["data"] = result
        if rule_warns:
            out["_warn"] = rule_warns
        return out

    def _rules(self, c, coll, rid, cur, result, action):
        enforce = self.rules_mode == "enforce"
        codes, warns, renumbered = [], [], False
        vs = checks.new_violations(coll, cur, result, self.today)
        vs += self._duplicates(c, coll, rid, cur, result)
        if (enforce or self.checked) and action in ("create", "restore") and coll in docno.NUMBERED and any(v.code.endswith(".no.duplicate") for v in vs):
            old = result.get("no")
            st = c.execute("SELECT data FROM records WHERE coll='doc' AND id='settings' AND deleted=0").fetchone()
            others = [json.loads(r["data"]) for r in c.execute(
                "SELECT data FROM records WHERE coll=? AND deleted=0 AND id<>?", (coll, rid)).fetchall()]
            no = docno.next_no(coll, json.loads(st["data"]) if st and st["data"] else {}, others,
                               docno.rec_day(coll, result) or None)
            result = {**result, "no": no}
            renumbered = True
            codes.append(f"{coll[:-1]}.no.renumbered")
            warns.append(f"{COLL_NAME[coll]} 번호 {old} 은(는) 이미 쓰인 번호입니다 — {no} (으)로 바꿔 저장했습니다")
            vs = [v for v in vs if not v.code.endswith(".no.duplicate")]
        if not vs:
            return result, codes, warns, renumbered
        if enforce:
            raise ValueError(vs[0].message)
        label = label_of(coll, rid, result)
        for v in vs:
            codes.append(v.code)
            warns.append(f"{COLL_NAME[coll]} {label}: {v.message} — 저장은 했습니다. 확인하세요")
        return result, codes, warns, renumbered

    def _duplicates(self, c, coll, rid, cur, result):
        u = self.UNIQUE.get(coll)
        if not u:
            return []
        key, code, msg = u
        val = result.get(key)
        if not isinstance(val, str) or not val.strip() or (cur and cur.get(key) == val):
            return []
        n = c.execute(f"SELECT COUNT(*) n FROM records WHERE coll=? AND deleted=0 AND id<>? AND {self.db.json_text('data', key)}=?",
                      (coll, rid, val)).fetchone()["n"]
        return [checks.Violation(code, msg.format(val))] if n else []

    def close(self) -> None:
        if self._for_server:                            # DB 는 부른 쪽 것
            return
        try:
            self.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        self.db.close()

    def reopen(self) -> None:
        """닫은 뒤 같은 데이터 폴더의 DB 를 다시 엶 (복원 · 가져오기 뒤, 또는 실패해서 되돌린 뒤). 화면들이 같은 Writer 를 계속 씀.
        열 수 없으면 WriteError — 이때 연결은 닫힌 채."""
        if self._for_server:
            raise WriteError("서버에서는 DB 를 다시 열지 않습니다")
        self.close()
        rules_mode, user_name = self._args
        self.__init__(self.data_dir, rules_mode=rules_mode, user_name=user_name, backup=self.backup, today=self.today, account=self.account)
