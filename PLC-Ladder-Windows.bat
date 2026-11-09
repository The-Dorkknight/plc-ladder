@echo off
rem Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
rem Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
cd /d "%~dp0"
set PYEXE=
where py >nul 2>nul && set PYEXE=py -3
if not defined PYEXE where python >nul 2>nul && set PYEXE=python
if not defined PYEXE (
  echo Python 3 was not found. Install it from https://www.python.org/downloads/windows/ ^(tick "Add to PATH"^).
  pause
  exit /b 1
)
rem pyserial is only needed to talk to a real PLC; install it once, quietly, if it is missing.
%PYEXE% -c "import serial" >nul 2>nul || (echo Installing pyserial for serial ports... & %PYEXE% -m pip install --user --quiet pyserial)
%PYEXE% ladder_server.py %*
if errorlevel 1 pause
