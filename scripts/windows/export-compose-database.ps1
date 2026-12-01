param([string]$Database='catalogdesk')
$ErrorActionPreference='Stop'
$Root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if ($Database -notmatch '^[A-Za-z0-9_-]{1,63}$') { throw 'Database must contain only letters, digits, underscore or hyphen (up to 63 characters).' }
$Docker=Get-Command docker -ErrorAction SilentlyContinue
if (-not $Docker) { throw 'Docker CLI is unavailable. This optional migration helper only applies when an earlier CatalogDesk MongoDB Compose volume exists.' }
Push-Location $Root
$MongoId=$null; $StartedHere=$false; $Stage=$null
try {
    $MongoId=(& docker compose -f docker-compose.mongo-legacy.yml ps --all --quiet mongo | Select-Object -First 1)
    if (-not $MongoId) { throw 'No existing Compose mongo container was found for this project. No container or database was created.' }
    $Busy=(& docker compose -f docker-compose.mongo-legacy.yml ps --status running --quiet api worker frontend 2>$null)
    if ($Busy) { throw 'Stop the old CatalogDesk api, worker and frontend containers first. This script will not interrupt them.' }
    $Running=(& docker inspect --format '{{.State.Running}}' $MongoId).Trim()
    if ($Running -ne 'true') { & docker start $MongoId | Out-Null; if ($LASTEXITCODE -ne 0) { throw 'Could not start the existing Mongo container.' }; $StartedHere=$true }
    $Ready=$false
    for ($i=0; $i -lt 30; $i++) {
        $Ping=(& docker exec $MongoId mongosh --quiet --eval "db.adminCommand('ping').ok" 2>$null)
        if ($LASTEXITCODE -eq 0 -and ([string]$Ping).Trim() -eq '1') { $Ready=$true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $Ready) { throw 'The existing Mongo container did not become ready. Its volume was not changed.' }
    $Image=(& docker inspect --format '{{.Config.Image}}' $MongoId).Trim()
    $Stage=Join-Path $Root ("data\temp\compose-export-" + [guid]::NewGuid().ToString('N'))
    $DumpFolder=Join-Path $Stage 'database'; New-Item -ItemType Directory -Force -Path $DumpFolder,(Join-Path $Stage 'storage') | Out-Null
    & docker run --rm --network "container:$MongoId" --mount "type=bind,source=$Stage,destination=/backup" $Image mongodump --uri 'mongodb://127.0.0.1:27017' --db $Database --out /backup/database
    if ($LASTEXITCODE -ne 0) { throw "mongodump failed in the existing Compose Mongo image '$Image'. The source volume remains unchanged." }
    if (-not (Test-Path (Join-Path $DumpFolder $Database))) { throw 'The dump did not contain the requested database. No migration archive was created.' }
    Copy-Item (Join-Path $Root '.env.example') (Join-Path $Stage '.env.example')
    $Manifest=[ordered]@{application='CatalogDesk';version='0.1.0';created_at=(Get-Date).ToUniversalTime().ToString('o');database=$Database;format='mongodump';source='existing optional Docker Compose Mongo volume';includes=@('MongoDB logical dump','empty local-storage directory','configuration template');secrets_included=$false}
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $Stage 'manifest.json')
    $Archive=Join-Path $Root ("data\backups\catalogdesk-compose-$((Get-Date).ToString('yyyyMMdd-HHmmss')).zip")
    New-Item -ItemType Directory -Force -Path (Split-Path $Archive) | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory($Stage,$Archive,[System.IO.Compression.CompressionLevel]::Optimal,$false)
    Write-Host "Existing Compose database exported without changing its volume: $Archive" -ForegroundColor Green
    Write-Host 'This legacy BSON dump is preserved only; convert the old collections with mongoexport --jsonArray, then import JSON with backend/scripts/import_mongo_export.py.'
} finally {
    if ($Stage -and (Test-Path $Stage)) { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue }
    if ($StartedHere -and $MongoId) { & docker stop $MongoId | Out-Null }
    Pop-Location
}
