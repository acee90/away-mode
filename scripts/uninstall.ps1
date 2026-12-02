param(
    [switch]$Purge
)

$ErrorActionPreference = "SilentlyContinue"
$InstallBase = Join-Path $env:LOCALAPPDATA "away-mode"
$BinDir = Join-Path $InstallBase "bin"
$ExePath = Join-Path $BinDir "away-mode.exe"
$LegacyCmd = Join-Path $BinDir "away-mode.cmd"
$ConfigDir = Join-Path $env:APPDATA "away-mode"
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"

Write-Host "[1/4] Restoring NORMAL display state and stopping daemon..."
if (Test-Path $ExePath) {
    & $ExePath off | Out-Null
} elseif (Test-Path $LegacyCmd) {
    & $LegacyCmd off | Out-Null
}
Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%away-mode.exe%daemon%' OR CommandLine LIKE '%away_mode.cli daemon%'" | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
}

Write-Host "[2/4] Removing startup entry and PATH..."
Remove-ItemProperty -Path $RunKey -Name "AwayMode"
$UserPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath) {
    $Cleaned = ($UserPath -split ";" | Where-Object { $_ -and ($_ -ne $BinDir) }) -join ";"
    [System.Environment]::SetEnvironmentVariable("Path", $Cleaned, "User")
}

Write-Host "[3/4] Removing installed files..."
if (Test-Path $InstallBase) {
    Remove-Item -Recurse -Force $InstallBase
}

Write-Host "[4/4] Cleaning configuration..."
if ($Purge) {
    if (Test-Path $ConfigDir) {
        Remove-Item -Recurse -Force $ConfigDir
    }
    Write-Host "Removed configuration at $ConfigDir (-Purge)."
} else {
    Write-Host "Kept configuration at $ConfigDir (pass -Purge to remove)."
}

Write-Host "away-mode uninstalled."
