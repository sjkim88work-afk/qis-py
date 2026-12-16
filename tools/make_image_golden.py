"""로고 · 서명 골든 (6단계-사2b) — v6.1 core/06-render.js 의 setLogo · setSign 이 만든 그림 · 안내를 적는다 (qis-desktop v6.1.0 · 크롬 필요).

  QIS_CHROME=/usr/bin/google-chrome python tools/make_image_golden.py /경로/qis-desktop

넣는 그림은 여기서 만들어 골든에 base64 로 같이 적는다 (시험은 같은 바이트를 씀):
  회색 무늬 서명 (줄이지 않음 — 밝기 규칙을 픽셀마다 봄) · 큰 서명 (줄임) · JPEG 서명 · 반투명 로고 · 긴 · 넓은 로고 (줄임) ·
  GIF · WebP · BMP 로고 · 그림이 아닌 파일 · 깨진 PNG.
결과: tests/golden/image_v61.json
"""
from __future__ import annotations

import base64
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

PORT = 8813


def _img(w, h, kind):
    from PySide6.QtGui import QColor, QImage
    img = QImage(w, h, QImage.Format_ARGB32)
    for y in range(h):
        for x in range(w):
            if kind == "alpha":
                img.setPixelColor(x, y, QColor((x * 5) % 256, (y * 7) % 256, 128, (x + y * 3) % 256))
            else:
                img.setPixelColor(x, y, QColor((x * 2 + y) % 256, (x * 3) % 256, (y * 6) % 256))
    return img


def _bytes(img, fmt, q=-1) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    assert img.save(buf, fmt, q), fmt
    buf.close()
    return bytes(ba)


def _gif(w, h) -> bytes:
    """회색 팔레트 GIF (Qt 는 GIF 를 쓰지 못해 직접 만듦 — 9비트 LZW, 250 화소마다 clear 코드라 표가 커지지 않음)."""
    import struct
    pal = b"".join(bytes((i, i, i)) for i in range(256))
    px = [(x * 2 + y) % 256 for y in range(h) for x in range(w)]
    codes = []
    for i, v in enumerate(px):
        if i % 250 == 0:
            codes.append(256)
        codes.append(v)
    codes.append(257)
    acc = nbits = 0
    data = bytearray()
    for c in codes:
        acc |= c << nbits
        nbits += 9
        while nbits >= 8:
            data.append(acc & 255)
            acc >>= 8
            nbits -= 8
    if nbits:
        data.append(acc & 255)
    blocks = b"".join(bytes((len(data[i:i + 255]),)) + bytes(data[i:i + 255]) for i in range(0, len(data), 255))
    return (b"GIF89a" + struct.pack("<HHBBB", w, h, 0xF7, 0, 0) + pal + b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0)
            + b"\x08" + blocks + b"\x00\x3b")


def inputs() -> list[dict]:
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    g = _img(120, 40, "gray")
    return [
        {"case": "sign_gray", "fn": "sign", "name": "sig.png", "type": "image/png", "b64": _bytes(g, "PNG")},
        {"case": "sign_big", "fn": "sign", "name": "big.png", "type": "image/png", "b64": _bytes(_img(900, 300, "gray"), "PNG")},
        {"case": "sign_jpeg", "fn": "sign", "name": "s.jpg", "type": "image/jpeg", "b64": _bytes(_img(200, 60, "gray"), "JPEG", 95)},
        {"case": "logo_alpha", "fn": "logo", "name": "logo.png", "type": "image/png", "b64": _bytes(_img(300, 100, "alpha"), "PNG")},
        {"case": "logo_tall", "fn": "logo", "name": "tall.png", "type": "image/png", "b64": _bytes(_img(100, 800, "gray"), "PNG")},
        {"case": "logo_wide", "fn": "logo", "name": "wide.png", "type": "image/png", "b64": _bytes(_img(1001, 3, "gray"), "PNG")},
        {"case": "logo_gif", "fn": "logo", "name": "l.gif", "type": "image/gif", "b64": _gif(40, 20)},
        {"case": "logo_webp", "fn": "logo", "name": "l.webp", "type": "image/webp", "b64": _bytes(_img(40, 20, "gray"), "WEBP", 100)},
        {"case": "logo_bmp", "fn": "logo", "name": "l.bmp", "type": "image/bmp", "b64": _bytes(_img(40, 20, "gray"), "BMP")},
        {"case": "logo_text", "fn": "logo", "name": "note.txt", "type": "text/plain", "b64": "그림 아님".encode()},
        {"case": "logo_broken", "fn": "logo", "name": "x.png", "type": "image/png", "b64": b"\x89PNG broken" * 20},
        {"case": "sign_broken", "fn": "sign", "name": "x.png", "type": "image/png", "b64": b"\x89PNG broken" * 20},
    ]


JS = r"""async (cases) => {
  const out = [];
  window.fetch = () => new Promise(() => {});
  save = () => {}; render = () => {};
  let toasts = [];
  toast = (m) => { toasts.push(String(m)); };
  for (const c of cases) {
    toasts = [];
    db.settings.logo = ''; db.settings.signs = {};
    const bin = Uint8Array.from(atob(c.b64), (ch) => ch.charCodeAt(0));
    const f = new File([bin], c.name, { type: c.type });
    if (c.fn === 'logo') await setLogo(f); else await setSign('홍길동', f);
    out.push({ case: c.case, toasts, url: c.fn === 'logo' ? db.settings.logo : (db.settings.signs || {})['홍길동'] || '' });
  }
  return out;
}"""


def main(desktop: str) -> int:
    from playwright.sync_api import sync_playwright
    desk = Path(desktop).resolve()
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
                pg = b.new_page(timezone_id="UTC")
                pg.goto(f"http://127.0.0.1:{PORT}/")
                pg.wait_for_function("typeof dataReady!=='undefined'&&dataReady")
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(1000)
                res = pg.evaluate(JS, cases)
                b.close()
        finally:
            srv.terminate()
            srv.wait()
    out = [{**c, **r} for c, r in zip(cases, res)]
    dst = ROOT / "tests" / "golden" / "image_v61.json"
    dst.write_text(json.dumps({"source": golden_data.source(desk), "cases": out}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} ({dst.stat().st_size:,} 바이트)")
    for r in out:
        print(" ·", r["case"], r["toasts"], len(r["url"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
