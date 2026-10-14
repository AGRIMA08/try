Write-Host "========================================================" -ForegroundColor Cyan
Write-Host " Pushing TeamDeploy Cloud MVP to GitHub: AGRIMA08/try" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host ""

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Git is not installed on your system or not in PATH." -ForegroundColor Red
    Write-Host "To install Git via Windows Package Manager, run:" -ForegroundColor Yellow
    Write-Host "  winget install --id Git.Git -e" -ForegroundColor White
    Write-Host "Or download from https://git-scm.com/download/win" -ForegroundColor Yellow
    Write-Host ""
    Read-Host "Press Enter to exit..."
    exit 1
}

Write-Host "[1/3] Staging all files..." -ForegroundColor Gray
git add .

Write-Host "[2/3] Creating commit..." -ForegroundColor Gray
git commit -m "feat: complete TeamDeploy cloud MVP with dashboard, k8s manifests, and build worker"

Write-Host "[3/3] Pushing to main branch..." -ForegroundColor Gray
git branch -M main
git push -u origin main

Write-Host ""
Write-Host "Push complete! Check: https://github.com/AGRIMA08/try" -ForegroundColor Green
Read-Host "Press Enter to exit..."
