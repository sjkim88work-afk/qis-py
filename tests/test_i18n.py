"""영문 화면 (qis/i18n.py · qis/ui/lang.py · qis/resources/en.json) — 사전이 소스와 맞는지, 한국어는 그대로인지, 영문 화면에 한글이 남지 않는지."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import i18n_keys as K  # noqa: E402

from qis import i18n as I  # noqa: E402

HAN = re.compile("[가-힣]")


@pytest.fixture
def en():
    I.use("en")
    yield
    I.keep([])
    I.use("ko")


def test_every_text_is_in_dictionary():
    """화면에 글을 더하거나 고치면 en.json 에도 넣음 (python tools/i18n_keys.py 가 빠진 것을 보임). 화면에 안 나오는 글이면 tools/i18n_skip.json."""
    got = K.missing()
    assert not got, "영문 사전에 없는 글:\n" + "\n".join(f"{k}  ({v[0]})" for k, v in got.items())


def test_dictionary_shape():
    d = K.load("qis/resources/en.json")
    hole = re.compile(r"\{(\d*)\}")
    for ko, eng in d.items():
        n = ko.count("{}")
        idx = hole.findall(eng)
        assert eng.strip() and len(idx) == n, ko
        assert all(int(x) < n for x in idx if x), ko
    han = [k for k, v in d.items() if HAN.search(v)]
    assert len(han) == 3, han                     # 설정 안내에서 한국어 낱말 자체를 가리키는 줄


def test_korean_is_untouched():
    assert I.CURRENT[0] == "ko" and not I.on()
    for s in ("저장", "<b>완료</b> 3건", "", None):
        assert I.tr(s) is s and I.tr_html(s) is s


@pytest.mark.parametrize("ko, want", [
    ("저장", "Save"),
    ("9점 · 강제 A: 고객 클레임 · 완료/NCR 발행 시점 등급 고정", "9 points · Forced A: Customer claim · Grade fixed at completion/NCR issue"),
    ("조사 · 진행 기록 — 직접 기록 0 · 자동 3", "Investigation · progress records — Manual records 0 · Automatic 3"),
    ("구상 청구 — 실패비용 25,000원 — 협력사에 청구", "Claim chargeback — Failure cost KRW 25,000 — claim from the supplier"),
    ("2026년 9월", "Sep 2026"),
    ("130만", "1.30M"),
    ("+ 불량 등록", "+ Register defect"),
])
def test_translate(en, ko, want):
    assert I.tr(ko) == want


def test_html_keeps_tags_and_escapes(en):
    assert I.tr_html("<p>불량 <b>5</b>건 · 수량 <b>3</b></p>") == "<p>Defect <b>5</b> cases · qty <b>3</b></p>"
    assert I.tr_html("<b>완료</b> &lt;b&gt;꺾쇠&lt;/b&gt; <i>접수</i>") == "<b>Done</b> &lt;b&gt;꺾쇠&lt;/b&gt; <i>Received</i>"


def test_user_text_stays(en):
    I.keep(["대성브라켓", "완료 건 다시 확인\n둘째 줄", "협력사 대책서 평가 (NCR QNCN-2026-001)"])
    assert I.tr("대성브라켓") == "대성브라켓"
    assert I.tr("완료 건 다시 확인") == "완료 건 다시 확인"
    assert I.tr("대성브라켓 — 완료") == "대성브라켓 — Done"
    assert I.tr("선별 작업 중 추가 불량 3건 발견") == "선별 작업 중 추가 불량 3건 발견"
    assert not HAN.search(I.tr("협력사 대책서 평가 (NCR QNCN-2026-001)"))      # 프로그램이 기록에 넣은 다음 조치


def test_english_screens(tmp_path):
    out = tmp_path / "r.json"
    env = {**os.environ, "QIS_UI_INI": str(tmp_path / "ui.ini"), "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "i18n_run.py"), str(tmp_path / "data"), str(out)], env=env, capture_output=True,
                       text=True, timeout=300, check=False)
    assert out.exists(), r.stderr[-3000:]
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["parts"] == {"label": ["Done", "완료"], "combo": ["Overseas", "국외", "우리 회사만의 말"], "edit": ["완료", "완료"],
                            "button": ["Save", "저장", "Delete"], "cell": ["Done", "완료"]}
    assert got["left"] == {}
    assert len(got["names"]) >= 13 and not any(HAN.search(x) for x in got["names"])


def test_language_choice_is_remembered(qapp):
    from qis.ui import lang
    assert lang.saved() == "ko"
    lang.save("en")
    assert lang.saved() == "en"
    lang.save("xx")
    assert lang.saved() == "ko"
