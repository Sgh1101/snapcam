@echo off
cd /d "%~dp0"
start "" pyw "%~dp0main.py"
if errorlevel 1 (
    py "%~dp0main.py"
)
