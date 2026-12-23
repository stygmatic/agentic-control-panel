@echo off
rem Real-world test using your real Claude Code login (a few cents). Runs in a throwaway copy. Results: .jarvis\realtest.txt
cd /d "%~dp0"
if not exist .jarvis mkdir .jarvis
set OUT=.jarvis\realtest.txt
echo Jarvis real test started %DATE% %TIME% > %OUT%
py -3 --version >nul 2>&1
if %errorlevel%==0 (
  py -3 scripts\realtest.py >> %OUT% 2>&1
  goto done
)
python --version >nul 2>&1
if %errorlevel%==0 (
  python scripts\realtest.py >> %OUT% 2>&1
  goto done
)
echo NO WORKING PYTHON 3 FOUND >> %OUT%
:done
echo REAL TEST FINISHED %DATE% %TIME% >> %OUT%
