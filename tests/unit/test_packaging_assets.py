"""Packaging assets and the launcher's packaged self-check (B-007 / PR #11).

These tests hold the installer contract still without building anything: the
PyInstaller spec, the NSIS script, the PowerShell wrappers and the additive CI
workflow are all asserted textually, and ``_smoke_self_check`` is executed for
real because it is Qt-free. The actual Windows build and install run live in
the ``CI Windows Installer`` workflow.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging"
WORKFLOW = ROOT / ".github" / "workflows" / "ci-installer.yml"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing packaging asset: {path}"
    return path.read_text(encoding="utf-8")


def test_launcher_parser_exposes_the_smoke_test_flag() -> None:
    from drilling_intelligence.ui.app import build_parser

    parsed = build_parser().parse_args(["--smoke-test"])
    assert parsed.smoke_test is True
    plain = build_parser().parse_args([])
    assert plain.smoke_test is False


def test_smoke_self_check_creates_and_cleans_a_workspace(tmp_path, monkeypatch) -> None:
    """The Qt-free half of the packaged proof runs for real and cleans up."""
    from drilling_intelligence.ui.app import _smoke_self_check

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    _smoke_self_check()

    home = tmp_path / "Prog-Proc"
    assert home.is_dir()
    leftovers = list(home.iterdir())
    assert leftovers == [], f"smoke workspace not cleaned up: {leftovers}"


def test_smoke_self_check_propagates_workspace_failures(tmp_path, monkeypatch) -> None:
    from drilling_intelligence.ui.app import _smoke_self_check

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with (
        patch(
            "drilling_intelligence.wells.workspace.Workspace.open",
            side_effect=RuntimeError("workspace refused"),
        ),
        pytest.raises(RuntimeError, match="workspace refused"),
    ):
        _smoke_self_check()


def test_write_smoke_failure_leaves_a_log(tmp_path, monkeypatch) -> None:
    from drilling_intelligence.ui.app import _write_smoke_failure

    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path), raising=False)
    _write_smoke_failure(RuntimeError("boom"))
    log = tmp_path / "prog-proc-smoke-failure.log"
    assert log.is_file()
    assert "boom" in log.read_text(encoding="utf-8")


def test_spec_builds_a_windowed_one_folder_bundle_with_docs() -> None:
    spec = _read(PACKAGING / "prog_proc.spec")
    assert 'name="Prog-Proc"' in spec
    assert "console=False" in spec
    assert "prog_proc_entry.py" in spec
    assert "COLLECT(" in spec
    assert 'str(root / "README.md")' in spec
    assert 'str(root / "packaging" / "LICENSE.txt")' in spec
    # Installed-wheel contract: no migrations directory is bundled (the spec
    # docstring names the directory on purpose; the data list must not carry it).
    assert 'str(root / "migrations"' not in spec
    assert 'str(root / "alembic.ini"' not in spec
    # alembic's env.py is loaded from disk at runtime in source checkouts.
    assert 'hiddenimports=["logging.config"]' in spec


def test_spec_injects_the_static_builtins_only_on_linux() -> None:
    """Debian links many extensions into libpython; the bundle must re-provide them.

    The Windows installer build must never enter this branch (Windows Python
    ships these as DLLs), so the guard is ``sys.platform`` and the directory
    comes from an explicit environment variable - never a hardcoded path.
    """
    spec = _read(PACKAGING / "prog_proc.spec")
    assert 'sys.platform.startswith("linux")' in spec
    assert '"PROG_PROC_PYEXT_DIR"' in spec
    assert "EXT_SUFFIX" in spec
    for module in ("_struct", "_datetime", "_socket", "_md5", "zlib", "unicodedata"):
        assert f'"{module}"' in spec, f"spec must re-provide {module}"
    # No absolute local path may leak into the committed spec.
    assert "/tmp/" not in spec  # noqa: S108 - asserting absence, not using a temp path
    assert "cpython-3.11.2" not in spec


def test_entry_module_defers_to_the_public_launcher() -> None:
    entry = _read(PACKAGING / "prog_proc_entry.py")
    assert "from drilling_intelligence.ui.app import main" in entry
    assert "raise SystemExit(main())" in entry


def test_license_file_reproduces_the_readme_licensing_statement() -> None:
    license_text = _read(PACKAGING / "LICENSE.txt")
    readme = _read(ROOT / "README.md")
    assert "LicenseRef-Proprietary" in license_text
    first_sentence = "Proprietary: an internal engineering platform for the drilling team."
    assert first_sentence in license_text
    assert first_sentence in readme
    assert "not legal advice" in license_text


def test_build_script_pins_the_packaging_tools_and_verifies_outputs() -> None:
    script = _read(PACKAGING / "build_windows.ps1")
    assert "pyinstaller==6.22.3" in script
    assert "pyinstaller-hooks-contrib==2026.11" in script
    assert "python -m PyInstaller" in script
    assert "packaging/prog_proc.spec" in script
    assert "dist/Prog-Proc/Prog-Proc.exe" in script
    # PyInstaller 6 one-folder layout: datas land under _internal/ (CI run 2
    # failed by asserting them at the bundle root).
    assert "dist/Prog-Proc/_internal/" in script
    # Version recording must use distribution metadata: the hooks wheel has no
    # top-level module (CI run 1 failed on `import pyinstaller_hooks_contrib`).
    assert "importlib.metadata" in script
    assert "pyinstaller_hooks_contrib" not in script


def test_installer_script_reads_the_project_version_and_runs_makensis() -> None:
    script = _read(PACKAGING / "make_installer.ps1")
    assert r'(?m)^version\s*=\s*"([^"]+)"' in script
    assert "makensis" in script
    # /NOCD: makensis must keep the repository root as its working directory
    # (CI run 3 failed when it chdir'd into packaging/).
    assert "/NOCD" in script
    assert "packaging/installer.nsi" in script
    assert "dist/installer-path.txt" in script


def test_nsis_installer_covers_the_bundled_contract() -> None:
    nsi = _read(PACKAGING / "installer.nsi")
    assert "RequestExecutionLevel user" in nsi
    assert 'InstallDir "$LOCALAPPDATA\\Programs\\Prog-Proc"' in nsi
    assert 'CreateShortCut "$SMPROGRAMS\\Prog-Proc.lnk"' in nsi
    assert 'File /oname=README.md "README.md"' in nsi
    assert 'File /oname=LICENSE.txt "packaging\\LICENSE.txt"' in nsi
    assert 'WriteUninstaller "$INSTDIR\\Uninstall.exe"' in nsi
    assert "RMDir /r $INSTDIR" in nsi
    assert "MUI2.nsh" in nsi


def test_install_smoke_covers_install_run_and_uninstall() -> None:
    script = _read(PACKAGING / "install_smoke.ps1")
    assert '"/S", "/D=$installDir"' in script
    assert "Prog-Proc.lnk" in script
    assert '"--smoke-test"' in script
    assert "Uninstall.exe" in script
    assert "still present after uninstall" in script


def test_installer_workflow_is_additive_and_pinned() -> None:
    workflow = _read(WORKFLOW)
    assert "runs-on: windows-2022" in workflow
    assert 'python-version: "3.11"' in workflow  # B-008 release runtime
    assert "constraints/ui.txt" in workflow
    assert "constraints/build.txt" in workflow
    assert "fetch-depth: 0" in workflow
    assert "./packaging/build_windows.ps1" in workflow
    assert "./packaging/make_installer.ps1" in workflow
    assert "./packaging/install_smoke.ps1" in workflow
    assert "windows-installer-a1" in workflow
    assert "git diff --check" in workflow
    # Action pins must match the SHAs the existing workflows already use.
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in workflow
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in workflow
    # The workflow must not re-trigger itself or alter other workflows' triggers.
    assert 'branches: ["**"]' in workflow


def test_existing_workflows_are_untouched_by_the_packaging_slice() -> None:
    """The installer workflow is additive; the qualification gates stay byte-identical."""
    for name in ("ci.yml", "ci-windows.yml", "prog-proc-windows.yml"):
        text = _read(ROOT / ".github" / "workflows" / name)
        assert "pyinstaller" not in text.lower()
        assert "makensis" not in text.lower()
        assert "Prog-Proc-Setup" not in text


def test_smoke_flag_appears_in_the_public_help() -> None:
    from drilling_intelligence.ui.app import build_parser

    help_text = build_parser().format_help()
    assert "--smoke-test" in help_text
    assert re.search(r"0\s*=\s*pass", help_text)
