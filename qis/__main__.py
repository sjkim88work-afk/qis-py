"""QIS 실행 — python -m qis [--data 폴더] [--selftest 결과.json] [--shot 폴더] [--theme v61|new] [--lang ko|en]

  --data       데이터 폴더 (기본: v6 과 같은 곳, paths.user_data_dir)
  --selftest   창을 화면에 띄우지 않고 열어 본 뒤 결과를 JSON 으로 적고 끝냄 (빌드 점검용)
  --shot       각 화면을 그림 파일로 저장하고 끝냄 (화면 확인용)
  --theme      이번 실행만 이 화면 스타일로 (v61 · new — 기억하지 않음. 없으면 설정에서 고른 것)
  --lang       이번 실행만 이 언어로 (ko · en — 기억하지 않음. 없으면 설정에서 고른 것)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import remote, shared, timing
from . import __version__
from .db import DBError, Store
from .lock import AlreadyRunning, InstanceLock
from .paths import ConfigError, db_path, user_data_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="qis", description=f"QIS {__version__}")
    ap.add_argument("--data", help="데이터 폴더")
    ap.add_argument("--selftest", metavar="JSON")
    ap.add_argument("--shot", metavar="DIR")
    ap.add_argument("--theme", choices=["v61", "new"], help="이번 실행만 이 화면 스타일로 (기억하지 않음)")
    ap.add_argument("--lang", choices=["ko", "en"], help="이번 실행만 이 언어로 (기억하지 않음)")
    a = ap.parse_args(argv)

    timing.mark("시작 준비")
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .ui import lang, theme
    from .ui.fit import fit_main
    timing.mark("Qt 읽기")

    if QApplication.instance() is None:
        QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)      # PDF 출력(QtWebEngine)이 쓰려면 앱을 만들기 전에
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("QIS")
    if sys.platform == "win32" and app.style().name().lower() != "fusion":
        # Windows 11 기본 모양은 표에서 고른 칸마다 파란 막대를 그림 (2026-12-17 사용자) — 시험 (Linux) 과 같은 Fusion 으로
        app.setStyle("Fusion")
    timing.mark("Qt 시작")
    fonts = theme.load_fonts()
    timing.mark("글꼴 읽기")
    qss = theme.use(a.theme or theme.saved())          # 화면 모듈을 읽기 전에 — 모듈이 읽을 때 T 로 만드는 값이 있음
    if app.font() != theme.app_font():                  # 같으면 다시 입히지 않음 — 이미 떠 있는 창이 많을 때 (시험) 모든 칸을 다시 그려 오래 걸림
        app.setFont(theme.app_font())
    if app.styleSheet() != qss:
        app.setStyleSheet(qss)
    lang.start(a.lang or lang.saved())                  # 영문이면 화면 부품에 끼워 넣음 (qis/ui/lang.py) — 첫 창을 띄우기 전에
    timing.mark("화면 스타일")
    from .ui import waiting
    from .ui.main_window import MENU, MainWindow
    timing.mark("화면 코드 읽기")

    data = Path(a.data).resolve() if a.data else user_data_dir()
    if not (a.selftest or a.shot):
        timing.set_dir(data)
    result: dict = {"version": __version__, "data": str(data)}
    lock = InstanceLock(data)               # 함께 쓰기여도 이 PC 의 폴더를 잠금 — 한 PC 에서 두 번 켜지 않게
    local, user = data, None
    note = ""
    try:
        lock.acquire()
        if a.selftest or a.shot:
            share = conf = None             # 점검 — 이 폴더만 봄
        else:
            conf = server_conf(local)
            share = None if conf else shared.folder(local)
            if share is None and conf is None:
                if not first_run(data):
                    lock.release()
                    return 0
                conf, share = server_conf(local), shared.folder(local)       # 첫 실행 창에서 연결했을 수 있음
        if conf is not None:
            got = open_server(local, conf)
            if got is None:
                lock.release()
                return 0
            store, user = got
        elif share is not None:
            got = open_shared(local, share)
            if got is None:
                lock.release()
                return 0
            store, user = got
            data = share
        else:
            store, note = open_store(data)
    except (AlreadyRunning, DBError, ConfigError, OSError, shared.SharedError, remote.config.ConfigError) as e:
        lock.release()
        result["error"] = str(e)
        if note:
            result["recovered"] = note
        if a.selftest:
            Path(a.selftest).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return 1
        QMessageBox.critical(None, "QIS", (note + "\n\n" if note else "") + str(e))
        return 1
    timing.mark("DB 열기")
    if note:
        result["recovered"] = note
        if not (a.selftest or a.shot):
            QMessageBox.information(None, "QIS", note)

    # 저장: 잠금을 잡은 뒤에만 만든다 (v6.1 과 동시에 쓰지 않게). 저장할 수 없는 DB 면 보기 전용으로 연다.
    from .write import WriteError, Writer
    def make_writer():
        try:
            if user is None:
                return Writer(data), ""
            if user["role"] == "viewer":
                return None, shared.RO_VIEWER
            if conf is not None:
                return remote.RemoteWriter(store.client, user), ""
            return Writer(data, account=user["username"]), ""
        except WriteError as e:
            return None, str(e)
    writer, ro_reason = make_writer()
    timing.mark("저장 준비")
    api = None
    if not (a.selftest or a.shot):
        api = start_api(local, fetch=store.client.fetch) if conf is not None else start_api(local, None if user is None else store.path)
    timing.mark("조회 API 시작")
    splash = None if (a.selftest or a.shot) else loading_splash(app)    # 큰 DB 는 여는 데 몇 초 — 그동안 '불러오는 중' 표시
    timing.mark("불러오는 중 창")
    try:
        while True:
            try:
                win = MainWindow(store, writer, ro_reason, data_dir=None if conf is not None else data,
                                 auto_backup=not (a.selftest or a.shot) and conf is None, user=user,
                                 local_dir=None if a.selftest or a.shot else local)
                break
            except remote.RemoteError as e:          # 로그인한 뒤 화면을 만드는 사이 서버가 끊김 — 켤 때와 같은 물음으로
                err = e
            if splash is not None:
                splash.close()
            waiting.WATCH.clear()
            got = open_server(local, conf, store.client, err)
            if got is None:
                return 0
            store, user = got
            if writer is not None:
                writer.close()
            writer, ro_reason = make_writer()
            if splash is not None:
                splash.show()
                app.processEvents()
        timing.mark("첫 화면 (대시보드) 만들기")
        full = fit_main(win)                     # 처음 크기: min(1440×880, 화면의 95%). 화면이 작으면 최대화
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
                result["pdf"] = pdf_check(win.db)               # 출력(QtWebEngine → PDF)이 묶음 안에서 도는지
                result["fonts"] = fonts                          # 새 스타일 글꼴 (Pretendard) 이 묶음 안에 있는지
                result["ok"] = result["pdf"]["ok"] and "Pretendard" in fonts
                Path(a.selftest).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return 0 if result["ok"] else 1
        if full:
            win.showMaximized()
        else:
            win.show()
        if splash is not None:
            splash.close()
            splash.deleteLater()
        timing.mark("창 띄우기")
        from PySide6.QtCore import QTimer

        def _shown():
            timing.mark("첫 화면 그리기")
            timing.startup_done(f"v{__version__} · 불량 {len(win.db.defects)} · NCR {len(win.db.ncrs)} · 테마 {theme.CURRENT[0]}")
        QTimer.singleShot(0, _shown)
        return app.exec()
    finally:
        if api is not None:
            api.stop()
        if writer is not None:
            writer.close()
        store.close()
        if conf is not None:
            log_out(store.client)
        lock.release()


def first_run(data: Path) -> bool:
    """데이터가 없으면 (새 컴퓨터) 가져오기 · 새로 시작을 고르게 함. 돌려줌: 계속 켤지 (끝내기를 고르면 False)."""
    from . import firstrun
    if not firstrun.needed(data):
        return True
    from PySide6.QtWidgets import QDialog

    from .ui.firstrun_dlg import FirstRunDialog
    return FirstRunDialog(data).exec() == QDialog.Accepted


def open_shared(local: Path, share: Path):
    """공유 폴더의 DB 와 이 PC 의 사용자. 연결할 수 없으면 다시 할지 물음. 돌려줌: (Store, 사용자), 끝내면 None.
    혼자 쓰던 데이터로 저절로 바꾸지 않음 — 모르고 다른 곳에 입력하게 됨."""
    from PySide6.QtWidgets import QMessageBox
    while True:
        try:
            p = shared.check(share)
            user = shared.enter(p, shared.account(), shared.display_name())
            return Store(p, shared=True), user
        except (shared.SharedError, DBError, OSError) as e:
            box = QMessageBox(QMessageBox.Warning, "QIS", str(e))
            retry = box.addButton("다시 시도", QMessageBox.AcceptRole)
            leave = box.addButton("이 PC 연결 끊기", QMessageBox.DestructiveRole)
            box.addButton("끝내기", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is leave:
                if QMessageBox.question(None, "QIS", "공유 폴더 연결을 끊을까요? 다시 켜면 이 PC 에 있던 데이터를 엽니다.") == QMessageBox.Yes:
                    shared.disconnect(local)
                    return None
            elif box.clickedButton() is not retry:
                return None


def server_conf(local: Path) -> dict | None:
    """이 PC 의 server.json. 공유 폴더 연결도 있으면 어느 데이터를 열지 알 수 없어 멈춤."""
    if (local / remote.config.NAME).exists() and (local / shared.POINTER).exists():
        raise remote.config.ConfigError(
            f"서버 연결 (server.json) 과 공유 폴더 연결 (shared.json) 이 함께 있어 어느 데이터를 열지 알 수 없습니다. "
            f"관리자에게 물어 쓰지 않는 파일을 지우고 다시 켜세요.\n\n{local}")
    return remote.config.load(local)


def _server_ask(text: str) -> str:
    """서버에 연결할 수 없을 때 — 돌려줌: 'retry' · 'leave' · ''."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Warning, "QIS", text)
    keys = {"retry": box.addButton("다시 시도", QMessageBox.AcceptRole), "leave": box.addButton("이 PC 연결 끊기", QMessageBox.DestructiveRole)}
    box.addButton("끝내기", QMessageBox.RejectRole)
    box.exec()
    got = next((k for k, b in keys.items() if b is box.clickedButton()), "")
    if got == "leave" and QMessageBox.question(None, "QIS", "서버 연결을 끊을까요? 다시 켜면 이 PC 에 있던 데이터를 엽니다.") != QMessageBox.Yes:
        return "retry"
    return got


