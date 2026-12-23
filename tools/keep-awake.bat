@echo off
start "" pythonw "%~dp0keep_awake.pyw" || start "" py -3 "%~dp0keep_awake.pyw"
