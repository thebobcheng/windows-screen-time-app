@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py safe-mode
) else (
  py -3 focusfence.py safe-mode
)
pause
