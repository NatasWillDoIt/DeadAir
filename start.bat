@echo off
setlocal
cd /d "%~dp0"
title DeadAir
if exist venv\ready.txt goto run
echo.
echo   Setting up DeadAir. This happens once and takes a few minutes.
echo.
set "PY="
for %%V in (3.12 3.13 3.11 3.10) do if not defined PY (py -%%V -c "1" >nul 2>&1 && set "PY=py -%%V")
if not defined PY (python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1 && set "PY=python")
if not defined PY (
  echo   Python is missing. Install Python 3.12 from https://www.python.org/downloads/
  echo   Tick "Add python.exe to PATH" in the installer, then open start.bat again.
  pause
  exit /b 1
)
if not exist venv\Scripts\python.exe %PY% -m venv venv
venv\Scripts\python.exe -m pip install --upgrade pip -q
venv\Scripts\python.exe -m pip install --prefer-binary -r requirements.txt
if errorlevel 1 (
  echo.
  echo   Setup didn't finish. Check your internet connection and open start.bat again.
  pause
  exit /b 1
)
echo ok> venv\ready.txt
goto go
:run
echo   Checking for link-downloader updates...
venv\Scripts\python.exe -m pip install -q -U --disable-pip-version-check "yt-dlp[default,deno]" >nul 2>&1
:go
venv\Scripts\python.exe app.py
pause
