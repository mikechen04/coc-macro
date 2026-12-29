# Builds dist/ClashMacro/ClashMacro.exe:  pyinstaller ClashMacro.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(["run.py"], datas=[("cocmacro/web", "cocmacro/web"), *collect_data_files("rapidocr")],
             hiddenimports=["pystray._win32"], excludes=["tkinter", "matplotlib"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="ClashMacro", console=False)
COLLECT(exe, a.binaries, a.datas, name="ClashMacro")
