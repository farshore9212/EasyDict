"""Fetch pinned RapidOCRLite native library and PP-OCRv6 ONNX models into easydict_win/resources/ocr/.

Idempotent: verifies SHA256 of existing files and only downloads what is missing or changed.
Uses the Python standard library only so it can run before or after pip install.

Usage:
    python scripts/fetch_ocr_assets.py
    python scripts/fetch_ocr_assets.py --platform win32
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = ROOT / "easydict_win" / "resources" / "ocr"

RAPIDOCRLITE_TAG = "v5.0.0a16"
RAPIDOCRLITE_BASE = f"https://github.com/RapidAI/RapidOCRLite/releases/download/{RAPIDOCRLITE_TAG}"
MODELSCOPE_BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0"

# Native C ABI shared libraries extracted from the official RapidOCRLite SDK archives (Apache-2.0).
# Each entry maps (platform, machine) -> (archive_url, archive_sha256, member_suffix, dest_name, lib_sha256).
SDK_SPECS: dict[tuple[str, str], tuple[str, str, str, str, str]] = {
    ("win32", "amd64"): (
        f"{RAPIDOCRLITE_BASE}/RapidOCRLite-SDK-win_amd64-5.0.0a16.zip",
        "4dde8e9e316920a49f0308c4f1c6271309bb1e6fb208ecd0aa48a7b760f2b276",
        "/bin/rapidocrlite.dll",
        "rapidocrlite.dll",
        "680612675edb4586274a82bc7c17718f7cfb58e3b340f1146e7b897fe3eb3f3c",
    ),
    ("linux", "x86_64"): (
        f"{RAPIDOCRLITE_BASE}/RapidOCRLite-SDK-linux_x86_64-5.0.0a16.tar.gz",
        "bc8572584eb40383aa6c2d94400f70c79ca5c778187093a74dbd1835503f0d62",
        "/lib/librapidocrlite.so.5.0.0",
        "librapidocrlite.so",
        "42a1925bc1f8e950459eb19ee9fef8da6cf41b441bdc01f86933a0ac2c8817f5",
    ),
}

# PP-OCRv6 models (Apache-2.0): det_tiny (1.74 MB) + rec_small (20.25 MB) + dict (0.07 MB).
# Empirically matches det_small + rec_small accuracy across zh-Hans/zh-Hant/en/ja/code/small-UI
# while saving ~8 MB on disk, running ~17% faster, and using ~30 MB less RAM.
MODEL_FILES: dict[str, tuple[str, str]] = {
    "PP-OCRv6_det_tiny.onnx": (
        f"{MODELSCOPE_BASE}/onnx/PP-OCRv6/det/PP-OCRv6_det_tiny.onnx",
        "f42c0fbd294d95eac1a550e131b277dac97462c8025fa4b6c3cec1b7894bd3d5",
    ),
    "PP-OCRv6_rec_small.onnx": (
        f"{MODELSCOPE_BASE}/onnx/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx",
        "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
    ),
    "ppocrv6_dict.txt": (
        f"{MODELSCOPE_BASE}/paddle/PP-OCRv6/rec/PP-OCRv6_rec_small/ppocrv6_dict.txt",
        "b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d",
    ),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_machine(machine: str, plat: str) -> str:
    low = machine.lower()
    if low in ("amd64", "x86_64", "x64"):
        return "amd64" if plat == "win32" else "x86_64"
    return low


def _download(url: str, expected_sha256: str, retries: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Easydict-Win-Build/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = resp.read()
            got = sha256_bytes(data)
            if got != expected_sha256:
                raise ValueError(f"SHA256 mismatch for {url}: got {got}, expected {expected_sha256}")
            return data
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"failed to download {url}: {last_err}") from last_err


def _write_atomic(dest: Path, data: bytes, executable: bool = False) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if os.name != "nt":
            tmp.chmod(0o755 if executable else 0o644)
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _extract_from_archive(archive_bytes: bytes, url: str, suffix: str) -> tuple[bytes, bytes | None]:
    lib_data: bytes | None = None
    license_data: bytes | None = None
    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            for info in zf.infolist():
                name = info.filename.replace("\\", "/")
                if name.endswith(suffix):
                    lib_data = zf.read(info)
                elif name.endswith("/LICENSE"):
                    license_data = zf.read(info)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                name = member.name.replace("\\", "/")
                if name.endswith(suffix):
                    f = tf.extractfile(member)
                    if f is not None:
                        lib_data = f.read()
                elif name.endswith("/LICENSE"):
                    f = tf.extractfile(member)
                    if f is not None:
                        license_data = f.read()
    if lib_data is None:
        raise RuntimeError(f"could not find *{suffix} inside {url}")
    return lib_data, license_data


def fetch_assets(dest: Path = DEFAULT_DEST, target_platform: str | None = None,
                 target_machine: str | None = None) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    plat = target_platform or sys.platform
    if target_machine:
        arch = _normalize_machine(target_machine, plat)
    elif plat == "win32":
        arch = "amd64"
    else:
        arch = _normalize_machine(platform.machine(), plat)

    spec = SDK_SPECS.get((plat, arch))
    if spec is None:
        raise SystemExit(f"Unsupported platform/arch for RapidOCRLite SDK: {plat}/{arch}")

    url, archive_sha, suffix, lib_name, lib_sha = spec
    lib_path = dest / lib_name
    license_path = dest / "LICENSE-rapidocrlite.txt"
    if not (lib_path.exists() and sha256_file(lib_path) == lib_sha and license_path.exists()):
        print(f"Downloading {url} ...")
        archive_bytes = _download(url, archive_sha)
        lib_data, license_data = _extract_from_archive(archive_bytes, url, suffix)
        if sha256_bytes(lib_data) != lib_sha:
            raise RuntimeError(f"extracted {lib_name} SHA256 mismatch")
        _write_atomic(lib_path, lib_data, executable=(plat != "win32"))
        if license_data is not None:
            _write_atomic(license_path, license_data)
        print(f"  -> {lib_path.relative_to(ROOT) if lib_path.is_relative_to(ROOT) else lib_path} ({len(lib_data) / 1048576:.2f} MB)")
    else:
        print(f"  ok {lib_name} (cached)")

    for filename, (model_url, expected_sha) in MODEL_FILES.items():
        target = dest / filename
        if target.exists() and sha256_file(target) == expected_sha:
            print(f"  ok {filename} (cached)")
            continue
        print(f"Downloading {filename} ...")
        data = _download(model_url, expected_sha)
        _write_atomic(target, data)
        print(f"  -> {filename} ({len(data) / 1048576:.2f} MB)")

    return dest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch RapidOCRLite native library and PP-OCRv6 models.")
    p.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    p.add_argument("--platform", choices=("win32", "linux"), default=None)
    p.add_argument("--machine", default=None)
    p.add_argument("--clean", action="store_true", help="remove existing assets before downloading")
    args = p.parse_args(argv)
    if args.clean and args.dest.exists():
        shutil.rmtree(args.dest)
    fetch_assets(args.dest, target_platform=args.platform, target_machine=args.machine)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
