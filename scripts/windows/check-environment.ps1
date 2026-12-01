param([switch]$Quiet)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Checks = [ordered]@{}
$OsVersion = [System.Environment]::OSVersion.Version
$Checks.WindowsVersion = $OsVersion.ToString()
$Checks.Windows = ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT) -and ($OsVersion.Major -ge 10)
$PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($PythonLauncher) { $PythonVersion = (& py -3 --version 2>$null) } else { $PythonVersion = (& python --version 2>$null) }
$Checks.PythonVersion = [string]$PythonVersion
$PythonMatch = [regex]::Match([string]$PythonVersion, '([0-9]+\.[0-9]+)')
$Checks.Python = $PythonMatch.Success -and ([version]$PythonMatch.Groups[1].Value -ge [version]'3.11')
$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
$NodeVersion = if ($NodeCommand) { (& node --version 2>$null) } else { '' }
$Checks.NodeVersion = [string]$NodeVersion
$NodeMatch = [regex]::Match([string]$NodeVersion, 'v?([0-9]+\.[0-9]+)')
$Checks.Node = $NodeMatch.Success -and ([version]$NodeMatch.Groups[1].Value -ge [version]'20.9')
$Checks.Npm = [bool](Get-Command npm -ErrorAction SilentlyContinue)
$Checks.ProjectEnv = Test-Path (Join-Path $Root '.env')
$Checks.FrontendDependencies = Test-Path (Join-Path $Root 'frontend\node_modules\next')
$Checks.Venv = Test-Path (Join-Path $Root 'backend\.venv\Scripts\python.exe')
$Checks.SQLite = $true # Python's sqlite3 ships in the standard library
if (-not $Quiet) {
    Write-Host "CatalogDesk environment: $Root"
    foreach ($Name in @('WindowsVersion','Windows','PythonVersion','Python','NodeVersion','Node','Npm','SQLite','ProjectEnv','FrontendDependencies','Venv')) {
        $Value = $Checks[$Name]; $Color = if ($Value) { 'Green' } else { 'Yellow' }
        Write-Host ("{0,-24} {1}" -f $Name, $Value) -ForegroundColor $Color
    }
}
return ($Checks.Windows -and $Checks.Python -and $Checks.Node -and $Checks.Npm)
