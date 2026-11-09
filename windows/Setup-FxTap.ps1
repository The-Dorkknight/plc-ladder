# PLC Ladder - Windows one-step setup: Python, pyserial, virtual COM pair for the GX tap, desktop shortcut
#
# What it does (double-click Setup-FxTap.bat, say Yes to the admin prompt):
#   1. checks Python 3 (installs it with winget if missing) and installs pyserial for your user
#   2. downloads the signed com0com 3.0.0.0 virtual serial port driver from SourceForge and installs it silently
#      (or uses a com0com*.zip you put next to this script)
#   3. makes one linked pair of virtual COM ports, e.g. COM5 <-> COM6, with baud-rate emulation
#      (reuses only a pair this script made before; other com0com pairs are left alone)
#   4. tests the pair, writes %USERPROFILE%\WhoAreYoUSB\fxtap.json and puts an "FX Tap" shortcut on your desktop
#
# Then: GX Developer uses the first port (e.g. COM5). FX Tap uses the second (COM6) plus your real USB adapter,
# passes every byte between them and records it.
#
# Work in progress: written and syntax-checked, NOT yet run on a real Windows PC.
# Part of Who are yoUSB?  (c) Matthew Armstrong, PolyForm Noncommercial 1.0.0

param(
    [string]$Stage = "user",          # "user" (normal) or "admin" (the elevated part, started by this script)
    [string]$UserHome = "",           # your profile folder, passed to the admin part
    [int]$First = 5,                  # lowest COM number to use (old GX Developer versions only list COM1-COM10)
    [switch]$NoShortcut
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
$App = Join-Path $Root "ladder_server.py"
if (-not $UserHome) { $UserHome = $env:USERPROFILE }
$Work = Join-Path $UserHome "WhoAreYoUSB"
$CfgPath = Join-Path $Work "fxtap.json"
$ResultPath = Join-Path $Work "fxtap-setup-result.json"
$ZipName = "com0com-3.0.0.0-i386-and-x64-signed.zip"
$ZipUrls = @(
    "https://downloads.sourceforge.net/project/com0com/com0com/3.0.0.0/$ZipName",
    "https://sourceforge.net/projects/com0com/files/com0com/3.0.0.0/$ZipName/download"
)

function Say([string]$text, [string]$colour = "Gray") { Write-Host $text -ForegroundColor $colour }

# ---------------------------------------------------------------- helpers (pure; also used by the tests)
function Get-SetupcPairs([string]$listText) {
    # setupc list prints lines like:  CNCA0 PortName=COM20,EmuBR=yes
    $pairs = @{}
    foreach ($line in ($listText -split "`r?`n")) {
        if ($line -match '^\s*CNC([AB])(\d+)\s+(.*)$') {
            $side = $Matches[1]; $n = [int]$Matches[2]; $prm = $Matches[3]
            $name = ""
            if ($prm -match 'PortName=([^,\s]+)') { $name = $Matches[1] }
            if (-not $pairs.ContainsKey($n)) { $pairs[$n] = @{ A = ""; B = "" } }
            $pairs[$n][$side] = $name
        }
    }
    return $pairs
}

function Select-FreePair([string[]]$used, [int]$from) {
    $taken = @{}
    foreach ($u in $used) { if ($u) { $taken[$u.ToUpper()] = $true } }
    for ($n = $from; $n -lt 255; $n++) {
        if (-not $taken["COM$n"] -and -not $taken["COM$($n + 1)"]) { return @("COM$n", "COM$($n + 1)") }
    }
    throw "No two free COM numbers between COM$from and COM255."
}

function Get-UsedComNames {
    $names = @()
    try { $names += [System.IO.Ports.SerialPort]::GetPortNames() } catch { }
    try {
        $map = Get-ItemProperty -Path "HKLM:\HARDWARE\DEVICEMAP\SERIALCOMM" -ErrorAction Stop
        foreach ($p in $map.PSObject.Properties) { if ($p.Value -is [string] -and $p.Value -match '^COM\d+$') { $names += $p.Value } }
    } catch { }
    try {
        # ports Windows has handed out before (COM Name Arbiter); avoid them too
        $db = (Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\COM Name Arbiter" -ErrorAction Stop).ComDB
        if ($db) {
            for ($i = 0; $i -lt $db.Length; $i++) {
                for ($b = 0; $b -lt 8; $b++) { if ($db[$i] -band (1 -shl $b)) { $names += "COM$($i * 8 + $b + 1)" } }
            }
        }
    } catch { }
    return $names | Sort-Object -Unique
}

function Find-Setupc {
    foreach ($p in @("${env:ProgramFiles(x86)}\com0com\setupc.exe", "$env:ProgramFiles\com0com\setupc.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

function Invoke-Native([scriptblock]$block) {
    # Windows PowerShell 5.1 turns a native program's stderr into errors; with "Stop" that would end the script
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $block } finally { $ErrorActionPreference = $old }
}

function Invoke-Setupc([string]$setupc, [string[]]$arguments) {
    # setupc must run from its own folder
    Push-Location (Split-Path -Parent $setupc)
    try {
        Say ("  setupc " + ($arguments -join " ")) "DarkGray"
        $out = Invoke-Native { & $setupc --silent @arguments 2>&1 | Out-String }
        if ($LASTEXITCODE -ne 0) { throw "setupc $($arguments -join ' ') failed (exit $LASTEXITCODE): $out" }
        return $out
    } finally { Pop-Location }
}

function Find-Python {
    $env:PYTHONIOENCODING = "utf-8"
    try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
    foreach ($c in @(@("py", "-3"), @("python"), @("python3"))) {
        $cmd = Get-Command $c[0] -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        $extra = @(); if ($c.Count -gt 1) { $extra = $c[1..($c.Count - 1)] }
        try {
            $v = Invoke-Native { & $c[0] @extra -c "import sys; print(sys.version_info[0], sys.executable)" 2>$null }
            if ($v -match '^3 (.+)$') { return @{ Exe = $c[0]; Args = $extra; Path = $Matches[1].Trim() } }
        } catch { }
    }
    return $null
}

function Test-ComPair([string]$a, [string]$b) {
    $pa = New-Object System.IO.Ports.SerialPort $a, 9600, ([System.IO.Ports.Parity]::Even), 7, ([System.IO.Ports.StopBits]::One)
    $pb = New-Object System.IO.Ports.SerialPort $b, 9600, ([System.IO.Ports.Parity]::Even), 7, ([System.IO.Ports.StopBits]::One)
    try {
        $pa.Open(); $pb.Open()
        $pa.Write([byte[]](5), 0, 1)
        Start-Sleep -Milliseconds 300
        return ($pb.BytesToRead -ge 1)
    } catch {
        return $false
    } finally {
        if ($pa.IsOpen) { $pa.Close() }; if ($pb.IsOpen) { $pb.Close() }
    }
}

# ---------------------------------------------------------------- admin part: driver + port pair
function Install-Com0com {
    $setupc = Find-Setupc
    if ($setupc) { Say "com0com is already installed ($setupc)" "Green"; return $setupc }
    $tmp = Join-Path $env:TEMP "fxtap_com0com"
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = Get-ChildItem -Path $Here -Filter "com0com*.zip" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($zip) {
        $zipPath = $zip.FullName
        Say "Using $zipPath"
    } else {
        $zipPath = Join-Path $tmp $ZipName
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $ok = $false
        foreach ($u in $ZipUrls) {
            try {
                Say "Downloading com0com (signed 3.0.0.0) from SourceForge..."
                Invoke-WebRequest -Uri $u -OutFile $zipPath -UserAgent "Wget/1.21" -UseBasicParsing -MaximumRedirection 10
                $head = [System.IO.File]::ReadAllBytes($zipPath)[0..1]
                if ($head[0] -eq 0x50 -and $head[1] -eq 0x4B) { $ok = $true; break }
                Say "  got a web page instead of the zip, trying the next link" "Yellow"
            } catch { Say "  download failed: $($_.Exception.Message)" "Yellow" }
        }
        if (-not $ok) {
            Start-Process "https://sourceforge.net/projects/com0com/files/com0com/3.0.0.0/"
            throw "Could not download com0com. Your browser is open at the download page: save $ZipName into $Here and run Setup-FxTap.bat again."
        }
    }
    try { Unblock-File -Path $zipPath } catch { }
    $dest = Join-Path $tmp "unzipped"
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Expand-Archive -Path $zipPath -DestinationPath $dest -Force
    Get-ChildItem -Path $dest -Recurse -File | ForEach-Object { try { Unblock-File -Path $_.FullName } catch { } }
    $arch = if ([Environment]::Is64BitOperatingSystem) { "x64" } else { "x86|i386" }
    $exe = Get-ChildItem -Path $dest -Recurse -Filter "*.exe" | Where-Object { $_.Name -match "setup" -and $_.Name -match $arch } | Select-Object -First 1
    if (-not $exe) { $exe = Get-ChildItem -Path $dest -Recurse -Filter "*.exe" | Where-Object { $_.Name -match "setup" } | Select-Object -First 1 }
    if (-not $exe) { throw "No com0com installer found inside $zipPath" }
    Say "Installing $($exe.Name) silently. If Windows asks 'Would you like to install this device software?', click Install." "Cyan"
    Start-Process -FilePath $exe.FullName -ArgumentList "/S" -Wait
    $setupc = Find-Setupc
    if (-not $setupc) {
        Say "Silent install did not finish; opening the normal installer. Accept the defaults." "Yellow"
        Start-Process -FilePath $exe.FullName -Wait
        $setupc = Find-Setupc
    }
    if (-not $setupc) { throw "com0com did not install (setupc.exe not found)." }
    return $setupc
}

function Get-PairsWithRetry([string]$setupc) {
    # the driver installs devices in the background; give it a few seconds to show up
    for ($i = 0; $i -lt 5; $i++) {
        $pairs = Get-SetupcPairs (Invoke-Setupc $setupc @("list"))
        if ($pairs.Count -gt 0) { return $pairs }
        Start-Sleep -Seconds 2
    }
    return $pairs
}

function Set-ComPair([string]$setupc, $previous) {
    $pairs = Get-PairsWithRetry $setupc
    # 1. a pair this script made before (names in fxtap.json): reuse it
    if ($previous) {
        foreach ($n in ($pairs.Keys | Sort-Object)) {
            if ($pairs[$n].A -eq $previous.gx_port -and $pairs[$n].B -eq $previous.tap_port) {
                Say "Reusing the FX Tap pair $($pairs[$n].A) <-> $($pairs[$n].B)" "Green"
                Invoke-Setupc $setupc @("change", "CNCA$n", "EmuBR=yes") | Out-Null
                Invoke-Setupc $setupc @("change", "CNCB$n", "EmuBR=yes") | Out-Null
                return @($pairs[$n].A, $pairs[$n].B, $n)
            }
        }
    }
    $free = Select-FreePair (Get-UsedComNames) $First
    # 2. the installer's own unnamed default pair (CNCA0/CNCB0 without COM names): name it
    foreach ($n in ($pairs.Keys | Sort-Object)) {
        if ($pairs[$n].A -notmatch '^COM\d+$' -and $pairs[$n].B -notmatch '^COM\d+$') {
            Say "Naming the com0com pair CNCA$n/CNCB$n as $($free[0]) <-> $($free[1])"
            Invoke-Setupc $setupc @("change", "CNCA$n", "PortName=$($free[0]),EmuBR=yes") | Out-Null
            Invoke-Setupc $setupc @("change", "CNCB$n", "PortName=$($free[1]),EmuBR=yes") | Out-Null
            return @($free[0], $free[1], $n)
        }
    }
    # 3. otherwise a new pair (other pairs, e.g. made for another program, are left alone)
    Say "Making a new com0com pair $($free[0]) <-> $($free[1])"
    Invoke-Setupc $setupc @("install", "PortName=$($free[0]),EmuBR=yes", "PortName=$($free[1]),EmuBR=yes") | Out-Null
    $pairs = Get-PairsWithRetry $setupc
    $n = $pairs.Keys | Where-Object { $pairs[$_].A -eq $free[0] } | Select-Object -First 1
    if ($null -eq $n) { throw "com0com made the pair but 'setupc list' does not show $($free[0]); try a reboot and run setup again." }
    return @($free[0], $free[1], $n)
}

function Get-DriverProblem {
    try {
        $devs = Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object { $_.FriendlyName -like "*com0com*" }
        foreach ($d in $devs) {
            if ($d.Status -ne "OK") {
                $code = (Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName "DEVPKEY_Device_ProblemCode" -ErrorAction SilentlyContinue).Data
                return "$($d.FriendlyName): status $($d.Status), problem code $code"
            }
        }
    } catch { }
    return ""
}

function Invoke-AdminStage {
    New-Item -ItemType Directory -Force -Path $Work | Out-Null
    $result = @{ ok = $false; error = "" }
    try {
        $setupc = Install-Com0com
        $previous = $null
        if (Test-Path $CfgPath) { try { $previous = Get-Content $CfgPath -Raw | ConvertFrom-Json } catch { } }
        $pair = Set-ComPair $setupc $previous
        Start-Sleep -Seconds 2
        $problem = Get-DriverProblem
        $result = @{ ok = $true; gx_port = $pair[0]; tap_port = $pair[1]; pair = $pair[2]; setupc = $setupc; driver_problem = $problem }
    } catch {
        $result.error = $_.Exception.Message
    }
    $result | ConvertTo-Json | Set-Content -Path $ResultPath -Encoding UTF8
}

# ---------------------------------------------------------------- normal part
function Invoke-UserStage {
    Say "PLC Ladder - FX Tap setup" "Cyan"
    Say "Makes a pair of virtual COM ports so the Tap (Probe tab) can sit between GX Developer and your PLC.`n"
    New-Item -ItemType Directory -Force -Path $Work | Out-Null
    if (-not (Test-Path $App)) { throw "ladder_server.py not found at $App (keep this 'windows' folder next to it)." }
    $onNet = $Here.StartsWith("\\")
    try { if (-not $onNet) { $onNet = ([System.IO.DriveInfo]::new((Split-Path -Qualifier $Here))).DriveType -eq "Network" } } catch { }
    if ($onNet -or $Here -match "OneDrive") {
        Say "Warning: this folder is on a network drive or in OneDrive. The admin step may not see it." "Yellow"
        Say "If setup says 'did not report back', copy the folder to e.g. C:\WhoAreYoUSB and run it from there.`n" "Yellow"
    }

    # 1. Python + pyserial (for this user, no admin needed)
    $py = Find-Python
    if (-not $py) {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Say "Python 3 not found: installing it with winget..." "Yellow"
            winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements | Out-Host
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $py = Find-Python
        }
        if (-not $py) {
            Start-Process "https://www.python.org/downloads/windows/"
            throw "Python 3 is needed. Install it from python.org (tick 'Add python.exe to PATH'), then run Setup-FxTap.bat again."
        }
    }
    Say "Python: $($py.Path)" "Green"
    Invoke-Native { & $py.Exe @($py.Args) -m pip install --user --upgrade --quiet pyserial 2>&1 | Out-Host }
    Invoke-Native { & $py.Exe @($py.Args) -c "import serial" 2>$null }
    if ($LASTEXITCODE -ne 0) { throw "pyserial could not be installed for that Python (no internet? run: py -3 -m pip install pyserial)." }
    Say "pyserial: OK" "Green"

    # 2. com0com + port pair (needs admin: one Windows prompt)
    if (Test-Path $ResultPath) { Remove-Item $ResultPath -Force }
    Say "`nAsking Windows for admin rights to install the virtual port driver..." "Cyan"
    $psArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Stage", "admin",
                "-UserHome", "`"$UserHome`"", "-First", "$First")
    try { Start-Process -FilePath "powershell.exe" -ArgumentList $psArgs -Verb RunAs -Wait }
    catch { throw "Admin rights were refused, so the driver could not be installed." }
    if (-not (Test-Path $ResultPath)) { throw "The admin step did not report back (see the other window)." }
    $r = Get-Content $ResultPath -Raw | ConvertFrom-Json
    if (-not $r.ok) { throw "Driver setup failed: $($r.error)" }
    if ($r.driver_problem) {
        Say "`nWindows reports a problem with the com0com driver: $($r.driver_problem)" "Red"
        Say "Problem code 52 means Windows (usually Secure Boot) refused the driver's signature. Options:" "Yellow"
        Say "  - use the Linux route instead: GX in a VM, 'fx-tap --gx pty' on Linux, no driver needed"
        Say "  - use another virtual serial port pair tool and start FX Tap with its port names"
        Say "  - (not recommended) Windows test-signing mode, which needs Secure Boot switched off"
    }

    # 3. test the pair, save the settings, shortcut
    $ok = Test-ComPair $r.gx_port $r.tap_port
    if ($ok) { Say "Port pair $($r.gx_port) <-> $($r.tap_port): bytes pass through - OK" "Green" }
    else { Say "Port pair $($r.gx_port) <-> $($r.tap_port) made, but the loop-back test did not pass (a reboot often fixes this)." "Yellow" }
    $pyw = $py.Path -replace 'python\.exe$', 'pythonw.exe'
    if (-not (Test-Path $pyw)) { $pyw = $py.Path }
    $cfg = [ordered]@{ gx_port = $r.gx_port; tap_port = $r.tap_port; com0com_pair = $r.pair; pair_tested = $ok;
                       python = $py.Path; pythonw = $pyw; made_by = "windows/Setup-FxTap.ps1"; date = (Get-Date -Format s) }
    $cfg | ConvertTo-Json | Set-Content -Path $CfgPath -Encoding UTF8
    Remove-Item $ResultPath -Force -ErrorAction SilentlyContinue

    # a launcher with the exact Python that has pyserial (FX-Tap.bat uses it)
    Set-Content -Path (Join-Path $Work "FX-Tap-launch.cmd") -Encoding ASCII -Value @(
        "@echo off", "start `"`" `"$($py.Path)`" `"$App`"")
    if (-not $NoShortcut) {
        $ws = New-Object -ComObject WScript.Shell
        $lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "PLC Ladder.lnk"))
        $lnk.TargetPath = $py.Path
        $lnk.Arguments = "`"$App`""
        $lnk.WorkingDirectory = $Work
        $lnk.Description = "PLC Ladder - Probe > Tap GX records what GX Developer says to the PLC"
        $lnk.Save()
        Say "Desktop shortcut 'PLC Ladder' made." "Green"
    }

    Say "`nDone." "Cyan"
    Say "  In GX Developer: Online > Transfer setup > PC side I/F > Serial USB / RS-232C: COM port $($r.gx_port), 9600 bps."
    Say "  In PLC Ladder (Probe tab > Tap GX): GX-side port $($r.tap_port), PLC port = your USB-serial adapter. Leave 'Let writes through' unticked"
    Say "  for the first capture (read/upload from the PLC)."
    Say "  Settings saved in $CfgPath (PLC Ladder reads them and pre-fills the Tap tab)"
}

if ($Stage -eq "admin") {
    try { Invoke-AdminStage } catch { Say $_.Exception.Message "Red"; Start-Sleep -Seconds 8 }
} elseif ($Stage -eq "user") {
    try { Invoke-UserStage } catch { Say "`nSetup stopped: $($_.Exception.Message)" "Red"; exit 1 }
}
# any other -Stage value (e.g. "none") just loads the functions, for testing
