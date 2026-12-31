"""서버 · 클라이언트 경계: 양쪽이 서로를 부르지 않는지 소스의 import 로 확인."""

import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# 화면 · 서버 쪽 것: 양쪽이 함께 읽는 코드는 어느 것도 부르지 않음
ONE_SIDE = {"PySide6", "qis.ui", "qis.remote", "qis_server", "fastapi", "uvicorn", "psycopg"}
RULES = ("qis/write", "qis/domain")   # 표준 라이브러리만
SHARED = RULES + tuple(f"qis/{n}.py" for n in (
    "shared", "api_v1", "paths", "files", "backup", "db", "firstrun", "i18n"))


def _imported(node, package):
    """import 문 하나가 부르는 절대 모듈 이름들."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level:  # 상대 경로: 점 하나는 지금 꾸러미, 늘 때마다 한 단계 위
        parts = package[: len(package) - node.level + 1]
        base = ".".join(parts + ([node.module] if node.module else []))
    else:
        base = node.module
    # `from a import b` 의 b 는 하위 모듈일 수 있음
    return [base] + [f"{base}.{a.name}" for a in node.names if a.name != "*"]


def _imports(root, base):
    """root (폴더 또는 .py 하나) 의 import: ('파일:줄', 모듈 이름들).

    모듈 이름은 base 부터 셈 (상대 import 를 푸는 기준).
    """
    root = base / root  # 절대 경로를 주면 그대로
    files = [root] if root.is_file() else sorted(root.rglob("*.py"))
    assert files, f"{root}: .py 파일이 없음"  # 없는 경로 · 빈 폴더가 통과하지 않게
    for path in files:
        package = list(path.relative_to(base).parent.parts)
        nodes = ast.walk(ast.parse(path.read_bytes(), str(path)))
        for node in sorted(nodes, key=lambda n: getattr(n, "lineno", 0)):
            modules = _imported(node, package)
            if modules:
                yield f"{path.relative_to(base).as_posix()}:{node.lineno}", modules


def found(root, names, base=REPO):
    """names (하위 모듈 포함) 를 부르는 곳. '파일:줄 모듈' 목록."""
    hits = []
    for where, modules in _imports(root, base):
        bad = [m for m in modules if any(m == n or m.startswith(n + ".") for n in names)]
        if bad:
            hits.append(f"{where} {bad[0]}")
    return hits


def outside(root, base=REPO):
    """표준 라이브러리도 qis 도 아닌 것을 부르는 곳. '파일:줄 모듈' 목록."""
    allowed = sys.stdlib_module_names | {"qis"}
    return [f"{where} {modules[0]}" for where, modules in _imports(root, base)
            if any(m.split(".")[0] not in allowed for m in modules)]


def test_client_never_imports_server():
    assert not found("qis", {"qis_server", "fastapi", "uvicorn", "psycopg"})


def test_server_never_imports_ui():
    assert not found("qis_server", {"PySide6", "qis.ui", "qis.remote"})


def test_shared_code_imports_neither_side():
    """서버가 읽는 코드가 화면을 거쳐 불러들이지 않게."""
    assert not [hit for root in SHARED for hit in found(root, ONE_SIDE)]


def test_shared_rules_use_only_stdlib():
    assert not [hit for root in RULES for hit in outside(root)]


def test_client_connection_uses_only_stdlib_and_no_ui():
    """서버 연결 (qis/remote) 은 화면 없이도 돌고, 프로그램에 새 꾸러미를 더하지 않음."""
    assert not found("qis/remote", {"PySide6", "qis.ui", "qis_server"})
    assert not outside("qis/remote")


def test_server_api_number():
    import qis_server

    assert qis_server.API == 1


def test_found_detects_every_import_form(tmp_path):
    """found 가 실제로 잡아내야 빈 결과에 뜻이 있음."""
    write = tmp_path / "qis" / "write"
    write.mkdir(parents=True)
    (write / "a.py").write_text(
        "import qis.ui.theme\n"
        "from qis import remote\n"
        "def f():\n"
        "    from PySide6.QtCore import Qt\n"
        "from ..ui import x\n"
        "from .. import ui\n"
        "import qis.uix\n"
        "from . import ui\n",
        encoding="utf-8",
    )
    (tmp_path / "qis" / "__init__.py").write_text("from . import ui\n", encoding="utf-8")
    assert found("qis", {"qis.ui", "qis.remote", "PySide6"}, base=tmp_path) == [
        "qis/__init__.py:1 qis.ui",
        "qis/write/a.py:1 qis.ui.theme",
        "qis/write/a.py:2 qis.remote",
        "qis/write/a.py:4 PySide6.QtCore",
        "qis/write/a.py:5 qis.ui",
        "qis/write/a.py:6 qis.ui",
    ]


def test_found_resolves_relative_imports_from_a_subfolder(tmp_path):
    """하위 폴더만 훑어도 꾸러미 이름은 맨 위부터."""
    write = tmp_path / "qis" / "write"
    write.mkdir(parents=True)
    (write / "a.py").write_text("from ..ui import x\n", encoding="utf-8")
    assert found("qis/write", {"qis.ui"}, base=tmp_path) == ["qis/write/a.py:1 qis.ui"]


def test_found_and_outside_take_a_single_file(tmp_path):
    (tmp_path / "qis").mkdir()
    (tmp_path / "qis" / "shared.py").write_text(
        "from __future__ import annotations\n"
        "import os.path\n"
        "from qis import paths\n"
        "from . import ui\n"
        "def f():\n"
        "    import requests\n",
        encoding="utf-8",
    )
    assert found("qis/shared.py", {"qis.ui"}, base=tmp_path) == ["qis/shared.py:4 qis.ui"]
    assert outside("qis/shared.py", base=tmp_path) == ["qis/shared.py:6 requests"]
