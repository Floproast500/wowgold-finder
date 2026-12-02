@echo off
setlocal
title WoW Gold Finder
cd /d "%~dp0"
rem Windows launcher. Uses the bundled Python if present, otherwise an installed Python 3.9+.
rem On Linux use WoWGold.sh instead.
if exist "%~dp0python\python.exe" (
  "%~dp0python\python.exe" "%~dp0run.py" %*
  goto done
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0run.py" %*
  goto done
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0run.py" %*
  goto done
)
echo.
echo Python was not found.
echo  - On Windows: download the WoWGold-Finder windows-x64 zip, which includes Python,
echo    or install Python 3.9+ from https://www.python.org/downloads/
echo  - On Linux: run WoWGold.sh instead of this file.
echo.
pause
exit /b 1
:done
if errorlevel 1 (
  echo.
  echo WoW Gold Finder stopped with an error - see the messages above.
  pause
)
