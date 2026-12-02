@echo off
setlocal
title WoW Gold Finder - Install
cd /d "%~dp0"
rem Installs WoW Gold Finder for this Windows user (no admin rights needed), adds Start menu
rem and desktop shortcuts and an uninstaller, and installs the in-game addon into WoW: Forever.
if not exist "%~dp0python\python.exe" (
  echo This installer needs the Windows package of WoW Gold Finder, which includes Python.
  echo Download WoWGold-Finder-...-windows-installer.zip and unzip it first.
  pause
  exit /b 1
)
"%~dp0python\python.exe" "%~dp0installer\install.py" %*
if errorlevel 1 (
  echo.
  echo The installer stopped with an error - see the messages above.
)
echo.
pause
