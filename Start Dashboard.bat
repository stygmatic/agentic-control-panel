@echo off
rem Starts the local Jarvis dashboard (bound to 127.0.0.1 only) and opens it in your browser.
cd /d "%~dp0"
py -3 --version >nul 2>&1
if %errorlevel%==0 (
  py -3 scripts\bridge.py --open
  goto done
)
python --version >nul 2>&1
if %errorlevel%==0 (
  python scripts\bridge.py --open
  goto done
)
echo Python 3 was not found. Run "Check Setup.bat" for install steps.
:done
pause
