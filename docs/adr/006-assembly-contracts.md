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
- `disconnect_sockets` and `remove_joint` delete a mate or joint by ID. Use them before swapping
  partners or moving an instance to a part revision without the old socket.
- The 1,000,000 mm range applies to stored input. Computed poses may exceed it.
- Joint limits are radians or millimetres by joint kind. A joint moves an instance relative to its
  transform parent, about an axis in the parent frame.
- REST and CLI input is limited to 4 MiB, which fits the largest valid part. Text parameters are
  limited to 500 characters to keep that bounded.
- A quaternion may be up to 1e-6 off unit length. It is normalised when used, and stored as sent.
- Unknown bounds, mass or parameters stay null and need a reason.

## Compatibility

- Versions 1.0 and 1.1 are both accepted. A request without a version still means 1.0, so retries of
  earlier commands replay.
- A project stays at 1.0 until its first assembly edit. Older revisions remain readable.
- The first 1.1 write raises the store version to 2 in the same transaction. Older builds then refuse
  the store. There is no downgrade.
- Snapshots of 1.0 projects have no `assembly` key in storage, receipts or responses. PR 5 builds and
  strict 1.0 clients can therefore read them.
- An older build that is already running when a store moves to version 2 gets validation errors until
  it restarts. One 1.1 write locks older builds out of every project in that store.

## Limits

- `inspect_assembly` checks sockets at rest only. Solid interference, clearance and motion sweeps
  belong to M06-02.
- Each command stores a full snapshot twice, in the revision and in the receipt. A vehicle with
  hundreds of parts will grow the store quickly. M02-03 must address this before M06.
- Referenced artifact digests are not checked against the artifact store yet. M02-03 owns that.
