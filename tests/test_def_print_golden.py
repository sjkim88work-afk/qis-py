"""FAR 요청서 · 사내 대책서 출력 골든 — v6.1 printFar · printIca 가 만든 HTML 과 qis/domain/def_print.py 의 HTML 이 글자 그대로 같은지."""
from __future__ import annotations

import difflib
import json
from pathlib import Path

import pytest

from def_print_cases import CASES
from qis.domain import Db
from qis.domain import def_print as P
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
def test_same_as_v6(case, files):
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
