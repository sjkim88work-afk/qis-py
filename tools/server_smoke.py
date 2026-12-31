"""서버 설치 점검에서 PC 의 프로그램이 하는 일 — tools/server_smoke.sh 가 부름. 진짜 클라이언트 (qis.remote) 로 하고, 표준 라이브러리만 씀.

  python tools/server_smoke.py save      로그인 → 비밀번호 바꾸기 → 첨부가 있는 기록 저장 → 지금 백업 (관리자 화면의 단추)
  python tools/server_smoke.py same      그대로 있는지 (다시 켠 뒤)
  python tools/server_smoke.py restored  되살린 서버: 다른 DB 로 바뀌었고, 옛 로그인이 끝났고, 기록과 첨부가 같음
  python tools/server_smoke.py kept      되살린 뒤의 것이 그대로 있음 (판을 바꾸거나 되돌린 뒤)
  python tools/server_smoke.py big       받을 수 있는 가장 큰 저장에 가까운 것 하나

환경변수: QIS_SMOKE_URL · QIS_SMOKE_CA (http 면 비움) · QIS_SMOKE_PW1 (처음 비밀번호) · QIS_SMOKE_PW2 (바꾼 비밀번호) · QIS_SMOKE_STATE (사이에 기억할 것을 적는 파일)
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qis.remote import Client, NeedLogin, RemoteStore, RemoteWriter  # noqa: E402
from qis.write.attach import FileOps  # noqa: E402

USER = "smoke-admin"
STATE = Path(os.environ["QIS_SMOKE_STATE"])


def att(fid: str, raw: bytes) -> dict:
    return {"id": fid, "name": f"{fid}.jpg", "mime": "image/jpeg", "kind": "photo", "data": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}


def connect(pw: str) -> Client:
    c = Client(os.environ["QIS_SMOKE_URL"], os.environ.get("QIS_SMOKE_CA") or None)
    c.check()
    c.login(USER, os.environ[pw])
    return c


def seen(c: Client) -> dict:
    """클라이언트에 보이는 것 모두."""
    s = RemoteStore(c)
    with s.snapshot():
        out = {"db": s.db_id, "seq": s.seq(), "issues": s.records("issues"), "revs": sorted([*k, v] for k, v in s.revs().items())}
    out["photo"] = s.files.get("smoke1")
    return out


def save(c: Client, rid: str, title: str, files: list) -> None:
    s = RemoteStore(c)
    with s.snapshot():
        db_id = s.db_id
    rec = {"id": rid, "title": title, "date": "2026-12-20", "photos": [f["id"] for f in files]}
    r = RemoteWriter(c, c.user).sync([{"coll": "issues", "id": rid, "data": rec, "rev": 0}], files=FileOps(put=files), owners=[("issues", rid)], db_id=db_id)
    assert r["results"][0]["ok"] and (not files or r["files"]["saved"]), r


def main(what: str) -> None:
    if what == "save":
        c = connect("QIS_SMOKE_PW1")
        assert c.user["must_change"], "처음 로그인에 비밀번호를 바꾸게 하지 않음"
        c.change_password(os.environ["QIS_SMOKE_PW1"], os.environ["QIS_SMOKE_PW2"])
        save(c, "smoke", "설치 점검", [att("smoke1", os.urandom(300_000))])
        now = seen(c)
        assert [x["title"] for x in now["issues"]] == ["설치 점검"] and now["photo"]
        c.post("/api/admin/unlock", {"password": os.environ["QIS_SMOKE_PW2"]})
        b = c.post("/api/admin/backup")
        end = time.monotonic() + 120
        while b["running"] or (b["last"] or {}).get("reason") != "manual":     # 저절로 하던 백업에는 방금 저장한 것이 없을 수 있음
            assert time.monotonic() < end, "백업이 끝나지 않음"
            time.sleep(0.5)
            b = c.get("/api/admin/backup")
        assert b["last"] and not b["error"] and not b["stale"], b
        STATE.write_text(json.dumps({"seen": now, "backup": b["last"]["name"], "token": c._who[0]}), encoding="utf-8")
        print(b["last"]["name"])
    elif what == "same":
        assert seen(connect("QIS_SMOKE_PW2")) == json.loads(STATE.read_text(encoding="utf-8"))["seen"]
    elif what == "restored":
        was = json.loads(STATE.read_text(encoding="utf-8"))
        c = connect("QIS_SMOKE_PW2")
        now = seen(c)
        assert now["db"] != was["seen"]["db"], "DB 의 번호가 그대로임"
        assert {**now, "db": 0} == {**was["seen"], "db": 0}, "기록이나 첨부가 다름"
        c._who = was["token"], c.user
        try:
            c.get("/api/seq")
        except NeedLogin:
            pass
        else:
            raise AssertionError("되살리기 전의 로그인이 살아 있음")
        save(connect("QIS_SMOKE_PW2"), "smoke2", "되살린 뒤", [])
    elif what == "kept":
        now = seen(connect("QIS_SMOKE_PW2"))
        was = json.loads(STATE.read_text(encoding="utf-8"))["seen"]
        assert {x["id"] for x in now["issues"]} == {"smoke", "smoke2"} and now["photo"] == was["photo"], "기록이나 첨부가 다름"
    elif what == "big":
        c = connect("QIS_SMOKE_PW2")
        files = [att(f"big{i}", os.urandom(18 * 2 ** 20)) for i in range(4)]            # base64 로 96MiB — 한도는 100MiB
        t = time.monotonic()
        save(c, "smokebig", "큰 저장", files)
        print(f"큰 저장 {sum(len(f['data']) for f in files) / 2 ** 20:.0f}MiB: {time.monotonic() - t:.1f}초")
    else:
        raise SystemExit(__doc__)
    print(f"확인함: {what}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1])
