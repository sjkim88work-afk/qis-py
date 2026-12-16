"""로고 · 서명 그림 만들기 (6단계-사2b) — v6.1 core/06-render.js 의 setLogo · setSign 과 같은 일.

- 로고: 600×200 안으로 줄여 (늘리지는 않음) PNG data URL. SVG 는 받지 않음 (v6.1 은 받지만 다음에 열 때 migrate 가 지움 — 아래 SVG_MSG).
- 서명: 360×120 안으로 줄인 뒤 흰 배경을 투명하게 — 밝기 (r+g+b)/3 가 200 넘으면 투명, 150~200 은 (200-밝기)×5 만큼만 보임. PNG data URL.
- 받는 그림: PNG · JPEG · GIF · WebP · BMP (v6 isImgURL 이 받는 종류와 같음). 파일은 30MB (첨부 한도와 같음) 이하, 5천만 화소 이하.
결과는 늘 data:image/png;base64,… 라 v6 isImgURL 을 통과함.
"""
from __future__ import annotations

import base64
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader

from ..domain.js import js_round

MAX_FILE = 30 * 1048576
MAX_PIXELS = 50_000_000
FORMATS = {"png", "jpeg", "jpg", "gif", "webp", "bmp"}
MSG_TYPE = "이미지 파일(PNG, JPG, SVG)을 선택하세요"                  # v6 setLogo 글 그대로
SVG_MSG = "SVG 는 v6.1 도 다음에 열 때 지워지므로 받지 않습니다 — PNG(투명 배경) · JPG 로 올리세요"


class ImageError(ValueError):
    pass


IMAGE_SUFFIX = {".png", ".jpg", ".jpeg", ".jfif", ".pjpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tif", ".tiff", ".heic", ".heif", ".avif"}


def _read(path: Path, need_type: bool) -> QImage:
    """need_type: v6 setLogo 처럼 그림 종류 (브라우저의 File.type — 확장자로 정해짐) 가 image/ 가 아니면 거부. setSign 은 보지 않음."""
    p = Path(path)
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            head = f.read(512)
    except OSError as e:
        raise ImageError(f"'{p.name}'을(를) 열 수 없습니다 ({e})") from e
    if p.suffix.lower() == ".svg" or head.lstrip().startswith((b"<svg", b"<?xml")):
        raise ImageError(SVG_MSG)
    if need_type and p.suffix.lower() not in IMAGE_SUFFIX:
        raise ImageError(MSG_TYPE)
    if size > MAX_FILE:
        raise ImageError(f"파일이 너무 큽니다 ({MAX_FILE // 1048576}MB 이하)")
    bad = ImageError(f"'{p.name}'을(를) 열 수 없습니다 (HEIC 등은 JPG로 변환 후 첨부)")       # v6 readImg 글
    r = QImageReader(str(p))
    r.setAutoTransform(True)
    r.setDecideFormatFromContent(True)
    if bytes(r.format()).decode().lower() not in FORMATS:       # 브라우저가 그리는 종류만 (TIFF 등은 v6 도 열지 못함)
        raise bad
    s = r.size()
    if s.isValid() and s.width() * s.height() > MAX_PIXELS:
        raise ImageError("그림이 너무 큽니다 (5천만 화소 이하)")
    img = r.read()
    if img.isNull():
        raise bad
    return img


def _fit(img: QImage, mw: int, mh: int) -> QImage:
    """v6: sc = min(1, mw/너비, mh/높이), 크기 = max(1, round(너비×sc))."""
    w, h = img.width(), img.height()
    sc = min(1, mw / w, mh / h)
    W, H = max(1, js_round(w * sc)), max(1, js_round(h * sc))
    img = img.convertToFormat(QImage.Format_ARGB32)
    if (W, H) != (w, h):
        img = img.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)
    return img


def _png_url(img: QImage) -> str:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return "data:image/png;base64," + base64.b64encode(bytes(ba)).decode()


def logo_url(path: Path) -> str:
    return _png_url(_fit(_read(path, True), 600, 200))


def white_to_alpha(img: QImage) -> QImage:
    """v6 setSign 의 픽셀 규칙 (getImageData 와 같은 곱하지 않은 RGBA 로)."""
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = bytearray(bytes(img.constBits())[: bpl * h])
    for y in range(h):
        o = y * bpl
        for k in range(o, o + w * 4, 4):
            l = (a[k] + a[k + 1] + a[k + 2]) / 3
            if l > 200:
                a[k + 3] = 0
            elif l > 150:
                a[k + 3] = js_round((200 - l) * 5)
    out = QImage(bytes(a), w, h, bpl, QImage.Format_RGBA8888)
    return out.copy()


def sign_url(path: Path) -> str:
    return _png_url(white_to_alpha(_fit(_read(path, False), 360, 120)))


def decode(url: str) -> QImage:
    """data URL → 그림 (시험 · 확인용)."""
    img = QImage()
    img.loadFromData(base64.b64decode(url.split(",", 1)[1]))
    return img
