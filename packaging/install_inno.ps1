# Make sure Inno Setup 6 (ISCC.exe) is available; used by GitHub Actions.
# Some Windows runner images include it, newer ones don't: install with
# Chocolatey (preinstalled on GitHub's Windows runners) when it is missing.
$ErrorActionPreference = "Stop"
$known = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe")
if ((Get-Command ISCC.exe -ErrorAction SilentlyContinue) -or ($known | Where-Object { Test-Path $_ })) {
    Write-Host "Inno Setup already installed"
    exit 0
}
choco install innosetup --no-progress -y
if ($LASTEXITCODE -ne 0) { throw "choco install innosetup failed ($LASTEXITCODE)" }
if (-not ($known | Where-Object { Test-Path $_ })) { throw "ISCC.exe still not found after install" }
Write-Host "Inno Setup installed"
