@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  python -m venv .venv
)
rem Reinstall when requirements.txt changes (e.g. the Qt GUI added PySide6).
fc /b requirements.txt .venv\installed-requirements.txt >nul 2>&1
if errorlevel 1 (
  echo Installing or updating packages, this can take a minute the first time...
  .venv\Scripts\python -m pip install -r requirements.txt && copy /y requirements.txt .venv\installed-requirements.txt >nul
)
start "" .venv\Scripts\pythonw.exe -m ft991a
