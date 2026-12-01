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
    $ExpectedPath=if ($Entry.path) {$Entry.path} elseif ($Entry.name -eq 'backend') {$WorkerPython} else {$null}
    if (-not $Current -or $Current.StartTime.ToUniversalTime().ToString('o') -ne $Entry.started -or ($ExpectedPath -and $Proc.ExecutablePath -ne $ExpectedPath)) { Write-Host "Skipping PID $($Entry.pid): process identity changed." -ForegroundColor Yellow; continue }
    if ($Entry.name -eq 'frontend' -and $Proc.CommandLine -notlike "*$Root\frontend\node_modules\next\dist\*") { Write-Host "Skipping PID $($Entry.pid): command does not match CatalogDesk." -ForegroundColor Yellow; continue }
    if ($Entry.name -eq 'backend' -and $Proc.CommandLine -notlike '*uvicorn app.main:app*') { Write-Host "Skipping PID $($Entry.pid): command does not match CatalogDesk." -ForegroundColor Yellow; continue }
    if ($Entry.name -eq 'backend') {
        # Older Windows starts may create a child Python process that owns the
        # listener. Stop it only when it is an exact uvicorn descendant of this
        # verified CatalogDesk launcher and is bound to the configured port.
        $Listener=Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($Listener) {
            $Child=Get-CimInstance Win32_Process -Filter "ProcessId = $($Listener.OwningProcess)" -ErrorAction SilentlyContinue
            if ($Child -and [int]$Child.ParentProcessId -eq [int]$Entry.pid -and $Child.CommandLine -like '*uvicorn app.main:app*--host 127.0.0.1 --port 8000*') {
                Stop-Process -Id $Child.ProcessId -Force
                Write-Host "Stopped verified CatalogDesk backend listener $($Child.ProcessId)."
            } elseif ($Child) { Write-Host "Leaving port 8000 listener PID $($Child.ProcessId) untouched; it is not a verified CatalogDesk child." -ForegroundColor Yellow }
        }
    }
    Stop-Process -Id $Entry.pid -Force; Write-Host "Stopped CatalogDesk $($Entry.name)."
}
Remove-Item -LiteralPath $StateFile -Force
