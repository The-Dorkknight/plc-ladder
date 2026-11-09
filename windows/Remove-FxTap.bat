@echo off
rem Who are yoUSB? - remove the FX Tap virtual COM pair and shortcut (com0com itself stays; remove it in Settings > Apps)
title Remove FX Tap
set "PS=%windir%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%windir%\sysnative\WindowsPowerShell\v1.0\powershell.exe" set "PS=%windir%\sysnative\WindowsPowerShell\v1.0\powershell.exe"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0Remove-FxTap.ps1" %*
echo.
pause
