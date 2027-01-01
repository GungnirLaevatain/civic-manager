@echo off
setlocal
chcp 65001 >nul

if defined CM_PY goto run_custom

where py >nul 2>nul
if not errorlevel 1 goto run_py
where python >nul 2>nul
if not errorlevel 1 goto run_python

echo Python 3 was not found. Install Python 3 or set CM_PY to python.exe.
pause
exit /b 1

:run_custom
"%CM_PY%" "%~dp0generate_civic_manager.py" %*
goto done

:run_py
py -3 "%~dp0generate_civic_manager.py" %*
goto done

:run_python
python "%~dp0generate_civic_manager.py" %*

:done
if errorlevel 1 (
  echo.
  echo Generation or validation failed. Read the messages above.
  pause
  exit /b 1
)
echo.
echo Regeneration and static validation completed.
pause
exit /b 0
