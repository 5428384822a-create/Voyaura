@echo off
cd /d "%~dp0"
api\.venv\Scripts\python.exe scripts\r2_runtime.py stop
pause
