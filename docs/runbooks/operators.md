# Local operator runbook

Use the same checkout/environment/data root for all local adapters. Specify a full absolute data
root in client configuration so different working directories cannot silently create separate stores.

## Draft planning command

Create a project and use its returned UUID and current revision:

```json
{
  "schema_version": "1.0",
  "project_id": "<returned-project-uuid>",
  "base_revision": 0,
  "idempotency_key": "checkpoint-before-first-edit",
  "operation": "create_checkpoint",
  "args": {"label": "Before first edit"},
  "dry_run": false
}
```

`set_vehicle_spec` uses the same envelope and a VehicleSpec object as args. A planning example is
`fixtures/kaito-lumi-planning.json`; it is not approved source input. All missing dimensions require
unknown reasons. Retry identical commands with the same key after disconnect; on stale revision
read the latest snapshot and replan with a new key. On key conflict do not blindly retry.

Assembly edits use the same envelope with `"schema_version": "1.1"`: `define_part`,
`define_material`, `attach_component`, `detach_component`, `define_joint`, `remove_joint`,
`connect_sockets` and `disconnect_sockets`. One request may be up to 4 MiB. See ADR-006.

Graph edits and rollback use `"schema_version": "1.2"`: `define_node`, `remove_node` and `rollback`.
See ADR-007.

Traced outlines use `"schema_version": "1.3"`: `define_outline` and `remove_outline`. An outline traced
from a private drawing is private too. See ADR-008.

Vehicle sizes use `"schema_version": "1.4"` when they hold `construction` (`ladder` or `unibody`),
`body_type` (`three_box`, `two_box`, `van` or `pickup`), or `front_track_mm` and `rear_track_mm` in
place of `track_mm`. The length may differ from wheelbase plus overhangs by up to 1 mm, because
published sizes are rounded; more than 0.01 mm needs version 1.4.
A graph node that depends on one of these new fields needs 1.4 too.

Vehicle sizes need `"schema_version": "1.5"` when they hold `tyre_diameter_mm` or `tyre_width_mm`, or
when they do not fit together: a length more than 1 mm away from wheelbase plus overhangs, or a track
wider than the vehicle. Such sizes are kept, and the vehicle build reports each one as a conflict.
Before 1.5 they were refused.

## Projects and revisions

`ves list-projects` and `ves list-revisions <project id>` show 100 entries by default and up to 500 with
`--limit`. For the next page, pass the last project ID with `--after` or the last revision with `--before`.
Revisions are listed newest first. A revision made by an older build has no time, and a project whose
stored creation request is damaged has no name; use its ID.

## Jobs

Queue a job with `ves submit-job <file>`, then read it with `ves get-job <id>`. Jobs run while the REST
or MCP server is open, or with `ves run-jobs`. `ves list-jobs`, `ves cancel-job` and
`ves graph-status` cover the rest. Use a new key for each new job; the same key and input returns the
same job. `ves capabilities` lists the job types and their parameters.

`ves concerns <id>` lists what to look at in a finished vehicle build, without the rest of its report.

Failed attempts keep their files, which can hold a copy of the model. `ves kept-files` lists them.
`ves delete-kept-files --job-id <id>` deletes those of one job, `--all --yes` those of all ended jobs.

## Build rules

`ves build-rules` lists how vehicles are built: the public rules and those of this data folder.
`ves propose-build-rule <file>` proposes one; a person confirms or withdraws it in the studio window.
`ves deviations <project id>` lists what a person accepted for one vehicle although it breaks a rule. Send
the same `idempotency_key` again only for the same request. See ADR 012. Example file:

```json
{
  "text": "The test bracket has four holes.",
  "unchecked": "A person looks",
  "decided_by": "team",
  "idempotency_key": "rule-four-holes"
}
```

To have another value than a public rule, add `"replaces": {"rule_id": "S1", "version": 1}` with the version
that you read. Once confirmed, the new rule counts instead of it, for its `parts` or, without them, for all.
`"only_project": "<project id>"` makes it a rule for the vehicle of that project alone. If the public rule has
changed or another rule replaces it already, the answer is `stale_version`: read the list again. 

