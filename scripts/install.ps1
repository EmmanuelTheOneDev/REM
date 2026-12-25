# Installs REM: desktop shortcuts + auto-start at Windows login.
$ErrorActionPreference = "Stop"

$project = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path -Parent $python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $python }

$ws = New-Object -ComObject WScript.Shell

function New-Lnk($Path, $Target, $Arguments, $Description) {
    $sc = $ws.CreateShortcut($Path)
    $sc.TargetPath = $Target
    $sc.Arguments = $Arguments
    $sc.WorkingDirectory = $project
    $sc.Description = $Description
    $sc.WindowStyle = 7
    $sc.Save()
}

$startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$desktop = [Environment]::GetFolderPath("Desktop")

New-Lnk (Join-Path $startup "REM.lnk") $pythonw "-m app.main" "REM activity recorder (starts with Windows)"
New-Lnk (Join-Path $desktop "REM.lnk") $pythonw "-m app.main --show" "Open the REM desktop app"

$urlPath = Join-Path $desktop "REM Dashboard.url"
if (Test-Path $urlPath) { Remove-Item $urlPath -Force }

Write-Host "REM installed:"
Write-Host "  Startup : $startup\REM.lnk"
Write-Host "  Desktop : $desktop\REM.lnk"
Write-Host ""
Write-Host "REM starts automatically at login. Double-click the REM desktop shortcut to open the app window."
