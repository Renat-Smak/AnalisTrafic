@echo off
setlocal
cd /d "%~dp0"
set "traffic_python=runtime\python.exe"
set "traffic_version="
if exist "%traffic_python%" goto start
set "traffic_python=python"
where py.exe >nul 2>nul
if errorlevel 1 goto start
set "traffic_python=py"
set "traffic_version=-3"
:start
if "%~1"=="" (
    "%traffic_python%" %traffic_version% -B app.py --open --port 8765
) else (
    "%traffic_python%" %traffic_version% -B app.py %*
)
if errorlevel 1 pause
