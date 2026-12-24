# Review of PR 203: the Windows package test builds the sample car

Task VES-0023, independent Claude review. PR 203, head `537a4983719455e22b7497979534648bf07630d2`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict: PASS** once CI is green, with one low finding. W197-5 is closed.

**Findings**

- **D203-1, low here, but needed before a person gets an installer: a finished build looks as if nothing happened.** After four minutes the view is empty and says
  "Next: build the vehicle", the status line says "Started a build of revision 8.", and the result is out of sight below. Seen in the picture of the Windows run.

**What held**

- Run 51644929609: the installed program built one CAD part after 19 s and the whole sample car in 243 s, without Blender. "Built, and its checks passed".
- Files in use and a foreign folder were refused as before. 364 program files were checked, 0 libraries are missing.
- The unpacked installer matches `SHA256.txt`, and its `package.json` names the head of the pull request.

**Not covered**

- Running the installer by hand, Windows 10, antivirus programs, a computer without WebView2.
