# Review of PR 197: Windows installer

Task VES-0023, independent Claude review. PR 197, head `dce5ac3728ff2f1b120e339430b4000ca0b56a59`, base `claude/desktop/parent` at `e50434a`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed yet** because of W197-1 and W197-2.

Checked by reading the code and the installer template of tauri-bundler 2.11.1, and by unpacking the installer of run 51619671312 (`490c761`). The installer
was not run here, because Wine crashes on this machine.

**Findings**

- **W197-1, medium, from reading: the installer can delete a person's own folders.** Before it copies files it deletes `python`, `service` and `licences` in the
  chosen folder, without checking that an earlier installation is there. A typed path or `/D=` is taken as it is.
- **W197-2, medium: the licence list is not complete.** cadquery-ocp-novtk brings 71 libraries. The list names only Open CASCADE for it, the text of the LGPL-2.1
  is missing, and others such as FreeImage, LibRaw and OpenEXR (by file name) are not listed for this package.
- **W197-3, low, from reading:** with a damaged installation the window falls back to developer settings and names a path of the build machine.
- **W197-4, low, from reading:** the installer does not check that the old files are gone. A service or CAD job that is still ending may hold some of them.

**What held**

- Uninstalling keeps the projects, also with "Delete the application data" and `/DELETEAPPDATA`.
- The installer matches its published SHA-256 number.
- Every program file, the window included, finds its libraries by name in the package or in Windows.
- Python looks only at its own files. No test or developer tools are inside. The longest path has 141 characters.

**Not covered**

- Running the installer by hand, Windows 10, antivirus programs, a computer without WebView2, and an update from a different version.
