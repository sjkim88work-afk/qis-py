"""첨부 골든 (7단계-가) — v6.1 이 실제로 만든 첨부 기록 · 저장 결과 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/opt/pw-browsers/chromium-1243/chrome-linux64/chrome python tools/make_attach_golden.py /경로/qis-desktop

1. 기록 (크롬에서 v6.1 core/23-photos.js attImgRec · attDocRec 을 그대로 부름) — 넣는 파일은 여기서 만들어 골든에 base64 로 같이 적음:
   큰 JPEG (줄임) · 투명 PNG (흰 바탕) · 긴 PNG · 넓은 1601×3 (반올림) · 설정 크기 · 품질 · 원본 그대로 (PNG · JPEG · GIF · BMP · WebP) ·
   EXIF 방향 6 JPEG · 깨진 그림 · HEIC · PDF · 종류 모르는 파일 · 빈 파일 · 한도 경계 (0.01MB = 10485.76 바이트 — 10485 · 10486).
2. 저장소 (v6.1 의 파이썬 files.py Files.put_many · delete_many 를 빈 DB 에 차례로): 새 사진 · 문서 → 같은 내용 다시 → 바뀐 내용 (_versions) →
   지우기 (_trash · 틀린 id · 없는 id) → 지운 것 다시 넣기 → 틀린 id → 너무 큼. 단계마다 files 표 · 새 변경 이력 · files/ (시각 붙은 이름은 * 로).
결과: tests/golden/attach_v61.json — 크롬의 시각 · Math.random 을 고정해 다시 만들어도 같은 파일 (uid · createdAt 까지).
"""
from __future__ import annotations

import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402
from make_image_golden import _bytes, _gif  # noqa: E402

PORT = 8814
NOW = "2026-12-15T01:02:03.004Z"           # 크롬의 Date (createdAt · uid 앞부분)
SEED = """(() => {                          // Math.random 을 정해진 수열로 (mulberry32) — uid 뒷부분이 늘 같게
  let a = 0x51C0FFEE;
  Math.random = () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
})();"""


