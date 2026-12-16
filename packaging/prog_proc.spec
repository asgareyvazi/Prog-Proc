# -*- mode: python ; coding: utf-8 -*-
"""One-folder build for the Prog-Proc desktop application (B-007 / PR #11).

The bundle follows the installed-wheel contract: the package carries no
``migrations/`` directory, so ``ensure_schema`` builds the schema from ORM
metadata exactly as a pip-installed copy does. ``README.md`` and
``packaging/LICENSE.txt`` ship next to the executable so the installer can
place them in the install directory without a second source tree.
"""

import os
import sys
import sysconfig
from pathlib import Path

root = Path(SPECPATH).parent

# Debian/Ubuntu interpreters link many extensions statically into libpython, so
# they appear in ``sys.builtin_module_names`` and PyInstaller skips them - but
# the bundled libpython is built separately and does not contain them. A Linux
# validation build therefore collects them from ``PROG_PROC_PYEXT_DIR`` (a
# CPython source build's ``build/lib.*`` directory, including a locally compiled
# ``zlib``). The Windows installer build never enters this branch: Windows
# Python ships these modules as importable DLLs that PyInstaller collects.
extra_binaries = []
if sys.platform.startswith("linux"):
    ext_dir = os.environ.get("PROG_PROC_PYEXT_DIR")
    if not ext_dir:
        raise SystemExit(
            "PROG_PROC_PYEXT_DIR must point at a CPython build's lib directory "
            "when building on Linux (see packaging/prog_proc.spec)"
        )
    suffix = sysconfig.get_config_var("EXT_SUFFIX") or ""
    for name in (
        "_bisect",
        "_blake2",
        "_csv",
        "_datetime",
        "_heapq",
        "_md5",
        "_opcode",
        "_pickle",
        "_posixsubprocess",
        "_random",
        "_sha1",
        "_sha256",
        "_sha3",
        "_sha512",
        "_socket",
        "_statistics",
        "_struct",
        "array",
        "binascii",
        "cmath",
        "fcntl",
        "grp",
        "math",
        "select",
        "spwd",
        "unicodedata",
        "zlib",
        "syslog",
    ):
        candidate = os.path.join(ext_dir, f"{name}{suffix}")
        if not os.path.isfile(candidate):
            raise SystemExit(f"missing extension for the Linux bundle: {candidate}")
        extra_binaries.append((candidate, "."))

a = Analysis(
    [str(root / "packaging" / "prog_proc_entry.py")],
    pathex=[str(root / "src")],
    binaries=extra_binaries,
    datas=[
        (str(root / "README.md"), "."),
        (str(root / "packaging" / "LICENSE.txt"), "."),
    ],
    # ``migrations/env.py`` is loaded from disk at runtime when a migrations
    # directory is found (source checkouts), and PyInstaller cannot see its
    # imports from the bytecode graph. Everything else env.py needs is already
    # collected; an installed copy without a migrations directory never loads it.
    hiddenimports=["logging.config"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Prog-Proc",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Prog-Proc",
)
