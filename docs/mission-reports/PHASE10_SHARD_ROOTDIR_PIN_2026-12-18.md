# Phase 10 — shard identity pinned to the project configuration (2026-12-18)

Scope: close the hardening recommendation left open by the Phase 9 CI diagnosis.

- **Mechanism (reproduced locally, not assumed):** pytest derives rootdir and inifile from positional arguments and from existing paths passed as option values. A shard run carrying an existing absolute path as `--progproc-expected-manifest` value moved the common ancestor outside the project, lost `pyproject.toml`, and changed the pytest-configuration digest (full repository: 3243 → 3077 nodes, digest `5521e488…` → `a09ae34a…`, exit 4). The Phase 9 CI attempt-1 mismatch (`4956583c…` vs `e09c565f…`) was not reproduced in CI and is not claimed to be this exact trigger.
- **Change:** the collection step and the sharded-suite step in `.github/workflows/ci.yml` now pass `-c pyproject.toml --rootdir=.`. Both invocations share the pin, so the expected manifest is produced and validated under the same configuration. No other workflow changed.
- **Regression guard:** `tests/unit/test_pytest_shard_rootdir_pin.py` runs a pinned shard with an outside manifest path in a temporary project (exit 0, identical digest, 3 nodes selected) and asserts both CI invocations keep the pins.
- **Constraints:** the official `tools/constraints.py --set development|ui|audit` renewal was run after upstream drift (Pygments 2.21.0 → 2.21.1 in all three; filelock 4.6.2 → 4.7.0 in audit). `--check` passes for all five sets.

Verification: local unit suite `-n 2 --dist loadscope` 1160 passed / 32 skipped / 0 failed; ruff and mypy clean on the new test. The integration and UI lanes, the exact-SHA CI and the shard reconciliation are verified by the GitHub Actions run recorded on the pushed commit.

NOT RUN / NOT QUALIFIED / OWNER-GATED items from Phase 9 are unchanged.
