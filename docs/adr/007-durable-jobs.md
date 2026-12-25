# ADR-007: Durable jobs, generation graph, rollback and store version 3

Status: implemented for M02-03; independent review pending. Supersedes the store version rules in
ADR-006 under "Compatibility". Its schema 1.0 and 1.1 rules still hold.

## Jobs

- Jobs live in the project SQLite store. `JobService` submits, reads and cancels. `JobRunner` runs
  them. REST and MCP servers start one runner; `ves run-jobs` drains the queue from the CLI.
- Each attempt is a separate Python process that runs one function named by the allowlist
  `JOB_TYPES`. A request can never name a module, command or path.
- Submission needs the current base revision and a unique key. The same key and input returns the
  same job, even after the project has moved on. Different input under a used key is a conflict.
- Jobs queued from one base revision cannot all commit. The first one that commits moves the project,
  and the others do their work and then fail with `stale_revision`. Queue the next committing job after
  the previous one has finished.
- A runner holds a 15 second lease and renews it. If the service dies, any runner requeues the job
  after the lease expires. Workers end when their service dies. Each attempt has its
  own lease token and directory, so a late runner cannot publish over a newer attempt.
- Job success, its project command and its graph build are one transaction. A failed, cancelled or
  timed-out job never changes the project. If the project moved while a committing job ran, the job
  fails with `stale_revision`. Its output is not merged.
- A job records its job type version. It fails with `generator_version`, and nothing is built, if the
  runner or worker that picks it up has another version. Submit it again after an upgrade.
- Crashes and lost workers are retried, up to `max_attempts` (default 3, limit 5), with a growing
  delay. A service crash uses an attempt, so a job that kills the service cannot loop. A clean stop
  does not. Timeouts and failures reported by the worker are final, unless the worker marks the
  failure retryable.
- Cancel wins until the success transaction commits.
- Output files become digest-addressed artifacts. Failed attempts keep their request, log and
  partial output under `jobs/<job>/<attempt>/`. The successful attempt is removed. A cancelled job
  keeps nothing, not even its earlier failed attempts.
  If a folder cannot be deleted, for example because another program holds a file open on Windows, the
  runner tries again for a few seconds, says so in its output and leaves the note
  `jobs/<job>/<attempt>.remove`. Each start of a runner deletes the noted folders,
  everything of cancelled jobs, and finished attempts of jobs that succeeded. It only looks into the
  folders of jobs that are in the store.
- The folders of failed attempts can hold a copy of a person's model, and they never go by themselves.
  `GET /v1/kept-files` lists them for all projects, one entry per ended job, and
  `DELETE /v1/jobs/{job_id}/kept-files` deletes those of one job. The job stays in the history. A job that
  is queued or running is neither listed nor deleted. "All" is one delete for each listed job, so nothing
  goes that the person has not seen. What another program holds open stays listed as `delete_pending`
  until the next start. If even the note for that cannot be written, the answer is the error
  `files_in_use`. A damaged job record hides no other job: what cannot be read in it is null, and its
  files can still be deleted. MCP can list but not delete: that is for a person.
- Deleting only takes folders at `jobs/<job>/<attempt>/` of a job in the store and never follows a link.
  If someone replaces `jobs` or a folder in it with a link, VES neither lists nor deletes what is there,
  not even for a cancelled job.

### Adding a job type

Add one `register(JobType(...))` call in `src/ves/jobs.py` with a name, version, a strict Pydantic
parameter model and `"module:function"`. The function takes a `JobContext`, creates
`context.output`, writes its files there and returns a JSON report. Raise `JobFailure` for a clear
failure. The module is imported only in the worker, so CAD and Blender packages never load in the
service. An optional `commit` function turns the result into one project command.
A type that needs a program, not only a package, names what is missing with `check_ready`.
A type with `uses_assembly` gets the assembly of the job's base revision. Revisions never change, so a
later edit cannot reach a queued job. `check_assembly` can refuse an unsuitable one at submission.
Such a type cannot build a graph node, because the node's fingerprint does not cover the assembly.
Then regenerate `contracts/`.

## Generation graph

- The graph is project data (schema 1.2), revisioned with the snapshot and separate from the
  transform tree and mates. Projects without a graph have no `graph` key, so they stay readable to
  strict 1.0 and 1.1 clients. Cycles and unknown inputs are rejected.
