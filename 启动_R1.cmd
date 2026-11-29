@echo off
chcp 65001 >nul
cd /d "%~dp0"
"api\.venv\Scripts\python.exe" -X utf8 scripts\r1_runtime.py start
if errorlevel 1 pause
