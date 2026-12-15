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
    datas=[(str(ROOT / "LICENSE"), "."), (str(ROOT / "NOTICE"), ".")],
    hiddenimports=["qis.ui.pages.dashboard", "qis.ui.pages.defects"],
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="QIS", console=False, upx=False,
          target_arch="arm64" if MAC else None)
coll = COLLECT(exe, a.binaries, a.datas, name="QIS", upx=False)
if MAC:
    app = BUNDLE(coll, name="QIS.app", bundle_identifier="kr.kimseonjung.qis")
