@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title DeadAir

rem ---------- 1. Find a 64-bit Python 3.10 to 3.14 ----------
for %%V in (3.12 3.13 3.14 3.11 3.10) do if not defined PY (py -%%V -c "1" >nul 2>&1 && set "PY=py -%%V")
if defined PY goto havepy
python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto havepy
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" "C:\Python312\python.exe" "C:\Python313\python.exe" "C:\Python314\python.exe" "C:\Python311\python.exe" "C:\Python310\python.exe" "C:\Program Files\Python313\python.exe" "C:\Program Files\Python312\python.exe") do call :try "%%~P"
if defined PY goto havepy

rem ---------- 2. No good Python: install Python 3.13 for this user ----------
echo.
echo   DeadAir needs Python 3.10 to 3.14. No good Python was found.
echo   Downloading Python 3.13 (about 30 MB, once)...
set "PYURL=https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"
set "PYEXE=%TEMP%\deadair-python-setup.exe"
if exist "%PYEXE%" del "%PYEXE%" >nul 2>&1
where curl >nul 2>&1
if not errorlevel 1 (
  curl -L --fail --silent --show-error -o "%PYEXE%" "%PYURL%"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -Uri '%PYURL%' -OutFile '%PYEXE%' } catch { exit 1 }"
)
if not exist "%PYEXE%" goto pyfailed
echo   Installing Python 3.13 for this Windows user (no admin needed)...
"%PYEXE%" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Shortcuts=0
del "%PYEXE%" >nul 2>&1
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "C:\Python313\python.exe" "C:\Program Files\Python313\python.exe") do call :try "%%~P"
if defined PY goto havepy
:pyfailed
echo.
echo   Python could not be installed automatically.
echo   Check your internet connection, or install Python 3.13 by hand from
echo   https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo   Then open start.bat again.
pause
exit /b 1

:try
if defined PY exit /b 0
if not exist "%~1" exit /b 0
"%~1" -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=%~1"
exit /b 0

rem ---------- 3. Check the venv ----------
:havepy
echo   Using Python: %PY%
if not exist venv\Scripts\python.exe goto fresh
venv\Scripts\python.exe -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1
if not errorlevel 1 goto checkready
echo   Removing an old venv that uses an unsupported Python version...
rmdir /s /q venv
goto fresh

:checkready
if exist venv\ready.txt goto run

:fresh
echo.
echo   Setting up DeadAir. This happens once and takes a few minutes.
echo.
if not exist venv\Scripts\python.exe (
  %PY% -m venv venv
  if errorlevel 1 goto setfailed
)
venv\Scripts\python.exe -m pip install --upgrade pip -q
venv\Scripts\python.exe -m pip install --prefer-binary -r requirements.txt
if errorlevel 1 goto setfailed
rem Deno is optional (needed only for YouTube links). Do not stop setup if it fails.
echo   Installing the Deno helper (optional)...
venv\Scripts\python.exe -m pip install -q --prefer-binary deno >nul 2>&1
echo ok> venv\ready.txt
goto go

:setfailed
echo.
echo   Setup didn't finish. Check your internet connection and open start.bat again.
pause
exit /b 1

:run
echo   Checking for link-downloader updates...
venv\Scripts\python.exe -m pip install -q -U --disable-pip-version-check "yt-dlp[default]" >nul 2>&1
if not exist venv\Scripts\deno.exe venv\Scripts\python.exe -m pip install -q --prefer-binary deno >nul 2>&1

:go
venv\Scripts\python.exe app.py
pause
