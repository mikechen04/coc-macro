@echo off
rem Runs the macro from source. Needs Python 3.10 or newer from python.org.
cd /d "%~dp0"
if not exist .venv\ok (
  py -3 -m venv .venv || (echo Install Python from python.org first. & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (pause & exit /b 1)
  echo ok> .venv\ok
)
start "" .venv\Scripts\pythonw -m cocmacro
