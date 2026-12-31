@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if not exist ".venv\Scripts\python.exe" (
  echo Setting up for first use...
  %PY% -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
".venv\Scripts\python.exe" run.py %*
pause
exit /b
:fail
echo.
echo Setup failed. Install Python 3.10 or newer from python.org, tick "Add python.exe to PATH", and try again.
pause
exit /b 1
