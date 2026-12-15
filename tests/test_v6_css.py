"""qis/domain/v6_css.py (진행 현황 '이력 출력' 이 쓰는 v6.1 화면 CSS) 가 손으로 고쳐지거나 v6.1 과 어긋나지 않았는지.

1. 적어 둔 SHA256 이 CSS 글과 맞는지 (언제나).
2. qis-desktop 이 있으면 (환경 변수 QIS_DESKTOP, 없으면 이 저장소 옆의 qis-desktop) tools/make_v6_css.py 가 만드는 글이 지금 파일과 같은지.
   qis-desktop 이 없으면 건너뜀. 다른 커밋이면 CSS 만 견주고, CSS 도 다르면 'v6_css.py 를 다시 만들어야 함' 으로 건너뜀.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path

import pytest

from qis.domain import v6_css

ROOT = Path(__file__).resolve().parent.parent


def test_sha256_matches_css():
    assert hashlib.sha256(v6_css.CSS.encode()).hexdigest() == v6_css.SHA256
    assert v6_css.SOURCE == "qis-desktop 6fe15b7" and len(v6_css.CSS) > 10_000


def _tool():
    spec = importlib.util.spec_from_file_location("make_v6_css", ROOT / "tools" / "make_v6_css.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_file_is_what_the_tool_makes():
    desk = Path(os.environ.get("QIS_DESKTOP") or ROOT.parent / "qis-desktop")
    if not (desk / "qis" / "web" / "src" / "css").is_dir():
        pytest.skip(f"qis-desktop 이 없음 ({desk})")
    m = _tool()
    src = m.golden_data.source(desk)
    if src != v6_css.SOURCE:          # 다른 커밋이어도 CSS 가 같으면 그대로 맞음
        if hashlib.sha256(m.css_of(desk).encode()).hexdigest() == v6_css.SHA256:
            return
        pytest.skip(f"qis-desktop 이 다른 커밋 ({src}) 이고 CSS 도 다릅니다 — v6_css.py ({v6_css.SOURCE}) 를 다시 만들어야 합니다: "
                    f"python tools/make_v6_css.py {desk}")
    assert m.build(desk) == (ROOT / "qis" / "domain" / "v6_css.py").read_text(encoding="utf-8")
