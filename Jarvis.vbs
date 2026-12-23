' Starts Jarvis with no console window and opens it as an app window.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
sh.Run "cmd /c (py -3 scripts\bridge.py --open || python scripts\bridge.py --open) > .jarvis\bridge.log 2>&1", 0, False
