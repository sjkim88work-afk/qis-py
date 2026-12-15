"""v6.1 화면 CSS (qis-desktop qis/web/src/css/*.css, 이름 순으로 이어 붙인 것 — webbuild 와 같음) 를 qis/domain/v6_css.py 로 적는다.
진행 현황 '이력 출력' 이 v6 처럼 화면 CSS 그대로 인쇄하려고 씀.

  python tools/make_v6_css.py /경로/qis-desktop
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import golden_data  # noqa: E402


DST = ROOT / "qis" / "domain" / "v6_css.py"


def css_of(desk: Path) -> str:
    css = ""
    for p in sorted(x for x in (desk / "qis" / "web" / "src" / "css").glob("*.css") if x.is_file()):
        t = p.read_text(encoding="utf-8")
        css += t if t.endswith("\n") else t + "\n"
    return css


def build(desktop) -> str:
    """qis/domain/v6_css.py 에 적을 글 (시험 tests/test_v6_css.py 가 지금 파일과 견줌)."""
    desk = Path(desktop).resolve()
    css = css_of(desk)
    return ('"""v6.1 화면 CSS — tools/make_v6_css.py 가 만듦 (고치지 말 것)."""\n'
            f"SOURCE = {golden_data.source(desk)!r}\nSHA256 = {hashlib.sha256(css.encode()).hexdigest()!r}\nCSS = {css!r}\n")


def main(desktop: str) -> int:
    text = build(desktop)
    DST.write_text(text, encoding="utf-8")
    print(f"썼습니다: {DST} ({len(text):,} 글자)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
