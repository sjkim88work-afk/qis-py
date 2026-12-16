"""첨부 한 건 만들기 (7단계-가) — v6.1 core/23-photos.js attImgRec · attDocRec 과 24-sqlite-export.js readImg · shrink 를 옮김.

- 사진: 긴 변을 설정 '사진 최대 크기'(photoMax, 기본 1600) 로 줄여 (늘리지는 않음) 흰 바탕에 그린 JPEG (품질 photoQ, 기본 80) +
  작은 그림 (긴 변 320 · 품질 70). 설정 '원본 그대로'(photoOrig) 면 받은 파일을 그대로 (PNG · JPEG · GIF · WebP · BMP, data URL 2천7백만 자 이하).
  기록 모양 (키 순서까지 v6 과 같음): {id, name, caption:'', data, thumb, createdAt, isNew:true}.
- 문서: 파일 내용 그대로 data URL. {id, kind:'doc', name, mime, size, data, thumb:'', createdAt, isNew:true}.
  한도 (화면마다 v6 과 같음): 20MB (특채 문서 15MB). 넘으면 v6 과 같은 안내로 거부.
- 사진인지 문서인지는 v6 처럼 파일 종류 (브라우저의 File.type — 확장자로 정해짐) 가 image/ 로 시작하는지로 정함 (MIME 표).
- 붙여넣은 그림 (클립보드) 은 크롬과 같이 'image.png' (PNG) 파일로 봄.
결과가 v6 과 같은지는 tests/test_attach_golden.py 가 v6.1 을 크롬에서 돌린 골든 (tools/make_attach_golden.py) 과 비교한다.

v6 과 다른 점: 읽기 전에 크기를 봄 — 사진 파일은 64MB · 5천만 화소, SVG 는 받지 않음 (v6 은 브라우저가 그릴 수 있으면 받음).
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path

from .domain.defect_form import now_iso, uid
from .domain.js import js_round, num

PHOTO_ORIG_MAX = 27e6            # v6 PHOTO_ORIG_MAX — data URL 글자 수
IMG_MAX_FILE = 64 * 1048576      # 이 프로그램: 사진 파일 크기 한도 (읽기 전에)
IMG_MAX_PIXELS = 50_000_000
DOC_MB = 20                      # v6 attDocRec 기본 · 대부분 화면
CONC_MB = 15                     # v6 concAdd (특채 문서)
PASTE_NAME = "image.png"         # 크롬이 붙여넣은 그림에 주는 이름

# 파일 고르기 창의 거르기 (v6 accept 와 같은 확장자)
RD_ACCEPT = ".pdf .ppt .pptx .xls .xlsx .xlsm .csv .doc .docx .hwp .hwpx .zip .msg .eml"
QQ_ACCEPT = ".pdf .xlsx .xlsm .xls .csv .pptx .pptm .ppt .docx .doc .hwp .hwpx .txt .zip"
INSP_ACCEPT = ".pdf .xlsx .xls .docx .doc .pptx .ppt .hwp .hwpx .zip"
IMG_ACCEPT = "*.png *.jpg *.jpeg *.jfif *.pjpeg *.pjp *.gif *.webp *.bmp *.heic *.heif *.avif *.tif *.tiff *.ico"

# 확장자 → 파일 종류 (크롬 · 윈도우가 주는 값. 모르는 확장자는 '' — v6 도 mime '')
MIME = {
    ".png": "image/png", ".apng": "image/apng", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jfif": "image/jpeg", ".pjpeg": "image/jpeg",
    ".pjp": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp", ".svg": "image/svg+xml", ".svgz": "image/svg+xml",
    ".ico": "image/x-icon", ".tif": "image/tiff", ".tiff": "image/tiff", ".heic": "image/heic", ".heif": "image/heif", ".avif": "image/avif",
    ".pdf": "application/pdf", ".txt": "text/plain", ".csv": "text/csv", ".json": "application/json", ".xml": "text/xml",
    ".htm": "text/html", ".html": "text/html", ".zip": "application/x-zip-compressed", ".eml": "message/rfc822",
    ".msg": "application/vnd.ms-outlook", ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12", ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pptm": "application/vnd.ms-powerpoint.presentation.macroEnabled.12",
    ".hwp": "application/x-hwp", ".hwpx": "application/vnd.hancom.hwpx",
}
_FILE_URL = re.compile(r"data:[\w.+-]+/[\w.+-]+(;[^,;]*)*;base64,[A-Za-z0-9+/=\s]+")
_IMG_URL = re.compile(r"data:image/(png|jpe?g|gif|webp|bmp);base64,[A-Za-z0-9+/=\s]+")
_READ_FORMATS = {"png", "jpeg", "jpg", "gif", "webp", "bmp"}     # 브라우저가 그리는 종류 (TIFF · HEIC 는 v6 도 열지 못함)


class AttachError(ValueError):
    """첨부로 받을 수 없는 파일 — 글은 v6 의 안내와 같음."""


def is_file_url(u) -> bool:
    return isinstance(u, str) and _FILE_URL.fullmatch(u) is not None


def is_img_url(u) -> bool:
    return isinstance(u, str) and _IMG_URL.fullmatch(u) is not None


def is_doc(r) -> bool:
    """v6 isDocRec."""
    return isinstance(r, dict) and r.get("kind") == "doc"


def mime_of(name: str) -> str:
    return MIME.get(Path(str(name or "")).suffix.lower(), "")


@dataclass
class Source:
    """고른 · 끌어다 놓은 · 붙여넣은 파일 하나 (브라우저의 File). path 가 있으면 읽을 때 크기를 먼저 봄."""
    name: str
    mime: str
    path: Path | None = None
    raw: bytes | None = None

    @classmethod
    def from_path(cls, p) -> "Source":
        p = Path(p)
        return cls(p.name, mime_of(p.name), p)

    @classmethod
    def from_bytes(cls, name: str, raw: bytes, mime: str | None = None) -> "Source":
        return cls(name, mime if mime is not None else mime_of(name), None, raw)

    @property
    def is_image(self) -> bool:
        return self.mime.startswith("image/")

    def size(self) -> int:
        if self.raw is not None:
            return len(self.raw)
        try:
            return self.path.stat().st_size
        except OSError as e:
            raise AttachError(f"{self.name}: 파일을 읽지 못했습니다") from e

    def read(self, limit: int | None = None) -> bytes:
        if self.raw is not None:
            return self.raw
        try:
            with self.path.open("rb") as f:
                b = f.read(limit + 1 if limit is not None else -1)
        except OSError as e:
            raise AttachError(f"{self.name}: 파일을 읽지 못했습니다") from e
        if limit is not None and len(b) > limit:
            raise AttachError(f"{self.name}: 파일이 너무 큽니다")
        return b


def data_url(mime: str, raw: bytes) -> str:
    """FileReader.readAsDataURL — 종류가 없으면 application/octet-stream."""
    return f"data:{mime or 'application/octet-stream'};base64," + base64.b64encode(raw).decode()


# ---- 사진 ----
def _read_img(src: Source):
    """v6 readImg — 그림으로 열 수 없으면 v6 과 같은 안내."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader
    bad = AttachError(f"'{src.name}'을(를) 열 수 없습니다 (HEIC 등은 JPG로 변환 후 첨부)")
    if src.size() > IMG_MAX_FILE:
        raise AttachError(f"'{src.name}' 은(는) 너무 큽니다 ({IMG_MAX_FILE // 1048576}MB 이하 사진만 첨부할 수 있습니다)")
    raw = src.read(IMG_MAX_FILE)
    ba = QByteArray(raw)
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf)
    r.setAutoTransform(True)                  # 크롬처럼 EXIF 방향을 따름
    r.setDecideFormatFromContent(True)
    if bytes(r.format()).decode().lower() not in _READ_FORMATS:
        raise bad
    s = r.size()
    if s.isValid() and s.width() * s.height() > IMG_MAX_PIXELS:
        raise AttachError(f"'{src.name}' 은(는) 너무 큽니다 (5천만 화소 이하 사진만 첨부할 수 있습니다)")
    img = r.read()
    if img.isNull():
        raise bad
    return img, raw


