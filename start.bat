@echo off
setlocal
cd /d "%~dp0"
title DeadAir
set "PY="
for %%V in (3.12 3.13 3.14 3.11 3.10) do if not defined PY (py -%%V -c "1" >nul 2>&1 && set "PY=py -%%V")
if defined PY goto havepy
python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
:havepy
if defined PY goto checkvenv
echo.
echo   DeadAir needs Python 3.10 to 3.14 (64-bit).
echo   Python 3.15 and newer do not work yet.
echo   Install Python 3.12 from https://www.python.org/downloads/
echo   Tick "Add python.exe to PATH" in the installer, then open start.bat again.
pause
exit /b 1
:checkvenv
if not exist venv\Scripts\python.exe goto fresh
venv\Scripts\python.exe -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1
if not errorlevel 1 goto checkready
echo   Removing an old venv that uses an unsupported Python version...
rmdir /s /q venv
:fresh
if exist venv\ready.txt goto run
echo.
echo   Setting up DeadAir. This happens once and takes a few minutes.
echo.
%PY% -m venv venv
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
:checkready
if exist venv\ready.txt goto run
echo.
echo   Setting up DeadAir. This happens once and takes a few minutes.
echo.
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
