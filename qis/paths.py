"""데이터 폴더 — v6.x 데스크톱 프로그램과 같은 곳을 쓴다 (기존 데이터를 그대로 엶).

  맥      ~/Library/Application Support/QIS
  윈도우  %LOCALAPPDATA%\\QIS
  그 밖   $XDG_DATA_HOME/QIS (기본 ~/.local/share/QIS)

환경변수 QIS_DATA_DIR 또는 명령 줄 --data 로 다른 폴더를 쓸 수 있다 (시험 · 개발용).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME

DB_NAME = "qis.db"


def user_data_dir() -> Path:
    env = os.environ.get("QIS_DATA_DIR") or os.environ.get("QIS_DESKTOP_DIR")
    if env:
        return Path(env).resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / APP_NAME).resolve()
    if sys.platform.startswith("win"):
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(local) / APP_NAME).resolve()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(base) / APP_NAME).resolve()


def db_path(data_dir: Path) -> Path:
    """qis.json 의 db_url 이 sqlite:///경로 면 그 파일, 아니면 데이터 폴더의 qis.db (v6 과 같은 규칙).
    환경변수 QIS_DB_URL 이 있으면 그것이 qis.json 보다 앞선다 (v6 config.load_config 와 같음)."""
    import json
    cfg = Path(data_dir) / "qis.json"
    url = ""
    if cfg.exists():
        try:
            url = (json.loads(cfg.read_text(encoding="utf-8")).get("db_url") or "").strip()
        except (OSError, ValueError):
            url = ""
    env = os.environ.get("QIS_DB_URL")
    if env is not None:
        url = env.strip()
    if url.startswith("sqlite:///") and len(url) > len("sqlite:///"):
        p = Path(url[len("sqlite:///"):])
        return p if p.is_absolute() else Path(data_dir) / p
    return Path(data_dir) / DB_NAME
