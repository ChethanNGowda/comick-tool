$ErrorActionPreference = 'Stop'
$Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path; $StateFile=Join-Path $Root 'data\jobs\processes.json'; $WorkerPython=Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $StateFile)) { Write-Host 'No CatalogDesk process record found.'; exit 0 }
$State=Get-Content $StateFile -Raw | ConvertFrom-Json
foreach ($Entry in @($State.processes | Where-Object { $_.name -eq 'worker' })) {
    $WorkerProc=Get-CimInstance Win32_Process -Filter "ProcessId = $($Entry.pid)" -ErrorAction SilentlyContinue
    $Current=Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue
    $ExpectedWorkerPath=if ($Entry.path) {$Entry.path} else {$WorkerPython}
    if ($WorkerProc -and $Current -and $Current.StartTime.ToUniversalTime().ToString('o') -eq $Entry.started -and $WorkerProc.ExecutablePath -eq $ExpectedWorkerPath -and $WorkerProc.CommandLine -like '*app.jobs.worker*') {
        New-Item -ItemType File -Force -Path (Join-Path $Root 'data\jobs\worker.stop') | Out-Null
        Write-Host 'Waiting for the worker to finish its current operation...' -ForegroundColor Yellow
        for ($Wait=0; $Wait -lt 120 -and (Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue); $Wait++) { Start-Sleep -Seconds 1 }
        if (Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue) { throw 'Worker is still active after two minutes. Backend and frontend remain running; retry stop.ps1 after the current task finishes.' }
        Write-Host 'Stopped CatalogDesk worker gracefully.'
    } elseif ($WorkerProc) { Write-Host "Skipping PID $($Entry.pid): process identity changed." -ForegroundColor Yellow }
}
foreach ($Entry in @($State.processes | Where-Object { $_.name -ne 'worker' })) {
    $Proc=Get-CimInstance Win32_Process -Filter "ProcessId = $($Entry.pid)" -ErrorAction SilentlyContinue
    if (-not $Proc) { continue }
    $Current=Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue
    if (-not $Current -or $Current.StartTime.ToUniversalTime().ToString('o') -ne $Entry.started -or $Proc.ExecutablePath -ne $Entry.path) { Write-Host "Skipping PID $($Entry.pid): process identity changed." -ForegroundColor Yellow; continue }
    if ($Entry.name -eq 'frontend' -and $Proc.CommandLine -notlike "*$Root\frontend\node_modules\next\dist\*") { Write-Host "Skipping PID $($Entry.pid): command does not match CatalogDesk." -ForegroundColor Yellow; continue }
    if ($Entry.name -eq 'backend' -and $Proc.CommandLine -notlike '*uvicorn app.main:app*') { Write-Host "Skipping PID $($Entry.pid): command does not match CatalogDesk." -ForegroundColor Yellow; continue }
    Stop-Process -Id $Entry.pid -Force; Write-Host "Stopped CatalogDesk $($Entry.name)."
}
Remove-Item -LiteralPath $StateFile -Force
