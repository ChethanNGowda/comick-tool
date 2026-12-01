param([Parameter(Mandatory=$true)][string]$Backup,[switch]$Apply)
$ErrorActionPreference='Stop'; $Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python=Join-Path $Root 'backend\.venv\Scripts\python.exe'; if (-not (Test-Path $Python)) { throw 'Backend environment missing. Run setup.ps1 first.' }
if (-not [System.IO.Path]::IsPathRooted($Backup)) { $Backup=Join-Path (Join-Path $Root 'data\backups') $Backup }
$Backup=(Resolve-Path $Backup).Path
$Allowed=(Resolve-Path (Join-Path $Root 'data\backups')).Path.TrimEnd('\') + '\'
if (-not $Backup.StartsWith($Allowed,[System.StringComparison]::OrdinalIgnoreCase)) { throw 'Restore source must be inside project data\backups.' }
if ($Apply) {
    $StateFile=Join-Path $Root 'data\jobs\processes.json'
    if (Test-Path $StateFile) { $State=Get-Content $StateFile -Raw | ConvertFrom-Json; $Running=@($State.processes | Where-Object { $_.name -in @('backend','worker','frontend') -and (Get-Process -Id $_.pid -ErrorAction SilentlyContinue) }); if ($Running.Count -gt 0) { throw 'Stop CatalogDesk before applying a restore.' } }
}
Push-Location (Join-Path $Root 'backend')
try { $Args=@('-m','scripts.restore_sqlite',$Backup); if ($Apply) { $Args += '--apply' }; & $Python @Args; if ($LASTEXITCODE -ne 0) { throw 'SQLite restore failed validation.' } }
finally { Pop-Location }
