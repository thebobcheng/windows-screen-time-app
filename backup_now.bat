@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py backup-now
) else (
  py -3 focusfence.py backup-now
)
pause
