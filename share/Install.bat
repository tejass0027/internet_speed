@echo off
setlocal

set "INSTALL_DIR=%LOCALAPPDATA%\InternetSpeed"
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
copy /Y "%~dp0InternetSpeed.exe" "%INSTALL_DIR%\InternetSpeed.exe" >nul

taskkill /F /IM InternetSpeed.exe >nul 2>&1

set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%STARTUP%\InternetSpeed.lnk'); $s.TargetPath='%INSTALL_DIR%\InternetSpeed.exe'; $s.WorkingDirectory='%INSTALL_DIR%'; $s.Description='Internet speed hotkey (Ctrl+Alt+I)'; $s.Save()"

start "" "%INSTALL_DIR%\InternetSpeed.exe"

echo.
echo Installed. Internet Speed now starts automatically when you log in.
echo.
echo   Ctrl+Alt+I         Quick speed check (~10-15s)
echo   Ctrl+Alt+Shift+I   Full precise test (~1-2 min)
echo.
pause
