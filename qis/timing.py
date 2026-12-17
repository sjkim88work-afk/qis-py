"""속도 기록 — 켤 때 걸음마다 · 메뉴를 옮길 때마다 걸린 시간을 데이터 폴더의 logs/speed.log 에 적는다 (2026-12-17 사용자: 'Windows 에서 느림').

실험실 (리눅스) 숫자로는 사용자 PC 의 느림을 설명하지 못해서, 사용자 PC 에서 어디에 시간이 드는지 보려고 둔다.
기록은 짧은 글 몇 줄 (지난 기록은 앞에서 잘라 200KB 아래로). 기록하다 실패해도 프로그램은 그대로 돈다.
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

T0 = time.perf_counter()          # 이 모듈을 처음 읽은 때 (= 파이썬 코드가 시작된 무렵)
MAX_BYTES = 200_000
_marks: list[tuple[str, float]] = []
_file: list[Path] = []


def process_age() -> float | None:
    """프로세스가 만들어진 뒤 지금까지 초 (Windows 만 — 실행 파일을 연 뒤 파이썬이 시작될 때까지의 시간을 보려고). 모르면 None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(k.GetCurrentProcess(), ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        created = ((c.dwHighDateTime << 32) | c.dwLowDateTime) / 1e7 - 11644473600     # 1601 → 1970
        return time.time() - created
    except Exception:  # noqa: BLE001 — 기록용, 실패하면 없음
        return None


START_AGE = process_age()         # 파이썬 코드가 시작될 때 이미 지난 시간 (실행 파일 · DLL 읽기 · 백신 검사)


def mark(name: str) -> None:
    _marks.append((name, time.perf_counter()))


def set_dir(data_dir) -> None:
    _file[:] = [Path(data_dir) / "logs" / "speed.log"]


def _write(lines: list[str]) -> None:
    if not _file:
        return
    p = _file[0]
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > MAX_BYTES:
            keep = p.read_bytes()[-MAX_BYTES // 2:]
            p.write_bytes(keep[keep.find(b"\n") + 1:])
        with p.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:  # noqa: BLE001 — 기록 실패는 무시 (프로그램은 그대로)
        pass


def startup_done(extra: str = "") -> None:
    """켜기 기록을 적음: 걸음마다 걸린 초 + 합계."""
    now = time.perf_counter()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"[{stamp}] 켜기 {extra}".rstrip()]
    if START_AGE is not None:
        lines.append(f"  실행 파일 열기 → 파이썬 시작   {START_AGE:6.2f}초")
    prev = T0
    for name, t in _marks:
        lines.append(f"  {name:<28} {t - prev:6.2f}초")
        prev = t
    total = now - T0 + (START_AGE or 0)
    lines.append(f"  합계 (첫 화면까지)           {total:6.2f}초")
    _marks.clear()
    _write(lines)


def menu(key: str, parts: dict[str, float]) -> None:
    """메뉴 이동 한 번: parts = {걸음: 초}."""
    stamp = datetime.now().strftime("%H:%M:%S")
    tot = sum(parts.values())
    detail = " · ".join(f"{k} {v:.2f}" for k, v in parts.items())
    _write([f"[{stamp}] 메뉴 {key:<7} {tot:6.2f}초  ({detail})"])
