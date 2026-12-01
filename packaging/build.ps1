# Build dist\MicrobitHub.exe with PyInstaller (icon + version info), smoke-test
# it, and optionally build the installer. Used locally and by GitHub Actions.
#
#   .\packaging\build.ps1                                  # uses .venv if present
#   .\packaging\build.ps1 -Python python -SkipSmokeTest
#   .\packaging\build.ps1 -Installer                       # also dist\MicrobitHub-Setup-<version>.exe
param(
    [string]$Python = "",
    [switch]$SkipSmokeTest,
    [switch]$Installer
)
$ErrorActionPreference = "Stop"

# Runs a native program and returns its exit code. In Windows PowerShell 5.1,
# a program writing to stderr (PyInstaller logs there) while output is
# redirected becomes a terminating error under "Stop", so relax it here and
# judge the program by its exit code instead.
function Invoke-Native([scriptblock]$Command) {
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Command | Out-Host } finally { $ErrorActionPreference = $saved }
    return $LASTEXITCODE
}

$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    if (-not $Python) {
        $venvPy = Join-Path $root ".venv\Scripts\python.exe"
        $Python = if (Test-Path $venvPy) { $venvPy } else { "python" }
    }
    $version = (& $Python -c "import microbithub; print(microbithub.__version__)").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Could not read microbithub.__version__" }

    if ((Invoke-Native { & $Python packaging/version_info.py build/version_info.txt }) -ne 0) {
        throw "version_info.py failed"
    }
    # Options (icon, version info, what is left out) are in packaging/MicrobitHub.spec.
    $code = Invoke-Native { & $Python -m PyInstaller --noconfirm --clean `
        --workpath build/pyinstaller --distpath dist packaging/MicrobitHub.spec }
    if ($code -ne 0) { throw "PyInstaller failed with exit code $code" }

    $exe = Join-Path $root "dist\MicrobitHub.exe"
    $sizeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "Built $exe ($sizeMb MB, version $version)"

    $info = (Get-Item $exe).VersionInfo
    if ($info.ProductVersion -ne $version -or $info.ProductName -ne "MicrobitHub") {
        throw "Version info missing: ProductName '$($info.ProductName)', ProductVersion '$($info.ProductVersion)'"
    }
    Write-Host "Version info OK ($($info.ProductName) $($info.ProductVersion))"

    if (-not $SkipSmokeTest) {
        # Start the app headless, let it run an asyncio task, and expect exit code 0.
        $env:QT_QPA_PLATFORM = "offscreen"
        $p = Start-Process -FilePath $exe -ArgumentList "--quit-after", "2" -Wait -PassThru
        Remove-Item Env:QT_QPA_PLATFORM
        if ($p.ExitCode -ne 0) { throw "Smoke test failed: exit code $($p.ExitCode)" }
        Write-Host "Smoke test passed"

        # Load the parts the window doesn't load at start (sounds, charts, gamepad, BLE, serial).
        $report = Join-Path $root "build\bundle-check.txt"
        $env:QT_QPA_PLATFORM = "offscreen"
        $p = Start-Process -FilePath $exe -ArgumentList "--check-bundle", "`"$report`"" -Wait -PassThru
        Remove-Item Env:QT_QPA_PLATFORM
        if (Test-Path $report) { Get-Content $report | Write-Host }
        if ($p.ExitCode -ne 0) { throw "Bundle check failed: exit code $($p.ExitCode)" }
    }

    if ($Installer) {
        $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
        if (-not $iscc) {
            foreach ($dir in @("${env:ProgramFiles(x86)}\Inno Setup 6", "$env:ProgramFiles\Inno Setup 6",
                               "$env:LOCALAPPDATA\Programs\Inno Setup 6")) {
                if (Test-Path "$dir\ISCC.exe") { $iscc = "$dir\ISCC.exe"; break }
            }
        }
        if (-not $iscc) { throw "Inno Setup 6 not found (ISCC.exe). Install it: winget install JRSoftware.InnoSetup" }
        $code = Invoke-Native { & $iscc /Qp "/DAppVersion=$version" "/DSourceExe=$exe" packaging\installer.iss }
        if ($code -ne 0) { throw "ISCC failed with exit code $code" }
        $setup = Join-Path $root "dist\MicrobitHub-Setup-$version.exe"
        if (-not (Test-Path $setup)) { throw "Installer not found: $setup" }
        Write-Host "Built $setup ($([math]::Round((Get-Item $setup).Length / 1MB, 1)) MB)"
    }
}
finally {
    Pop-Location
}
