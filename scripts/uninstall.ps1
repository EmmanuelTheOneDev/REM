# Removes REM's desktop shortcuts and auto-start entry.
$ErrorActionPreference = "Stop"

$startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$desktop = [Environment]::GetFolderPath("Desktop")

$targets = @(
    (Join-Path $startup "REM.lnk"),
    (Join-Path $desktop "REM.lnk"),
    (Join-Path $desktop "REM Dashboard.url")
)

foreach ($t in $targets) {
    if (Test-Path $t) {
        Remove-Item $t -Force
        Write-Host "Removed $t"
    }
}

Write-Host "REM uninstalled from startup and desktop. Your recorded data in data\rem.db is untouched."
