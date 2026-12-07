@echo off
title Salary Tracker - 24/7 Windows Autostart Setup
cd /d "%~dp0"

echo ========================================================
echo       Salary Tracker Bot - 24/7 Autostart Manager
echo ========================================================
echo.
echo Choose an option:
echo [1] Enable 24/7 Autostart (Starts silently whenever Windows boots)
echo [2] Disable Autostart
echo [3] Start bot right now in the background (hidden)
echo [4] Stop bot background process
echo.

set /p choice="Enter option (1-4): "

set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_FOLDER%\TelegramSalaryTracker.lnk"
set "VBS_PATH=%~dp0start_background.vbs"

if "%choice%"=="1" (
    echo.
    echo Creating startup shortcut in: %STARTUP_FOLDER%
    powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%SHORTCUT_PATH%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%VBS_PATH%\"'; $s.WorkingDirectory = '%~dp0'; $s.Save()"
    echo.
    echo [OK] 24/7 Autostart enabled! The bot will now run in the background every time your computer starts.
    echo.
    set /p startnow="Do you want to start the bot right now? (y/n): "
    if /i "%startnow%"=="y" (
        wscript "%VBS_PATH%"
        echo [OK] Bot is now running silently in the background!
    )
    pause
    exit /b
)

if "%choice%"=="2" (
    echo.
    if exist "%SHORTCUT_PATH%" (
        del "%SHORTCUT_PATH%"
        echo [OK] Autostart shortcut removed successfully.
    ) else (
        echo [!] Autostart shortcut was not found.
    )
    pause
    exit /b
)

if "%choice%"=="3" (
    echo.
    echo Starting bot in hidden background mode...
    wscript "%VBS_PATH%"
    echo [OK] Bot started in the background!
    pause
    exit /b
)

if "%choice%"=="4" (
    call stop_bot.bat
    exit /b
)

echo Invalid choice.
pause
