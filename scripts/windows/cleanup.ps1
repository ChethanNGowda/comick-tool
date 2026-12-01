param([switch]$Apply, [switch]$Report)
$ErrorActionPreference='Stop'
$Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python=Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Backend virtual environment not found. Run scripts\windows\setup.ps1 first.' }
Push-Location (Join-Path $Root 'backend')
try {
    if ($Report) { & $Python -m scripts.cleanup_storage --report }
    elseif ($Apply) { & $Python -m scripts.cleanup_storage }
    else { & $Python -m scripts.cleanup_storage --dry-run }
    if ($LASTEXITCODE -ne 0) { throw 'Storage cleanup command failed.' }
} finally { Pop-Location }
