@echo off
rem Run the program (creates a virtual environment on first run)
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || exit /b 1
  .venv\Scripts\python -m pip install -r requirements.txt || exit /b 1
)
start "" .venv\Scripts\pythonw run.py
