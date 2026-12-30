"""소스의 한글 글 → 영문 사전 (qis/resources/en.json) 의 열쇠.

  python tools/i18n_keys.py        사전에 없는 글을 보임 (화면에 글을 더하거나 고쳤으면 여기 나온 것을 en.json 에 넣음)
  python tools/i18n_keys.py --unused   소스에 없는 사전 줄을 보임

글은 태그 · 줄바꿈으로 나눈 토막. f"…{x}…" 의 자리는 `{}`. 화면에 나오지 않는 글 (정규식 · 파일 머리글 이름 · 기록용 이름) 은
tools/i18n_skip.json 에 적어 둠.
"""
from __future__ import annotations

import ast
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
H = re.compile("[가-힣]")
HOLE = "\x00"
SKIP_FILES = {"qis/i18n.py", "qis/domain/ncr_print.py", "qis/domain/def_print.py", "qis/domain/supaudit_print.py", "qis/ui/lang.py", "qis/domain/v6_css.py", "qis/timing.py", "qis/domain/sqlite_export.py", "qis/write/relational.py",
              "qis/write/schema.py", "qis/domain/collate.py"}


def flat(n) -> str | None:
    """글 틀 (자리는 HOLE). 글이 아니면 None."""
    if isinstance(n, ast.Constant):
        return n.value if isinstance(n.value, str) else None
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else HOLE for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = flat(n.left), flat(n.right)
        return None if a is None and b is None else (HOLE if a is None else a) + (HOLE if b is None else b)
    return None


def keys(root: Path = ROOT) -> dict[str, list[str]]:
    """{글 토막: [파일:줄, …]}"""
    out: dict[str, list[str]] = collections.OrderedDict()
    for p in sorted((root / "qis").rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if rel in SKIP_FILES:
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}

        def emit(text: str, line: int, rel: str = rel) -> None:
            for seg in re.split(r"<[^<>]*>|\n", text):
                if H.search(seg):
                    s = re.sub(HOLE + "+", "{}", seg.replace("&nbsp;", " ")).strip()
                    out.setdefault(s, []).append(f"{rel}:{line}")

        def walk(n, docs: set = docs) -> None:
            if id(n) in docs:
                return
            f = flat(n)
            if f is None:
                for c in ast.iter_child_nodes(n):
                    walk(c)
                return
            emit(f, n.lineno)
            todo = [] if isinstance(n, ast.Constant) else [n]
            while todo:                                     # 자리 안의 글
                m = todo.pop()
                if isinstance(m, ast.BinOp) and isinstance(m.op, ast.Add):
                    todo += [m.left, m.right]
                elif isinstance(m, ast.JoinedStr):
                    for v in m.values:
                        if isinstance(v, ast.FormattedValue):
                            walk(v.value)
                elif not isinstance(m, ast.Constant):
                    walk(m)
        walk(tree)
    return out


def load(name: str):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def missing() -> dict[str, list[str]]:
    have = set(load("qis/resources/en.json")) | set(load("tools/i18n_skip.json"))
    return {k: v for k, v in keys().items() if k not in have}


if __name__ == "__main__":
    if "--unused" in sys.argv:
        src = keys()
        got = {k: [] for k in load("qis/resources/en.json") if k not in src}
    else:
        got = missing()
    for k, v in got.items():
        print(json.dumps(k, ensure_ascii=False), *v[:2])
    print(f"{len(got)}개")
