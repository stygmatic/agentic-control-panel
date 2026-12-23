@echo off
cd /d "%~dp0.."
py -3 tools\wakeup.py --test
pause
