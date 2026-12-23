# Foundation architecture

The initial executable vertical slice lives in `src/ves`. Modules will be extracted into the P17
monorepo packages as real seams and clients arrive; empty application/package placeholders are
not implemented services. See ADR-005.

| Module | Responsibility | Current boundary |
| --- | --- | --- |
| contracts.py | Pydantic schemas 1.0 to 1.4, UUIDs, dimensions/unknowns, typed commands, jobs, graph records and traced outlines | Passenger-car planning, assembly and generation records |
| assembly.py | Parts, sockets, materials, instances, joints, mates and rest-pose socket findings | Records and checks only; it does not build geometry |
| service.py / ProjectService | SQLite WAL, serialized writes, immutable revision snapshots, receipts | One local OS user; no multi-user ACL |
| graph.py | Generation graph, build order and derived dirty state | Records what must be rebuilt; it does not build |
| jobs.py | Durable queue, leased runner and allowlisted worker processes | Time and memory limits; no CPU cap |
| process.py | Starts workers with a memory limit and ends their child processes with them, also when the service is killed | Windows job object or Linux address space; not an OS sandbox |
| service.py / ArtifactStore | SHA-256 blobs, complete atomic publication, digest readback | Internal bytes interface; no upload endpoint |
| api.py | Bearer-authorized local REST and OpenAPI | Loopback only; no remote hosting qualification |
| cli.py | JSON operator commands, doctor, process launch | No arbitrary code tools |
| mcp.py | Local stdio MCP using the same ProjectService | Twelve actual tools; no remote transport |
| cad_worker.py | Allowlisted 10×20×30 mm box, STEP/BREP roundtrip and hashes | Separate bounded subprocess, not an OS sandbox |
| cad/ | Typed recipes built in a separate process, STEP and BREP read-back | Synthetic and preliminary test parts only; also the `cad-recipe` job type. Booleans are checked against their inputs. Reported bounds can be too large for some cut curved shapes |
| mesh/ and workers/ | Assembly to GLB through pinned Blender, checked without Blender | Rest pose only; the worker ships in the wheel; also runs as a job, see runbooks/blender-jobs.md |
| apps/desktop/ | Tauri window over the REST API; starts and stops it | Project picker and revision history; edits position only |
| backup.py | Backs up, checks and restores the whole store with one command each | Does not yet report every damaged record |
| capabilities.py | Actual installed versions and unavailable reasons | Installation is not qualification |

`BEGIN IMMEDIATE` serializes project writers across local processes. A command checks its persisted
receipt before its base revision: an exact retry returns the original result even after later edits.
Different input under the same key returns 409. An unrecognized schema, invalid dimension or
stale base never inserts a revision. Dry runs validate against current state and write no receipt.
Creation keys also replay the initial project snapshot. Opening
a store of version 1 or 2 backs it up and migrates it to version 3 in one transaction. Older builds
then refuse the whole store. The only way back is the backup, which loses later work; do not manually
alter user_version. See ADR-007.

Checkpoints are revision pointers, not vehicle approvals or backup archives. The `rollback` command
restores an earlier design as a new revision and keeps all history.
Published states are not reachable. The store records draft specs and makes no geometry claims.
Artifacts use same-filesystem atomic hard links after fsync; local filesystems must support that
operation. Readers validate digest and size. The prototype trusts the local OS account/storage root;
it is not hardened against a malicious process already running as that user.

Job success, its project command and its graph build are one transaction, so a failed, cancelled or
interrupted job never changes the project. The `cad-recipe` job type builds a synthetic or
preliminary test recipe and defines its part in one revision. The Blender export
also runs as a job; `docs/runbooks/blender-jobs.md` gives its inputs, limits and errors.

A store keeps the command and UTC time of each revision. Revisions made before that change have no time.

Production approval, project ACLs, geometric intake, archive export and all engine adapters
are outstanding. The source CAD test is independent of project
admission, so a passing box cannot be used to bypass the mandatory vehicle-input gate.
