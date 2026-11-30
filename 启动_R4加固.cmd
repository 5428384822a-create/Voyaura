@echo off
cd /d "%~dp0"
api\.venv\Scripts\python.exe scripts\r4_runtime.py start
pause