- A node names its generator, version, parameters, input nodes, and the vehicle dimensions and
  materials it reads. Its fingerprint covers all of these and the fingerprints of its inputs.
- Dirty is derived: a node is clean when a finished build exists for its current fingerprint and all
  its output files are present. Graph status lists built nodes with a lost file in `missing_outputs`
  too. Build the node again to restore the file. The check does not read the file contents. A
  wheelbase change therefore reaches the body but not the rim. A rollback makes earlier builds
  valid again without rebuilding.
- A job with `node_id` takes its type and parameters from the node. Its inputs are frozen at
  submission and must be clean. It may finish after the project moves, because the build counts only
  for the inputs it used.
- A rebuilt input with identical output still dirties the nodes after it.

## Rollback

- `rollback` restores the vehicle spec, assembly and graph of an earlier revision as a new
  revision. Checkpoints and all history stay. Rolling back a rollback is the redo.
- Part revision numbers and the vehicle ID are remembered outside the snapshot. After a rollback, a
  part number that was already used cannot be given a second meaning.

## Store version 3

Every command used to store the full snapshot twice as text. A revision is now one zlib-compressed
snapshot with a SHA-256 digest, checked on every read. A receipt refers to its revision and holds no
snapshot. A damaged revision gives `revision_corrupt`, never a wrong vehicle, and does not affect
other revisions.

Measured on Linux with 300 synthetic parts, one instance each, built by 600 commands. Sizes are for
snapshots with random UUIDs:

| | 2 sockets per part | 8 sockets per part | 2 sockets, then 2,000 more edits |
| --- | --- | --- | --- |
| Version 2 | 222 MB | 513 MB | 1,709 MB |
| Compressed snapshots (chosen) | 15 MB | 31 MB | 117 MB |
| Deltas with a keyframe every 50 revisions | 0.5 MB | 0.9 MB | 3 MB |

Compressed snapshots were chosen because they are simple, each revision stands alone, and the size is
acceptable at 300 parts. Average time per command stayed at 12 ms, against 13 ms for version 2. Growth
is still one compressed snapshot per command, about 50 KB at 300 parts. Reconsider deltas if projects
reach thousands of parts or tens of thousands of commands.

- Opening a version 1 or 2 store writes `projects.v<version>.backup.sqlite`, then migrates in one
  transaction. A crash or full disk leaves the old store as it was. Several processes opening it at
  once migrate it once. A 220 MB store written by the version 2 build took 7 seconds.
- Opening a version 3 store takes no write lock, so it can be opened and read while another process is
  writing. A new store or an older one needs the lock once, to create or migrate its tables.
- The `revision_log` table holds the command and UTC time of each revision for `list-revisions`. The
  first builds of version 3 did not have it. A current build adds and fills it on opening, and those
  builds ignore it, so the version number stays 3. Revisions made before the log existed have no time.
  If one of those builds writes to a store that already has the log, its revisions have no command
  either, because the log is filled only once. The listing shows null for whatever is missing.
- Old revisions are kept byte for byte, and old retries replay. A receipt that disagrees with its
  revision keeps its own copy.
- Damaged history stops the upgrade of the whole store: a revision that is missing, is not JSON or
  belongs to another row, a damaged receipt, or a latest revision that is not a valid snapshot. The
  `revision_corrupt` error names the project and the revision or receipt. The old store is unchanged,
  so an older build can still open it. Nothing is skipped or repaired automatically.
- The backup is never deleted automatically and needs as much disk space as the old store.
- Older builds refuse a version 3 store. Stop older servers before the upgrade, because they check the
  version only at start.
- Storage failures are reported as `store_busy` (503, retry), `store_error` (503) or `out_of_range`
  (422).

To go back to an older build, use the backup. All work done after the upgrade is lost.

1. Stop every VES process that uses the data directory.
2. Move `projects.sqlite`, `projects.sqlite-wal` and `projects.sqlite-shm` to another folder. The last
   two may not exist. If an old `-wal` file stays, SQLite applies it to the backup and corrupts it.
3. Copy `projects.v<version>.backup.sqlite` to `projects.sqlite`.
4. Start the older build. A current build would upgrade the store again.

## Artifact checks

- A new part revision is rejected with `artifact_missing` unless every digest it names is in the
  project's artifact store and intact.
