# Who are yoUSB? - undo Setup-FxTap: removes the com0com port pair it made, its settings file and the shortcut.
# The com0com driver itself stays installed; remove it in Settings > Apps > com0com if you want.
param([string]$Stage = "user", [string]$UserHome = "")
$ErrorActionPreference = "Stop"
if (-not $UserHome) { $UserHome = $env:USERPROFILE }
$Work = Join-Path $UserHome "WhoAreYoUSB"
$CfgPath = Join-Path $Work "fxtap.json"
$ResultPath = Join-Path $Work "fxtap-remove-result.txt"

function Find-Setupc {
    foreach ($p in @("${env:ProgramFiles(x86)}\com0com\setupc.exe", "$env:ProgramFiles\com0com\setupc.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

if (-not (Test-Path $CfgPath)) { Write-Host "No FX Tap settings found ($CfgPath): nothing to remove."; exit 0 }
$cfg = Get-Content $CfgPath -Raw | ConvertFrom-Json

if ($Stage -eq "admin") {
    $msg = "ok"
    try {
        $setupc = Find-Setupc
        if (-not $setupc) { throw "com0com (setupc.exe) is not installed." }
        if ($null -eq $cfg.com0com_pair) { throw "fxtap.json does not say which pair to remove." }
        Push-Location (Split-Path -Parent $setupc)
        $ErrorActionPreference = "Continue"
        try { $out = & $setupc --silent remove $cfg.com0com_pair 2>&1 | Out-String } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw "setupc remove failed (exit $LASTEXITCODE): $out" }
    } catch {
        $msg = $_.Exception.Message
        Write-Host $msg -ForegroundColor Red
        Start-Sleep -Seconds 8
    }
    Set-Content -Path $ResultPath -Value $msg -Encoding UTF8
    exit 0
}

Write-Host "Removing the FX Tap port pair $($cfg.gx_port) <-> $($cfg.tap_port)..."
if (Test-Path $ResultPath) { Remove-Item $ResultPath -Force }
$psArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Stage", "admin", "-UserHome", "`"$UserHome`"")
try { Start-Process -FilePath "powershell.exe" -ArgumentList $psArgs -Verb RunAs -Wait }
catch { Write-Host "Admin rights were refused; nothing removed." -ForegroundColor Red; exit 1 }
$res = if (Test-Path $ResultPath) { (Get-Content $ResultPath -Raw).Trim() } else { "the admin step did not report back" }
Remove-Item $ResultPath -Force -ErrorAction SilentlyContinue
if ($res -ne "ok") { Write-Host "Could not remove the pair: $res" -ForegroundColor Red; Write-Host "Settings kept in $CfgPath."; exit 1 }
Remove-Item $CfgPath -Force
Remove-Item (Join-Path $Work "FX-Tap-launch.cmd") -Force -ErrorAction SilentlyContinue
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "FX Tap.lnk"
if (Test-Path $lnk) { Remove-Item $lnk -Force }
Write-Host "Done. (com0com itself is still installed: Settings > Apps > com0com to remove it.)"
