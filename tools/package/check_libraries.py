"""Find libraries that a Windows package needs but neither brings nor can expect from Windows.

    uv run --with pefile==2024.8.26 python tools/package/check_libraries.py Build/package

A build machine has far more installed than the computer of a person, so a missing library does not
show in any test there. This reads what every program file asks for and fails on an unknown name.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pefile

# Part of every supported Windows. Do not add msvcp140, vcruntime140 or mfc140u: they are not.
WINDOWS = set(
    """aclui activeds advapi32 bcrypt bcryptprimitives cabinet cfgmgr32 combase comctl32 comdlg32
    credui crypt32 dbghelp dsound dwmapi dxgi gdi32 gdiplus imm32 iphlpapi kernel32 ktmw32 loadperf
    lz32 mpr msi msimg32 msvcrt mswsock ncrypt netapi32 normaliz ntdll ntdsapi odbc32 ole32 oleacc
    oleaut32 opengl32 pdh powrprof propsys psapi query rasapi32 rpcrt4 secur32 setupapi sfc
    shell32 shlwapi ucrtbase urlmon user32 userenv uxtheme version wevtapi winhttp wininet
    winmm winspool ws2_32 wsock32 wtsapi32""".split()
)
# Parts of pywin32 that VES never loads. They want libraries that the package leaves out.
NOT_LOADED = {
    "dde.pyd": "mfc140u.dll",
    "exchange.pyd": "msvcp140.dll",
    "mapi.pyd": "msvcp140.dll",
    "pythonwin.exe": "mfc140u.dll",
    "win32ui.pyd": "mfc140u.dll",
    "win32uiole.pyd": "mfc140u.dll",
}


def wanted(file: Path) -> set[str]:
    tables = ("IMAGE_DIRECTORY_ENTRY_IMPORT", "IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT")
    with pefile.PE(str(file), fast_load=True) as image:
        image.parse_data_directories([pefile.DIRECTORY_ENTRY[name] for name in tables])
        found = [
            *getattr(image, "DIRECTORY_ENTRY_IMPORT", []),
            *getattr(image, "DIRECTORY_ENTRY_DELAY_IMPORT", []),
        ]
        return {entry.dll.decode().lower() for entry in found}


def missing(folder: Path) -> tuple[int, dict[str, list[str]]]:
    files = [f for f in folder.rglob("*") if f.suffix.lower() in (".dll", ".pyd", ".exe")]
    brought = {f.name.lower() for f in files}
    lacking: dict[str, list[str]] = {}
    for file in files:
        for name in wanted(file):
            known = Path(name).stem in WINDOWS or name.startswith(("api-ms-win-", "ext-ms-win-"))
            if name in brought or known or NOT_LOADED.get(file.name.lower()) == name:
                continue
            lacking.setdefault(name, []).append(str(file.relative_to(folder)))
    return len(files), lacking


if __name__ == "__main__":
    count, lacking = missing(Path(sys.argv[1]))
    for name, users in sorted(lacking.items()):
        print(f"{name} is missing. Needed by {', '.join(sorted(users)[:5])}")
    if not count:
        raise SystemExit("No program files found")
    print(f"{count} program files checked, {len(lacking)} libraries missing")
    raise SystemExit(1 if lacking else 0)
