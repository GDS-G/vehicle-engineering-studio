# Install the studio on Windows

This is for people who want to use the studio, not change it. You need Windows 10 or 11 with 64 bit, and nothing
else: no Python, no Git and no command line.

## Get it

1. Sign in to GitHub and open **Actions**, then **Windows package** in this repository.
2. Open the newest run with a green mark. Under **Artifacts**, choose **Vehicle-Engineering-Studio-Windows**.
   GitHub keeps it for 30 days.
3. Unpack the ZIP file and double-click the file that ends in `setup.exe`.
4. Open **Vehicle Engineering Studio** from the Start menu.

The installer works for you alone and asks for no administrator. If the computer has no WebView2, it downloads it
from Microsoft. Most computers have it.

Keep the folder that the installer suggests, or choose an empty one. It stops if the folder already has a folder
named `python`, `service` or `licences` that is not its own.

There is no published release yet.

## The Windows warning

Windows says **Windows protected your PC**, because the program has no paid signature that names its publisher. That
does not mean that something was found. **More info** and then **Run anyway** starts it. Do that only with a file from
this repository. To check it, open PowerShell in the unpacked folder, enter `Get-FileHash *setup.exe`, and compare the
number with `SHA256.txt`.

## Your projects

They are in `%APPDATA%\studio.ves.desktop\projects`, apart from the program. A new version uses them again, and
uninstalling leaves them alone, even if you tick **Delete the application data**.

Before a new version, press **Back up all projects** under **Settings and disk space** on the start page. Save the file
on another disk. **Restore a backup** in the same place brings it back. Versions without these buttons need a copy of the
folder instead, made while the studio is closed. [desktop.md](desktop.md) says more about both buttons, and
[backup.md](backup.md) about the commands.

To install a new version, close the studio and run the new installer. If a job is still ending, it waits up to 30
seconds. After that it says so and changes nothing.

## What is not inside

Blender. Everything works without it except the export of a project to a GLB file.

## For developers

The workflow `.github/workflows/windows-package.yml` makes the installer and tries it: install into a path with
spaces, create a project, build a CAD part, close, open again, uninstall. The steps by hand, on Windows with Visual
Studio's C++ build tools, from the repository root:

```
npm ci --prefix apps/desktop
python tools/package/assemble.py --output Build/package
uv run --no-project --with pefile==2024.8.26 python tools/package/check_libraries.py Build/package
cd apps/desktop
npm run tauri -- build --config src-tauri/tauri.package.conf.json -- --locked
```

The installer is then in `src-tauri/target/release/bundle/nsis`.

- An installed window uses the folders `python` and `service` beside itself and ignores `VES_REPO`, `VES_PYTHON` and
  every other Python. If they are missing, a program from the installer says so and asks to install again. A program
  that you built yourself then works from the repository, as [desktop.md](desktop.md) describes.
- The test in CI uses the installed program like a new user. It also builds the whole sample car, on a computer without
  Blender, saves a backup and restores it.
- The same workflow tests a new version over an older one. Start it by hand with the run IDs and the SHA-256 of both
  installers. The older version makes a project with a changed size, a kept drawing and a build. The test installs the
  new one over it, compares everything, builds again, uninstalls, and compares the files once more.
- `check_libraries.py` fails if a program file needs a library that neither the package nor Windows has. A build
  machine has far more installed than most computers, so no other test would show that. `msvcp140.dll` is such a
  library: the CAD library needs it, and the package takes it from Microsoft's build tools.
- `licences` in the program folder lists the Python packages, the parts of the window and the compiled libraries inside
  them, with their licences and texts. A library that `tools/package/libraries.json` does not name stops the build.