def shrink(img, mx: float, q: float) -> str:
    """v6 shrink — 긴 변을 mx 이하로 (늘리지 않음), 흰 바탕에 그려 JPEG data URL (품질 q 0~1)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage, QImageWriter, QPainter
    w, h = img.width(), img.height()
    sc = min(1, mx / max(w, h))
    W, H = max(1, js_round(w * sc)), max(1, js_round(h * sc))
    src = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if (W, H) != (w, h):
        src = src.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out = QImage(W, H, QImage.Format_RGB32)
    out.fill(0xFFFFFFFF)
    p = QPainter(out)
    p.drawImage(0, 0, src)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    wr = QImageWriter(buf, b"jpeg")
    wr.setQuality(js_round(q * 100))
    wr.setOptimizedWrite(True)                # 크롬처럼 허프만 표를 맞춰 씀 (같은 그림이면 크기도 비슷)
    wr.write(out)
    buf.close()
    return "data:image/jpeg;base64," + base64.b64encode(bytes(ba)).decode()


def img_rec(src: Source, settings: dict, fallback_name: str = "") -> tuple[dict, list[str]]:
    """v6 attImgRec. 돌려줌: (첨부 한 건, 안내 글). 열 수 없으면 AttachError."""
    S = settings or {}
    img, raw = _read_img(src)
    notes: list[str] = []
    data = ""
    if num(S.get("photoOrig")):
        u = data_url(src.mime, raw)
        if is_img_url(u):
            if len(u) <= PHOTO_ORIG_MAX:
                data = u
            else:
                notes.append(f"'{src.name or '사진'}' 은(는) 원본이 너무 커서 (20MB 초과) 줄여서 저장합니다")
    return {
        "id": uid(),
        "name": src.name or fallback_name or "붙여넣은 이미지.jpg",
        "caption": "",
        "data": data or shrink(img, num(S.get("photoMax")) or 1600, (num(S.get("photoQ")) or 80) / 100),
        "thumb": shrink(img, 320, 0.7),
        "createdAt": now_iso(),
        "isNew": True,
    }, notes


# ---- 문서 ----
def doc_rec(src: Source, max_mb: float = DOC_MB) -> dict:
    """v6 attDocRec — 내용 그대로. 너무 크거나 읽지 못하면 AttachError (v6 의 안내 글)."""
    size = src.size()
    if size > max_mb * 1048576:
        raise AttachError(f"{src.name}: {max_mb:g}MB를 넘는 파일은 첨부할 수 없습니다")
    raw = src.read(int(max_mb * 1048576))
    data = data_url(src.mime, raw)
    if not is_file_url(data):
        raise AttachError(f"{src.name}: 파일을 읽지 못했습니다")
    return {"id": uid(), "kind": "doc", "name": src.name, "mime": src.mime, "size": len(raw), "data": data, "thumb": "",
            "createdAt": now_iso(), "isNew": True}


def file_rec(src: Source, settings: dict, max_mb: float = DOC_MB) -> tuple[dict, list[str]]:
    """그림이면 사진 (attImgRec), 아니면 문서 (attDocRec) — v6 의 진행 기록 · 신속대응 · 정기검사."""
    if src.is_image:
        return img_rec(src, settings)
    return doc_rec(src, max_mb), []


def strip_new(r: dict) -> dict:
    """v6 ({isNew, ...r}) => r."""
    return {k: v for k, v in r.items() if k != "isNew"}


def doc_icon(r: dict) -> str:
    """v6 docIcon."""
    m, n = str(r.get("mime") or ""), str(r.get("name") or "")
    if re.search("pdf", m or n, re.I):
        return "PDF"
    if re.search(r"sheet|excel|\.xls", m + n, re.I):
        return "XLS"
    if re.search(r"word|\.doc", m + n, re.I):
        return "DOC"
    if re.search(r"presentation|powerpoint|\.ppt", m + n, re.I):
        return "PPT"
    if re.search("image", m, re.I):
        return "IMG"
    if re.search("hwp", n, re.I):
        return "HWP"
    return "FILE"


def fmt_bytes(b) -> str:
    """v6 fmtBytes."""
    b = num(b)
    return f"{b / 1048576:.1f} MB" if b >= 1048576 else f"{max(1, js_round(b / 1024))} KB"


# ---- 열기 · 저장 (v6.1 desktop/attach.py) ----
OPEN_MIME_EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
                 "image/webp": ".webp", "image/bmp": ".bmp", "text/plain": ".txt", "text/csv": ".csv"}
OPEN_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".txt", ".csv"}
OPEN_DIR = "QIS_열어보기"


def safe_name(name: str, default: str = "QIS_파일") -> str:
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name or "")).strip(" .")
    return n[:120] or default


def mime_of_url(d) -> str:
    head = d.split(",", 1)[0][5:] if isinstance(d, str) and d.startswith("data:") else ""
    return head.split(";", 1)[0].strip().lower()


def open_name(name: str, d: str) -> str | None:
    """열어보기용 파일 이름 (확장자는 허용 목록 안에서만). 바로 열면 안 되는 형식이면 None (→ 저장 창)."""
    n = safe_name(name, "첨부")
    ext = Path(n).suffix.lower()
    if ext in OPEN_EXT:
        return n
    ext = OPEN_MIME_EXT.get(mime_of_url(d))
    if not ext:
        return None
    stem = Path(n).stem if Path(n).suffix else n
    return safe_name(stem, "첨부")[:100] + ext


def decode_url(d: str) -> bytes:
    if not is_file_url(d):
        raise ValueError("파일 내용이 올바르지 않습니다")
    return base64.b64decode(d.split(",", 1)[1])


def save_name(name: str, d: str) -> str:
    """저장 창에 넣을 이름 — 확장자가 없으면 내용의 형식으로 붙임 (v6 save_name 의 줄인 판)."""
    n = safe_name(name)
    if re.fullmatch(r"\.[a-z0-9]{1,8}", Path(n).suffix.lower()):
        return n
    ext = OPEN_MIME_EXT.get(mime_of_url(d)) or next((e for e, m in MIME.items() if m == mime_of_url(d)), "")
    return n[:112] + ext
