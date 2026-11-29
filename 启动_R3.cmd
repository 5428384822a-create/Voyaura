@echo off
cd /d "%~dp0"
api\.venv\Scripts\python.exe scripts\r3_runtime.py start --enable-local-model
pause
