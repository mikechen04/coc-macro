# Builds dist/SakuraMacro/SakuraMacro.exe:  pyinstaller SakuraMacro.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(["run.py"], datas=[("cocmacro/web", "cocmacro/web"), ("cocmacro/known", "cocmacro/known"), *collect_data_files("rapidocr")],
             hiddenimports=["pystray._win32"], excludes=["tkinter", "matplotlib"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="SakuraMacro", console=False, icon="cocmacro/web/icon.ico")
COLLECT(exe, a.binaries, a.datas, name="SakuraMacro")
