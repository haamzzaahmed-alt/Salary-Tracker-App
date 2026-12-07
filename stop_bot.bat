@echo off
title Stop Telegram Salary Tracker
echo Stopping Salary Tracker Bot background process...

powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*bot.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host 'Successfully terminated bot process PID:' $_.ProcessId }"

echo.
echo If any bot processes were running, they are now stopped.
pause
