@echo off
setlocal
cd /d %~dp0
where py >nul 2>nul
if %errorlevel%==0 (
  set PY=py -3
) else (
  set PY=python
)
%PY% -m venv .venv
if errorlevel 1 goto failed
call .venv\Scripts\activate.bat
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
python focusfence.py init
if errorlevel 1 goto failed
echo.
echo Installed. Run selftest.bat, then run_gui.bat. Browser setup steps are in README.md.
pause
exit /b 0
:failed
echo.
echo ERROR: Installation failed. Check Python and internet connectivity and try again.
pause
exit /b 1
