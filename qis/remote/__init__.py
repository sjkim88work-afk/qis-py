"""클라이언트의 서버 연결 — 표준 라이브러리만. 화면 · 서버 코드는 부르지 않는다.

client.py: 요청 하나 · 로그인 · 오류 종류. store.py: 읽기 (qis.db 의 Store 자리). writer.py: 저장 (Writer 자리). files.py: 첨부 (Files 자리).
config.py: 이 PC 가 쓰는 서버의 주소 (server.json).
"""
from . import config
from .client import Client, NeedLogin, Offline, Outdated, Refused, RemoteError
from .files import RemoteFiles, Unreadable
from .store import RemoteStore
from .writer import RemoteWriter, Unconfirmed

__all__ = ["Client", "NeedLogin", "Offline", "Outdated", "Refused", "RemoteError", "RemoteFiles", "RemoteStore", "RemoteWriter", "Unconfirmed", "Unreadable", "config"]
