param([switch]$BackendOnly,[switch]$FrontendOnly)
$ErrorActionPreference='Stop'; $Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python=Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not $FrontendOnly) { if (-not (Test-Path $Python)) { throw 'Backend venv missing. Run setup.ps1.' }; Push-Location (Join-Path $Root 'backend'); try { & $Python -m pytest -q -p no:cacheprovider; if ($LASTEXITCODE -ne 0) { throw "Backend tests failed ($LASTEXITCODE)." } } finally { Pop-Location } }
if (-not $BackendOnly) { Push-Location (Join-Path $Root 'frontend'); try { & npm run lint; if ($LASTEXITCODE -ne 0) { throw 'Frontend lint failed.' }; & npm run build; if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' } } finally { Pop-Location } }
Write-Host 'Requested checks passed.' -ForegroundColor Green