def _pic(w, h, alpha=False):
    from PySide6.QtGui import QColor, QImage
    img = QImage(w, h, QImage.Format_ARGB32)
    for y in range(h):
        for x in range(w):
            a = (x * 3 + y) % 256 if alpha else 255
            img.setPixelColor(x, y, QColor((x * 255) // max(1, w - 1), (y * 255) // max(1, h - 1), ((x // 40 + y // 40) % 2) * 200, a))
    return img


def _exif6(jpeg: bytes) -> bytes:
    """JPEG 에 EXIF 방향 6 (시계 방향 90°) 을 넣음 — 크롬 · Qt 모두 세워서 보여 줌."""
    tiff = b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, 6, 0) + b"\x00\x00\x00\x00"
    app1 = b"Exif\x00\x00" + tiff
    seg = b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
    return jpeg[:2] + seg + jpeg[2:]


def inputs() -> list[dict]:
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    small = _pic(300, 200, alpha=True)
    return [
        {"case": "big_jpeg", "fn": "img", "name": "현장.jpg", "type": "image/jpeg", "b64": _bytes(_pic(1700, 1000), "JPEG", 90)},
        {"case": "png_alpha", "fn": "img", "name": "투명.png", "type": "image/png", "b64": _bytes(small, "PNG")},
        {"case": "tall_png", "fn": "img", "name": "긴.png", "type": "image/png", "b64": _bytes(_pic(300, 2000), "PNG")},
        {"case": "wide_odd", "fn": "img", "name": "넓은.png", "type": "image/png", "b64": _bytes(_pic(1601, 3), "PNG")},
        {"case": "set_800_q50", "fn": "img", "name": "설정.jpg", "type": "image/jpeg", "b64": _bytes(_pic(1000, 700), "JPEG", 90),
         "S": {"photoMax": 800, "photoQ": 50}},
        {"case": "orig_png", "fn": "img", "name": "원본.png", "type": "image/png", "b64": _bytes(small, "PNG"), "S": {"photoOrig": 1}},
        {"case": "orig_jpeg", "fn": "img", "name": "원본.jpg", "type": "image/jpeg", "b64": _bytes(_pic(500, 400), "JPEG", 85), "S": {"photoOrig": 1}},
        {"case": "orig_gif", "fn": "img", "name": "원본.gif", "type": "image/gif", "b64": _gif(40, 20), "S": {"photoOrig": 1}},
        {"case": "orig_bmp", "fn": "img", "name": "원본.bmp", "type": "image/bmp", "b64": _bytes(_pic(40, 20), "BMP"), "S": {"photoOrig": 1}},
        {"case": "orig_webp", "fn": "img", "name": "원본.webp", "type": "image/webp", "b64": _bytes(_pic(40, 20), "WEBP", 100), "S": {"photoOrig": "1"}},
        {"case": "exif6", "fn": "img", "name": "세로.jpg", "type": "image/jpeg", "b64": _exif6(_bytes(_pic(400, 200), "JPEG", 90))},
        {"case": "broken", "fn": "img", "name": "깨진.png", "type": "image/png", "b64": b"\x89PNG broken" * 20},
        {"case": "heic", "fn": "img", "name": "IMG_0001.HEIC", "type": "image/heic", "b64": b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64},
        {"case": "pdf", "fn": "doc", "name": "대책서.pdf", "type": "application/pdf", "b64": b"%PDF-1.4\n% QIS\n" + bytes(range(256)) * 4},
        {"case": "no_type", "fn": "doc", "name": "자료.bin", "type": "", "b64": bytes(range(256))},
        {"case": "empty", "fn": "doc", "name": "빈.txt", "type": "text/plain", "b64": b""},
        {"case": "limit_ok", "fn": "doc", "name": "경계.pdf", "type": "application/pdf", "b64": b"%" * 10485, "mb": 0.01},
        {"case": "limit_over", "fn": "doc", "name": "넘음.pdf", "type": "application/pdf", "b64": b"%" * 10486, "mb": 0.01},
    ]


JS = r"""async (cases) => {
  const out = [];
  window.fetch = () => new Promise(() => {});
  save = () => {}; render = () => {};
  let toasts = [];
  toast = (m) => { toasts.push(String(m)); };
  const S0 = { ...db.settings };
  for (const c of cases) {
    toasts = [];
    db.settings = { ...S0, photoMax: 1600, photoQ: 80, photoOrig: 0, ...(c.S || {}) };
    const bin = Uint8Array.from(atob(c.b64), (ch) => ch.charCodeAt(0));
    const f = new File([bin], c.name, { type: c.type });
    let rec = null, err = '';
    try {
      rec = c.fn === 'img' ? await attImgRec(f) : await attDocRec(f, c.mb);
    } catch (e) { err = e.message; }
    out.push({ case: c.case, toasts, err, keys: rec ? Object.keys(rec) : null, rec });
  }
  return out;
}"""

V6 = r"""
import json, sys
from pathlib import Path
from qis.config import load_config
from qis.db import opened
from qis.files import Files
from qis.auth import ensure_local_user
data, steps = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
cfg = load_config(data)
out = []
with opened(cfg) as db:
    user = ensure_local_user(db, "관리자")
    F = Files(db, cfg)
    for st in steps:
        a0 = db.q1("SELECT COALESCE(MAX(id),0) n FROM audit")["n"]
        cfg.max_file_mb = st.get("mb", 30.0)
        err, n = "", None
        try:
            n = F.put_many(user, st["put"]) if "put" in st else F.delete_many(user, st["del"])
        except Exception as e:
            err = str(e)
        files = [dict(r) for r in db.q("SELECT id,name,mime,size,kind,deleted,created_by,deleted_by FROM files ORDER BY id")]
        audit = [[r["action"], r["coll"], r["rec_id"], r["label"], json.loads(r["detail"]) if r["detail"] else None]
                 for r in db.q("SELECT * FROM audit WHERE id>? ORDER BY id", (a0,))]
        out.append({"n": n, "err": err, "files": files, "audit": audit})
print(json.dumps(out, ensure_ascii=False))
"""

PH1 = {"id": "mo1abcd2ef3gh4", "defectId": "d1", "name": "현장.jpg", "caption": "불량부위", "data": "data:image/jpeg;base64,/9j/AAAA",
       "thumb": "data:image/jpeg;base64,/9j/BBBB", "createdAt": "2026-12-15T01:02:03.004Z", "updatedAt": "2026-12-15T01:02:03.004Z"}
DOC1 = {"id": "mo1doc5xyz6", "kind": "doc", "name": "대책서.pdf", "mime": "application/pdf", "size": 1234,
        "data": "data:application/pdf;base64,JVBERi0=", "thumb": "", "createdAt": "2026-12-15T01:02:03.004Z", "isNew": True}
IMG2 = {"id": "mo1img7", "name": "증빙.png", "caption": "", "data": "data:image/png;base64,iVBORw0KGgo=", "thumb": "data:image/jpeg;base64,/9j/CC",
        "createdAt": "2026-12-15T01:02:03.004Z", "defectId": "q1"}


def steps() -> list[dict]:
    return [
        {"put": [PH1, DOC1, IMG2]},
        {"put": [PH1]},                                                     # 같은 내용 — 할 일 없음
        {"put": [{**PH1, "caption": "라벨", "updatedAt": "2026-12-15T02:00:00.000Z"}]},   # 바뀐 내용 → _versions · file.replace
        {"del": [PH1["id"], "bad id!", "없는id", DOC1["id"]]},
        {"put": [PH1]},                                                     # 지운 것을 다시 → file.restore
        {"del": [DOC1["id"]]},                                              # 이미 지운 것 — 이력 없음
        {"put": [{"id": "../x", "name": "틀린 id"}]},
        {"put": [{**IMG2, "id": "mo1big"}], "mb": 0.0001},
    ]


def disk(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            k = str(p.relative_to(root)).replace("\\", "/")
            if k.startswith(("_versions/", "_trash/")):
                d, n = k.split("/", 1)
                k = f"{d}/{n.split('_', 1)[0]}_*"
            out[k] = p.read_text(encoding="utf-8")
    return out


def store(v6: Path) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        data.mkdir()
        res = []
        st = steps()
        for i in range(len(st)):                       # 단계마다 files/ 를 보려고 처음부터 i 단계까지 다시 돌림
            for p in sorted(data.glob("*")):
                subprocess.run(["rm", "-rf", str(p)], check=True)
            src = Path(tmp) / "s.json"
            src.write_text(json.dumps(st[:i + 1], ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([sys.executable, "-c", V6, str(data), str(src)], cwd=v6, capture_output=True, text=True, check=True)
            out = json.loads(r.stdout)[-1]
            out["disk"] = disk(data / "files")
            res.append(out)
    return res


def recs(desk: Path) -> list[dict]:
    from playwright.sync_api import sync_playwright
    cases = [{**c, "b64": base64.b64encode(c["b64"]).decode()} for c in inputs()]
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "QIS_DATA_DIR": str(Path(tmp) / "data"), "QIS_PORT": str(PORT)}
        subprocess.run([sys.executable, "-m", "qis", "init", "--name", "관리자"], cwd=desk, env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, "-m", "qis", "set", "port", str(PORT)], cwd=desk, env=env, check=True, capture_output=True)
        srv = subprocess.Popen([sys.executable, "-m", "qis", "serve"], cwd=desk, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=0.5)
                    break
                except OSError:
                    time.sleep(0.15)
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
                pg = b.new_page(timezone_id="UTC", bypass_csp=True)
                pg.clock.set_fixed_time(NOW)            # 같은 결과 (다시 만들어도 차이 없게) — 시각 · 번호 (uid) 를 고정
                pg.add_init_script(SEED)
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1000)
                res = pg.evaluate(JS, cases)
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    return [{**c, **r} for c, r in zip(cases, res)]


def main(desktop: str) -> int:
    desk = Path(desktop).resolve()
    out = {"source": golden_data.source(desk), "cases": recs(desk), "steps": steps(), "store": store(desk)}
    dst = ROOT / "tests" / "golden" / "attach_v61.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for r in out["cases"]:
        print(" ·", r["case"], r["toasts"], r["err"], r["keys"])
    for s in out["store"]:
        print(" ·", s["n"], s["err"], [a[0] for a in s["audit"]], sorted(s["disk"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/home/user/qis-desktop"))
