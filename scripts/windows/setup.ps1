param([switch]$SkipDependencyInstall)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$EnvironmentOk = & (Join-Path $PSScriptRoot 'check-environment.ps1')
if (-not $EnvironmentOk) { throw 'Python, Node.js, npm, and Windows are required.' }
$Runtime = Join-Path $Root 'data'
@('database','storage\covers','storage\screenshots','storage\authorised_media','storage\exports','storage\thumbnails','backups','cache','jobs','jobs\staging','jobs\locks','logs','temp','imdb') | ForEach-Object { New-Item -ItemType Directory -Force -Path (Join-Path $Runtime $_) | Out-Null }
$EnvFile = Join-Path $Root '.env'
if (-not (Test-Path $EnvFile)) { Copy-Item (Join-Path $Root '.env.example') $EnvFile; Write-Host 'Created .env from .env.example. Review it before starting.' -ForegroundColor Yellow }
else { Write-Host 'Keeping existing .env unchanged.' }
$VenvDirectory = Join-Path $Root 'backend\.venv'
$VenvPython = Join-Path $VenvDirectory 'Scripts\python.exe'
$BackendRoot = Join-Path $Root 'backend'
$FrontendRoot = Join-Path $Root 'frontend'

# Do not recreate an existing venv: Windows cannot replace python.exe while the
# backend or worker has it loaded. Reuse a healthy environment and keep its
# packages untouched while CatalogDesk processes are running.
if (Test-Path $VenvPython) {
    & $VenvPython --version *> $null
    $VenvCheckExit = $LASTEXITCODE
    if ($VenvCheckExit -ne 0) {
        $ProjectProcesses = @(Get-CimInstance Win32_Process | Where-Object {
            $_.Name -in @('python.exe', 'node.exe') -and $_.CommandLine -and
            (($_.CommandLine.IndexOf($BackendRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
             ($_.CommandLine.IndexOf($FrontendRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0))
        })
        if ($ProjectProcesses.Count -gt 0) {
            throw 'The existing Python environment cannot run and CatalogDesk processes are using the project. Stop CatalogDesk with .\scripts\windows\stop.ps1, then rerun setup.ps1.'
        }
        $RecoveryPath = "$VenvDirectory.recovery-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        Move-Item -LiteralPath $VenvDirectory -Destination $RecoveryPath
        Write-Host "Preserved the unusable environment at $RecoveryPath" -ForegroundColor Yellow
    }
    else {
        Write-Host 'Reusing the existing Python environment.' -ForegroundColor DarkGray
    }
}
if (-not (Test-Path $VenvPython)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $VenvDirectory }
    else { & python -m venv $VenvDirectory }
    if ($LASTEXITCODE -ne 0) { throw 'Python virtual environment creation failed. Check that Python can write to the project folder.' }
}

$ProjectProcesses = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -in @('python.exe', 'node.exe') -and $_.CommandLine -and
    (($_.CommandLine.IndexOf($BackendRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
     ($_.CommandLine.IndexOf($FrontendRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0))
})
if (-not $SkipDependencyInstall -and $ProjectProcesses.Count -eq 0) {
    & $VenvPython -m pip install -r (Join-Path $Root 'backend\requirements-dev.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed.' }
    Push-Location $FrontendRoot
    try { & npm ci; if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' } } finally { Pop-Location }
}
elseif (-not $SkipDependencyInstall) {
    Write-Host 'CatalogDesk processes are using the local environment; leaving Python and Node dependencies unchanged. Stop CatalogDesk and rerun setup.ps1 to install dependency updates.' -ForegroundColor Yellow
}
if (-not $SkipDependencyInstall) {
    Push-Location (Join-Path $Root 'backend')
    try { & $VenvPython -c "from app.core.config import get_settings; get_settings()"; if ($LASTEXITCODE -ne 0) { throw 'Local configuration validation failed. Review .env without sharing its contents.' } }
    finally { Pop-Location }
}
Write-Host 'Setup finished. Review .env and start with scripts\windows\start.ps1.' -ForegroundColor Green
