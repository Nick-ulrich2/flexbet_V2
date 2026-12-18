$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$FrontendDir = Join-Path $RepoRoot "frontend"
$NextBuildDir = Join-Path $FrontendDir ".next"

if (-not (Test-Path $VenvPython)) {
    throw "Environnement Python introuvable : $VenvPython"
}

$env:PATH = "C:\Program Files\nodejs;" + $env:PATH

if (-not (Test-Path $NextBuildDir)) {
    Write-Host "[KoraIQ] Compilation Next.js introuvable — lancement de npm.cmd run build..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) {
            throw "Echec du build frontend."
        }
    } finally {
        Pop-Location
    }
}

Write-Host "[KoraIQ] Démarrage Backend FastAPI (http://127.0.0.1:8000)..." -ForegroundColor Green
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "Set-Location '$RepoRoot'; & '$VenvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
)

Write-Host "[KoraIQ] Démarrage Frontend KoraIQ (http://localhost:3000)..." -ForegroundColor Green
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "`$env:PATH = 'C:\Program Files\nodejs;' + `$env:PATH; Set-Location '$FrontendDir'; npm.cmd run start"
)

Write-Host ""
Write-Host "KoraIQ prêt :" -ForegroundColor White
Write-Host "  - Interface Web : http://localhost:3000"
Write-Host "  - API & Swagger : http://127.0.0.1:8000/docs"
