@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026

setlocal
set "WIN_DIR=%~dp0"
if "%WIN_DIR:~-1%"=="\" set "WIN_DIR=%WIN_DIR:~0,-1%"
set "START_BAT=%WIN_DIR%\start.bat"
set "ICON_FILE=%WIN_DIR%\comick-tools.ico"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$targets = @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'ComicK Tools')); " ^
  "foreach ($dir in $targets) { " ^
  "  if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }; " ^
  "  $sc = $ws.CreateShortcut((Join-Path $dir 'ComicK Tools.lnk')); " ^
  "  $sc.TargetPath = 'cmd.exe'; " ^
  "  $sc.Arguments = '/c \"\"' + '%START_BAT%' + '\"\"'; " ^
  "  $sc.WorkingDirectory = '%WIN_DIR%'; " ^
  "  $sc.IconLocation = '%ICON_FILE%,0'; " ^
  "  $sc.Description = 'Start ComicK Tools'; " ^
  "  $sc.Save(); " ^
  "}; " ^
  "Write-Host 'Created ComicK Tools shortcuts on Desktop and Start Menu. Right-click -> Pin to taskbar.'"
