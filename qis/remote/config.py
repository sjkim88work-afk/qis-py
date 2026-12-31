"""이 PC 가 쓰는 서버 — 데이터 폴더의 server.json {"url": 주소, "ca": 인증서 파일}. 있으면 서버 방식.

ca 는 회사가 만든 인증서를 쓸 때만 (없으면 ""). 상대 경로는 데이터 폴더부터. 읽을 수 없으면 오류 —
혼자 쓰기로 조용히 바뀌면 다른 데이터에 입력하게 됨.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

NAME = "server.json"
CA_NAME = "server-ca.pem"               # 고른 인증서 파일의 사본


class ConfigError(Exception):
    """server.json 을 쓸 수 없음."""


def load(local: Path) -> dict | None:
    """{"url", "ca": 인증서 파일의 전체 경로 또는 ""}. 파일이 없으면 None."""
    f = Path(local) / NAME
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        url, ca = d["url"], d.get("ca") or ""
        if not isinstance(url, str) or not url or not isinstance(ca, str):
            raise ValueError("url · ca")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ConfigError(f"서버 연결 설정을 읽을 수 없습니다: {f} ({type(e).__name__})") from None
    return {"url": url, "ca": str(Path(local) / ca) if ca else ""}


def save(local: Path, url: str, ca: str = "") -> None:
    """ca: 고른 인증서 파일 — 옮기거나 지워도 되게 데이터 폴더에 사본을 둠."""
    local = Path(local)
    local.mkdir(parents=True, exist_ok=True)
    if ca:
        _write(local / CA_NAME, Path(ca).read_bytes())
    _write(local / NAME, json.dumps({"url": url, "ca": CA_NAME if ca else ""}, ensure_ascii=False).encode())


def remove(local: Path) -> None:
    for n in (NAME, CA_NAME):
        (Path(local) / n).unlink(missing_ok=True)


def _write(f: Path, data: bytes) -> None:
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, f)
