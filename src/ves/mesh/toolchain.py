"""Pinned Blender and glTF Validator: download, checksum, location and version check."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

BLENDER_VERSION = "4.5.9"
VALIDATOR_VERSION = "2.0.0-dev.3.10"
_BLENDER = "https://download.blender.org/release/Blender4.5/"
_VALIDATOR = (
    "https://github.com/KhronosGroup/glTF-Validator/releases/download/" + VALIDATOR_VERSION + "/"
)


class ToolchainError(RuntimeError):
    pass


@dataclass(frozen=True)
class Pin:
    url: str
    sha256: str
    executable: str


# Blender hashes are from the published blender-4.5.9.sha256. Khronos publishes no checksums, so
# the validator hashes were computed from the release files on 2026-12-23.
PINS = {
    ("blender", "linux-x64"): Pin(
        _BLENDER + "blender-4.5.9-linux-x64.tar.xz",
        "dcdc3eca6c9825bb35a8033b689c053f3cb5a9b0cd2a61b2eac2a49436b4ad3d",
        "blender-4.5.9-linux-x64/blender",
    ),
    ("blender", "windows-x64"): Pin(
        _BLENDER + "blender-4.5.9-windows-x64.zip",
        "41da973b9bf95bb312cbeff4d1982feb13259b43c821686b9bafea4dfe5477cf",
        "blender-4.5.9-windows-x64/blender.exe",
    ),
    ("gltf-validator", "linux-x64"): Pin(
        _VALIDATOR + "gltf_validator-2.0.0-dev.3.10-linux64.tar.xz",
        "168eba887964125abe17ae97899b38d0b3cfd73c266c78424c194929ddcbc522",
        "gltf_validator",
    ),
    ("gltf-validator", "windows-x64"): Pin(
        _VALIDATOR + "gltf_validator-2.0.0-dev.3.10-win64.zip",
        "c5068f51205deedc28acc3529ee7e11ee60e853454f673093398eba80142202c",
        "gltf_validator.exe",
    ),
}


def host_platform() -> str:
    machine = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower()
    )
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    return f"{system}-{machine}"


def install(tool: str, destination: Path) -> Path:
    """Download the pinned archive, verify it, then unpack it. Returns the executable."""
    pin = PINS.get((tool, host_platform()))
    if pin is None:
        raise ToolchainError(f"No pinned {tool} for {host_platform()}")
    folder = destination.resolve() / f"{tool}-{pin.sha256[:12]}"
    executable = folder / pin.executable
    if executable.is_file():
        return executable
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination.resolve() / pin.url.rsplit("/", 1)[1]
    digest = hashlib.sha256()
    with urllib.request.urlopen(pin.url, timeout=60) as source, archive.open("wb") as target:
        while block := source.read(1 << 20):
            digest.update(block)
            target.write(block)
    if digest.hexdigest() != pin.sha256:
        archive.unlink()
        raise ToolchainError(f"Checksum mismatch for {archive.name}: {digest.hexdigest()}")
    # Unpack beside the final folder so an interrupted run never looks installed.
    staging = folder.with_name(folder.name + ".partial")
    shutil.rmtree(staging, ignore_errors=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as package:
            package.extractall(staging)
    else:
        with tarfile.open(archive) as package:
            package.extractall(staging, filter="data")
    staging.rename(folder)
    archive.unlink()
    if not executable.is_file():
        raise ToolchainError(f"{pin.executable} is missing from {archive.name}")
    return executable


def _configured(variable: str) -> Path | None:
    value = os.environ.get(variable, "").strip()
    if not value:
        return None
    path = Path(value)
    if not path.is_file():
        raise ToolchainError(f"{variable} does not point to a file")
    return path.absolute()  # Blender starts in another folder.


def find_blender() -> Path | None:
    """VES_BLENDER_PATH, or None when unset. A set but unusable path is an error, not absence."""
    path = _configured("VES_BLENDER_PATH")
    if path is None:
        return None
    result = subprocess.run(
        [str(path), "--background", "--factory-startup", "--version"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    found = re.search(r"^Blender (\d+\.\d+\.\d+)", result.stdout, re.MULTILINE)
    if result.returncode or not found:
        raise ToolchainError("VES_BLENDER_PATH did not report a Blender version")
    if found[1] != BLENDER_VERSION:
        raise ToolchainError(f"Blender {found[1]} found, but {BLENDER_VERSION} is pinned")
    return path


def find_validator() -> Path | None:
    return _configured("VES_GLTF_VALIDATOR_PATH")
