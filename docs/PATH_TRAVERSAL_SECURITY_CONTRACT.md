# Path Traversal Security Contract — Batch Import source opening (2026-11-29A)

This document states the exact, per-platform guarantees of the manifest/source path
opening code in `src/drilling_intelligence/operations/ddr_batch.py`
(`_open_entry_fd`). The platforms do **not** provide identical semantics; the
differences are deliberate and documented here rather than hidden behind a single
"TOCTOU-safe" claim.

## Linux / POSIX (fd-relative traversal)

- The workspace base directory is opened once with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_BINARY`.
- Every intermediate component is opened with `openat(dir_fd, component, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_BINARY)` — resolution is relative to the parent **fd**, never to a path string, so there is no check-then-use window.
- The final component is opened with `openat(dir_fd, name, O_RDONLY | O_NOFOLLOW | O_BINARY)` and verified regular via `fstat`.
- A symlink at ANY component fails the open (`ELOOP` via `O_NOFOLLOW`).
- `O_BINARY` is a no-op on POSIX but keeps the byte contract identical across platforms.

## Windows (handle-based traversal)

Windows has no `openat` equivalent; full-path `CreateFileW` resolution is from the
process namespace. The defensible guarantee is built from three mechanisms:

1. **Reparse-point refusal at open time**: every component is opened with
   `FILE_FLAG_OPEN_REPARSE_POINT`, so a symlink/junction is opened as the reparse
   point itself, never followed.
2. **Handle-based attribute inspection**: `GetFileInformationByHandleEx` with
   `FileAttributeTagInfo` reads `dwFileAttributes`/`dwReserved0` (the reparse tag)
   from the opened **handle**, not from a path string — a path swapped between
   check and use cannot change what was validated. `FILE_ATTRIBUTE_REPARSE_POINT`
   is refused; directory/file kind is verified from the same handle; `GetFileType`
   must report `FILE_TYPE_DISK`.
3. **Component pinning**: intermediate directory handles are kept open (share mode
   excludes `FILE_SHARE_DELETE`) until the final fd exists, so a validated component
   cannot be renamed/replaced underneath the traversal.

The final regular file's handle is converted with the **stdlib**
`msvcrt.open_osfhandle` (the CRT fd then owns the handle; closing the fd closes the
handle exactly once — the raw handle is never closed again). `ctypes.CDLL("msvcrt")`
does not export `open_osfhandle` under the Universal CRT and must not be used for
this.

Windows does **not** provide a kernel-enforced "resolve strictly relative to this
directory handle" primitive; the guarantee above is the strongest defensible
combination, and it is weaker than POSIX `openat`. If a stronger guarantee is ever
required, the correct response is to fail closed, not to claim equivalence.

## All platforms

- Atomic staging uses exclusive temporary creation (`O_EXCL`-style) inside the
  workspace, fsync before publication, and final identity verification by SHA-256
  over the exact source bytes (`O_BINARY` on Windows — text-mode translation would
  corrupt the digest).
- Non-Windows platforms without `dir_fd` support fail closed with
  `ValidationError`; there is no insecure lstat-then-open fallback anywhere.
- Resource lifetime: intermediate handles are closed in a `finally`; the final fd
  is returned to the caller, which closes it exactly once; cancellation paths close
  both fd and handles without double-close.
