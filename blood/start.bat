@echo off
rem Start the Blood version of DeadAir (cut the dead air out of a video).
rem Usage: start.bat video.mp4 [--shape 9:16^|1:1^|16:9] [--style NAME] [--gap S] [--max-len S] [--out DIR]
rem You can also drag a video file onto this file.
setlocal
cd /d "%~dp0"

where blood >nul 2>nul
if errorlevel 1 (
  if exist "%LOCALAPPDATA%\Programs\Blood\bin\blood.exe" set "PATH=%LOCALAPPDATA%\Programs\Blood\bin;%PATH%"
)
where blood >nul 2>nul
if errorlevel 1 (
  echo Blood 0.0.29 is not installed.
  echo Install it with PowerShell:
  echo   powershell -File https://raw.githubusercontent.com/anomalyco/blood/HEAD/tools/install/install.ps1
  echo Blood on Windows also needs Clang 16+, lld-link, MSVC Build Tools and the Windows SDK.
  pause
  exit /b 1
)

if "%~1"=="" (
  echo Usage: start.bat video.mp4 [--shape 9:16^|1:1^|16:9] [--style NAME] [--gap S] [--max-len S] [--out DIR]
  echo Or drag a video file onto start.bat.
  pause
  exit /b 0
)

if not exist bdead.exe (
  echo Getting the deadair_core library ^(needs internet the first time^)...
  blood pkg fetch
  blood build
  if errorlevel 1 (
    echo The build failed. Check that Clang, lld-link, MSVC Build Tools and the Windows SDK are installed.
    pause
    exit /b 1
  )
)

bdead.exe %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" pause
endlocal & exit /b %RC%
