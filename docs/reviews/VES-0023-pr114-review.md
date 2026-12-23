# Review of PR 114: stored copy of the CI tools

Task VES-0023, independent Claude review. PR 114 (VES-0014), head `b8fbef5be504a1a497b943cd85b64c8b0c831f2b`, base `main`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.**

- By GitHub's cache rules a pull request cannot change the copy that other branches read. This is from reading, not from a trial. Somebody
  with write access can fill a copy for a parent branch and the pull requests into it, not for main.
- `actions/cache` is pinned to the commit of v5.0.5, checked with `git ls-remote`.
- Restored files need no second check: whoever can change main's copy can also change main's code. New pins give a new key.
- With downloads blocked, the installer used an unpacked copy at once, and Blender 4.5.9 started.
- Not proven before the merge: that a pull request job finds the copy.

**T114-1, low, optional.** `toolchain.yml` tries the download only once. The pull request jobs try four times.

## Retest at `0162e6cc51af3044e323ccf42e34fd5751313314`

**Verdict: PASS when CI is green.** T114-1 is closed: four attempts, and the last failure still fails the job.

- In the register, VES-0022 is now the only open task that may change `contracts/foundation-v1.json`, the only file in that folder.
- The desktop types can stay with VES-0036: an operation added to the CAD recipes as a trial does not change them.

Head `ef00bb07c4d15bde146246439ef3689be5804969` is confirmed too: it equals the automatic merge of `0162e6c` and main at `f7a7bee`.
