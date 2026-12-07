@echo off
title Salary Tracker Web App
cd /d "%~dp0"
echo Starting Salary Tracker Independent App on http://localhost:8080 ...
start "" "http://localhost:8080"
python web_app.py
pause
