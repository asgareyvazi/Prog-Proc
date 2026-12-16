# Wrap the one-folder build into the NSIS EXE installer (B-007 / PR #11).
# Run from the repository root: NSIS resolves File/OutFile against this directory.
# The windows-2022 runner image ships NSIS 3.10 preinstalled; nothing is fetched.
$ErrorActionPreference = "Stop"

$pyproject = Get-Content -Raw -Path "pyproject.toml"
if ($pyproject -notmatch '(?m)^version\s*=\s*"([^"]+)"') { throw "pyproject.toml has no project version" }
$version = $Matches[1]

# Backslashes: NSIS OutFile/SETUP_OUTFILE is a Windows path.
$setup = "dist\Prog-Proc-Setup-$version.exe"
# /NOCD keeps the repository root as makensis' working directory: without it
# makensis chdirs to the script's directory and File/OutFile resolve under
# packaging/ (CI run 3 failed with "no files found" for dist\Prog-Proc).
makensis /NOCD "/DPRODUCT_VERSION=$version" "/DSETUP_OUTFILE=$setup" "packaging/installer.nsi"
if ($LASTEXITCODE -ne 0) { throw "makensis failed" }

if (-not (Test-Path $setup)) { throw "installer not produced: $setup" }
Set-Content -Path "dist/installer-path.txt" -Value ((Resolve-Path $setup).Path) -Encoding ascii
Write-Output "installer: $setup"
