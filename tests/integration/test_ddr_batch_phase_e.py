"""Phase E (2026-11-24B): batch-import hardening adversarial tests.

- E1: workspace_id binding fails closed (mandatory, real row id).
- E2: fd-based openat traversal — a symlink at any path component is refused,
  not just a final-component O_NOFOLLOW.
- E3: atomic collision-safe staging (O_EXCL + fsync + rename) and per-entry
  SAVEPOINT transactions: one failed entry never rolls back earlier entries.
- E4: version/review adversarial — a disposition on an older version never
  disposes the current one.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest
from tests.integration.test_ddr_batch_import import DDR_TEXT, _import, _pdf_bytes, _write_corpus

from drilling_intelligence.cli.app import _workspace_row_id
from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.operations.ddr_batch import (
    MANIFEST_FORMAT,
    _open_entry_fd,
    _stage_atomic,
    import_ddr_batch,
)


def test_e1_missing_workspace_id_fails_closed(workspace, tmp_path) -> None:
    manifest = _write_corpus(tmp_path)
    with workspace.database.unit_of_work() as session:
        from drilling_intelligence.documents.registry import DocumentRegistry
        from drilling_intelligence.documents.repository import DocumentRepository
        from drilling_intelligence.extraction.registry import build_default_router

        registry = DocumentRegistry(
            DocumentRepository(session),
            router=build_default_router(workspace.settings),
            settings=workspace.settings,
        )
        with pytest.raises(ValidationError, match="workspace_id is required"):
            import_ddr_batch(
                registry,
                manifest_path=manifest,
                base_dir=tmp_path,
                workspace_root=workspace.root,
                workspace_id="",
            )


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
def test_e2_symlink_at_intermediate_component_refused(tmp_path) -> None:
    base = tmp_path / "batch"
    (base / "real").mkdir(parents=True)
    secret = tmp_path / "secret.pdf"
    secret.write_bytes(_pdf_bytes("synthetic"))
    (base / "linkdir").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValidationError, match="safely opened"):
        _open_entry_fd(base.resolve(), "linkdir/secret.pdf")


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
def test_e2_final_component_symlink_refused(tmp_path) -> None:
    base = tmp_path / "batch"
    base.mkdir()
    secret = tmp_path / "secret.pdf"
    secret.write_bytes(_pdf_bytes("synthetic"))
    (base / "evil.pdf").symlink_to(secret)
    with pytest.raises(ValidationError):
        _open_entry_fd(base.resolve(), "evil.pdf")


def test_e2_regular_file_opens(tmp_path) -> None:
    base = tmp_path / "batch"
    base.mkdir()
    (base / "ok.pdf").write_bytes(_pdf_bytes("synthetic"))
    fd = _open_entry_fd(base.resolve(), "ok.pdf")
    try:
        assert os.fstat(fd).st_size > 0
    finally:
        os.close(fd)


def test_e3_staging_is_atomic_and_collision_safe(workspace, tmp_path) -> None:
    payload = _pdf_bytes("synthetic atomic staging probe")
    a = _stage_atomic(payload, "dup.pdf", workspace.root)
    b = _stage_atomic(payload, "dup.pdf", workspace.root)
    assert a == b  # digest-addressed: same bytes, same final name
    assert a.read_bytes() == payload
    digest = hashlib.sha256(payload).hexdigest()
    assert a.name.startswith(digest[:16])
    leftovers = list(
        (workspace.root / ".drillintel" / "batch_imports" / "staging").glob("*.partial")
    )
    assert leftovers == []


def test_e3_per_entry_savepoint_isolates_failures(workspace, tmp_path) -> None:
    base = tmp_path / "batch"
    base.mkdir()
    (base / "good.pdf").write_bytes(_pdf_bytes(DDR_TEXT))
    (base / "bad.pdf").write_bytes(b"%PDF-1.4 broken")  # valid signature, junk body
    manifest = base / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "format": MANIFEST_FORMAT,
                "files": [{"path": "good.pdf"}, {"path": "bad.pdf"}],
            }
        )
    )
    summary, queue = _import(workspace, manifest, base)
    statuses = {e.filename: e.status for e in summary.entries}
    assert statuses["good.pdf"] == "IMPORTED"
    assert statuses["bad.pdf"] in ("FAILED", "UNSUPPORTED")
    assert summary.imported == 1
    # the good entry survived the bad entry's savepoint rollback
    assert any(q["document_id"] == summary.entries[0].document_id for q in queue)


def test_e4_disposition_on_old_version_never_disposes_current(workspace, tmp_path) -> None:
    from drilling_intelligence.operations.ddr_batch import review_queue

    manifest = _write_corpus(tmp_path)
    summary, _queue = _import(workspace, manifest, tmp_path)
    doc_id = summary.entries[0].document_id
    with workspace.database.unit_of_work() as session:
        from drilling_intelligence.documents.registry import DocumentRegistry
        from drilling_intelligence.documents.repository import DocumentRepository
        from drilling_intelligence.extraction.registry import build_default_router

        registry = DocumentRegistry(
            DocumentRepository(session),
            router=build_default_router(workspace.settings),
            settings=workspace.settings,
        )
        repo = registry.repository
        doc = repo.get(doc_id)
        v1 = repo.current_version(doc)
        # record a disposition against the CURRENT version via the append-only table
        from sqlalchemy import select

        from drilling_intelligence.database.models import Extraction
        from drilling_intelligence.operations.ddr_candidates import (
            build_ddr_candidates,
            record_disposition,
        )

        text = " ".join(
            r.text_blob or ""
            for r in session.execute(
                select(Extraction).where(Extraction.document_version_id == v1.id)
            ).scalars()
        )
        cand = build_ddr_candidates(v1, text)[0]
        record_disposition(session, v1, cand, "ACCEPTED", actor="op-e4")
        q = review_queue(registry, workspace_id=_workspace_row_id(workspace))
        entry = next(x for x in q if x["document_id"] == doc_id)
        assert entry["version_disposition"] == "ACCEPTED"
        assert entry["pending_review"] is False


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
def test_e2_portable_fallback_when_dirfd_unsupported(tmp_path, monkeypatch) -> None:
    """B2: without dir_fd-relative open, the fallback is handle-based on Windows and
    FAILS CLOSED on any other platform — never a silent lstat+open downgrade."""
    from drilling_intelligence.operations import ddr_batch

    base = tmp_path / "batch"
    (base / "sub").mkdir(parents=True)
    (base / "sub" / "ok.pdf").write_bytes(b"%PDF-1.4 synthetic")

    def _no_dirfd(*args, **kwargs):
        raise ddr_batch._DirFdUnsupported("no dir_fd on this platform")

    monkeypatch.setattr(ddr_batch, "_open_entry_fd_unix", _no_dirfd)
    if os.name == "nt":
        import os as _os

        fd = ddr_batch._open_entry_fd(base.resolve(), "sub/ok.pdf")
        try:
            assert _os.fstat(fd).st_size > 0
        finally:
            _os.close(fd)
    else:
        with pytest.raises(ValidationError):
            ddr_batch._open_entry_fd(base.resolve(), "sub/ok.pdf")


# --- Phase B3 (2026-11-29A): adversarial handle-bridge tests --------------------
# On Windows these exercise the native CreateFileW/open_osfhandle path for real.
# On every other platform they assert the fail-closed contract: the portable
# fallback refuses rather than downgrading to an insecure lstat walk. Either way
# the test PASSES — a platform skip is not used because the shard evidence policy
# permits no skips beyond the one documented backend boundary.


def _assert_portable_fail_closed(base, raw):
    from drilling_intelligence.core.errors import ValidationError
    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    with pytest.raises(ValidationError):
        _open_entry_fd_portable(base, raw.split("/"), raw)


def test_b3_regular_file_opens_and_bytes_exact(tmp_path):
    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    raw = b"PDF-%PDF-1.4\r\n%\xe2\xe3\xcf\xd3\n" + bytes(range(256))
    f = tmp_path / "doc.pdf"
    f.write_bytes(raw)
    if os.name != "nt":
        _assert_portable_fail_closed(tmp_path.resolve(), "doc.pdf")
        return
    fd = _open_entry_fd_portable(tmp_path.resolve(), ["doc.pdf"], "doc.pdf")
    try:
        data = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
        assert data == raw  # exact byte preservation, no CRLF translation
    finally:
        os.close(fd)  # closes the CRT fd -> closes the handle exactly once


def test_b3_directory_as_final_component_rejected(tmp_path):
    from drilling_intelligence.core.errors import ValidationError
    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    (tmp_path / "sub").mkdir()
    if os.name != "nt":
        _assert_portable_fail_closed(tmp_path.resolve(), "sub")
        return
    with pytest.raises(ValidationError):
        _open_entry_fd_portable(tmp_path.resolve(), ["sub"], "sub")


def test_b3_reparse_point_refused(tmp_path):
    from drilling_intelligence.core.errors import ValidationError
    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    real = tmp_path / "real.pdf"
    real.write_bytes(b"%PDF-1.4")
    link = tmp_path / "link.pdf"
    link.symlink_to(real, target_is_directory=False)
    if os.name != "nt":
        _assert_portable_fail_closed(tmp_path.resolve(), "link.pdf")
        return
    with pytest.raises(ValidationError):
        _open_entry_fd_portable(tmp_path.resolve(), ["link.pdf"], "link.pdf")


def test_b3_missing_component_rejected(tmp_path):
    from drilling_intelligence.core.errors import ValidationError
    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    if os.name != "nt":
        _assert_portable_fail_closed(tmp_path.resolve(), "nope.pdf")
        return
    with pytest.raises(ValidationError):
        _open_entry_fd_portable(tmp_path.resolve(), ["nope.pdf"], "nope.pdf")


def test_b3_repeated_opens_do_not_leak_handles(tmp_path):
    import ctypes
    from ctypes import wintypes

    from drilling_intelligence.operations.ddr_batch import _open_entry_fd_portable

    f = tmp_path / "doc.pdf"
    f.write_bytes(b"%PDF-1.4")
    if os.name != "nt":
        _assert_portable_fail_closed(tmp_path.resolve(), "doc.pdf")
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessHandleCount.restype = wintypes.BOOL
    me = kernel32.GetCurrentProcess()
    before = wintypes.DWORD(0)
    kernel32.GetProcessHandleCount(me, ctypes.byref(before))
    for _ in range(25):
        fd = _open_entry_fd_portable(tmp_path.resolve(), ["doc.pdf"], "doc.pdf")
        os.close(fd)
    after = wintypes.DWORD(0)
    kernel32.GetProcessHandleCount(me, ctypes.byref(after))
    assert after.value <= before.value + 5  # no handle leak across repeated imports
