"""서버 · 클라이언트 경계: 양쪽이 서로를 부르지 않는지 소스의 import 로 확인."""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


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


def found(root, names, base=REPO):
    """root 아래 .py 가 names (하위 모듈 포함) 를 부르는 곳. '파일:줄 모듈' 목록.

    모듈 이름은 base 부터 셈 (상대 import 를 푸는 기준).
    """
    root = base / root  # 절대 경로를 주면 그대로
    files = sorted(root.rglob("*.py"))
    assert files, f"{root}: .py 파일이 없음"  # 빈 폴더가 통과하지 않게
    hits = []
    for path in files:
        package = list(path.relative_to(base).parent.parts)
        nodes = ast.walk(ast.parse(path.read_bytes(), str(path)))
        for node in sorted(nodes, key=lambda n: getattr(n, "lineno", 0)):
            bad = [m for m in _imported(node, package)
                   if any(m == n or m.startswith(n + ".") for n in names)]
            if bad:
                hits.append(f"{path.relative_to(base).as_posix()}:{node.lineno} {bad[0]}")
    return hits


def test_client_never_imports_server():
    assert not found("qis", {"qis_server", "fastapi", "uvicorn", "psycopg"})


def test_server_never_imports_ui():
    assert not found("qis_server", {"PySide6", "qis.ui", "qis.remote"})


def test_shared_rules_use_no_qt():
    assert not found("qis/write", {"PySide6"}) and not found("qis/domain", {"PySide6"})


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
