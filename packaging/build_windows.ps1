# Build the one-folder Prog-Proc application with pinned PyInstaller tools.
# B-007 / PR #11: packaging tool only - neither pin touches pyproject.toml or
# constraints/*.txt, so the project's dependency sets and their --check gates
# are unchanged. PyInstaller's own docs ask for both pins together.
$ErrorActionPreference = "Stop"

$PyInstallerPin = "pyinstaller==6.22.3"
$HooksPin = "pyinstaller-hooks-contrib==2026.11"

Write-Output "packaging pins: $PyInstallerPin $HooksPin"
python -m pip install $PyInstallerPin $HooksPin
if ($LASTEXITCODE -ne 0) { throw "pip install of the packaging pins failed" }

# Record the installed tool versions through distribution metadata: the hooks
# distribution ships files under PyInstaller/hooks/contrib, not a top-level
# importable module (the first CI run proved that with a ModuleNotFound error).
python -c "from importlib.metadata import version; print('pyinstaller=' + version('pyinstaller')); print('hooks=' + version('pyinstaller-hooks-contrib'))"
if ($LASTEXITCODE -ne 0) { throw "could not record the packaging tool versions" }

python -m PyInstaller --noconfirm --clean packaging/prog_proc.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$exe = "dist/Prog-Proc/Prog-Proc.exe"
if (-not (Test-Path $exe)) { throw "expected build output missing: $exe" }
# PyInstaller 6 one-folder layout keeps everything but the executable under
# _internal/, which is where the spec's datas (README, LICENSE) land.
foreach ($required in @("README.md", "LICENSE.txt")) {
    if (-not (Test-Path "dist/Prog-Proc/_internal/$required")) { throw "expected bundle file missing: _internal/$required" }
}
Write-Output "build ok: $exe"
