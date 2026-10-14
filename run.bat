@echo off
setlocal

set "ROOT_DIR=%~dp0"
set "VENV_PY=%ROOT_DIR%control-plane\.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
    cd /d "%ROOT_DIR%control-plane"
    "%VENV_PY%" run.py
    pause
    exit /b 0
)

echo [!] Virtual environment not found at: %VENV_PY%
pause
