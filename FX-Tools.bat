@echo off
rem FX Tools - Rosetta readback, map scan, AD/DA view (Windows). Needs Python 3 + pyserial.
cd /d "%~dp0"
python -c "import serial" 2>nul || python -m pip install --user pyserial
:menu
echo.
echo FX Tools - FX3U clone (read-only unless you pick 4)
echo   1  Rosetta readback
echo   2  Map scan (PLC in RUN)
echo   3  AD/DA live view
echo   4  DA sweep D132
echo   q  Quit
set /p c=Choose: 
if "%c%"=="1" python tools\rosetta.py readback
if "%c%"=="2" python tools\fxscan.py map --seconds 40
if "%c%"=="3" python tools\fxscan.py adda --seconds 120
if "%c%"=="4" python tools\fxscan.py adda --seconds 48 --sweep-da D132
if /i "%c%"=="q" exit /b
pause
goto menu
