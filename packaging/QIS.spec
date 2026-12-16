# -*- mode: python ; coding: utf-8 -*-
"""QIS 파이썬판 묶음 — pyinstaller packaging/QIS.spec
  윈도우: dist/QIS/QIS.exe (폴더째 배포 — Qt 라이브러리는 별도 파일: LGPL 동적 연결)
  맥:     dist/QIS.app
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
MAC = sys.platform == "darwin"

a = Analysis(
    [str(ROOT / "packaging" / "qis_app.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "LICENSE"), "."), (str(ROOT / "NOTICE"), "."),
           (str(ROOT / "qis" / "resources" / "v61_app.html"), "qis/resources"),     # 읽기 전용 공유본의 v6.1 앱 HTML (qis/share.py)
           (str(ROOT / "qis" / "resources" / "fonts"), "qis/resources/fonts")],    # 새 스타일 글꼴 Pretendard (OFL) — qis/ui/theme.py
    hiddenimports=["qis.ui.pages.dashboard", "qis.ui.pages.defects", "PySide6.QtWebEngineCore", "PySide6.QtPdf"],
    # QtWebEngineCore 는 넣음 — 통보서 · 8D 보고서를 PDF 로 그림 (qis/ui/report_pdf.py). 화면용 QtWebEngineWidgets 는 쓰지 않음
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml"],
    noarchive=False,
)
# QtWebEngine 의 화면 글자 번역(약 44MB)은 한국어 · 영어만 남김 — PDF 출력에는 쓰지 않음
_KEEP = ("ko.pak", "en-US.pak")
a.datas = [d for d in a.datas if "qtwebengine_locales" not in d[0].replace("\\", "/") or d[0].replace("\\", "/").endswith(_KEEP)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="QIS", console=False, upx=False,
          target_arch="arm64" if MAC else None)
coll = COLLECT(exe, a.binaries, a.datas, name="QIS", upx=False)
if MAC:
    app = BUNDLE(coll, name="QIS.app", bundle_identifier="kr.kimseonjung.qis")
