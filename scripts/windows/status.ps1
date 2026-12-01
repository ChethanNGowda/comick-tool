$ErrorActionPreference='Continue'
$Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$StateFile=Join-Path $Root 'data\jobs\processes.json'
Write-Host 'CatalogDesk local status'
try { $Result=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; Write-Host "Backend: $($Result.status); database: $($Result.services.database)" } catch { Write-Host 'Backend: stopped or unavailable' -ForegroundColor Yellow }
$State=if (Test-Path $StateFile) { Get-Content $StateFile -Raw | ConvertFrom-Json } else { $null }
foreach ($Name in @('backend','worker','frontend')) {
    $Entry=if ($State) { $State.processes | Where-Object name -eq $Name | Select-Object -First 1 } else { $null }
    $Alive=if ($Entry) { [bool](Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue) } else { $false }
    Write-Host ("{0,-12} {1}" -f $Name, $(if ($Alive) {'running (managed)'} else {'stopped'}))
}
$Db=Join-Path $Root 'data\database\catalogdesk.sqlite3'
if (Test-Path $Db) { Write-Host "SQLite: $Db ($((Get-Item $Db).Length) bytes)" } else { Write-Host 'SQLite: not created yet' }
$Python=Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (Test-Path $Python) { Push-Location (Join-Path $Root 'backend'); try { & $Python -m scripts.local_status } finally { Pop-Location } }
try { $Bytes=(Get-ChildItem (Join-Path $Root 'data\storage') -File -Recurse -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum; Write-Host "Storage bytes: $Bytes" } catch {}
$Latest=Get-ChildItem (Join-Path $Root 'data\backups') -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
Write-Host ("Latest backup: {0}" -f $(if ($Latest) {$Latest.Name} else {'none'}))
