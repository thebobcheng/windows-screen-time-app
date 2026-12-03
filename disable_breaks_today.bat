@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py disable-breaks-today
) else (
  python focusfence.py disable-breaks-today
)
pause
