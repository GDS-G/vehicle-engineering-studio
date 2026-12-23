# ADR-006: Assembly contracts, schema 1.1

Status: implemented for M02-02; independent review pending.

## Decisions

- `src/ves/assembly.py` owns parts, sockets, materials, instances, joints and mates. All use stable
  UUIDs. Slugs are readable aliases.
- A transform is a unit quaternion (xyzw) and a translation in mm. It maps child coordinates to the
  parent frame. Scale is never stored, so a shape change always means a new part revision.
- The generation graph, transform tree and mating graph are separate. The transform tree rejects
  cycles. Mates may form loops because they never drive a transform.
- Part revisions are immutable and sequential. An instance pins one revision, so a new revision
  never changes an assembled vehicle until someone re-attaches the instance.
- Mated sockets are coincident and share one orientation at rest. Each socket has its own tolerance
  and the tighter one applies. P17's 1 mm and 1 degree are fixture values, not defaults.
- Misfit is a finding, not a rejected edit. Work in progress must be saveable. Broken references
  are rejected.
- Joint limits are radians or millimetres by joint kind. A joint moves an instance relative to its
  transform parent, about an axis in the parent frame.
- Unknown bounds, mass or parameters stay null and need a reason.

## Compatibility

- Versions 1.0 and 1.1 are both accepted. A request without a version still means 1.0, so retries of
  earlier commands replay.
- A project stays at 1.0 until its first assembly edit. Older revisions remain readable.
- The first 1.1 write raises the store version to 2 in the same transaction. Older builds then refuse
  the store. There is no downgrade.
- Snapshots now include an `assembly` key, which is null for 1.0 projects. A strict 1.0 client must
  allow that key.

## Limits

- `inspect_assembly` checks sockets at rest only. Solid interference, clearance and motion sweeps
  belong to M06-02.
- Each command stores a full snapshot twice, in the revision and in the receipt. A vehicle with
  hundreds of parts will grow the store quickly. M02-03 must address this before M06.
- Referenced artifact digests are not checked against the artifact store yet. M02-03 owns that.
