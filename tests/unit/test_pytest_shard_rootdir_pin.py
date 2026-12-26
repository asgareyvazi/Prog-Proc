"""Regression guard: shard identity must not depend on argv-derived rootdir.

Pytest derives rootdir and inifile from the positional arguments and from any
existing path that appears as an option value. When a shard run carried an
existing absolute manifest path as ``--progproc-expected-manifest`` value, the
common ancestor moved outside the project, the inifile was lost, and the
pytest-configuration digest changed (observed locally: 3243 -> 3077 nodes,
digest ``5521e488...`` -> ``a09ae34a...``). The CI collection and shard
invocations therefore pin the configuration with ``-c pyproject.toml`` and
``--rootdir=.``. These tests prove the pinned invocation is stable with an
outside manifest path and that the CI workflow keeps both pins.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PINS = ["-c", "pyproject.toml", "--rootdir=."]
IDENTITY = [
    "--progproc-head-sha",
    "LOCAL",
    "--progproc-run-id",
    "LOCAL",
    "--progproc-run-attempt",
    "1",
    "--progproc-repository",
    "LOCAL",
    "--progproc-workflow",
    "LOCAL",
    "--progproc-workflow-ref",
    "LOCAL",
]


def _env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": str(ROOT), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "suite").mkdir(parents=True)
    (project / "pyproject.toml").write_text('[tool.pytest.ini_options]\nminversion = "8"\n')
    (project / "suite" / "test_smoke.py").write_text(
        "def test_one(): assert True\ndef test_two(): assert True\ndef test_three(): assert True\n"
    )
    return project


def test_pinned_shard_run_is_stable_with_outside_manifest_path(tmp_path: Path) -> None:
    project = _project(tmp_path)
    manifest = tmp_path / "canonical.json"
    base = [sys.executable, "-m", "pytest", "-p", "tools.pytest_shard", *PINS, *IDENTITY]
    collected = subprocess.run(
        [*base, "--collect-only", "-q", "--progproc-collection-manifest", str(manifest)],
        cwd=project,
        env=_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    canonical_digest = json.loads(manifest.read_text())["pytest_config_sha256"]

    # The expected manifest lives OUTSIDE the project, exactly the argv shape
    # that flipped rootdir before the pins existed.
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    expected = outside / "expected.json"
    expected.write_text(manifest.read_text())
    selection = tmp_path / "selection.json"
    result = tmp_path / "result.json"
    run = subprocess.run(
        [
            *base,
            "--progproc-collection-manifest",
            str(tmp_path / "observed.json"),
            "--progproc-expected-manifest",
            str(expected),
            "--progproc-selection-result",
            str(selection),
            "--progproc-shard-result",
            str(result),
            "--progproc-shard-index",
            "0",
            "--progproc-shard-count",
            "1",
        ],
        cwd=project,
        env=_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    observed = json.loads((tmp_path / "observed.json").read_text())
    assert observed["pytest_config_sha256"] == canonical_digest
    assert json.loads(selection.read_text())["collection_count"] == 3


def test_ci_collection_and_shard_commands_keep_rootdir_pins() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    collection = workflow.split("name: Collect complete pytest universe", 1)[1].split(
        "- name: Publish canonical collection manifest", 1
    )[0]
    shard = workflow.split("name: Run sharded Qt-enabled full suite", 1)[1].split(
        "- name: Validate shard pytest totals", 1
    )[0]
    for block in (collection, shard):
        assert "-c pyproject.toml" in block
        assert "--rootdir=." in block
    assert "--progproc-expected-manifest canonical-collection/pytest-collection.json" in shard


def test_digest_is_independent_of_installed_plugin_set(tmp_path: Path) -> None:
    # The digest once resolved config.getini values, which changed with the plugin set
    # (pytest-xdist present vs absent gave different digests for the same pinned config).
    project = _project(tmp_path)
    digests = []
    for index, extra in enumerate(([], ["-p", "no:cacheprovider"])):
        manifest = tmp_path / f"manifest-{index}.json"
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--collect-only",
                "-q",
                "-p",
                "tools.pytest_shard",
                *PINS,
                *IDENTITY,
                *extra,
                "--progproc-collection-manifest",
                str(manifest),
            ],
            cwd=project,
            env=_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        digests.append(json.loads(manifest.read_text())["pytest_config_sha256"])
    assert digests[0] == digests[1]
