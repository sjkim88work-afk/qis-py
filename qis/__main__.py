"""QIS 실행 — python -m qis [--data 폴더] [--selftest 결과.json] [--shot 폴더]

  --data       데이터 폴더 (기본: v6 과 같은 곳, paths.user_data_dir)
  --selftest   창을 화면에 띄우지 않고 열어 본 뒤 결과를 JSON 으로 적고 끝냄 (빌드 점검용)
  --shot       각 화면을 그림 파일로 저장하고 끝냄 (화면 확인용)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .db import DBError, Store
from .lock import AlreadyRunning, InstanceLock
from .paths import ConfigError, db_path, user_data_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="qis", description=f"QIS {__version__}")
    ap.add_argument("--data", help="데이터 폴더")
    ap.add_argument("--selftest", metavar="JSON")
    ap.add_argument("--shot", metavar="DIR")
    a = ap.parse_args(argv)

    from PySide6.QtWidgets import QApplication, QMessageBox

    from .ui.main_window import MENU, MainWindow
    from .ui.theme import QSS, app_font

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("QIS")
    app.setFont(app_font())
    app.setStyleSheet(QSS)

    data = Path(a.data).resolve() if a.data else user_data_dir()
    result: dict = {"version": __version__, "data": str(data)}
    lock = InstanceLock(data)
    try:
        lock.acquire()
        store = Store(db_path(data))
    except (AlreadyRunning, DBError, ConfigError) as e:
        lock.release()
        result["error"] = str(e)
        if a.selftest:
            Path(a.selftest).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return 1
        QMessageBox.critical(None, "QIS", str(e))
        return 1

    # 저장: 잠금을 잡은 뒤에만 만든다 (v6.1 과 동시에 쓰지 않게). 저장할 수 없는 DB 면 보기 전용으로 연다.
    from .write import WriteError, Writer
    writer, ro_reason = None, ""
    try:
        writer = Writer(data)
    except WriteError as e:
        ro_reason = str(e)
    try:
        win = MainWindow(store, writer, ro_reason)
        win.resize(1440, 880)
        if a.selftest or a.shot:
            win.show()
            app.processEvents()
            keys = [k for _, items in MENU for k, _ in items]
            for k in keys:
                win.go(k)
                app.processEvents()
                if a.shot:
                    Path(a.shot).mkdir(parents=True, exist_ok=True)
                    win.grab().save(str(Path(a.shot) / f"{k}.png"))
            result.update(ok=True, schema=store.schema, counts=store.counts(), pages=keys, writable=writer is not None,
                          readonly_reason=ro_reason)
            if a.selftest:
                Path(a.selftest).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return 0
        win.show()
        return app.exec()
    finally:
        if writer is not None:
            writer.close()
        store.close()
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
