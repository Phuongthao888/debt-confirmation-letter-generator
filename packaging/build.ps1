# Build app + installer. Used by GitHub Actions and for local test builds.
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.1
param([Parameter(Mandatory = $true)][string]$Version, [string]$Python = "python")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Bad version: $Version" }

Set-Content build_version.txt $Version -NoNewline -Encoding ascii
try {
    & $Python -m PyInstaller --noconfirm --clean packaging\app.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
} finally { Remove-Item build_version.txt }

$env:DEBTLETTER_DATA_DIR = Join-Path ([IO.Path]::GetTempPath()) "debtletter-self-test"
$test = Start-Process dist\DebtLetter\DebtLetter.exe -ArgumentList "--self-test" -PassThru -Wait
if ($test.ExitCode -ne 0) {
    Get-Content "$env:DEBTLETTER_DATA_DIR\logs\app.log" -Encoding utf8 -Tail 40
    throw "Self-test of the packaged app failed"
}
Write-Host "Self-test passed"

$iscc = @("${env:ProgramFiles(x86)}", "$env:ProgramFiles", "$env:LOCALAPPDATA\Programs") |
    ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    if ($env:CI) { throw "Inno Setup 6 not found" }
    Write-Warning "Inno Setup 6 is not installed: only dist\DebtLetter was built, no installer."
    exit 0
}
& $iscc "/DMyAppVersion=$Version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed ($LASTEXITCODE)" }
