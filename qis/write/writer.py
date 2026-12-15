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
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import checks, docno
from .relational import Relational

COLLS = ("suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections")
DOCS = ("settings", "bom")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
SKIP_DIFF = {"updatedAt", "_dirty"}
MODES = ("warn", "enforce", "off")
SOLO_USER = "local"

COLL_NAME = {"suppliers": "협력사", "parts": "부품", "defects": "불량", "ncrs": "NCR", "receipts": "입고",
             "reviews": "월간 검토", "cases": "RCA", "actions": "RCA 조치", "issues": "이슈", "qrqcs": "신속대응", "inspections": "정기검사", "doc": "설정"}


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


def _json_text(col: str, key: str) -> str:
    if not col.replace("_", "").isalnum() or not key.replace("_", "").isalnum():
        raise ValueError("허용되지 않는 이름")
    return f"json_extract({col},'$.{key}')"


class _Conn:
    """v6 SqliteDB 와 같은 연결 설정 · 묶음 (relational.py 가 쓰는 q · q1 · tx · get_meta 포함)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.conn = sqlite3.connect(str(self.path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def tx(self):
        conn = self.conn

        class _Tx:
            def __enter__(self_):
                conn.execute("BEGIN IMMEDIATE")
                return conn

            def __exit__(self_, et, e, tb):
                conn.execute("ROLLBACK" if et else "COMMIT")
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


def _load_cfg(data_dir: Path) -> dict:
    cfg = {"rules_mode": "warn", "max_record_mb": 5.0, "max_bom_mb": 60.0, "backup_dir": ""}
    f = data_dir / "qis.json"
    if f.exists():
        try:
            for k, v in json.loads(f.read_text(encoding="utf-8")).items():
                if k in cfg:
                    cfg[k] = v
        except (OSError, ValueError):
            pass
    return cfg


class Writer:
    UNIQUE = {"ncrs": ("no", "ncr.no.duplicate", "NCR 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "cases": ("CaseNo", "case.no.duplicate", "RCA 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "issues": ("no", "issue.no.duplicate", "이슈 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "qrqcs": ("no", "qrqc.no.duplicate", "신속대응 번호 중복 — {} 은(는) 이미 사용 중입니다"),
              "suppliers": ("name", "supplier.name.duplicate", "같은 이름의 협력사가 이미 있습니다 ({})"),
              "parts": ("partNo", "part.partNo.duplicate", "같은 품번이 이미 있습니다 ({})")}

    def __init__(self, path, rules_mode: str | None = None, user_name: str | None = None, backup: bool = True,
                 today: str | None = None):
        """path: 데이터 폴더 또는 qis.db 파일. rules_mode 를 주지 않으면 qis.json 의 값 (기본 warn)."""
        p = Path(path)
        self.db_path = p if p.suffix in (".db", ".sqlite") or p.is_file() else p / "qis.db"
        self.data_dir = self.db_path.parent
        if not self.db_path.exists():
            raise WriteError(f"DB 파일이 없습니다: {self.db_path}")
        self.cfg = _load_cfg(self.data_dir)
        if rules_mode is not None:
            self.cfg["rules_mode"] = rules_mode
        self.today = today            # 규칙의 '오늘' (시험에서만 고정)
        self.backup = backup
        self._backed_up = False
        self.db = _Conn(self.db_path)
        try:
            schema = int(self.db.get_meta("schema") or 0) if self.db.has_table("meta") else 0
            if schema != 4:
                raise WriteError(f"이 DB 는 스키마 {schema} 입니다. 저장하려면 스키마 4 가 필요합니다 — "
                                 "v6.1 을 한 번 실행해 DB 를 최신으로 바꾼 뒤 다시 여세요")
            if not all(self.db.has_table(t) for t in ("record_versions", "audit", "suppliers", "defects", "ncr_defects")):
                raise WriteError("v6 관계형 표가 없는 DB 입니다 — v6.1 을 한 번 실행한 뒤 다시 여세요")
            self.rel = Relational(self.db)
            self.rel.ensure()
            self.user = self._ensure_user(user_name)
        except BaseException:
            self.db.close()
            raise

    # ---- 사용자 (v6 auth.ensure_local_user) ----
    def _ensure_user(self, name: str | None) -> dict:
        name = (name or "").strip()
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

    def _safety_copy(self) -> None:
        if not self.backup or self._backed_up:
            return
        dest = self.backup_root / "db" / f"qis_{datetime.now().strftime('%Y%m%d_%H%M%S')}_py.sqlite"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        out = sqlite3.connect(str(tmp))
        self.db.conn.backup(out)
        out.close()
        tmp.replace(dest)
        info = {"at": now(), "reason": "py_first_write", "db": dest.name, "dir": str(self.backup_root)}
        with self.db.tx() as c:
            self.db.audit(c, user=self.user, action="backup", label=dest.name, detail=info)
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

    def sync(self, changes: list) -> dict:
        self._safety_copy()
        results, warns, rule_warns = [], [], []
        with self.db.tx() as c:
            for ch in changes:
                try:
                    results.append(self._apply(c, self.user, ch))
                except ValueError as e:
                    results.append(self._reject(c, ch, "invalid", str(e)))
        seq = self.db.seq()
        for r in results:
            rule_warns += r.pop("_warn", [])
        warns += rule_warns[:3]
        if len(rule_warns) > 3:
            warns.append(f"규칙 확인 알림이 {len(rule_warns) - 3}건 더 있습니다 — 관리 › 변경 이력에서 확인하세요")
        return {"seq": seq, "results": results, "warnings": warns}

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
        if enforce and action in ("create", "restore") and coll in docno.NUMBERED and any(v.code.endswith(".no.duplicate") for v in vs):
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
        n = c.execute(f"SELECT COUNT(*) n FROM records WHERE coll=? AND deleted=0 AND id<>? AND {_json_text('data', key)}=?",
                      (coll, rid, val)).fetchone()["n"]
        return [checks.Violation(code, msg.format(val))] if n else []

    def close(self) -> None:
        try:
            self.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        self.db.close()
