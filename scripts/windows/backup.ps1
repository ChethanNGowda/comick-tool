param([int]$Keep=10)
$ErrorActionPreference='Stop'; $Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python=Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Backend environment missing. Run setup.ps1 first.' }
Push-Location (Join-Path $Root 'backend')
try { & $Python -m scripts.backup_sqlite --keep $Keep; if ($LASTEXITCODE -ne 0) { throw 'SQLite backup failed validation.' } }
finally { Pop-Location }
