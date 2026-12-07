@echo off
title Telegram Salary Tracker Bot
echo ========================================================
echo           Telegram Salary Tracker Bot Runner
echo ========================================================
echo.

cd /d "%~dp0"

if not exist .env (
    echo [!] .env file not found. Creating from .env.example...
    copy .env.example .env
    echo Please edit .env and insert your TELEGRAM_BOT_TOKEN.
    notepad .env
    pause
    exit /b
)

echo Starting Bot...
python bot.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Bot stopped with an error code %ERRORLEVEL%.
    pause
)

