#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$RelayUrl = if ($env:AWAY_MODE_RELAY_URL) { $env:AWAY_MODE_RELAY_URL.Trim().TrimEnd('/') } else { "https://away-mode-relay.outshinelee.workers.dev" }
$ReleaseBase = if ($env:AWAY_MODE_RELEASE_BASE_URL) { $env:AWAY_MODE_RELEASE_BASE_URL.Trim().TrimEnd('/') } else { "$RelayUrl/releases/latest" }
$AssetName = "away-mode-windows-x86_64.exe"

$InstallBase = Join-Path $env:LOCALAPPDATA "away-mode"
$BinDir = Join-Path $InstallBase "bin"
$ExePath = Join-Path $BinDir "away-mode.exe"
$ConfigDir = Join-Path $env:APPDATA "away-mode"
$ConfigPath = Join-Path $ConfigDir "config.toml"

$TempDir = Join-Path $env:TEMP ("away-mode-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $TempDir | Out-Null

try {
    $DownloadedExe = Join-Path $TempDir $AssetName
    $SumsPath = Join-Path $TempDir "SHA256SUMS.txt"

    if ($env:AWAY_MODE_BINARY_PATH) {
        if (-not (Test-Path $env:AWAY_MODE_BINARY_PATH)) {
            throw "AWAY_MODE_BINARY_PATH not found: $($env:AWAY_MODE_BINARY_PATH)"
        }
        Write-Host "[1/4] Using local binary at $($env:AWAY_MODE_BINARY_PATH)..."
        Copy-Item -Force -Path $env:AWAY_MODE_BINARY_PATH -Destination $DownloadedExe
    } else {
        Write-Host "[1/4] Downloading $AssetName from $ReleaseBase..."
        Invoke-WebRequest -Uri "$ReleaseBase/$AssetName" -OutFile $DownloadedExe -UseBasicParsing
        try {
            Invoke-WebRequest -Uri "$ReleaseBase/SHA256SUMS.txt" -OutFile $SumsPath -UseBasicParsing
            $MatchLine = Get-Content $SumsPath | Where-Object { $_ -match "^([0-9a-fA-F]{64})\s+\*?$([regex]::Escape($AssetName))$" } | Select-Object -First 1
            if ($MatchLine) {
                $ExpectedHash = ($MatchLine -split "\s+")[0].ToLowerInvariant()
                $ActualHash = (Get-FileHash -Path $DownloadedExe -Algorithm SHA256).Hash.ToLowerInvariant()
                if ($ExpectedHash -ne $ActualHash) {
                    throw "SHA-256 checksum mismatch for ${AssetName}! Expected $ExpectedHash, got $ActualHash"
                }
                Write-Host "Verified SHA-256 checksum ($($ActualHash.Substring(0, 12))...)"
            }
        } catch [System.Net.WebException] {
            Write-Host "NOTE: SHA256SUMS.txt not found at $ReleaseBase; skipping checksum verification." -ForegroundColor Yellow
        }
    }

    Write-Host "[2/4] Installing native binary into $BinDir..."
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

    # Stop any running away-mode daemon (both native Rust .exe and legacy Python daemon)
    Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%away-mode.exe%daemon%' OR CommandLine LIKE '%away_mode.cli daemon%'" -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 300

    Move-Item -Force -Path $DownloadedExe -Destination $ExePath
    $LegacyCmd = Join-Path $BinDir "away-mode.cmd"
    if (Test-Path $LegacyCmd) {
        Remove-Item -Force -Path $LegacyCmd -ErrorAction SilentlyContinue
    }

    @"
@echo off
"%~dp0away-mode.exe" mcp %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "away-mode-mcp.cmd")

    $LegacyRepo = Join-Path $InstallBase "repo"
    if (Test-Path $LegacyRepo) {
        Remove-Item -Recurse -Force $LegacyRepo -ErrorAction SilentlyContinue
    }

    $UserPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
    if (-not $UserPath) { $UserPath = "" }
    if ($UserPath -notlike "*$BinDir*") {
        $NewPath = if ($UserPath) { "$UserPath;$BinDir" } else { $BinDir }
        [System.Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
        $env:Path = "$env:Path;$BinDir"
    }

    Write-Host "[3/4] Initializing configuration..."
    $FirstInstall = -not (Test-Path $ConfigPath)
    & $ExePath init-config
    if ($env:AWAY_MODE_RELAY_URL -and (Test-Path $ConfigPath)) {
        $CfgText = Get-Content -Raw -Encoding UTF8 $ConfigPath
        if ($CfgText -match "(?ms)\[relay\].*?url\s*=") {
            $CfgText = [regex]::Replace($CfgText, '(?ms)(\[relay\][^\[]*?url\s*=\s*)"[^"]*"', "`$1`"$RelayUrl`"")
        } else {
            $CfgText = $CfgText.TrimEnd() + "`r`n`r`n[relay]`r`nurl = `"$RelayUrl`"`r`n"
        }
        Set-Content -Encoding UTF8 -Path $ConfigPath -Value $CfgText
        Write-Host "Configured relay URL: $RelayUrl"
    }

    Write-Host "[4/4] Registering startup & starting away-mode daemon..."
    $RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    $VbsPath = Join-Path $InstallBase "start-daemon.vbs"
    @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "$BinDir"
WshShell.Run """$ExePath"" daemon", 0, False
"@ | Set-Content -Encoding ASCII $VbsPath

    Set-ItemProperty -Path $RunKey -Name "AwayMode" -Value "wscript.exe `"$VbsPath`""

    Start-Process -FilePath $ExePath -ArgumentList "daemon" -WorkingDirectory $BinDir -WindowStyle Hidden

    Start-Sleep -Seconds 2
    $DaemonReady = $false
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:8765/status" -TimeoutSec 2
        $DaemonReady = $true
    } catch {
        $DaemonReady = $false
    }

    $HasVirtual = Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "Virtual|Parsec|Idd|VDD|SudoMaker" }
    Write-Host ""
    if ($DaemonReady) {
        $Ver = (& $ExePath --version 2>$null)
        Write-Host "away-mode installed and running! ($Ver)" -ForegroundColor Green
        Write-Host "Pair device : away-mode pair"
        if ($FirstInstall) {
            Write-Host ""
            Write-Host "Generating initial pairing QR & code..."
            try {
                & $ExePath pair
            } catch {
                Write-Host "Could not generate pairing code automatically. Run 'away-mode pair' later." -ForegroundColor Yellow
            }
        }
    } else {
        Write-Host "away-mode installed, but daemon did not respond on 127.0.0.1:8765." -ForegroundColor Yellow
    }
    if (-not $HasVirtual) {
        Write-Host ""
        Write-Host "NOTE: No virtual display driver detected; using built-in Windows monitor power-off (SC_MONITORPOWER)." -ForegroundColor Yellow
        Write-Host "      (Install Virtual Display Driver only if you need the screen to stay off during active remote mouse/keyboard input.)"
    }
} finally {
    if (Test-Path $TempDir) {
        Remove-Item -Recurse -Force $TempDir -ErrorAction SilentlyContinue
    }
}
