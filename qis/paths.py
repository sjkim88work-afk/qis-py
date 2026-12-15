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


class ConfigError(Exception):
    """qis.json 또는 db_url 이 잘못됨 — v6 과 같이 열지 않는다 (다른 파일에 저장하지 않게)."""


def read_qis_json(data_dir: Path) -> dict:
    """데이터 폴더의 qis.json (없으면 {}). 읽을 수 없거나 형식이 틀리면 ConfigError (v6 load_config 도 여기서 멈춤)."""
    import json
    f = Path(data_dir) / "qis.json"
    if not f.exists():
        return {}
    try:
        v = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"설정 파일을 읽을 수 없습니다: {f} ({e})") from e
    except ValueError as e:
        raise ConfigError(f"설정 파일(qis.json)의 형식이 올바르지 않습니다: {f} — {e}") from e
    if not isinstance(v, dict):
        raise ConfigError(f"설정 파일(qis.json)의 형식이 올바르지 않습니다: {f} — {{ … }} 모양이어야 합니다")
    return v


def db_path(data_dir: Path) -> Path:
    """DB 파일 — v6 db.parse_db_url 과 같은 규칙.
    db_url 비움 · sqlite · sqlite:// · sqlite:/// → 데이터 폴더의 qis.db / sqlite:///경로 → 그 파일 (상대 경로는 데이터 폴더 기준).
    그 밖의 모양은 ConfigError. 환경변수 QIS_DB_URL 이 있으면 qis.json 보다 앞선다 (v6 config.load_config 와 같음)."""
    url = str(read_qis_json(data_dir).get("db_url") or "").strip()
    env = os.environ.get("QIS_DB_URL")
    if env is not None:
        url = env.strip()
    if not url or url in ("sqlite", "sqlite://", "sqlite:///"):
        return Path(data_dir) / DB_NAME
    if url.startswith("sqlite:///"):
        p = Path(url[len("sqlite:///"):])
        return p if p.is_absolute() else Path(data_dir) / p
    if url.startswith(("postgresql://", "postgres://")):
        raise ConfigError("PostgreSQL은 더 이상 지원하지 않습니다 — qis.json 의 db_url 을 비우면 SQLite(qis.db)를 씁니다")
    raise ConfigError(f"db_url 형식을 알 수 없습니다: {url} — 비워 두면 SQLite(qis.db)를 씁니다 "
                      "(다른 파일은 sqlite:///경로 로 적습니다)")
