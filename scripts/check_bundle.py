"""Check a PyInstaller bundle after trimming (see easydict.spec): every Qt / FFmpeg / Python /
ONNX Runtime / OpenCV DLL imported by a bundled binary must be in the bundle too. A plugin whose
dependency was removed would fail to load silently at run time.

Usage:  python scripts/check_bundle.py dist/Easydict      (Windows; uses pefile)
"""

from __future__ import annotations

import sys
from pathlib import Path

OURS = ("qt6", "pyside6", "shiboken6", "avcodec", "avformat", "avutil", "swresample", "swscale", "python3",
        "libcrypto", "libssl", "sqlite3", "libffi", "onnxruntime", "opencv", "libopenblas", "libscipy_openblas",
        "msvcp140", "vcruntime140", "concrt140")


def main(root: Path) -> int:
    import pefile

    files = [p for p in root.rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".exe")]
    present = {p.name.lower() for p in files}
    missing: dict[str, list[str]] = {}
    for path in files:
        try:
            pe = pefile.PE(str(path), fast_load=True)
            pe.parse_data_directories(directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        except pefile.PEFormatError:
            continue
        imports = list(getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])) + list(getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", []))
        for entry in imports:
            name = entry.dll.decode("ascii", "replace").lower()
            if name.startswith(OURS) and name not in present:
                missing.setdefault(name, []).append(str(path.relative_to(root)))
        pe.close()
    print(f"{len(files)} binaries checked in {root}")
    for name, users in sorted(missing.items()):
        print(f"MISSING {name}: needed by {', '.join(users[:6])}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/Easydict")))
