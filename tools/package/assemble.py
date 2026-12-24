"""Collect everything the desktop window needs to run without a repository, in one folder.

    uv run python tools/package/assemble.py --output Build/package

The folder gets its own Python with the locked packages, the VES service, and the licences. It is
made for the system this runs on. The installer copies it beside the window, which looks there
first.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from fnmatch import fnmatch
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = sys.platform == "win32"
PYTHON = "3.12.13"
RUNTIME = "msvcp140.dll"
# Not used by the service: Tcl/Tk windows, headers, and Python's own tests.
UNUSED = ("include", "libs", "tcl", "Lib/tkinter", "Lib/idlelib", "Lib/test", "Lib/turtledemo")
# Makes this Python ignore PYTHONPATH, PYTHONHOME, the registry, and packages that the person
# installed for another Python 3.12. Every process that the service starts follows it as well.
ONLY_OWN_FILES = "DLLs\nLib\n.\nimport site\n"


def run(*command: str | Path, **more) -> str:
    done = subprocess.run([str(c) for c in command], check=True, stdout=subprocess.PIPE, **more)
    return done.stdout.decode()


def interpreter(python: Path) -> Path:
    return python / "python.exe" if WINDOWS else python / "bin/python3"


def install_python(python: Path, work: Path) -> None:
    env = os.environ | {"UV_PYTHON_INSTALL_DIR": str(work / "python")}
    run("uv", "python", "install", "--no-bin", PYTHON, env=env)
    (found,) = (p for p in (work / "python").glob(f"cpython-{PYTHON}-*") if not p.is_symlink())
    shutil.copytree(found, python, symlinks=not WINDOWS)
    for marker in python.rglob("EXTERNALLY-MANAGED"):
        marker.unlink()  # This copy belongs to the package, not to uv.


def install_packages(python: Path, work: Path) -> None:
    locked = work / "requirements.txt"
    only = ("--locked", "--extra", "cad", "--no-dev", "--no-emit-project")
    run("uv", "export", *only, "--output-file", locked, cwd=ROOT)
    into = ("uv", "pip", "install", "--python", interpreter(python), "--link-mode", "copy")
    run(*into, "--require-hashes", "--only-binary", ":all:", "--requirements", locked, cwd=ROOT)
    run("uv", "build", "--wheel", "--out-dir", work / "wheel", cwd=ROOT)
    (wheel,) = (work / "wheel").glob("*.whl")
    run(*into, "--no-deps", wheel, cwd=ROOT)


def visual_c_runtime() -> Path:
    """The copy that Microsoft offers for other programs, from the installed build tools."""
    vswhere = Path(os.environ["ProgramFiles(x86)"], "Microsoft Visual Studio/Installer/vswhere.exe")
    studio = run(vswhere, "-latest", "-products", "*", "-property", "installationPath").strip()
    found = sorted(Path(studio, "VC/Redist/MSVC").glob(f"*/x64/Microsoft.VC*.CRT/{RUNTIME}"))
    if not found:
        raise SystemExit(f"{RUNTIME} was not found in the build tools at {studio}")
    return found[-1]


def finish_for_windows(python: Path) -> None:
    for name in UNUSED:
        shutil.rmtree(python / name, ignore_errors=True)
    for name in ("tcl86t.dll", "tk86t.dll", "_tkinter.pyd"):
        (python / "DLLs" / name).unlink(missing_ok=True)
    # lib3mf, which the CAD library loads, needs this file and brings none. Windows has it only if
    # another program installed it.
    shutil.copy2(visual_c_runtime(), python / RUNTIME)
    (python / "python312._pth").write_text(ONLY_OWN_FILES, encoding="ascii")


def site_packages(python: Path) -> Path:
    return python / ("Lib/site-packages" if WINDOWS else "lib/python3.12/site-packages")


def licence_name(about: metadata.PackageMetadata) -> str:
    short = (about.get("License-Expression") or about.get("License") or "").strip()
    named = [c.split(" :: ")[-1] for c in about.get_all("Classifier", []) if "License ::" in c]
    if short and short != "UNKNOWN" and "\n" not in short and len(short) < 100:
        return short
    return ", ".join(named) or "See its licence text"


def write_licences(python: Path, folder: Path) -> list[str]:
    """One list with every Python package, and the licence texts that the packages contain."""
    lines, without = [], []
    folder.mkdir(parents=True)
    found = metadata.distributions(path=[str(site_packages(python))])
    for package in sorted(found, key=lambda d: d.metadata["Name"].lower()):
        name, version = package.metadata["Name"], package.version
        if name == "vehicle-engineering-studio":
            continue
        lines.append(f"{name} {version}: {licence_name(package.metadata)}")
        texts = [f for f in package.files or [] if is_licence(Path(package.locate_file(f)))]
        for text in texts:
            target = folder / f"{name}-{version}" / "-".join(text.parts[-2:])
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(package.locate_file(text), target)
        if not texts:
            without.append(name)
    own = next((p for p in (python / "LICENSE.txt", python / "LICENSE") if p.is_file()), None)
    if own:
        shutil.copyfile(own, folder / f"Python-{PYTHON}.txt")
    head = f"Python {PYTHON}: PSF-2.0\n"
    (folder / "PYTHON.txt").write_text(head + "\n".join(lines) + "\n", encoding="utf-8")
    return without


def write_library_licences(python: Path, folder: Path) -> None:
    """The compiled libraries inside Python and inside packages that bring no licence text.

    Stops at a library that libraries.json does not name, so that the list stays complete."""
    here = Path(__file__).parent
    known = json.loads((here / "libraries.json").read_text(encoding="utf-8"))
    site = site_packages(python)
    files = [f for f in python.rglob("*.dll") if not f.is_relative_to(site)]
    for package in metadata.distributions(path=[str(site)]):
        inside = [Path(package.locate_file(f)) for f in package.files or []]
        if not any(is_licence(f) for f in inside):
            files += [f for f in inside if f.suffix.lower() in (".dll", ".pyd")]
    unknown, used = [], set()
    for file in files:
        # Wheels add a hash: jpeg8-c8ae4649b8bcf41ec8bfd359bd6239ff.dll
        name = re.sub(r"-[0-9a-f]{32}$", "", file.stem.lower())
        name = name.split(".cp")[0]
        found = [
            n for n, entry in enumerate(known) if any(fnmatch(name, p) for p in entry["files"])
        ]
        used.update(found)
        if not found and name not in ("python3", "python312"):
            unknown.append(file.name)
    if unknown:
        raise SystemExit(f"Add these libraries to tools/package/libraries.json: {sorted(unknown)}")
    lines = []
    for n, entry in enumerate(known):
        if entry["files"] and n not in used:
            continue
        version = f" {entry['version']}" if entry["version"] else ""
        lines.append(f"{entry['name']}{version}: {entry['licence']}.")
        lines.append(f"    Source: {entry['source']}")
        if entry["texts"]:
            lines.append(f"    Text: {', '.join(f'libraries/{t}.txt' for t in entry['texts'])}")
    (folder / "LIBRARIES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copytree(here / "licences", folder / "libraries")


def is_licence(file: Path) -> bool:
    named = file.name.lower().startswith(("licen", "copying", "notice", "copyright", "unlicense"))
    return named and file.is_file() and file.suffix.lower() not in (".py", ".pyc", ".rs", ".js")


def write_window_licences(folder: Path) -> list[str]:
    """The same for the window: what its program and its page are made of. Needs `npm ci` first."""
    app = ROOT / "apps/desktop"
    target = ("--filter-platform", "x86_64-pc-windows-msvc") if WINDOWS else ()
    # Fetches the packages as well, so that their licence texts are there to copy.
    crates = json.loads(
        run(
            "cargo", "metadata", "--format-version", "1", "--locked", *target, cwd=app / "src-tauri"
        )
    )["packages"]
    parts = [
        (c["name"], c["version"], c["license"], Path(c["manifest_path"]).parent)
        for c in crates
        if c["source"]
    ]
    lock = json.loads((app / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    for place, about in lock.items():
        if place and not about.get("dev") and (app / place).is_dir():
            name = place.split("node_modules/")[-1]
            parts.append((name, about["version"], about.get("license"), app / place))
    lines, without = [], []
    for name, version, licence, home in sorted(parts):
        lines.append(f"{name} {version}: {licence or 'See its licence text'}")
        texts = [f for f in home.iterdir() if is_licence(f)]
        for text in texts:
            target = folder / f"{name.replace('/', '-')}-{version}" / text.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(text, target)
        if not texts:
            without.append(name)
    (folder / "WINDOW.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return without


def assemble(output: Path) -> None:
    work = output.with_name(output.name + "-work")
    for old in (output, work):
        shutil.rmtree(old, ignore_errors=True)
    output.mkdir(parents=True)
    python = output / "python"
    install_python(python, work)
    install_packages(python, work)
    if WINDOWS:
        finish_for_windows(python)
    (output / "service").mkdir()
    shutil.copy2(ROOT / "apps/desktop/sidecar/serve.py", output / "service")
    without = write_licences(python, output / "licences")
    if WINDOWS:
        write_library_licences(python, output / "licences")
    without += write_window_licences(output / "licences")
    # Compiled here once, so the first start is not slower than the later ones.
    checked = ("--invalidation-mode", "unchecked-hash")
    # Python's own files hold a few that are broken on purpose, so its exit code says nothing here.
    library = site_packages(python).parent
    command = [str(interpreter(python)), "-m", "compileall", "-q", "-j", "0", *checked, library]
    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # A pull request is built from a merge that nobody finds later, so CI names the commit itself.
    commit = os.environ.get("VES_COMMIT") or run("git", "rev-parse", "HEAD", cwd=ROOT).strip()
    (output / "package.json").write_text(json.dumps({"commit": commit, "python": PYTHON}) + "\n")
    shutil.rmtree(work)
    files = [f for f in output.rglob("*") if f.is_file()]
    print(
        json.dumps(
            {
                "folder": str(output),
                "files": len(files),
                "size_mb": round(sum(f.stat().st_size for f in files) / 1e6),
                "longest_path": max(len(str(f.relative_to(output))) for f in files),
                "without_licence_text": without,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    assemble(parser.parse_args().output.resolve())
