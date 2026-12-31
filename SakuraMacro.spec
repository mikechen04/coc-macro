# Builds dist/SakuraMacro/SakuraMacro.exe:  pyinstaller SakuraMacro.spec
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

# OpenVINO's parts for graphics chips and other model formats are big and not needed
KEEP = "openvino.dll", "intel_cpu_plugin", "onnx_frontend", "tbb"
parts = [(f, to) for f, to in collect_dynamic_libs("openvino") if any(k in f for k in KEEP)]
a = Analysis(["run.py"], datas=[("cocmacro/web", "cocmacro/web"), ("cocmacro/known", "cocmacro/known"), *collect_data_files("rapidocr")],
             binaries=parts, hiddenimports=["pystray._win32", "openvino"],
             excludes=["tkinter", "matplotlib", "openvino_telemetry", "torch", "tensorflow"])
a.binaries = [b for b in a.binaries if "openvino" not in b[0] or b[0].endswith(".pyd") or any(k in b[0] for k in KEEP)]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="SakuraMacro", console=False, icon="cocmacro/web/icon.ico")
COLLECT(exe, a.binaries, a.datas, name="SakuraMacro")
