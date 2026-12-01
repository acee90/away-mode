#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$RepoUrl = if ($env:AWAY_MODE_REPO_URL) { $env:AWAY_MODE_REPO_URL } else { "https://github.com/acee90/away-mode.git" }
$ZipUrl = "https://github.com/acee90/away-mode/archive/refs/heads/main.zip"
$InstallBase = Join-Path $env:LOCALAPPDATA "away-mode"
$RepoDir = Join-Path $InstallBase "repo"
$BinDir = Join-Path $InstallBase "bin"
$ConfigDir = Join-Path $env:APPDATA "away-mode"
$ConfigPath = Join-Path $ConfigDir "config.toml"

Write-Host "[1/5] Checking Python 3..."
function Find-RealPython {
    # 1. Check py launcher
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $exe = (& py -3 -c "import sys; print(sys.executable)" 2>$null)
        if ($exe -and (Test-Path $exe.Trim()) -and ($exe -notlike "*\WindowsApps\*")) {
            $ver = & $exe.Trim() -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($ver -and ([version]$ver -ge [version]"3.10")) { return $exe.Trim() }
        }
    }
    # 2. Check PATH (excluding Microsoft Store WindowsApps stub)
    foreach ($cmd in (Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($cmd.Source -and ($cmd.Source -notlike "*\WindowsApps\*")) {
            $ver = & $cmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($ver -and ([version]$ver -ge [version]"3.10")) { return $cmd.Source }
        }
    }
    # 3. Check standard Python install directories
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
        "$env:ProgramFiles\Python3*\python.exe"
    )
    foreach ($pattern in $candidates) {
        foreach ($p in (Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)) {
            $ver = & $p.FullName -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($ver -and ([version]$ver -ge [version]"3.10")) { return $p.FullName }
        }
    }
    return $null
}

$PythonExe = Find-RealPython
if (-not $PythonExe) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "Installing Python 3.12 via winget..."
        winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements | Out-Null
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
        $PythonExe = Find-RealPython
    }
}
if (-not $PythonExe) {
    throw "Python 3.10+ is required. Please install Python from https://www.python.org/ and re-run."
}
Write-Host "Using Python: $PythonExe"
$PythonwCandidate = Join-Path (Split-Path $PythonExe) "pythonw.exe"
$PythonwExe = if (Test-Path $PythonwCandidate) { $PythonwCandidate } else { $PythonExe }

Write-Host "[2/5] Fetching away-mode..."
New-Item -ItemType Directory -Force -Path $InstallBase | Out-Null
if (Get-Command git -ErrorAction SilentlyContinue) {
    if (Test-Path (Join-Path $RepoDir ".git")) {
        git -C $RepoDir pull --ff-only
    } else {
        if (Test-Path $RepoDir) { Remove-Item -Recurse -Force $RepoDir }
        git clone --depth 1 $RepoUrl $RepoDir
    }
} else {
    $ZipPath = Join-Path $InstallBase "main.zip"
    $ExtractDir = Join-Path $InstallBase "extract"
    Invoke-WebRequest -Uri $ZipUrl -OutFile $ZipPath -UseBasicParsing
    if (Test-Path $ExtractDir) { Remove-Item -Recurse -Force $ExtractDir }
    Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir -Force
    Remove-Item -Force $ZipPath
    if (Test-Path $RepoDir) { Remove-Item -Recurse -Force $RepoDir }
    $ExtractedRoot = Get-ChildItem -Directory $ExtractDir | Select-Object -First 1
    Move-Item $ExtractedRoot.FullName $RepoDir
    Remove-Item -Recurse -Force $ExtractDir
}

Write-Host "[3/5] Installing launchers & PATH..."
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$SrcPath = Join-Path $RepoDir "src"

@"
@echo off
set "PYTHONPATH=$SrcPath;%PYTHONPATH%"
"$PythonExe" -m away_mode.cli %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "away-mode.cmd")

@"
@echo off
set "PYTHONPATH=$SrcPath;%PYTHONPATH%"
"$PythonExe" -m away_mode.mcp_server %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "away-mode-mcp.cmd")

$UserPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if ($UserPath -notlike "*$BinDir*") {
    $NewPath = if ($UserPath) { "$UserPath;$BinDir" } else { $BinDir }
    [System.Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
    $env:Path = "$env:Path;$BinDir"
}

Write-Host "[4/5] Initializing configuration..."
$FirstInstall = -not (Test-Path $ConfigPath)
& (Join-Path $BinDir "away-mode.cmd") init-config
if ($env:AWAY_MODE_RELAY_URL -and (Test-Path $ConfigPath)) {
    $RelayUrl = $env:AWAY_MODE_RELAY_URL.Trim()
    $CfgText = Get-Content -Raw -Encoding UTF8 $ConfigPath
    if ($CfgText -match "(?ms)\[relay\].*?url\s*=") {
        $CfgText = [regex]::Replace($CfgText, '(?ms)(\[relay\][^\[]*?url\s*=\s*)"[^"]*"', "`$1`"$RelayUrl`"")
    } else {
        $CfgText = $CfgText.TrimEnd() + "`r`n`r`n[relay]`r`nurl = `"$RelayUrl`"`r`n"
    }
    Set-Content -Encoding UTF8 -Path $ConfigPath -Value $CfgText
    Write-Host "Configured relay URL: $RelayUrl"
}

Write-Host "[5/5] Registering startup & starting away-mode daemon..."
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$VbsPath = Join-Path $InstallBase "start-daemon.vbs"
@"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "$RepoDir"
Set env = WshShell.Environment("PROCESS")
env("PYTHONPATH") = "$SrcPath"
WshShell.Run """$PythonwExe"" -m away_mode.cli daemon", 0, False
"@ | Set-Content -Encoding ASCII $VbsPath

Set-ItemProperty -Path $RunKey -Name "AwayMode" -Value "wscript.exe `"$VbsPath`""

# Stop any existing away-mode daemon before starting fresh
Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%away_mode.cli daemon%'" -ErrorAction SilentlyContinue | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
$env:PYTHONPATH = $SrcPath
Start-Process -FilePath $PythonwExe -ArgumentList "-m", "away_mode.cli", "daemon" -WorkingDirectory $RepoDir -WindowStyle Hidden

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
    Write-Host "away-mode installed and running!" -ForegroundColor Green
    Write-Host "Pair device : away-mode pair"
    if ($FirstInstall) {
        Write-Host ""
        Write-Host "Generating initial pairing QR & code..."
        try {
            & (Join-Path $BinDir "away-mode.cmd") pair
        } catch {
            Write-Host "Could not generate pairing code automatically. Run 'away-mode pair' later." -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "away-mode installed, but daemon did not respond on 127.0.0.1:8765." -ForegroundColor Yellow
    $LogFile = Join-Path $InstallBase "daemon.log"
    if (Test-Path $LogFile) {
        Write-Host "Last lines of $LogFile :" -ForegroundColor Yellow
        Get-Content $LogFile -Tail 15
    }
}
if (-not $HasVirtual) {
    Write-Host ""
    Write-Host "NOTE: No virtual display driver detected; using built-in Windows monitor power-off (SC_MONITORPOWER)." -ForegroundColor Yellow
    Write-Host "      (Install Virtual Display Driver only if you need the screen to stay off during active remote mouse/keyboard input.)"
}
