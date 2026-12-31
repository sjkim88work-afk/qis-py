"""옮기기 연습 — 쓰던 qis.db 의 복사본과, 그것을 옮긴 서버가 같은지 견줌 (docs/서버_설치.md 10장).

  python tools/rehearsal.py 복사본/qis.db --url https://192.168.0.50:8443 --ca qis-server.crt --user hong

  --pdf 5        PDF 로 만들어 견줄 NCR 의 수 (0 이면 하지 않음)
  --detail       다른 기록 · 첨부의 번호도 보임 (기록의 내용은 보이지 않음)
  --out 파일      결과를 파일로도 남김

견주는 것: 기록의 수와 내용 · 첨부의 수와 내용 · 대시보드와 KPI 의 숫자 · NCR 통보서와 8D 보고서의 PDF.
읽기만 함 — 복사본도 서버의 기록도 바꾸지 않음 (서버에는 로그인한 이력만 남음). 비밀번호는 물어서 받고, 받은 것은 이 PC 밖으로 보내지 않음.
이 PC 의 QIS 가 쓰는 데이터로는 하지 않음 — 복사본으로만.
끝값: 0 견준 것이 모두 같음 (양쪽 모두에 없는 첨부가 있으면 마지막 줄에 알림) · 1 다른 것이 있음 · 2 견주지 못함
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qis import paths, shared  # noqa: E402
from qis.db import DBError, Store  # noqa: E402
from qis.domain import Db  # noqa: E402
from qis.domain import dash, kpi, ncr_print  # noqa: E402
from qis.domain.ppm import last_months  # noqa: E402
from qis.files import FILE_ID_RE, Files, must_exist, refs  # noqa: E402
from qis.remote import Client, RemoteError, RemoteStore, Unreadable  # noqa: E402
from qis.remote.files import AT_ONCE  # noqa: E402
from qis.write.writer import COLL_NAME  # noqa: E402


class Stop(Exception):
    """견주지 않음 — 글을 그대로 보임."""


def today() -> str:
    return date.today().isoformat()


# ---------------------------------------------------------------- 복사본
def held(folder: Path) -> bool:
    """켜져 있는 QIS 가 이 폴더의 qis.lock (qis/lock.py) 을 잡고 있는지. 파일은 만들지도 고치지도 않음."""
    try:
        f = open(folder / "qis.lock", "rb")
    except FileNotFoundError:
        return False
    with f:
        try:                                                    # 잡히면 파일을 닫을 때 풀림
            if sys.platform.startswith("win"):
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def same_place(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:                                             # 없는 폴더
        return False


def check_source(src: Path) -> None:
    """견주어도 되는 복사본인지. 아니면 Stop."""
    if not src.is_file():
        raise Stop(f"파일이 없습니다: {src}")
    own = paths.user_data_dir()
    try:
        db, share = paths.db_path(own), shared.folder(own)
    except (paths.ConfigError, shared.SharedError) as e:
        raise Stop(f"이 PC 의 QIS 가 어느 데이터를 쓰는지 알 수 없어 하지 않았습니다 — {e}") from None
    if same_place(src, db) or any(same_place(up, x) for up in src.resolve().parents for x in (own, share) if x):
        raise Stop("이 PC 의 QIS 가 쓰는 데이터입니다 — 폴더를 통째로 다른 곳에 복사하고 그 복사본으로 하세요")
    if held(src.resolve().parent):
        raise Stop("QIS 가 이 폴더로 열려 있습니다 — 쓰는 데이터가 아니라 복사본으로 하세요")
    journal = Path(f"{src}-journal")
    if journal.exists() and journal.stat().st_size:
        raise Stop("복사본에 끝나지 않은 저장이 남아 있습니다 (-journal 파일) — QIS 를 끈 뒤 다시 복사하세요")


@contextmanager
def opened(src: Path):
    """복사본을 엶. SQLite 가 옆에 파일을 만들 수 있어, 임시 폴더에 한 번 더 복사해 거기서 (끝나면 지움)."""
    with tempfile.TemporaryDirectory(prefix="qis_rehearsal_") as d:
        for suffix in ("", "-wal"):
            if Path(f"{src}{suffix}").exists():
                shutil.copyfile(f"{src}{suffix}", Path(d) / f"qis.db{suffix}")
        store = Store(Path(d) / "qis.db")
        try:
            yield store
        finally:
            store.close()


# ---------------------------------------------------------------- 견주는 것 (→ 같은지 (None: 견줄 것이 없음), 한 줄 설명, 다른 것의 번호)
def text(v) -> str:
    """견줄 수 있는 글로 — 묶음 (set) 의 차례에 흔들리지 않게."""
    def plain(x):
        if isinstance(x, (set, frozenset)):
            return sorted(map(str, x))
        return asdict(x) if is_dataclass(x) else repr(x)
    return json.dumps(v, default=plain, ensure_ascii=True)


def counts(a: Store, b: RemoteStore) -> tuple:
    old, new = a.counts(), b.counts()
    bad = [f"{COLL_NAME.get(c, c)}: 복사본 {old.get(c, 0)} · 서버 {new.get(c, 0)}" for c in sorted(old.keys() | new.keys()) if old.get(c, 0) != new.get(c, 0)]
    if not any(old.values()) and not bad:
        return None, "기록이 하나도 없음", []
    return not bad, " · ".join(bad or [f"{COLL_NAME.get(c, c)} {n}" for c, n in old.items()]), []


def records(a: Store, b: RemoteStore) -> tuple:
    """기록마다: 내용 · 고친 횟수 · 지웠는지. 차례도 같아야 함."""
    def of(s):
        out, order = {k: [rev, None] for k, rev in s.revs().items()}, []
        for coll in {c for c, _ in out}:
            for n, d in enumerate(s.records(coll)):
                rid = d.get("id") if isinstance(d, dict) else None
                key = coll, str(rid or f"{n + 1}번째")
                out.setdefault(key, [None, None])[1] = text(d)
                order.append(key)
        return out, sorted(order, key=lambda k: k[0])
    (old, was), (new, now) = of(a), of(b)
    bad = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    if not old and not new:
        return None, "기록이 하나도 없음", []
    if not bad and was != now:
        return False, "차례가 다름", []
    return not bad, f"{len(bad)}건이 다름" if bad else f"지운 것까지 {len(old)}건", [f"{c}/{i}" for c, i in bad]


def attachments(a: Store, folder: Path, b: RemoteStore) -> tuple:
    """→ (…, 양쪽 모두에 없는 첨부). 볼 것: 기록이 가리키는 것 · 목록 (files 표) 에 있는 것 · 폴더에 있는 것."""
    has = a.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='files'").fetchone()
    listed = {r["id"]: r["deleted"] for r in a.con.execute("SELECT id, deleted FROM files")} if has else {}
    named = {i: "" for r in a.con.execute("SELECT data FROM records WHERE deleted=0 AND data IS NOT NULL") for i in refs(json.loads(r["data"]))}
    ids = set(must_exist(named, listed))
    if ids and not (folder / "files").is_dir():
        raise Stop("복사본에 files 폴더가 없습니다 (첨부가 있어야 함) — 데이터 폴더를 files 까지 통째로 다시 복사하고, 서버에도 그것을 옮겼는지 확인하세요")
    there = {p.stem for p in folder.glob("files/??/*.json") if p.stem[:2] == p.parent.name and FILE_ID_RE.fullmatch(p.stem)}
    ids = sorted(ids | {i for i in there if not listed.get(i)})
    bad, none = [], set()
    for n in range(0, len(ids), AT_ONCE):
        part = ids[n:n + AT_ONCE]
        print(f"\r첨부를 견주는 중 {n + len(part)}/{len(ids)}", end="", file=sys.stderr, flush=True)
        new = fetch(b, part)
        for i in part:
            old, now = Files(folder).get(i), new.get(i)         # 읽은 것을 모두 들고 있지 않게 하나씩
            if old is None and now is None:
                none.add(i)
            elif digest(old) != digest(now):
                bad.append(i)
    if ids:
        print(file=sys.stderr)
    n = len(ids) - len(none)
    said = f"{len(bad)}개가 다름" if bad else f"견준 첨부 {n}개"
    return not bad if n else None, f"{said} · 양쪽 모두에 없는 첨부 {len(none)}개", bad, none


def fetch(b: RemoteStore, ids: list) -> dict:
    """서버의 첨부 {물은 id: 내용}. 서버는 물은 차례대로 주고 없는 것은 뺌. 안의 id 가 파일 이름과 다른 옛 첨부가 있어,
    빠진 것이 있으면 어느 것인지 반씩 나눠 물음."""
    lost: list = []
    try:
        got = b.files.get_many(ids)
    except Unreadable as e:
        got, lost = e.got, e.ids
    if len(got) + len(lost) == len(ids):
        return dict(zip([i for i in ids if i not in lost], got))
    if len(ids) == 1:
        return {}
    half = len(ids) // 2
    return fetch(b, ids[:half]) | fetch(b, ids[half:])


def digest(rec: dict | None) -> str:
    return hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest() if rec else ""


def board(db: Db) -> dict:
    """대시보드: 메뉴 옆 숫자 · 오늘 챙길 일 · 최근 12달의 발생."""
    todo = dash.todo(db, ro=True)
    return {"메뉴": dash.nav_counts(db), "할 일": [todo, todo.head(), todo.cnt()], "발생": {m: dash.month_kpis(db, m) for m in last_months(db.today[:7], 12)}}


def kpis(db: Db) -> dict:
    return {y: kpi.view(db, y, None) for y in kpi.kpi_years(db)}


def pdf_pages(path: Path) -> list:
    """쪽마다 글자와 그림."""
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    doc.load(str(path))
    out = []
    for n in range(doc.pageCount()):
        img = doc.render(n, (doc.pagePointSize(n) * 1.5).toSize())
        out.append((doc.getAllText(n).text(), img.width(), img.height(), hashlib.sha256(bytes(img.constBits())).hexdigest()))
    doc.close()
    if not out:                                                 # 읽지 못한 둘이 같은 것으로 보이지 않게
        raise Stop("만든 PDF 를 읽지 못했습니다")
    return out


def drawn(r: dict | None, folder: str) -> list:
    """보고서를 PDF 로 만들어 읽은 것. 없는 NCR 이면 빈 목록."""
    from qis.ui.report_pdf import html_to_pdf
    if not r:
        return []
    f = Path(folder) / "ncr.pdf"
    ok, why = html_to_pdf(r["html"], f, r["margin_mm"])
    if not ok:
        raise Stop(f"PDF 를 만들지 못했습니다 — {why}")
    return pdf_pages(f)


def pdfs(a: Db, b: Db, want: int, none: set) -> tuple:
    """NCR 의 통보서와 8D 보고서를 양쪽 자료로 만들어 — 사진이 있는 것, 새것부터. none: 양쪽 모두에 없는 첨부 (그 NCR 은 서버에서 PDF 가 막힘)."""
    def rank(n):
        return any((a.by_id("defects", i) or {}).get("photos") for i in n.get("defectIds") or []), str(n.get("issueDate") or "")
    done, skipped, bad = 0, 0, []
    with tempfile.TemporaryDirectory(prefix="qis_rehearsal_") as d:
        for n in sorted(a.ncrs, key=rank, reverse=True):
            if done >= want:
                break
            nid = n.get("id")
            print(f"\rNCR PDF 를 견주는 중 {done + 1}/{want}", end="", file=sys.stderr, flush=True)
            try:
                made = [[build(db, nid, db.files.get_many) for db in (a, b)] for build in (ncr_print.notice_html, ncr_print.eightd_html)]
            except Unreadable as e:
                if set(e.ids) <= none:
                    skipped += 1
                else:                                           # 원본에는 있는데 서버가 읽지 못함
                    done += 1
                    bad.append(f"ncrs/{nid}")
                continue
            done += 1
            if any(drawn(old, d) != drawn(new, d) for old, new in made):
                bad.append(f"ncrs/{nid}")
    print(file=sys.stderr)
    said = f"{len(bad)}건이 다름" if bad else f"{done}건 (통보서 · 8D)" if done else "견준 NCR 이 없음"
    return not bad if done else None, said + (f" · 첨부가 양쪽 모두에 없어 견주지 못함 {skipped}건" if skipped else ""), bad


# ---------------------------------------------------------------- 실행
def compare(src: Path, client: Client, want: int) -> tuple[list, str, set]:
    """→ ([(이름, 같은지, 설명, 번호들)], 덧붙일 말, 양쪽 모두에 없는 첨부)."""
    day = today()
    now = f"{day}T00:00:00.000Z"                                # 양쪽이 같은 날 · 같은 시각으로 셈하게
    out = []
    with opened(src) as a:
        b = RemoteStore(client)
        with b.snapshot():
            old, new = Db.from_store(a, day, now), Db.from_store(b, day, now)
            old.data_dir = src.parent
            out.append(("기록 수", *counts(a, b)))
            out.append(("기록 내용", *records(a, b)))
            *files, none = attachments(a, src.parent, b)
            out.append(("첨부", *files))
            out.append(("대시보드", (same := text(board(old)) == text(board(new))), "메뉴 옆 숫자 · 오늘 챙길 일 · 최근 12달" if same else "숫자가 다름", []))
            out.append(("KPI", (same := text(kpis(old)) == text(kpis(new))), " · ".join(kpi.kpi_years(old)) if same else "숫자가 다름", []))
            if want:
                out.append(("NCR PDF", *pdfs(old, new, want, none)))
            note = f"옮긴 뒤 서버에 저장한 것이 있습니다 (순번 {a.seq()} → {b.seq()}). 그만큼은 달라도 옮기기의 잘못이 아닙니다." if b.seq() != a.seq() else ""
    return out, note, none


def report(rows: list, note: str, none: set, detail: bool) -> str:
    lines = [f"{'없음' if same is None else '같음' if same else '다름'}  {name:<8} {said}" for name, same, said, _ in rows]
    if detail:
        for name, _, _, ids in rows:
            if ids:
                lines += ["", f"{name} — 다른 것:", *(f"  {i}" for i in ids)]
        if none:
            lines += ["", "양쪽 모두에 없는 첨부:", *(f"  {i}" for i in sorted(none))]
    if note:
        lines += ["", note]
    empty = [name for name, same, _, _ in rows if same is None]
    if not good(rows):
        end = "같지 않습니다." + ("" if detail else " 어느 것인지는 --detail 을 붙이면 나옵니다.")
    else:
        end = "견준 것은 모두 같습니다." if none or empty else "모두 같습니다."
    if empty:
        end += f" 견주지 않은 것: {' · '.join(empty)}."
    if none:
        end += f" 주의: 첨부 {len(none)}개가 복사본에도 서버에도 없습니다 — files 폴더를 빠짐없이 복사했는지 먼저 확인하세요."
    return "\n".join([*lines, "", end])


def good(rows: list) -> bool:
    return all(same is not False for _, same, _, _ in rows)


def main(argv: list[str] | None = None, ask=getpass.getpass) -> int:
    ap = argparse.ArgumentParser(prog="rehearsal", description="쓰던 qis.db 의 복사본과 그것을 옮긴 서버가 같은지 견줍니다 (읽기만 함).")
    ap.add_argument("db", type=Path, help="복사본의 qis.db — 첨부는 옆의 files 폴더")
    ap.add_argument("--url", required=True, help="서버 주소")
    ap.add_argument("--ca", help="서버의 인증서 파일 (qis-server.crt)")
    ap.add_argument("--user", required=True, help="아이디. 비밀번호는 물어봄")
    ap.add_argument("--pdf", type=int, default=5, metavar="N", help="PDF 로 만들어 견줄 NCR 의 수 (기본 5, 0 이면 하지 않음)")
    ap.add_argument("--detail", action="store_true", help="다른 기록 · 첨부의 번호도 보임")
    ap.add_argument("--out", type=Path, help="결과를 적을 파일")
    a = ap.parse_args(argv)
    client = None
    try:
        check_source(a.db)
        app = qt() if a.pdf else None  # noqa: F841 (PDF 를 만드는 동안 살아 있어야 함)
        try:
            client = Client(a.url, a.ca)
        except ValueError as e:                                 # 주소나 인증서가 틀림
            raise Stop(str(e)) from None
        client.check()
        client.login(a.user, ask(f"{a.user} 의 비밀번호: "))
        if client.user.get("must_change"):
            raise Stop("처음 로그인하는 아이디입니다 — QIS 로 한 번 로그인해 새 비밀번호를 정한 뒤 다시 하세요")
        rows, note, none = compare(a.db, client, a.pdf)
        said = report(rows, note, none, a.detail)
        print(said)
        if a.out:
            a.out.write_text(said + "\n", encoding="utf-8")
        return 0 if good(rows) else 1
    except (Stop, RemoteError, DBError) as e:
        why = str(e)
    except (OSError, sqlite3.Error) as e:
        why = f"파일을 읽거나 쓰지 못했습니다 ({getattr(e, 'filename', None) or type(e).__name__})"
    except Exception as e:                                      # 글에 기록의 내용이 들어 있을 수 있음. 끝값 1 (다름) 과 섞이지 않게
        why = f"예상하지 못한 오류 ({type(e).__name__})"
    finally:
        if client is not None:
            client.logout()
    print(f"견주지 못했습니다: {why}", file=sys.stderr)
    return 2


def qt():
    try:
        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtWidgets import QApplication
    except ImportError:
        raise Stop("PySide6 이 없습니다 — python -m pip install -r requirements.txt 를 하거나 --pdf 0 을 붙이세요") from None
    if QApplication.instance():
        return QApplication.instance()
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)    # QtWebEngine 이 쓰려면 앱을 만들기 전에
    return QApplication([])


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(errors="replace")                         # 윈도우 콘솔에 없는 글자가 있어도 멈추지 않게
    sys.exit(main())
