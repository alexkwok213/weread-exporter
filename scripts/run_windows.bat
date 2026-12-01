@echo off
setlocal
set "APP_ROOT=%~dp0.."
cd /d "%APP_ROOT%"
set "PYTHONPATH=%CD%\src"
python "%CD%\src\windows_app.py" %*
if errorlevel 1 (
  echo.
  echo Startup failed. Install Python 3.10+ and make sure "python" is on PATH.
  echo You can also run manually: python src\windows_app.py
)
if "%~1"=="" pause
endlocal