SERVER_ASK = [_server_ask]        # 시험에서 바꿔 끼움


def open_server(local: Path, conf: dict, client=None, err=None):
    """서버에 로그인하고 기록을 받음. 돌려줌: (RemoteStore, 사용자), 끝내면 None. 이 PC 의 데이터로 저절로 바꾸지 않음.
    client · err: 로그인한 뒤 화면을 만들다가 끊김 — 그 연결로, 물음부터."""
    from PySide6.QtWidgets import QDialog

    from .ui import waiting
    from .ui.login_dlg import LoginDialog
    try:
        client = client or remote.Client(conf["url"], conf["ca"] or None)
    except ValueError as e:
        raise remote.config.ConfigError(f"{e}\n\n{local / remote.config.NAME}") from None
    waiting.install(client)
    while True:
        try:
            if err is not None:
                e, err = err, None
                raise e
            client.check()
            if client.user is None and LoginDialog(client).exec() != QDialog.Accepted:
                log_out(client)
                return None
            store = remote.RemoteStore(client)
            with store.snapshot():
                return store, client.user
        except remote.RemoteError as e:
            got = SERVER_ASK[0](f"{e}\n\n서버: {client.url}")
            if got == "leave":
                remote.config.remove(local)
            if got != "retry":
                log_out(client)
                return None


