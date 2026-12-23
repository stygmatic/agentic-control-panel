@echo off
title Restart autopilot
rem Stops ONLY the autopilot (the pythonw process whose command line mentions autopilot.pyw) and starts it again. Run it only when no task is marked running.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*autopilot.pyw*' } | ForEach-Object { Write-Host ('Stopping autopilot process ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force }"
timeout /t 2 >nul
start "" pythonw "%~dp0autopilot.pyw" || start "" py -3 "%~dp0autopilot.pyw"
echo Autopilot restarted.
timeout /t 5 >nul
