"""읽기 전용 공유본 (6단계-아) — v6.1 core/22-settings-backup.js makeShareFile · shareStrip, core/00-boot.js APP_SRC.

v6 은 지금 열린 화면 (앱 HTML) 에 데이터를 넣어 HTML 파일 하나로 만든다. 받는 사람은 브라우저로 열어 읽기만 함 (v6 앱이 SHARE 로 엶).
파이썬판에는 v6 웹 앱이 없으므로 v6.1 의 앱 HTML (qis-desktop 6fe15b7 의 webbuild 결과) 을 qis/resources/v61_app.html 로 실어 쓴다.

- APP_SRC: v6 은 브라우저가 읽은 화면을 다시 글로 만든 것 (document.documentElement.outerHTML, 서버 표시 qisServer 뺌).
  실은 index.html 에서 같은 글을 만든다 (v6 서버가 빼는 인터넷 글꼴 줄 · 브라우저가 바꾸는 세 곳) — 결과의 sha256 이 v6 과 같아야 씀.
- 데이터: {meta, db (기준정보 뺌 — shareStrip), photos} 를 JSON.stringify 와 같은 글로 (< 는 \\u003c), '<head>' 바로 뒤에
  <script id="qmsShare" type="application/json"> 로 넣음.
- 파일: 같은 폴더의 임시 파일에 다 쓴 뒤 os.replace (실패하면 고른 자리의 파일은 그대로).
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
import sys
from pathlib import Path

from .domain.js import mkey, num, truthy
from .domain.master import ensure_contacts
from .domain.model import COLLS, Db, is_img_url
from .domain.sqlite_export import js_json

APP_FILE = "v61_app.html"
SOURCE = "qis-desktop 6fe15b7 (v6.1.0) qis/webbuild.py build()"
APP_SHA256 = "f5ffef5595b6c04643397aff5f2cba32091afc83006bd882e8a40634f4bcc738"        # 실은 index.html
APP_SRC_SHA256 = "6f002c0171cafe895f8402f70e0193dde6d50eae76f61cfdc398439e1139fa79"    # v6 APP_SRC (크롬에서 받은 것)
PH_IMG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAkCAIAAABAJy5dAAAANElEQVR42u3OQQkAAAgEsOvf0I9Pc1hDYbAAS/WcEiEhISEhISEhISEh"
          "ISEhISEhIaFPoQXCU6TAPfWPWAAAAABJRU5ErkJggg==")
_FILE_URL = re.compile(r"data:[\w.+-]+/[\w.+-]+(;[^,;]*)*;base64,[A-Za-z0-9+/=\s]+")
_FONTS = re.compile(r'<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>\s*')
NO_APP = "공유본 원본 (v6.1 앱 HTML) 을 찾지 못했습니다 — 프로그램을 다시 설치하세요"
BAD_APP = "공유본 원본 (v6.1 앱 HTML) 이 v6.1 과 다릅니다 — 프로그램을 다시 설치하세요"


class ShareError(Exception):
    pass


# ---- 앱 원본 ----
def resource_path(name: str = APP_FILE) -> Path:
    """실은 파일의 자리. 묶은 프로그램 (PyInstaller) 이면 sys._MEIPASS/qis/resources, 아니면 이 패키지의 resources."""
    base = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and base:
        return Path(base) / "qis" / "resources" / name
    return Path(__file__).resolve().parent / "resources" / name


def check_app(path: Path | None = None) -> dict:
    """자가 점검: 원본이 있고 sha256 이 맞는지, 만든 APP_SRC 가 v6 과 같은지."""
    p = path or resource_path()
    out = {"path": str(p), "ok": False}
    try:
        app_src(p)
        out["ok"] = True
    except ShareError as e:
        out["error"] = str(e)
    return out


def app_src(path: Path | None = None) -> str:
    """v6 APP_SRC 와 같은 글 (sha256 으로 확인)."""
    p = path or resource_path()
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise ShareError(f"{NO_APP} ({p})") from e
    if hashlib.sha256(raw).hexdigest() != APP_SHA256:
        raise ShareError(f"{BAD_APP} ({p})")
    h = to_app_src(raw.decode("utf-8"))
    if hashlib.sha256(h.encode("utf-8")).hexdigest() != APP_SRC_SHA256:
        raise ShareError(BAD_APP)
    return h


def to_app_src(index: str) -> str:
    """index.html → v6 APP_SRC:
    1. v6 서버 (routes/pages.py index_html) 가 인터넷 글꼴 줄을 뺌.
    2. 브라우저가 다시 글로 만들 때: <html …> 와 <head> 사이 빈칸 없앰 · 값 없는 hidden 속성은 hidden="" ·
       00-boot.js 가 도는 때는 </script> 뒤를 아직 읽지 않았으므로 끝은 </script></body></html>."""
    h = _FONTS.sub("", index)
    h = re.sub(r"(<html[^>]*>)\s+(<head>)", r"\1\2", h, count=1)
    a = h.index("</style>")
    b = h.index("<script>", a)
    h = h[:a] + re.sub(r"(<[a-zA-Z][^<>]*\s)hidden(?=[\s>])", r'\1hidden=""', h[a:b]) + h[b:]
    return h[:h.rindex("</script>") + len("</script>")] + "</body></html>"


# ---- 데이터 ----
def _pick(src: dict, keys) -> dict:
    """{a: x.a, …} 를 JSON 으로 — 없는 칸 (undefined) 은 빠짐."""
    return {k: src[k] for k in keys if k in src}


def _set_key(v):
    if isinstance(v, (dict, list)):
        return ("obj", id(v))
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", float(v))
    return (type(v).__name__, v)


def share_strip(d: dict) -> dict:
    """v6 shareStrip — 기록 (불량 · NCR · 입고 · RCA) 에 쓰인 협력사 · 부품의 이름만 남김. BOM 은 비움."""
    d = copy.deepcopy(d)
    recs = [*d["defects"], *d["ncrs"], *d["receipts"], *(d.get("cases") or [])]

    def first(r, a, b):
        v = r.get(a)
        return v if truthy(v) else r.get(b)
    sup_ids = {_set_key(v) for v in (first(r, "supplierId", "SupplierId") for r in recs) if truthy(v)}
    p_ids = {_set_key(v) for v in (first(r, "partId", "PartId") for r in recs) if truthy(v)}
    p_nos = {mkey(r.get("partNo")) for r in recs if truthy(r.get("partNo"))}
    d["parts"] = [_pick(p, ("id", "partNo", "name", "model", "supplierId", "safety")) for p in d["parts"]
                  if _set_key(p.get("id")) in p_ids or mkey(p.get("partNo")) in p_nos]
    for p in d["parts"]:
        if truthy(p.get("supplierId")):
            sup_ids.add(_set_key(p["supplierId"]))
    d["suppliers"] = [{**_pick(x, ("id", "code", "name", "short", "country", "region")), "contacts": [], "contactLog": []}
                      for x in d["suppliers"] if _set_key(x.get("id")) in sup_ids]
    d["bom"] = {"updatedAt": "", "fg": {}, "rows": []}
    return d


def db_object(db: Db, created: str) -> dict:
    """v6 의 db (srvBoot → migrate): meta · settings · bom · 묶음들 · deleted 순서."""
    out = {"meta": {"version": 1, "created": created}, "settings": db.settings, "bom": db.bom}
    for c in COLLS:
        out[c] = db.c.get(c, [])
    out["suppliers"] = [ensure_contacts(copy.deepcopy(x)) for x in out["suppliers"]]     # v6 migrate 의 ensureContacts (사본에)
    out["deleted"] = []
    return out


def ph_pending(p) -> bool:
    """v6 phIsPending — 내용이 없는 첨부 (정보만 · 회색 자리표시 · 형식이 틀린 data URL)."""
    if not isinstance(p, dict):
        return not truthy(p)
    d = p.get("data")
    if d == PH_IMG:
        return True
    if p.get("kind") == "doc":
        return not (isinstance(d, str) and _FILE_URL.fullmatch(d) is not None)
    return not is_img_url(d)


def photos(con, files) -> list[dict]:
    """v6 photoAll: 지워지지 않은 첨부 (files 표 순서 — v6 all_ids 와 같은 SQL) 중 내용이 있는 것."""
    ids = [r[0] for r in con.execute("SELECT id FROM files WHERE deleted=0")]
    return [p for p in files.get_many([i for i in ids if isinstance(i, str) and i]) if not ph_pending(p)]


def build(db: Db, phs: list[dict], *, version: str, now: str, created: str | None = None, app: str | None = None) -> dict:
    """공유 파일 글. created: v6 db.meta.created (화면을 연 시각). 돌려줌: {html, photos (개수), no_master}."""
    S = db.settings
    no_master = num(S.get("shareNoMaster")) != 0
    owners = S.get("owners") if isinstance(S.get("owners"), list) else []
    meta = {"created": now, "by": owners[0] if owners and truthy(owners[0]) else "",
            "company": S.get("company") if truthy(S.get("company")) else "", "ver": version, "photos": len(phs), "noMaster": no_master}
    d = db_object(db, created or now)
    data = js_json({"meta": meta, "db": share_strip(d) if no_master else d, "photos": phs}).replace("<", "\\u003c")
    src = app if app is not None else app_src()
    html = src.replace("<head>", '<head>\n<script id="qmsShare" type="application/json">' + data + "</script>", 1)
    return {"html": html, "photos": len(phs), "no_master": no_master}


def file_name(today: str) -> str:
    return f"QIS_읽기전용_{today}.html"


def done_text(r: dict) -> str:
    """v6 알림 그대로 (크기는 v6 html.length — UTF-16 글자 수 / 1048576)."""
    mb = len(r["html"].encode("utf-16-le")) / 2 / 1048576
    return (f"읽기 전용 공유 파일 {mb:.1f}MB를 만들었습니다 (사진 · 첨부 {r['photos']}개 포함)"
            f"{' (기준정보 제외)' if r['no_master'] else ''} — 메일 · Teams · 공유 폴더로 보내세요")


def write(dest: Path, html: str) -> int:
    """같은 폴더의 임시 파일에 다 쓴 뒤 os.replace. 돌려줌: 바이트 수."""
    dest = Path(dest)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    data = html.encode("utf-8")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return len(data)