- Existing revisions, retries and rollbacks are never rejected for a missing artifact. `inspect`
  reports each gap as an `artifact-missing` error instead. It checks presence only.
- Artifacts live in `artifacts/` below the data directory and are shared by all its projects. Only
  jobs and local Python code can add them; upload is not exposed.

A type that can clash with the project sets `needs_commit`. It is asked at submission, so a job that can
never succeed is refused before it runs, and again inside the success transaction. `cad-recipe` uses it
so that one part ID and revision can mean only one recipe. See docs/runbooks/cad.md.

### Job files over REST

`GET /v1/jobs/{job_id}/artifacts/{name}` returns one output file of a job, with the same bearer token as
every other route. `name` is only compared with the files in the job record, so a request can never give
a path. The whole file is read and checked against its digest and the 64 MiB limit before the first byte
is sent.

The file is then sent in blocks of 64 KiB, so a slow or stalled download does not hold all of it in
memory. The same open file is checked and sent, so replacing it has no effect. Another program could
still write into it, so each block is compared with the check again before it is sent. If a block has
changed, the connection is cut without sending it, and `Content-Length` shows that the file is
incomplete.

A stalled download keeps one connection and one open file until the client leaves, because sending has
no time limit. On Windows an open file cannot be deleted.

- The content type is always `application/octet-stream`, sent as an attachment with `nosniff`, so a
  browser never opens a file as a page.
- 404 `not_found`: no such job, or the job does not list that file.
- 404 `artifact_missing`: the job lists the file, but it is no longer in the store.
- 409 `artifact_corrupt`: the stored bytes do not match their digest.
- 422 `artifact_limit`: the stored file has grown past the limit, so it is damaged.
- 422 `unsafe_artifact`: the stored file is a link, which is never followed.
- 503 `store_error`: the file cannot be read now.

## Worker processes

`ves.process.Worker` starts every worker. Jobs and CAD recipes use it.

| | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Means | Job object | Process group with a small guard process | As Linux |
| Memory limit | Worker and children together | Address space of each process | None |
| Worker ends, crashes, times out or is cancelled | Its children are stopped | Same | Same |
| Service is killed | Worker and children are stopped | Same | Same |

- `JobType.memory_bytes` sets the limit, 4 GiB by default. A type whose worker starts another limited
  process needs more than that process, because Windows counts both.
- A lower limit set outside VES stays in force. On Linux, reports and `ves capabilities` show the limit
  that applies. On Windows they show the limit VES set, because an outside one is not visible.
- If a worker cannot be started, for example because its limit is refused, the job fails at once with
  `worker_start_failed`.
- Every worker with a memory limit gets one thread each for the maths libraries and two memory pools of
  the C library, whatever is set outside. Otherwise each processor core reserves address space: with 24
  cores a car body failed after seconds, before its work began.
- A Python worker that runs out of memory fails with `memory_limit` and is not retried. If it dies
  first, for example inside a CAD library, the result is `worker_crashed`.
- On Linux and macOS, a process that moves itself to a new session or group is not stopped. On Linux,
  a worker with several children can use the limit once per process. A shared limit would need cgroup
  rights that a normal user often lacks.
- A Windows worker starts suspended and joins its job object before it runs, so no child can escape.

## Limits

- Workers have a time limit and a memory limit but no CPU cap, and run as the same OS user.
  Isolation protects the service from crashes. It is not a security sandbox.
- Workers receive only the environment variables listed in `PASSED_ENVIRONMENT`. A job type that needs
  another one must add it there. Files the OS user can read are still readable.
- Output is limited to 64 files, directly in the output directory. Each may have 16 MiB, or what the job type
  allows with `JobType.artifact_bytes`, 64 MiB at most. Download, backup and restore accept files up to
  64 MiB. Builds from before VES-0036 refuse files over 16 MiB, also in a backup.
- A request without `timeout_s` gets the time limit of its job type, `JobType.timeout_s`, 120 s by default.
- `ves capabilities` shows both limits for each job type, and in `missing` why a type is not available.
- A killed process or a crash of the operating system during a backup can leave `.backup-*` files,
  which are safe to delete.
- Leases use the wall clock. A large clock change can cause an extra attempt, but not a second
  result.
- Old jobs and unreferenced artifacts are not cleaned up. Files of failed attempts go only when a
  person deletes them.
