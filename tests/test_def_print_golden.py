"""FAR 요청서 · 사내 대책서 출력 골든 — v6.1 printFar · printIca 가 만든 HTML 과 qis/domain/def_print.py 의 HTML 이 글자 그대로 같은지."""
from __future__ import annotations

import difflib
import json
from pathlib import Path

import pytest

from def_print_cases import CASES
from qis.domain import Db
from qis.domain import def_print as P
from qis.domain import ncr_print as NP
from qis.files import Files

G = json.loads((Path(__file__).parent / "golden" / "def_print_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    for f in G["files"]:
        p = d / "files" / f["id"][:2] / f"{f['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    return Files(d)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_same_as_v6(case, files, monkeypatch):
    monkeypatch.setattr(NP, "BILINGUAL", False)           # FAR 의 영문 병기는 v6.1 에 없음
    want = BY[case["name"]]
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    if case.get("settings"):
        db.settings.update(json.loads(json.dumps(case["settings"])))
    k, did = case["op"]
    r = (P.far_html if k == "far" else P.ica_html)(db, did, files.get_many)
    assert r["fname"] == want["fname"]
    assert r["html"] == want["html"], "\n".join(list(difflib.unified_diff(want["html"].split("\n"), r["html"].split("\n"), "v6", "py", lineterm="", n=1))[:40])


def test_unknown_defect():
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    assert P.far_html(db, "없음", lambda ids: []) is None and P.ica_html(db, "없음", lambda ids: []) is None


def test_far_bilingual(files):
    """협력사로 보내는 FAR 요청서는 한글 · 영문 병기. 사용자가 쓴 글은 그대로 (꺾쇠도 안전하게), 사내 대책서는 한국어만."""
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    h = P.far_html(db, "fp1", files.get_many)["html"]
    for ko, en in P.FAR_EN.items():
        assert f'<span class="en">{en}</span>' in h, ko
    assert "고객(클레임) (Customer (claim))" in h and "치수 측정 (Dimension measurement)" in h and "대상 (Target) 100 · 선별 (Sorted) 50 · 불량 (NG) 2" in h
    assert "첫 줄<br>둘째 &lt;줄&gt;" in h and "적색 라벨" in h
    assert h.count('<span class="en">') == len(P.FAR_EN) + 5                    # 항목 + 요청 문장 넷 + 비용 문구 (회사명 · 로고가 없으면 머리줄도 없음)
    assert "조사 중 (Under investigation)" in P.far_html(db, "fp2", files.get_many)["html"]
    assert 'class="en"' not in P.ica_html(db, "fp3", files.get_many)["html"]


def test_far_has_company_logo(files):
    """설정의 회사 로고가 요청서 머리에 들어감."""
    from def_print_cases import SET
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    assert SET["logo"] not in P.far_html(db, "fp2", files.get_many)["html"]
    db.settings.update(SET)
    h = P.far_html(db, "fp2", files.get_many)["html"]
    assert f'<img src="{SET["logo"]}"' in h and h.index("<img") < h.index("<h1>") and "Printed" in h
