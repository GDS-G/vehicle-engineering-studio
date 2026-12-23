# Foundation architecture

The initial executable vertical slice lives in `src/ves`. Modules will be extracted into the P17
monorepo packages as real seams and clients arrive; empty application/package placeholders are
not implemented services. See ADR-005.

| Module | Responsibility | Current boundary |
| --- | --- | --- |
| contracts.py | Pydantic schemas 1.0 and 1.1, UUIDs, dimensions/unknowns, typed commands | Passenger-car planning and assembly records |
| assembly.py | Parts, sockets, materials, instances, joints, mates and rest-pose socket findings | Records and checks only; it does not build geometry |
| service.py / ProjectService | SQLite WAL, serialized writes, immutable revision snapshots, receipts | One local OS user; no multi-user ACL |
| service.py / ArtifactStore | SHA-256 blobs, complete atomic publication, digest readback | Internal bytes interface; no upload endpoint |
| api.py | Bearer-authorized local REST and OpenAPI | Loopback only; no remote hosting qualification |
| cli.py | JSON operator commands, doctor, process launch | No arbitrary code tools |
| mcp.py | Local stdio MCP using the same ProjectService | Five actual tools; no remote transport |
| cad_worker.py | Allowlisted 10×20×30 mm box, STEP/BREP roundtrip and hashes | Separate bounded subprocess, not an OS sandbox |
| capabilities.py | Actual installed versions and unavailable reasons | Installation is not qualification |

`BEGIN IMMEDIATE` serializes project writers across local processes. A command checks its persisted
receipt before its base revision: an exact retry returns the original result even after later edits.
Different input under the same key returns 409. An unrecognized schema, invalid dimension or
stale base never inserts a revision. Dry runs validate against current state and write no receipt.
Creation keys also replay the initial project snapshot. The store
version is 1 until the first schema 1.1 write, which raises it to 2 in the same transaction. Builds
that support only version 1 then refuse the whole store. There is no downgrade; do not manually
alter user_version. See ADR-006.

Checkpoints are revision pointers, not vehicle approvals, backup archives or rollback commands.
Published states are not reachable. The store records draft specs and makes no geometry claims.
Artifacts use same-filesystem atomic hard links after fsync; local filesystems must support that
operation. Readers validate digest and size. The prototype trusts the local OS account/storage root;
it is not hardened against a malicious process already running as that user.

Production approval, project ACLs, durable jobs/cancellation/restart, dependency DAG,
geometric intake, viewport, archive backup/restore,
Blender and all engine adapters are outstanding. The source CAD test is independent of project
admission, so a passing box cannot be used to bypass the mandatory vehicle-input gate.
