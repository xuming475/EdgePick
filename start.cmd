@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" main.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Check Python 3.11+ and run: %PYTHON% -m pip install -r requirements.txt
  pause
)
popd
exit /b %RC%
