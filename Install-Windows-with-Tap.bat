@echo off
rem PLC Ladder - ONE-STEP Windows setup. Double-click me.
rem Installs Python (if missing) + pyserial, installs the com0com virtual serial driver, makes the COM5<->COM6 pair
rem GX Developer and the Tap use, and puts a 'PLC Ladder' shortcut on the desktop. Say Yes to the one admin prompt.
rem Required Notice: Copyright Matthew Armstrong. PolyForm Noncommercial 1.0.0. Work in progress, not yet run on real Windows.
title PLC Ladder - Windows setup
cd /d "%~dp0"
call "windows\Setup-FxTap.bat"
echo.
choice /m "Start PLC Ladder now"
if errorlevel 2 goto :eof
call "%~dp0PLC-Ladder-Windows.bat"