To confirm such a rule, name its `replaces` and `vehicle` in the request as the rule has them. This says that
the person has seen what the rule does. Without it the answer is `not_shown`, and nothing is confirmed. In a
change of a rule, a field that you leave out stays as it is. Only `null` clears it: with `"replaces": null` the
public rule counts again.

### Check a finished build

A `build-rules-check` job measures the parts of a vehicle build that succeeded. Its only parameter is
`build_job_id`. It uses the rules as they are when it is submitted. A rule that is not met does not fail
the job and does not change the result of the build. `ves rule-report <job id>` shows the rules,
`--rule S5` the findings of one. `not_checked` means that nobody looked, not that all is well.
`open_places` names each seam or other place that could not be measured in whole, with the reason, and
`missing` the planned parts that were not built. A build that does not list its parts in `subject.json` is
refused with `no_part_list`: build the vehicle again.
A person can accept a finding for one vehicle. It stays `not_met` and is shown as accepted.

## Drawings and disk space

`ves storage` shows the disk space by use for all projects. `ves drawings <project id>` lists the kept
drawings of one project. `ves delete-unused-drawings` deletes those that no view and no saved outline
uses and that were not used in the last 24 hours. `ves delete-drawing <project id> <digest>` deletes one;
add `--in-use` if a view or outline still names it. Deleting is final.

`ves activity` lists each picture that an AI client read, and each deletion of a drawing or of leftover
job files, with the time, the way in and the size. The last 10,000 reads and the last 10,000 deletions are
kept. `--deletions` leaves out the reads. The name of a drawing is shown only while it is kept.

`ves settings --keep-drawings on_request` keeps a drawing only when a person asks for it. The default,
`on_load`, keeps it as soon as it is loaded. See ADR-011.

Example job file:

```json
{
  "schema_version": "1.2",
  "project_id": "<returned-project-uuid>",
  "base_revision": 0,
  "idempotency_key": "first-cad-smoke",
  "job_type": "cad-smoke"
}
```

The `cad-recipe` job type builds a synthetic or preliminary test recipe and defines its part; see
[cad.md](cad.md). Exported STEP, BREP and GLB files carry no "preliminary test" label, so keep `part.json`
with them.

To build a graph node, give `node_id` instead of `job_type`.

Graph status lists `dirty` nodes in build order. `missing_outputs` names nodes whose build lost an
output file; build the node again to restore it.

## Local MCP

After `uv sync --locked`, use the absolute `.venv` Python executable. For clients supporting local
stdio servers, the configuration shape is:

```json
{
  "mcpServers": {
    "ves": {
      "command": "<absolute-venv-python-executable>",
      "args": ["-m", "ves.cli", "--data-dir", "<absolute-private-data-root>", "mcp"]
    }
  }
}
```

The server tells a client the order of steps when it connects. A refused command names only what is
wrong with the chosen operation. `list_jobs` leaves out the reports, and `list_capabilities` leaves out long
parameter schemas until `job_type` asks for one. `get_job` gives the failed and unmeasured checks of a
vehicle build and counts the rest; `whole=true` gives everything. `compare_builds` and
`compare_revisions` say what differs. They change nothing. A rule that neither build meets always stands
in `rules_still_not_met`, with `worse`, `better`, `mixed` or `same`. `not_comparable` stands for two versions
of the rule, and if a place was not looked at again; `why` says which. A lost part never reads as better.
`checked_alike` is false if two versions of VES made the two rule checks, or if that was not recorded; then
check both builds again before you compare them. `checked_by` in `get_rule_report` names the version of VES,
a digest of all code that a check can run, and the versions of the geometry packages. `counts` has only confirmed rules, and in `proposed` the
number of the others. `complete` in `check_vehicle` is false as long as nothing can be built.
`check_vehicle` says each thing once and has no `left_out`. An empty list is the text `[]`.

`propose_build_rule` refuses a kind of part that no public rule names, and `add_concern` a part that the
build does not have. Both answers list what there is. `counts_instead` in `list_build_rules` names the
rules that count instead of a public one, and for which parts.

