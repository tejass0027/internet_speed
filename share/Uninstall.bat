@echo off
setlocal

taskkill /F /IM InternetSpeed.exe >nul 2>&1

set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
del "%STARTUP%\InternetSpeed.lnk" >nul 2>&1

rmdir /S /Q "%LOCALAPPDATA%\InternetSpeed" >nul 2>&1

echo Uninstalled.
pause
