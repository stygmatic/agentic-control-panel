@echo off
rem Runs the Jarvis self-test and writes the results to .jarvis\verify.txt. Uses stand-in AI commands: free, no login, touches nothing of yours.
cd /d "%~dp0"
if not exist .jarvis mkdir .jarvis
set OUT=.jarvis\verify.txt
echo Jarvis verify started %DATE% %TIME% > %OUT%
py -3 --version >nul 2>&1
if %errorlevel%==0 (
  py -3 scripts\selftest.py >> %OUT% 2>&1
  goto done
)
python --version >nul 2>&1
if %errorlevel%==0 (
  python scripts\selftest.py >> %OUT% 2>&1
  goto done
)
echo NO WORKING PYTHON 3 FOUND. Install from https://www.python.org/downloads/ and tick "Add python.exe to PATH". >> %OUT%
:done
echo VERIFY FINISHED %DATE% %TIME% >> %OUT%
