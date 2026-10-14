@echo off
echo ========================================================
echo  Pushing TeamDeploy Cloud MVP to GitHub: AGRIMA08/try
echo ========================================================
echo.

where git >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Git is not installed or not in PATH.
    echo Please install Git from https://git-scm.com/download/win
    echo or run: winget install --id Git.Git -e
    echo.
    pause
    exit /b 1
)

echo [1/3] Staging all MVP files...
git add .

echo [2/3] Creating commit...
git commit -m "feat: complete TeamDeploy cloud MVP with dashboard, k8s manifests, and build worker"

echo [3/3] Pushing to remote main branch...
git branch -M main
git push -u origin main

echo.
echo ========================================================
echo  Push complete! Verify at: https://github.com/AGRIMA08/try
echo ========================================================
pause
