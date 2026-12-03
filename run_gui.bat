@echo off
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe focusfence.py gui
) else (
  py -3 focusfence.py gui
)
if errorlevel 1 (
  echo.
  echo FocusFence closed with an error. Please send the traceback if you need help.
  pause
)
