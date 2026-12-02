@echo off
rem Installs (or upgrades) WorkStation for you: no admin needed. Add -Uninstall to remove it.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 pause
