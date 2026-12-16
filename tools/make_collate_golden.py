"""한국어 글자 순서 골든 — 크롬의 localeCompare(…, 'ko') 결과를 적는다 (v6 kcmp · 협력사 · 차종 이름 정렬이 쓰는 것). 크롬 필요.

  QIS_CHROME=/usr/bin/google-chrome python tools/make_collate_golden.py

이름: 띄어쓰기 · 기호 · 숫자 · 한글 · 영문 대소문자 · 악센트가 섞인 이름 (손으로 고른 것 + 무작위 2,000개).
괄호 글자 (㈜ = 괄호 한글 '주' · ㈲ = 괄호 한자 '有' · ㈠) 는 ICU 처럼 풀어 (주) · (有) 자리 (같으면 풀어 쓴 것이 먼저).
뺀 것: 한자 (이 프로그램은 한글 뒤에 코드 순서로 둠 — 괄호 한자 몇 개만 넣음),
동그라미 숫자 (①) · 분수 (½) · ß · æ (ICU 는 숫자 · 글자 둘로 풀어 비교) · 가나 (일본 글자) · ℃ 처럼 PUNCT 에 없는 기호 (기호 묶음 끝에 둠).
전각 숫자 · 낱자 모음 (ㅏ 등) 도 뺌: ICU 비교가 이들에서 앞뒤가 맞지 않아 (A<B, B<C 인데 C<A) 정렬 결과가 넣는 순서에 따라 달라짐.
결과: tests/golden/collate_icu.json — kcmp (numeric · sensitivity base) 순서, localeCompare 'ko' 순서, 언어 없는 localeCompare 순서 (root_key).
"""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HAND = ["-가", "(주)가", "1가", "가 나", "가_1", "가-1", "가1", "가9", "가10", "가나", "아이오닉 6", "아이오닉5", "A1", "a1", "가", "각", "가01",
        "가1a", "", "Z-9", "Z-10", "abc 정밀", "ABC 정밀", "가#1", "가.1", "가,1", "가(1)", "가[1]", "가/1", "가+1", "가$1", "가~1", "가@1",
        "가&1", "가*1", "ㄱ", "ㄴ", "가나다", "각나", "é", "e", "가\t1", "2026-12-01", "2026-9-1", "M10", "M9", "m9",
        "가·나", "가(구형)", "가…", "가...", "가《나》", "가「나」", "가【나】", "가〈나〉", "가『나』", "가‘나’", "가“나”", "가 → 나", "가※", "가○", "가★",
        "가～1", "가　나", "가－1", "가（1）",
        "㈜가", "(주)가", "㈜", "(주)", "㈜나", "(주)나", "㈲가", "(유)가", "㈲", "㈠가", "㈮", "(하)가", "(힣)", "㈎가", "(가)가", "(a)가"]
ALPHA = list("가나다각간갈하힣아이오닉주 _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789AaBbZz·…《》「」【】〈〉『』※→") + ["é"]


def names() -> list[str]:
    r = random.Random(5)
    return HAND + ["".join(r.choice(ALPHA) for _ in range(r.randint(1, 6))) for _ in range(2000)]


JS = """(w) => ({
  kcmp: [...w].sort((a, b) => a.localeCompare(b, 'ko', { numeric: true, sensitivity: 'base' })),
  ko: [...w].sort((a, b) => a.localeCompare(b, 'ko')),
  root: [...w].sort((a, b) => a.localeCompare(b)),
})"""


def main() -> int:
    from playwright.sync_api import sync_playwright
    w = names()
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("QIS_CHROME") or None)
        pg = b.new_page()
        out = pg.evaluate(JS, w)
        ver = b.version
        b.close()
    dst = ROOT / "tests" / "golden" / "collate_icu.json"
    dst.write_text(json.dumps({"chrome": ver, "names": w, **out}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"썼습니다: {dst} (이름 {len(w)}개, 크롬 {ver})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
