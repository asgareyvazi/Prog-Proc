# Install, run, and uninstall the Prog-Proc EXE installer (B-007 / PR #11).
# Silent NSIS install -> required files + Start Menu shortcut -> the bundled
# app's own --smoke-test (offscreen) -> silent uninstall -> verify removal.
param(
    [string]$SetupPath = ""
)

$ErrorActionPreference = "Stop"

if (-not $SetupPath) {
    if (-not (Test-Path "dist/installer-path.txt")) { throw "dist/installer-path.txt missing; run make_installer.ps1 first" }
    $SetupPath = (Get-Content -Raw "dist/installer-path.txt").Trim()
}
$setup = (Resolve-Path $SetupPath).Path
$installDir = Join-Path $env:LOCALAPPDATA "Prog-Proc-Installer-Smoke"
if (Test-Path $installDir) { Remove-Item -Recurse -Force $installDir }

# NSIS requires /D to be the final argument and must stay unquoted even when
# the path contains spaces; the smoke directory is chosen without spaces.
$install = Start-Process -FilePath $setup -ArgumentList "/S", "/D=$installDir" -Wait -PassThru
if ($install.ExitCode -ne 0) { throw "silent install exited $($install.ExitCode)" }

foreach ($required in @("Prog-Proc.exe", "Uninstall.exe", "README.md", "LICENSE.txt")) {
    if (-not (Test-Path (Join-Path $installDir $required))) { throw "installed file missing: $required" }
}
$shortcut = Join-Path ([Environment]::GetFolderPath("Programs")) "Prog-Proc.lnk"
if (-not (Test-Path $shortcut)) { throw "Start Menu shortcut missing: $shortcut" }

$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_OPENGL = "software"
# Run from a neutral directory so the bundle follows the installed-copy
# contract (schema from ORM metadata), not the source-checkout migration path.
$run = Start-Process -FilePath (Join-Path $installDir "Prog-Proc.exe") -ArgumentList "--smoke-test" -WorkingDirectory $env:TEMP -Wait -PassThru
if ($run.ExitCode -ne 0) { throw "installed app --smoke-test exited $($run.ExitCode)" }

$uninstall = Start-Process -FilePath (Join-Path $installDir "Uninstall.exe") -ArgumentList "/S" -Wait -PassThru
if ($uninstall.ExitCode -ne 0) { throw "silent uninstall exited $($uninstall.ExitCode)" }
if (Test-Path $installDir) { throw "install directory still present after uninstall: $installDir" }
if (Test-Path $shortcut) { throw "Start Menu shortcut still present after uninstall: $shortcut" }

Write-Output "install smoke: OK ($setup -> $installDir -> uninstalled)"
