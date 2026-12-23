# Review of PR 69: job files are sent in checked blocks

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 69 was not edited.

Reviewed: VES-0033 at `ef4ad5fd6d2c9327d824af9b4a399d87e8db593e`, compared with main.

**Verdict: pass, no findings.** J44-1 is closed.

Checked on a real server with a file of 16 MiB:

- 40 clients that never read: the server stays at 77 MB and still answers others.
- 24 clients at once: 96 complete downloads, 71 MB at most.
- The file was changed, cut, grown, replaced, deleted or turned into a link while it was sent. No wrong byte arrived. Either the
  original is finished or the connection is cut.
- Three writers changed the file all the time during 60 downloads. No wrong byte arrived.
- No stored file stays open after complete, cut and abandoned downloads.
- Codes before the first byte: 404 missing, 409 corrupt, 422 too large or a link, 503 a folder in its place.
- 130 adapter, core and job tests, ruff and contracts pass.

Note: each cut download writes a traceback to the server log.
