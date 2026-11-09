@echo off
rem Who are yoUSB? - FX Tap one-step setup (Python + pyserial + com0com virtual COM pair + desktop shortcut)
title FX Tap setup
set "PS=%windir%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%windir%\sysnative\WindowsPowerShell\v1.0\powershell.exe" set "PS=%windir%\sysnative\WindowsPowerShell\v1.0\powershell.exe"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup-FxTap.ps1" %*
echo.
pause
