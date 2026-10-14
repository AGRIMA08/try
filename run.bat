@echo off
setlocal enabledelayedexpansion

echo ========================================================
echo        Starting TeamDeploy Cloud Platform
echo ========================================================
echo.

set "ROOT_DIR=%~dp0"
set "VENV_PY=%ROOT_DIR%control-plane\.venv\Scripts\python.exe"

REM 1. If pre-configured virtual environment exists, launch immediately
if exist "%VENV_PY%" (
    echo [OK] Prepared Python environment detected!
    echo Starting TeamDeploy Control Plane...
    echo.
    echo ========================================================
    echo  Web Dashboard : http://localhost:8000/
    echo  API Swagger   : http://localhost:8000/docs
    echo ========================================================
    echo.
    start http://localhost:8000/
    cd /d "%ROOT_DIR%control-plane"
    "%VENV_PY%" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
    goto :end
)

REM 2. Check if Docker is available
where docker >nul 2>nul
if %errorlevel% equ 0 (
    echo [OK] Docker detected. Starting full multi-container stack...
    cd /d "%ROOT_DIR%"
    docker compose -f docker-compose.dev.yml up --build
    goto :end
)

REM 3. Fallback to system Python if venv is missing
where python >nul 2>nul
if %errorlevel% equ 0 (
    echo Setting up virtual environment...
    cd /d "%ROOT_DIR%control-plane"
    python -m venv .venv
    call .venv\Scripts\activate.bat
    pip install --quiet fastapi uvicorn sqlalchemy jinja2 pydantic-settings
    start http://localhost:8000/
    python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
    goto :end
)

echo [!] Could not locate Python or Docker.
pause

:end
pause
