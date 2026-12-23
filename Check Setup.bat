@echo off
rem Checks what Jarvis needs and tells you what is missing. Installs nothing.
cd /d "%~dp0"
echo.
echo === Jarvis setup check ===
echo.
set MISSING=0
where py >nul 2>&1 && (echo [ok]      Python launcher "py") || (where python >nul 2>&1 && (echo [ok]      python) || (echo [MISSING] Python 3  -^> https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^) & set MISSING=1))
where git >nul 2>&1 && (echo [ok]      git) || (echo [MISSING] Git  -^> https://git-scm.com/download/win  ^(Claude Code on Windows needs it^) & set MISSING=1)
where claude >nul 2>&1 && (echo [ok]      Claude Code) || (echo [MISSING] Claude Code  -^> see https://docs.claude.com/en/docs/claude-code/setup & set MISSING=1)
where codex >nul 2>&1 && (echo [ok]      Codex CLI ^(optional^)) || (echo [skip]    Codex CLI not found ^(optional: only needed for agent:codex tasks^))
where node >nul 2>&1 && (echo [ok]      Node.js ^(only needed if you install Claude Code or Codex via npm^)) || (echo [skip]    Node.js not found ^(fine if you use the native Claude Code installer^))
echo.
if exist "%~dp0CLAUDE.md" (echo [ok]      Vault files present) else (echo [MISSING] CLAUDE.md - this folder is incomplete)
echo.
if "%MISSING%"=="0" (echo Everything required is installed. Double-click "Start Jarvis.bat".) else (echo Install the MISSING items above, then run this check again.)
echo.
pause
