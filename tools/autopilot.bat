@echo off
rem Double-click to start the autopilot (runs queued tasks and repairs failures). Safe to start more than once only if the first is closed.
start "" pythonw "%~dp0autopilot.pyw" || start "" py -3 "%~dp0autopilot.pyw"
echo Autopilot started. You can close this window.
timeout /t 4 >nul
