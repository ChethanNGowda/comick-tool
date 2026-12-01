param()
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Data = Join-Path $Root 'data'; $StateDir = Join-Path $Data 'jobs'; $StateFile = Join-Path $StateDir 'processes.json'; $Logs = Join-Path $Data 'logs'
if (-not (Test-Path (Join-Path $Root '.env'))) { throw 'Project .env is missing. Run scripts\windows\setup.ps1 first.' }
$Python = Join-Path $Root 'backend\.venv\Scripts\python.exe'
$Node = Get-Command node -ErrorAction SilentlyContinue
$Next = Join-Path $Root 'frontend\node_modules\next\dist\bin\next'
if (-not (Test-Path $Python)) { throw 'Backend environment missing. Run scripts\windows\setup.ps1 first.' }
if (-not $Node -or -not (Test-Path $Next)) { throw 'Frontend dependencies missing. Run scripts\windows\setup.ps1 first.' }
New-Item -ItemType Directory -Force -Path $StateDir,$Logs,(Join-Path $Data 'database') | Out-Null
if (Test-Path $StateFile) {
    try {
        $Existing=Get-Content $StateFile -Raw | ConvertFrom-Json
        $Alive=@()
        foreach ($Entry in @($Existing.processes)) {
            $Current=Get-Process -Id $Entry.pid -ErrorAction SilentlyContinue
            $Process=Get-CimInstance Win32_Process -Filter "ProcessId = $($Entry.pid)" -ErrorAction SilentlyContinue
            if (-not $Current -or -not $Process -or -not $Entry.started) { continue }
            $ExpectedPath=if ($Entry.path) {$Entry.path} elseif ($Entry.name -in @('backend','worker')) {$Python} else {$Node.Source}
            $IdentityMatches=$Current.StartTime.ToUniversalTime().ToString('o') -eq $Entry.started -and $Process.ExecutablePath -eq $ExpectedPath
            if ($Entry.name -eq 'backend') { $IdentityMatches=$IdentityMatches -and $Process.CommandLine -like '*uvicorn app.main:app*' }
            elseif ($Entry.name -eq 'worker') { $IdentityMatches=$IdentityMatches -and $Process.CommandLine -like '*app.jobs.worker*' }
            elseif ($Entry.name -eq 'frontend') { $IdentityMatches=$IdentityMatches -and $Process.CommandLine -like "*$Root\frontend\node_modules\next\dist\*" }
            else { $IdentityMatches=$false }
            if ($IdentityMatches) { $Alive += $Entry } else { Write-Host "Ignoring stale PID record $($Entry.pid); process identity does not match." -ForegroundColor Yellow }
        }
        if ($Alive.Count -gt 0) { throw 'CatalogDesk already has managed processes. Run status.ps1 or stop.ps1 first.' }
        Remove-Item -LiteralPath $StateFile -Force
    }
    catch { if ($_.Exception.Message -like 'CatalogDesk already*') { throw }; Write-Host 'Ignoring an unreadable stale process record.' -ForegroundColor Yellow }
}
foreach ($Port in @(8000,3000)) { if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "Port $Port is already in use. CatalogDesk will not stop or adopt another process." } }
$Processes = @()
try {
    $Backend = Start-Process -FilePath $Python -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000') -WorkingDirectory (Join-Path $Root 'backend') -RedirectStandardOutput (Join-Path $Logs 'backend.out.log') -RedirectStandardError (Join-Path $Logs 'backend.err.log') -WindowStyle Hidden -PassThru
    $Processes += [pscustomobject]@{name='backend';pid=$Backend.Id;path=$Backend.Path;started=$Backend.StartTime.ToUniversalTime().ToString('o');command='uvicorn app.main:app --host 127.0.0.1 --port 8000'}
    [pscustomobject]@{root=$Root;processes=$Processes} | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 $StateFile
    $Worker = Start-Process -FilePath $Python -ArgumentList @('-m','app.jobs.worker') -WorkingDirectory (Join-Path $Root 'backend') -RedirectStandardOutput (Join-Path $Logs 'worker.out.log') -RedirectStandardError (Join-Path $Logs 'worker.err.log') -WindowStyle Hidden -PassThru
    $Processes += [pscustomobject]@{name='worker';pid=$Worker.Id;path=$Python;started=$Worker.StartTime.ToUniversalTime().ToString('o');command='app.jobs.worker'}
    [pscustomobject]@{root=$Root;processes=$Processes} | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 $StateFile
    $FrontendArgs = '"{0}" dev --hostname 127.0.0.1 --port 3000' -f $Next
    $Frontend = Start-Process -FilePath $Node.Source -ArgumentList $FrontendArgs -WorkingDirectory (Join-Path $Root 'frontend') -RedirectStandardOutput (Join-Path $Logs 'frontend.out.log') -RedirectStandardError (Join-Path $Logs 'frontend.err.log') -WindowStyle Hidden -PassThru
    $Processes += [pscustomobject]@{name='frontend';pid=$Frontend.Id;path=$Frontend.Path;started=$Frontend.StartTime.ToUniversalTime().ToString('o');command=$Next}
    [pscustomobject]@{root=$Root;processes=$Processes} | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 $StateFile
    Write-Host 'Waiting for the SQLite API and local frontend...'
    foreach ($Port in @(8000,3000)) {
        $Ok=$false
        for ($i=0; $i -lt 60; $i++) {
            Start-Sleep -Milliseconds 500
            $Client=[System.Net.Sockets.TcpClient]::new()
            try { $Client.Connect('127.0.0.1',$Port); $Ok=$true; break } catch {} finally { $Client.Dispose() }
        }
        if (-not $Ok) { throw "Service did not listen on 127.0.0.1:$Port. Inspect data\logs." }
    }
    $Health=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 5
    if ($Health.status -ne 'ok' -or $Health.services.database -ne 'sqlite') { throw 'Backend health check did not report a ready SQLite database.' }
    $FrontendListener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 3000 -State Listen | Select-Object -First 1
    if (-not $FrontendListener) { throw 'Frontend did not bind to 127.0.0.1:3000.' }
    $FrontendProcess=Get-Process -Id $FrontendListener.OwningProcess -ErrorAction Stop
    $Processes = @($Processes | Where-Object { $_.name -ne 'frontend' })
    $Processes += [pscustomobject]@{name='frontend';pid=$FrontendProcess.Id;path=$FrontendProcess.Path;started=$FrontendProcess.StartTime.ToUniversalTime().ToString('o');command='Next.js local dev server on 127.0.0.1:3000'}
    [pscustomobject]@{root=$Root;processes=$Processes} | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 $StateFile
    Write-Host 'CatalogDesk is running locally.' -ForegroundColor Green; Write-Host 'Application: http://127.0.0.1:3000'; Write-Host 'Backend:     http://127.0.0.1:8000'; Write-Host 'Database:    data\database\catalogdesk.sqlite3'
} catch {
    foreach ($Proc in $Processes) { Stop-Process -Id $Proc.pid -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $StateFile -Force -ErrorAction SilentlyContinue
    throw
}
