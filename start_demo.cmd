@echo off
rem Starts the demo server on this computer and opens it in the browser.
rem Safe to run twice: if the server already answers, it only opens the browser.
rem   start_demo.cmd          start (if needed) and open the browser
rem   start_demo.cmd noopen   start (if needed), do not open the browser
rem Windows' own curl and ping are called by full path: another tool of the same name on PATH
rem (Git ships one) would break the wait below.
setlocal
cd /d "%~dp0"
set URL=http://127.0.0.1:8600
set SYS=%SystemRoot%\System32

"%SYS%\curl.exe" -s -m 3 -o nul %URL%/healthz
if not errorlevel 1 goto ready

if not exist ".venv\Scripts\python.exe" (
  echo The Python environment .venv is missing. See README: pip install -e ".[dev]"
  pause
  exit /b 1
)

echo Starting the server. The first start takes up to a minute...
rem The API key comes from the local .env file, never from this script.
set ANTHROPIC_API_KEY=
set PLANT_TICKER=0
set PLANT_DEMO_CONTROLS=1
set PLANT_CMMS=demo
set PYTHONPATH=src
start "Plant Copilot server" /min cmd /c ".venv\Scripts\python -m plant_copilot web 8600 > data\server.log 2>&1"

set /a TRIES=0
:wait
rem a two-second pause that also works without an interactive console (timeout.exe does not)
"%SYS%\ping.exe" -n 3 127.0.0.1 > nul
"%SYS%\curl.exe" -s -m 3 -o nul %URL%/healthz
if not errorlevel 1 goto ready
set /a TRIES+=1
if %TRIES% lss 60 goto wait
echo The server did not start. Last lines of data\server.log:
powershell -NoProfile -Command "Get-Content data\server.log -Tail 15"
pause
exit /b 1

:ready
echo The server is running: %URL%
if /i "%1"=="noopen" exit /b 0
start "" %URL%
exit /b 0