def log_out(client) -> None:
    """끝낼 때 서버의 로그인도 끝냄 — 서버가 답하지 않아도 2초까지만 기다림."""
    import threading
    t = threading.Thread(target=client.logout, daemon=True)
    t.start()
    t.join(2)


def start_api(data: Path, db: Path | None = None, fetch=None):
    """조회 API /api/v1 (qis/api_v1.py) — 같은 PC 의 엑셀 · Power BI · Claude 의 QIS 확장이 읽음.
    포트를 열 수 없어도 (다른 프로그램이 씀) 프로그램은 그대로 연다. fetch: 있으면 DB 대신 서버에 물음. 돌려줌: 서버 또는 None."""
    from .api_v1 import ApiServer, port_of
    try:
        srv = ApiServer(db or db_path(data), port_of(data), **({"fetch": fetch} if fetch else {}))
    except Exception:
        return None
    return srv if srv.start() else None


def loading_splash(app):
    """프로그램을 켤 때 데이터를 읽는 동안 보이는 작은 창 (2026-12-17 사용자: 로딩을 기다릴 때 표시).
    QSplashScreen 은 쓰지 않음 — 띄울 때 창이 화면에 나올 때까지, finish 때 주 창이 나올 때까지 최대 1초씩 기다림
    (사용자 PC 속도 기록: '불러오는 중 창' 1.5~1.8초 · '창 띄우기' 1.1초). 보통 창을 띄우고, 주 창을 띄운 뒤 닫음."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    sp = QLabel("QIS 품질정보시스템\n\n데이터를 불러오는 중…", objectName="splash")      # 모양은 theme.qss 의 #splash
    sp.setWindowFlags(Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    sp.setAlignment(Qt.AlignCenter)
    sp.setFixedSize(380, 120)
    sp.setFont(app.font())
    sp.show()
    app.processEvents()
    return sp


def open_store(data: Path) -> tuple[Store, str]:
    """잠금을 잡은 뒤: 끝나지 못한 복원이 있으면 원래 DB 를 되돌리고 (qis/backup.py recover) DB 를 엶.
    돌려줌: (Store, 알릴 글). DB 가 없으면 DBError (빈 DB 를 만들지 않음) — 이때 알릴 글은 예외의 note."""
    from .backup import missing_hint, recover, unfinished_notice
    p = db_path(data)
    note = recover(data, p)
    try:
        store = Store(p)
    except DBError as e:
        hint = missing_hint(data, p)                  # qis.db 가 없으면 보관된 DB (restore_before_*/qis.db) 의 자리를 알림
        msg = "\n\n".join(x for x in (note, str(e), hint) if x)
        raise DBError(msg) from e
    return store, note or unfinished_notice(data)


def pdf_check(db) -> dict:
    """첫 NCR 의 통보서(없으면 짧은 견본)를 임시 폴더에 PDF 로 그려 쪽수 · 글자를 봄."""
    import tempfile
    import time
    from .domain import ncr_print as P
    from .ui.report_pdf import html_to_pdf, pdf_info
    t0 = time.time()
    n = next(iter(db.c.get("ncrs") or []), None)
    r = P.notice_html(db, n["id"], db.files.get_many) if n else None
    html = r["html"] if r else "<!doctype html><html><head><meta charset='utf-8'></head><body>Non-conformance Report 점검</body></html>"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "selftest.pdf"
        ok, err = html_to_pdf(html, out, P.NOTICE_MARGIN_MM, timeout_ms=90000)
        info = pdf_info(out) if ok else {"pages": 0, "text": ""}
    good = ok and info["pages"] >= 1 and "Non-conformance Report" in info["text"]
    return {"ok": good, "error": err, "pages": info["pages"], "ncr": n.get("no") if n else "", "sec": round(time.time() - t0, 2)}


if __name__ == "__main__":
    sys.exit(main())
