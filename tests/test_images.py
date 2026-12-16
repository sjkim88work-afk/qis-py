"""로고 · 서명 (6단계-사2b) — qis/ui/images.py 와 설정 화면의 올리기 · 삭제.

- v6 골든 (tools/make_image_golden.py, 크롬에서 v6.1 setLogo · setSign 을 돌림): 같은 파일에서
  - 크기가 같음 (줄이는 규칙 · 반올림).
  - 줄이지 않은 그림은 픽셀마다 투명도가 같고 색은 1 안 (브라우저 canvas 는 곱한 알파로 담아 둠). 서명의 흰 배경 규칙도 여기서 봄.
  - 그림이 아닌 파일 · 깨진 그림의 안내가 같음.
- 결과는 늘 PNG data URL (v6 isImgURL 통과). SVG 는 받지 않음. 너무 큰 파일 · 화소도 받지 않음.
- 화면: 파일 선택 → qis.db · 메모리 설정에 그림, 삭제는 확인 뒤. 거부되면 qis.db 해시 · 메모리 그대로. 보기 전용이면 단추가 꺼짐.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from qis.domain.model import is_img_url
from qis.ui import images as I

GOLD = json.loads((Path(__file__).parent / "golden" / "image_v61.json").read_text(encoding="utf-8"))
SAME_SIZE = {"sign_gray", "sign_jpeg", "logo_alpha", "logo_tall", "logo_gif", "logo_webp", "logo_bmp"}


def _px(img: QImage) -> list[tuple]:
    img = img.convertToFormat(QImage.Format_RGBA8888)
    b, w, h, bpl = bytes(img.constBits()), img.width(), img.height(), img.bytesPerLine()
    return [tuple(b[y * bpl + x * 4:y * bpl + x * 4 + 4]) for y in range(h) for x in range(w)]


def _file(tmp_path, c) -> Path:
    p = tmp_path / c["name"]
    p.write_bytes(base64.b64decode(c["b64"]))
    return p


def test_tool_inputs_match(qapp):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import make_image_golden as MG
    assert [c["case"] for c in MG.inputs()] == [c["case"] for c in GOLD["cases"]]


@pytest.mark.parametrize("c", GOLD["cases"], ids=[c["case"] for c in GOLD["cases"]])
def test_same_as_v6(tmp_path, qapp, c):
    p = _file(tmp_path, c)
    fn = I.logo_url if c["fn"] == "logo" else I.sign_url
    if not c["url"]:
        with pytest.raises(I.ImageError) as ei:
            fn(p)
        assert ("로고 적용 실패: " if c["fn"] == "logo" else "서명 등록 실패: ") + str(ei.value) == c["toasts"][0]
        return
    u = fn(p)
    assert u.startswith("data:image/png;base64,") and is_img_url(u)
    a, b = I.decode(u), I.decode(c["url"])
    assert (a.width(), a.height()) == (b.width(), b.height())
    if c["case"] in SAME_SIZE:
        pa, pb = _px(a), _px(b)
        assert [x[3] for x in pa] == [y[3] for y in pb]                       # 투명도 (서명의 흰 배경 규칙) 픽셀마다 같음
        assert max(abs(x[i] * x[3] - y[i] * y[3]) / 255 for x, y in zip(pa, pb) for i in range(3)) <= 1


def test_sign_rule_edges(qapp):
    """밝기 200 초과 → 투명, 150 초과 → (200-밝기)×5 (Math.round), 그 밖은 그대로."""
    img = QImage(6, 1, QImage.Format_ARGB32)
    from PySide6.QtGui import QColor
    for x, v in enumerate([255, 201, 200, 170, 151, 150]):
        img.setPixelColor(x, 0, QColor(v, v, v))
    img.setPixelColor(3, 0, QColor(170, 171, 171))           # 밝기 170.666… → 146.67 → 147
    out = _px(I.white_to_alpha(img))
    assert [p[3] for p in out] == [0, 0, 0, 147, 245, 255]


def test_refuses_svg_big_and_odd(tmp_path, qapp, monkeypatch):
    svg = tmp_path / "logo.svg"
    svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    hidden = tmp_path / "logo.png"
    hidden.write_text("<?xml version='1.0'?><svg/>")
    for p in (svg, hidden):
        with pytest.raises(I.ImageError, match="SVG"):
            I.logo_url(p)
    tif = tmp_path / "a.tif"
    img = QImage(4, 4, QImage.Format_ARGB32)
    img.fill(0xFF00FF00)
    img.save(str(tif), "TIFF")
    with pytest.raises(I.ImageError, match="열 수 없습니다"):              # 브라우저가 그리지 못하는 종류
        I.logo_url(tif)
    big = tmp_path / "big.png"
    img.save(str(big), "PNG")
    monkeypatch.setattr(I, "MAX_FILE", 10)
    with pytest.raises(I.ImageError, match="너무 큽니다"):
        I.logo_url(big)
    monkeypatch.setattr(I, "MAX_FILE", 30 * 1048576)
    monkeypatch.setattr(I, "MAX_PIXELS", 15)
    with pytest.raises(I.ImageError, match="화소"):
        I.sign_url(big)
    with pytest.raises(I.ImageError, match="열 수 없습니다"):
        I.logo_url(tmp_path / "없음.png")


# ---------------------------------------------------------------- 화면 (설정 › 로고 · 서명, 실제 qis.db)
from test_settings_ui import _hash, _page, _settings  # noqa: E402
from test_settings_ui import env as env  # noqa: E402,F401  (fixture)

from qis.ui.pages import settings as US  # noqa: E402


def _png(tmp_path, name="a.png", color=0xFF202020, w=50, h=20) -> Path:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(color)
    p = tmp_path / name
    img.save(str(p), "PNG")
    return p


def _brand(env):
    p = _page(env)
    p.nav_btns["brand"].click()
    return p


def test_upload_and_delete_logo(env, tmp_path, monkeypatch):
    f = _png(tmp_path)
    monkeypatch.setattr(US, "PICK_IMAGE", [lambda parent, title: str(f)])
    asks = []
    monkeypatch.setattr(US, "ASK_DELETE", [lambda parent, title, msg: asks.append((title, msg)) or True])
    p = _brand(env)
    p.find("setLogo(").click()
    url = env["db"].settings["logo"]
    assert url == I.logo_url(f) and _settings(env["data"])["logo"] == url
    assert p.status_msg.text() == "로고가 적용되었습니다" and p.saved_lb.text() == "✓ 저장됨"
    p.find("clearLogo()").click()
    assert asks == [("로고를 삭제할까요?", "상단 바와 출력물에서 로고가 빠집니다.")]
    assert env["db"].settings["logo"] == "" == _settings(env["data"])["logo"]
    assert p.find("clearLogo()") is None


def test_upload_and_delete_sign(env, tmp_path, monkeypatch):
    f = _png(tmp_path, color=0xFFFFFFFF)
    monkeypatch.setattr(US, "PICK_IMAGE", [lambda parent, title: str(f)])
    monkeypatch.setattr(US, "ASK_DELETE", [lambda parent, title, msg: True])
    p = _brand(env)
    on = next(k for k in p.ctl if k.startswith("setSign("))
    nm = json.loads(on[len("setSign("):on.index(",this.files")])
    p.ctl[on].click()
    url = env["db"].settings["signs"][nm]
    assert url == I.sign_url(f) and _settings(env["data"])["signs"][nm] == url
    assert {px[3] for px in _px(I.decode(url))} == {0}                         # 흰 종이는 모두 투명
    assert p.status_msg.text() == f"{nm} 서명이 등록되었습니다 (흰 배경 자동 제거)"
    p.find(f"clearSign({json.dumps(nm, ensure_ascii=False)})").click()
    assert nm not in env["db"].settings["signs"] and nm not in _settings(env["data"]).get("signs", {})


def test_bad_file_cancel_and_refused(env, tmp_path, monkeypatch):
    h0, mem0 = _hash(env["data"]), json.dumps(env["db"].settings, sort_keys=True)
    bad = tmp_path / "note.txt"
    bad.write_text("x")
    pick = [str(bad)]
    monkeypatch.setattr(US, "PICK_IMAGE", [lambda parent, title: pick[0]])
    p = _brand(env)
    p.find("setLogo(").click()
    assert p.status_msg.text() == "로고 적용 실패: 이미지 파일(PNG, JPG, SVG)을 선택하세요"
    pick[0] = ""
    p.find("setLogo(").click()
    monkeypatch.setattr(US, "ASK_DELETE", [lambda *a: False])
    for k in [k for k in p.ctl if k.startswith("clear")]:
        p.ctl[k].click()
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem0
    pick[0] = str(_png(tmp_path))
    w = env["writer"]
    monkeypatch.setattr(w, "sync", lambda changes: {"results": [{"coll": c["coll"], "id": c["id"], "ok": False, "message": "거부 (시험)"}
                                                                for c in changes]})
    p = _brand(env)
    p.find("setLogo(").click()
    assert env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다")
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem0


def test_readonly_buttons_off(env):
    p = _page(env, ro=True)
    p.nav_btns["brand"].click()
    keys = [k for k in p.ctl if k.startswith(("setLogo", "setSign", "clear"))]
    assert keys and all(not p.ctl[k].isEnabled() for k in keys)
    assert p.image_action("logo") is False
