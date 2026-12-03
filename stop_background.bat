@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py stop-background
) else (
  python focusfence.py stop-background
)
pause
