"""읽기 전용 공유본 골든 (6단계-아) — v6.1 core/22-settings-backup.js makeShareFile 이 만든 HTML 파일을 그대로 적는다
(qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_share_golden.py /경로/qis-desktop

1. v6 데이터 폴더를 만들고 (qis init) 백업 (BACKUP — 기록 + 사진 · 첨부) 을 v6 의 Store.import_with_photos 로 넣음.
2. v6 서버를 띄우고 크롬에서 연 뒤 (시각 고정) makeShareFile 을 두 번 부름 — 기본 (기준정보 뺌, shareNoMaster 1) · 기준정보 포함 (0).
   download · toast 를 가로채 파일 이름 · 내용 · 알림을 받음.
3. 적는 것: 파일 이름 · 알림 · 내용의 sha256 · 길이 · 공유 데이터 (qmsShare 안의 글) 전체, 그리고 v6 의 APP_SRC (앱 원본) sha256 · 길이,
   그리고 v6 이 서버로 보낸 화면 (index.html) 의 sha256 — 이 저장소에 실은 qis/resources/v61_app.html 과 같아야 함.
결과: tests/golden/share_v61.json
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402
import make_import_golden as MI  # noqa: E402

PORT = 8816
NOW = golden_data.TODAY + "T09:00:00.000Z"


def backup() -> dict:
    """가져오기 골든의 백업 + 기준정보를 빼는 규칙 (shareStrip) 을 볼 항목."""
    b = copy.deepcopy(MI.backup())
    sups = [s for s in b["suppliers"] if isinstance(s, dict)]
    sups[0].update({"short": "약칭", "country": "KR", "region": "경기", "addr": "주소 (빠져야 함)",
                    "contacts": [{"id": "c1", "name": "김주담", "mobile": "010-1", "primary": True}],
                    "contactLog": [{"id": "l1", "date": "2026-01-02", "note": "전화"}]})
    b["suppliers"].append({"id": "s_unused", "name": "기록에 안 쓰인 협력사", "code": "U1"})
    b["suppliers"].append({"id": "s_part", "name": "부품에만 쓰인 협력사", "code": "P1"})
    parts = [p for p in b["parts"] if isinstance(p, dict)]
    parts[0].update({"safety": True, "price": 1200, "currency": "KRW"})
    b["parts"] += [{"id": "p_unused", "partNo": "NO-USE", "name": "안 쓰임", "price": 5},
                   {"id": "p_byid", "partNo": "ID-ONLY", "name": "partId 로 쓰임", "supplierId": "s_part"},
                   {"id": "p_case", "partNo": "CASE-P", "name": "RCA PartId 로 쓰임", "model": "M"}]
    defs = [d for d in b["defects"] if isinstance(d, dict) and isinstance(d.get("id"), str)]
    defs[0]["partId"] = "p_byid"
    defs[1]["photos"] = ["ph1", "doc1", "ph2"]
    cases = [c for c in b.get("cases", []) if isinstance(c, dict)]
    if cases:
        cases[0]["PartId"] = "p_case"
    b["settings"] = {**b["settings"], "company": "회사 <이름>", "owners": ["홍길동", "김철수"], "logo": "data:image/png;base64,QUJD"}
    b["photos"] = list(b["photos"]) + [
        {"id": "ph_dupname", "name": "</script> 이름.png", "mime": "image/png", "data": "data:image/png;base64,QUJDRA==", "caption": "<b>설명</b>"},
        {"id": "doc_txt", "name": "메모.txt", "kind": "doc", "mime": "text/plain", "data": "data:text/plain;base64,7ZWc"},
        {"id": "doc_bad", "name": "깨진.pdf", "kind": "doc", "data": "data:application/pdf;base64,***"},
    ]
    return b


V6 = r"""
import json, sys
from pathlib import Path
from qis.config import load_config
from qis.db import opened
from qis.store import Store
from qis.files import Files
from qis.auth import ensure_local_user
data, src = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
cfg = load_config(data)
with opened(cfg) as db:
    user = ensure_local_user(db, "관리자")
    Store(db, cfg).import_with_photos(Files(db, cfg), user, src)
"""

JS = r"""async (modes) => {
  const out = [];
  const cap = [];
  download = (name, text, type) => { cap.push({ name, text, type }); };
  let toasts = [];
  toast = (m) => { toasts.push(String(m)); };
  for (const m of modes) {
    toasts = []; cap.length = 0;
    db.settings.shareNoMaster = m;
    await makeShareFile();
    const c = cap[0] || {};
    out.push({ mode: m, name: c.name, type: c.type, text: c.text, toasts });
  }
  return { out, app_src: APP_SRC, ver: APP_VER };
}"""


def share_data(html: str) -> str:
    a = html.index('<script id="qmsShare" type="application/json">') + len('<script id="qmsShare" type="application/json">')
    return html[a:html.index("</script>", a)]


def sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
    b = backup()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "QIS_DATA_DIR": str(Path(tmp) / "data"), "QIS_PORT": str(PORT)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        src = Path(tmp) / "b.json"
        src.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        subprocess.run([sys.executable, "-c", V6, str(Path(tmp) / "data"), str(src)], cwd=desk, env=env, check=True, capture_output=True)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
                    break
                except OSError:
                    time.sleep(0.15)
            served = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/").read().decode("utf-8")
            with sync_playwright() as pw:
                br = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = br.new_page(timezone_id="UTC")
                pg.clock.set_fixed_time(NOW.replace(".000Z", ""))
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                assert pg.evaluate("today()") == golden_data.TODAY
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1500)
                res = pg.evaluate(JS, [1, 0])
                br.close()
        finally:
            srv.terminate()
            srv.wait()
    built = subprocess.run([sys.executable, "-c", "import sys; from qis.webbuild import build; sys.stdout.buffer.write(build().encode('utf-8'))"],
                           cwd=desk, check=True, capture_output=True).stdout.decode("utf-8")
    out = []
    for r in res["out"]:
        t = r.pop("text")
        out.append({**r, "len": len(t), "sha256": sha(t), "data": share_data(t),
                    "head": t[:t.index('<script id="qmsShare"')], "tail_sha256": sha(t[t.index("</script>", t.index('<script id="qmsShare"')):])})
    g = {"today": golden_data.TODAY, "now": NOW, "source": golden_data.source(desk), "backup": b, "ver": res["ver"],
         "index_sha256": sha(built), "index_len": len(built), "served_sha256": sha(served),
         "app_src_sha256": sha(res["app_src"]), "app_src_len": len(res["app_src"]), "share": out}
    dst = ROOT / "tests" / "golden" / "share_v61.json"
    dst.write_text(json.dumps(g, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트) — index {g['index_sha256'][:12]} · APP_SRC {g['app_src_sha256'][:12]} ({g['app_src_len']})")
    for s in out:
        print(" ·", s["mode"], s["name"], s["len"], s["toasts"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
