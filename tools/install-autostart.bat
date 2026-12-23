@echo off
rem Makes the autopilot start by itself when you sign in to Windows.
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Jarvis Autopilot.lnk'); $s.TargetPath='%~dp0autopilot.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"
echo Done. The autopilot will start when you sign in.
pause
