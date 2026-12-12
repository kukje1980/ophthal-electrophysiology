@echo off
rem Build a standalone folder: dist\SpecularKR\SpecularKR.exe
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv || exit /b 1
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt || exit /b 1
.venv\Scripts\pyinstaller --noconfirm --windowed --name SpecularKR --hidden-import pyodbc run.py
