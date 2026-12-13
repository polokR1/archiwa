@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 "memory\chat.py"
if errorlevel 1 pause