The actual tools are `list_capabilities`, `create_project`, `list_projects`, `list_revisions`, `get_project`, `submit_command`,
`inspect_assembly`, `get_graph_status`, `submit_job`, `get_job`, `list_jobs`, `cancel_job`,
`compare_builds` and `compare_revisions`; the drawing, storage and build rule tools explain themselves.
This is a local SDK transport test target, not proof of Claude Desktop or hosted ChatGPT access.
Hosted clients cannot reach this localhost process without a separately implemented and authorized
connection. No remote MCP server is exposed. Keep stdio stdout protocol-only; diagnostics go to stderr.

## Local REST

Generate a random token in the operator's environment (for example using Python secrets), set
`VES_API_TOKEN` and run `uv run ves serve`. Do not commit or paste that token into a project or chat.
All routes require `Authorization: Bearer <token>`:

| Method/path | Behavior |
| --- | --- |
| GET /v1/capabilities | Actual operations, environment and missing features |
| GET /v1/openapi.json | Native API contract |
| POST /v1/projects | name and creation_key; idempotent initial draft |
| GET /v1/projects?limit=100&after={uuid} | Projects, ordered by ID |
| GET /v1/projects/{uuid}/revisions?limit=100&before=5 | Revisions with command and time, newest first |
| GET /v1/projects/{uuid}/snapshot?revision=0 | Current snapshot or immutable historical revision |
| GET /v1/projects/{uuid}/findings?revision=0 | Rest-pose socket and missing artifact findings |
| GET /v1/projects/{uuid}/graph?revision=0 | Graph nodes, dirty nodes and missing outputs |
| POST /v1/projects/{uuid}/jobs | Queue a job; returns 202 |
| GET /v1/projects/{uuid}/jobs?limit=100 | Jobs, newest first |
| GET /v1/jobs/{uuid} | One job |
| GET /v1/jobs/{uuid}/artifacts/{name} | Download one output file of a job |
| POST /v1/jobs/{uuid}/cancel | Cancel a queued or running job |
| POST /v1/projects/{uuid}/commands | Typed revisioned command |

403 means authorization failed; 422 means invalid contract/dimensions; 404 means missing
project/revision/job; 503 means the store is busy or failed, so retry later. 409 is a conflict, and an
unchanged retry does not fix it. Read the code in the reply: `stale_revision` and `idempotency_conflict`
are covered above, `inputs_dirty` means that the named input nodes must be built first, and
`revision_corrupt` means that the stored revision is damaged. There are no upload, approval or publication endpoints. Local bearer access grants this OS user's full VES store;
multi-project remote authorization is not implemented. Do not reverse proxy this prototype publicly.

## Failure and recovery

Keep failed CAD output and stderr as evidence. Re-run in a new Build directory after addressing the
cause. A kernel timeout kills the fixture process and reports failure; it never updates a project.
`doctor` reports installed packages and missing adapters; it does not certify CAD or Blender.
Use read-only historical revisions to inspect a prior state. Use `rollback` to return a
project to an earlier design. Do not copy a live database by copying only projects.sqlite.

To back up, run `uv run ves --data-dir <data directory> backup <new file>`. VES can keep running. Do this
regularly, on another disk: in a version 3 store each revision is kept once, so a damaged one can only come
back from a backup. Check the file with `ves verify-backup` and bring it back with `ves restore`; see
[backup.md](backup.md).

## Upgrade and restore a store

Stop every VES process before starting a newer build. Opening a version 1 or 2 store writes
`projects.v<version>.backup.sqlite`, then upgrades to version 3. Older builds then refuse the store.
Damaged old history stops the upgrade, names the project and leaves the old store unchanged.
To repair such a store by hand, follow [manual recovery](../reviews/VES-0005-damaged-store-recovery.md)
on a copy.

Restoring the backup loses all work done after the upgrade. Follow the four steps under "Store version
3" in [ADR-007](../adr/007-durable-jobs.md). Do not copy the backup over a store that still has its
`-wal` file; that corrupts it.
