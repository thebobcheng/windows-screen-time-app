@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py breaks-on
) else (
  python focusfence.py breaks-on
)
pause
