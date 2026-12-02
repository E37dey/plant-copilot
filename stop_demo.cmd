@echo off
rem Stops the demo server that listens on port 8600 (only that process).
setlocal
set FOUND=
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"127.0.0.1:8600 .*LISTENING"') do set FOUND=%%p
if not defined FOUND (
  echo No server is listening on port 8600.
  exit /b 0
)
taskkill /PID %FOUND% /F /T
echo Stopped.
