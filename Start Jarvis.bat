@echo off
rem Opens Claude Code inside the Jarvis vault. Skills, hooks and settings load from this folder.
cd /d "%~dp0"
where claude >nul 2>&1
if errorlevel 1 (
  echo Claude Code is not installed or not on PATH.
  echo Run "Check Setup.bat" for install steps.
  pause
  exit /b 1
)
claude
