# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 設定: GUI 版 (pdfutil-gui.exe) と CLI 版 (pdfutil.exe) を
# 1 つのフォルダ dist/PDFUtil/ にまとめて出力する。
#
#   pyinstaller --noconfirm packaging/windows/pdfutil.spec
#
# Windows はファイル名の大文字小文字を区別しないので、2 つの exe 名は
# 大文字小文字以外で区別すること（PDFUtil.exe と pdfutil.exe は衝突する）。
#
# tkinterdnd2 の D&D ライブラリは同梱の PyInstaller フックで自動的に取り込まれる。

from pathlib import Path

HERE = Path(SPECPATH)
ROOT = HERE.parent.parent

gui_a = Analysis(
    [str(HERE / "launch_gui.py")],
    pathex=[str(ROOT)],
    excludes=["pytest"],
)
cli_a = Analysis(
    [str(HERE / "launch_cli.py")],
    pathex=[str(ROOT)],
    excludes=["pytest", "tkinter", "tkinterdnd2"],
)

gui_exe = EXE(
    PYZ(gui_a.pure),
    gui_a.scripts,
    exclude_binaries=True,
    name="pdfutil-gui",
    console=False,  # GUI なので黒い画面を出さない
    upx=False,
)
cli_exe = EXE(
    PYZ(cli_a.pure),
    cli_a.scripts,
    exclude_binaries=True,
    name="pdfutil",
    console=True,
    upx=False,
)

coll = COLLECT(
    gui_exe,
    gui_a.binaries,
    gui_a.datas,
    cli_exe,
    cli_a.binaries,
    cli_a.datas,
    upx=False,
    name="PDFUtil",
)
