"""옮기기 연습 (tools/rehearsal.py) — 옮긴 서버와 qis.db 의 복사본이 같으면 0, 다르면 1, 견주지 못하면 2."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from test_api_v1 import base_db

import qis_server.auth as A
from qis import shared
from qis.files import refs
from qis.lock import InstanceLock
from qis_server.importdb import import_db

from .test_import import snap
from .test_remote import Srv

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rehearsal", ROOT / "tools" / "rehearsal.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
G = json.loads((ROOT / "tests" / "golden" / "print_v61.json").read_text(encoding="utf-8"))      # NCR · 불량 · 사진이 있는 시험 데이터

LOST = set().union(*(refs(r["data"]) for r in G["base"])) - {f["id"] for f in G["files"]}
FILES = G["files"] + [{**G["files"][0], "id": i} for i in sorted(LOST)]     # 시험 데이터에 파일이 없는 첨부도 채움


def make_src(d: Path) -> Path:
    p = base_db(d)
    con = sqlite3.connect(p)
    con.execute("DELETE FROM records")
    for n, r in enumerate(G["base"], 1):
        con.execute("INSERT INTO records(coll,id,rev,seq,data,deleted) VALUES(?,?,1,?,?,0)", (r["coll"], r["id"], n, json.dumps(r["data"], ensure_ascii=False)))
    con.execute("UPDATE meta SET v=? WHERE k='seq'", (str(len(G["base"])),))
    con.commit()
    con.close()
    for f in FILES:
        q = d / "files" / f["id"][:2] / f"{f['id']}.json"
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    return p


@pytest.fixture()
def src(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("QIS_DATA_DIR", str(tmp_path / "this-pc"))              # 이 PC 의 QIS — 진짜 데이터 폴더를 보지 않게
    return make_src(tmp_path / "copy")


@pytest.fixture()
def srv(pg, src, tmp_path, monkeypatch):
    """src 를 옮긴 서버."""
    monkeypatch.setattr(A, "COST", (2 ** 4, 8, 1))
    (tmp_path / "server").mkdir()
    import_db(src, None, pg, tmp_path / "server", missing_ok=True)
    s = Srv(pg, tmp_path / "server")
    yield s
    s.gate.close()
    s.stop()


@pytest.fixture()
def run(srv, src, qapp, capsys):
    """(끝값, 나온 글)."""
    def go(*args, pdf=0, who="view", pw=None):
        code = T.main([str(src), "--url", f"http://127.0.0.1:{srv.gate.port}", "--user", who, "--pdf", str(pdf), *map(str, args)],
                      ask=lambda prompt: srv.pw[who] if pw is None else pw)
        out = capsys.readouterr()
        assert srv.pw[who] not in out.out + out.err
        return code, out.out + out.err
    return go


def line(text: str, start: str) -> str:
    return next(x for x in text.splitlines() if start in x)


def test_same(run, src, srv, tmp_path):
    before, records = snap(src.parent), srv.rows("SELECT * FROM records ORDER BY coll, id")
    code, text = run("--out", tmp_path / "result.txt", pdf=3)
    assert code == 0, text
    n = sum(r["coll"] == "ncrs" for r in G["base"])
    assert f"NCR {n}" in line(text, "기록 수") and f"견준 첨부 {len(FILES)}개 · 양쪽 모두에 없는 첨부 0개" in line(text, "첨부") and "3건" in line(text, "NCR PDF")
    assert not [x for x in text.splitlines() if x.startswith("다름")] and "모두 같습니다." in text.splitlines()
    assert snap(src.parent) == before and srv.rows("SELECT * FROM records ORDER BY coll, id") == records          # 읽기만
    assert (tmp_path / "result.txt").read_text(encoding="utf-8").strip() in text
    # 기록의 내용 (이름 · 번호 · 제목) 은 나오지 않음
    for r in G["base"]:
        for k in ("name", "no", "title", "partNo"):
            v = r["data"].get(k) if isinstance(r["data"], dict) else None
            assert not (isinstance(v, str) and len(v) > 3 and v in text), v
    assert srv.rows("SELECT COUNT(*) n FROM sessions")[0]["n"] == 0            # 로그아웃함


def change(srv, coll, rid, **kw):
    d = {**srv.rec(coll, rid), **kw}
    with srv.pg.tx() as c:
        c.execute("UPDATE records SET data=? WHERE coll=? AND id=?", (json.dumps(d, ensure_ascii=False), coll, rid))


def server_file(srv) -> Path:
    return next(p for p in sorted((srv.dir / "files").rglob("*.json")) if p.stem == G["files"][0]["id"])


def test_changed_record(run, srv):
    d = next(r for r in G["base"] if r["coll"] == "defects" and r["data"].get("date"))
    change(srv, "defects", d["id"], qty=987654, date=T.today())
    code, text = run()
    assert code == 1 and "같지 않습니다" in text
    assert line(text, "기록 내용").startswith("다름") and line(text, "기록 수").startswith("같음") and line(text, "대시보드").startswith("다름")
    assert f"defects/{d['id']}" not in text
    assert f"defects/{d['id']}" in run("--detail")[1]


def test_lost_record(run, srv):
    with srv.pg.tx() as c:
        c.execute("DELETE FROM records WHERE coll='suppliers' AND id=(SELECT MIN(id) FROM records WHERE coll='suppliers')")
    code, text = run()
    assert code == 1 and line(text, "기록 수").startswith("다름") and line(text, "기록 내용").startswith("다름")


def test_deleted_only_on_one_side(run, srv):
    """지운 기록도 옮겨졌는지 — 화면에는 보이지 않지만 번호가 다시 쓰이지 않게 있어야 함."""
    with srv.pg.tx() as c:
        c.execute("INSERT INTO records(coll,id,rev,seq,data,deleted) VALUES('issues','gone',2,1,NULL,1)")
    code, text = run()
    assert code == 1 and line(text, "기록 수").startswith("같음") and line(text, "기록 내용").startswith("다름")


def test_kpi_is_compared(run, srv, monkeypatch):
    """기록이 같아도 숫자가 다르면 알림."""
    real, n = T.kpis, []
    monkeypatch.setattr(T, "kpis", lambda db: {**real(db), "x": n.append(1) or len(n)})
    code, text = run()
    assert code == 1 and line(text, "KPI").startswith("다름") and line(text, "기록 내용").startswith("같음")


@pytest.mark.parametrize("how", ["changed", "gone", "broken"])
def test_attachment(run, srv, how):
    p = server_file(srv)
    p.unlink() if how == "gone" else p.write_text("{" if how == "broken" else json.dumps({"id": p.stem, "data": "x"}), encoding="utf-8")
    code, text = run()
    assert code == 1 and line(text, "첨부").startswith("다름") and p.stem not in text
    assert p.stem in run("--detail")[1]


def test_attachment_missing_on_both_sides(run, srv, src):
    """--allow-missing 으로 옮긴 것 — 옮기기의 잘못이 아님. 알리기만 함."""
    p = server_file(srv)
    p.unlink()
    (src.parent / "files" / p.relative_to(srv.dir / "files")).unlink()
    con = sqlite3.connect(src)
    con.execute("INSERT INTO files(id,name) VALUES(?,'a')", (p.stem,))
    con.commit()
    con.close()
    with srv.pg.tx() as c:
        c.execute("INSERT INTO files(id,name,deleted) VALUES(?,'a',0)", (p.stem,))
    code, text = run(pdf=50)
    assert code == 0, text
    assert "양쪽 모두에 없는 첨부 1개" in line(text, "첨부") and "견주지 못함" in line(text, "NCR PDF")


def test_removed_attachment_still_named(run, srv, src):
    """뺀 첨부 (deleted=1) 를 기록이 아직 가리킴 — 없어진 것으로 알리지 않음."""
    p = server_file(srv)
    p.unlink()
    (src.parent / "files" / p.relative_to(srv.dir / "files")).unlink()
    con = sqlite3.connect(src)
    con.execute("INSERT INTO files(id,name,deleted) VALUES(?,'a',1)", (p.stem,))
    con.commit()
    con.close()
    with srv.pg.tx() as c:
        c.execute("INSERT INTO files(id,name,deleted) VALUES(?,'a',1)", (p.stem,))
    code, text = run()
    assert code == 0 and "양쪽 모두에 없는 첨부 0개" in line(text, "첨부") and "모두 같습니다." in text.splitlines()


def both(srv, src) -> list[tuple[Path, Path]]:
    """첨부 파일마다 (서버의 것, 복사본의 것)."""
    return [(p, src.parent / "files" / p.relative_to(srv.dir / "files")) for p in sorted((srv.dir / "files").rglob("*.json"))]


@pytest.mark.parametrize("left", [0, 2])
def test_attachments_only_the_records_know(run, srv, src, left):
    """files 표에 줄도 없고 파일도 양쪽에 없음 — 기록만 가리킴. files 를 덜 복사한 것일 수 있어 '모두 같습니다' 로 끝내지 않음."""
    assert not srv.rows("SELECT id FROM files")
    gone = {p.stem for p, _ in both(srv, src)[left:]}
    for pair in both(srv, src)[left:]:
        for p in pair:
            p.unlink()
    code, text = run(pdf=1)
    assert code == 0, text
    assert f"양쪽 모두에 없는 첨부 {len(gone)}개" in line(text, "첨부  ") and line(text, "첨부  ").startswith("같음" if left else "없음")
    last = line(text, "견준 것은 모두 같습니다")
    assert "모두 같습니다." not in text.splitlines() and f"첨부 {len(gone)}개" in last and "files 폴더" in last
    assert not any(i in text for i in gone)
    detail = run("--detail")[1]
    assert all(i in detail for i in gone)


def test_attachment_only_the_records_know_is_lost_on_the_way(run, srv, src):
    """복사본에만 없음 · 서버에만 없음은 다른 것."""
    (a, _), (_, b) = both(srv, src)[:2]
    a.unlink()
    b.unlink()
    code, text = run()
    assert code == 1 and "2개가 다름" in line(text, "첨부  ") and "양쪽 모두에 없는 첨부 0개" in line(text, "첨부  ")


@pytest.mark.parametrize("row", [False, True])
def test_copy_without_the_files_folder(run, srv, src, row):
    shutil.rmtree(src.parent / "files")
    if row:                                                     # 가리키는 기록 없이 목록에만 있음
        con = sqlite3.connect(src)
        con.execute("DELETE FROM records")
        con.execute("INSERT INTO files(id,name) VALUES('fa1','a')")
        con.commit()
        con.close()
    code, text = run()
    assert code == 2 and "files 폴더가 없습니다" in text and "같습니다" not in text


def test_rows_with_nothing_to_compare(run, srv, src):
    con = sqlite3.connect(src)
    con.execute("DELETE FROM records")
    con.commit()
    con.close()
    with srv.pg.tx() as c:
        c.execute("DELETE FROM records")
    for d in (src.parent, srv.dir):
        shutil.rmtree(d / "files")
    code, text = run(pdf=3)
    assert code == 0, text
    for name in ("기록 수", "기록 내용", "첨부  ", "NCR PDF"):
        assert line(text, name).startswith("없음"), name
    assert "모두 같습니다." not in text.splitlines() and "견주지 않은 것: 기록 수 · 기록 내용 · 첨부 · NCR PDF" in text


def test_pdf(run, srv):
    n = next(r for r in G["base"] if r["coll"] == "ncrs")
    change(srv, "ncrs", n["id"], title="바뀐 제목")
    code, text = run(pdf=50)
    assert code == 1 and line(text, "NCR PDF").startswith("다름") and "바뀐 제목" not in text
    assert "1건이 다름" in line(text, "NCR PDF")


def test_pdf_pictures_are_compared(qapp, tmp_path):
    """글자는 같고 그림만 다른 PDF."""
    from qis.ui.report_pdf import html_to_pdf
    made = []
    for color in ("red", "blue", "red"):
        made.append(tmp_path / f"{len(made)}.pdf")
        assert html_to_pdf(f'<p>글</p><div style="width:90px;height:90px;border:20px solid {color}"></div>', made[-1])[0]
    assert T.pdf_pages(made[0]) != T.pdf_pages(made[1]) and T.pdf_pages(made[0]) == T.pdf_pages(made[2])
    made[0].write_bytes(b"x")
    with pytest.raises(T.Stop):                                 # 읽지 못한 둘이 같은 것으로 보이지 않게
        T.pdf_pages(made[0])


def test_pdf_starts_with_the_ncrs_that_have_photos(srv, src, qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(T, "drawn", lambda r, d: seen.append(r["html"]) or [])
    with T.opened(src) as s:
        db = T.Db.from_store(s, T.today())
        db.data_dir = src.parent
        T.pdfs(db, db, 1, set())
    assert len(seen) == 4 and "<img" in seen[0]                 # 통보서 · 8D, 양쪽


def test_saved_after_the_import(run, srv):
    with srv.pg.tx() as c:
        c.execute("UPDATE meta SET v='999' WHERE k='seq'")
    assert "옮긴 뒤 서버에 저장한 것이 있습니다" in run()[1]


# ---------------------------------------------------------------- 견주지 않음 (2)
def refused(src, match, capsys, url="http://127.0.0.1:9"):
    """비밀번호를 묻기 전에 거부함."""
    def ask(prompt):
        raise AssertionError("비밀번호를 물음")
    assert T.main([str(src), "--url", url, "--user", "x"], ask=ask) == 2
    assert match in capsys.readouterr().err


def test_refuses_the_data_of_this_pc(src, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("QIS_DATA_DIR", str(src.parent))
    refused(src, "이 PC 의 QIS 가 쓰는", capsys)
    (tmp_path / "link").symlink_to(src.parent, target_is_directory=True)
    refused(tmp_path / "link" / "qis.db", "이 PC 의 QIS 가 쓰는", capsys)
    monkeypatch.setenv("QIS_DATA_DIR", str(tmp_path))                           # 데이터 폴더 안의 다른 폴더
    refused(src, "이 PC 의 QIS 가 쓰는", capsys)


def test_refuses_the_shared_folder_of_this_pc(src, tmp_path, capsys):
    pc = tmp_path / "this-pc"
    pc.mkdir()
    (pc / shared.POINTER).write_text(json.dumps({"folder": str(src.parent)}), encoding="utf-8")
    refused(src, "이 PC 의 QIS 가 쓰는", capsys)
    (pc / shared.POINTER).write_text("{", encoding="utf-8")                      # 어느 폴더인지 알 수 없으면 하지 않음
    refused(src, "설정을 읽을 수 없", capsys)


def test_refuses_another_file_of_this_pc(src, tmp_path, capsys):
    """qis.json 의 db_url 로 다른 곳의 파일을 쓰는 PC."""
    pc = tmp_path / "this-pc"
    pc.mkdir()
    (pc / "qis.json").write_text(json.dumps({"db_url": f"sqlite:///{src}"}), encoding="utf-8")
    refused(src, "이 PC 의 QIS 가 쓰는", capsys)


def test_refuses_a_folder_held_by_a_running_qis(src, capsys):
    before = snap(src.parent)
    with InstanceLock(src.parent):
        refused(src, "열려 있", capsys)
    (src.parent / "qis.lock").unlink()
    assert snap(src.parent) == before
    (src.parent / "qis.lock").write_text("123")                                 # 끈 뒤에 남은 파일은 괜찮음 — 파일도 그대로
    T.check_source(src)
    assert (src.parent / "qis.lock").read_text() == "123"


def test_refuses_an_unfinished_copy(src, capsys):
    Path(f"{src}-journal").write_bytes(b"x")
    refused(src, "끝나지 않은 저장", capsys)
    refused(src.parent / "none.db", "없습니다", capsys)


def test_wal_beside_the_copy_is_read(src, tmp_path):
    con = sqlite3.connect(src)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("UPDATE meta SET v='777' WHERE k='seq'")
    con.commit()
    two = tmp_path / "two"
    shutil.copytree(src.parent, two)
    con.close()
    before = snap(two)
    with T.opened(two / "qis.db") as s:
        assert s.seq() == 777
    assert snap(two) == before


def test_cannot_log_in(run, srv):
    code, text = run(pw="wrong-password")
    assert code == 2 and "wrong-password" not in text and "Traceback" not in text
    with srv.pg.tx() as c:
        c.execute("UPDATE users SET must_change=1 WHERE username='view'")
    code, text = run()
    assert code == 2 and "새 비밀번호" in text


def test_unexpected_error_is_told_without_its_text(run, monkeypatch):
    """글에 기록의 내용이 들어 있을 수 있음. 끝값도 '다름' (1) 과 섞이지 않게."""
    def bad(db):
        raise ValueError("비밀 내용")
    monkeypatch.setattr(T, "kpis", bad)
    code, text = run()
    assert code == 2 and "비밀 내용" not in text and "ValueError" in text


def test_no_server(src, capsys):
    assert T.main([str(src), "--url", "http://127.0.0.1:9", "--user", "x"], ask=lambda p: "pw") == 2
    assert "연결할 수 없습니다" in capsys.readouterr().err
    refused(src, "https://", capsys, url="http://192.168.0.50:8443")


def test_password_is_not_an_argument(src, capsys):
    with pytest.raises(SystemExit) as e:
        T.main([str(src), "--url", "https://x", "--user", "x", "--password", "p"])
    assert e.value.code == 2


def test_as_a_command(srv, src):
    """진짜로 켬. 터미널이 없으면 비밀번호를 표준 입력에서 읽음."""
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "rehearsal.py"), str(src), "--url", f"http://127.0.0.1:{srv.gate.port}", "--user", "view", "--pdf", "1"],
                       input=srv.pw["view"] + "\n", capture_output=True, encoding="utf-8", timeout=180, start_new_session=True,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0 and "모두 같습니다" in r.stdout and srv.pw["view"] not in r.stdout + r.stderr, r.stdout + r.stderr
