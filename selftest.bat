@echo off
setlocal
cd /d %~dp0
if exist .venv\Scripts\python.exe (
  set PY=.venv\Scripts\python.exe
) else (
  set PY=python
)
%PY% -m py_compile focusfence.py focusfence_features.py focusfence_polish.py focusfence_visuals.py focusfence_youtube.py focusfence_allowance.py focusfence_theme.py
if errorlevel 1 goto failed
%PY% tests\test_v80_design.py
if errorlevel 1 goto failed
%PY% tests\test_v71_polish.py
if errorlevel 1 goto failed
%PY% tests\test_v72_youtube_evening.py
if errorlevel 1 goto failed
%PY% tests\test_v69_youtube_reflection.py
if errorlevel 1 goto failed
%PY% tests\test_v68_smart_breaks.py
if errorlevel 1 goto failed
%PY% tests\test_time_picker_logic.py
if errorlevel 1 goto failed
%PY% tests\test_time_picker_live.py
if errorlevel 1 goto failed
%PY% tests\test_v65_cat_and_palette.py
if errorlevel 1 goto failed
%PY% tests\test_v63_fixes.py
if errorlevel 1 goto failed
%PY% tests\test_pixel_atlas_v62.py
if errorlevel 1 goto failed
%PY% tests\test_features_v54.py
if errorlevel 1 goto failed
%PY% tests\test_rules.py
if errorlevel 1 goto failed
%PY% tests\test_mini_timer.py
if errorlevel 1 goto failed
%PY% tests\test_audit.py
if errorlevel 1 goto failed
%PY% tests\test_gui_mock.py
if errorlevel 1 goto failed
%PY% tests\test_gui_tray_mock.py
if errorlevel 1 goto failed
%PY% tests\test_studio_ui.py
if errorlevel 1 goto failed
%PY% tests\test_arcade_ui.py
if errorlevel 1 goto failed
%PY% tests\test_polish_v58.py
if errorlevel 1 goto failed
echo.
echo PASS: Static and isolated logic checks passed.
echo NOTE: Actual Windows GUI, browser actions, and overlays still require hands-on testing.
pause
exit /b 0
:failed
echo FAIL: One or more tests failed.
pause
exit /b 1
