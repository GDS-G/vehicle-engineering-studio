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
`connect_sockets` and `disconnect_sockets`. The first one moves the store to version 2, and older
builds then refuse every project in it. One request may be up to 4 MiB. See ADR-006.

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

The actual tools are `list_capabilities`, `create_project`, `get_project`, `submit_command`,
`inspect_assembly`.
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
| GET /v1/projects/{uuid}/snapshot?revision=0 | Current snapshot or immutable historical revision |
| GET /v1/projects/{uuid}/findings?revision=0 | Rest-pose socket findings |
| POST /v1/projects/{uuid}/commands | Typed revisioned command |

403 means authorization failed; 409 means stale revision or idempotency conflict; 422 means invalid
contract/dimensions; 404 means missing project/revision. There are no jobs, exports, source uploads,
approval or publication endpoints. Local bearer access grants this OS user's full VES store;
multi-project remote authorization is not implemented. Do not reverse proxy this prototype publicly.

## Failure and recovery

Keep failed CAD output and stderr as evidence. Re-run in a new Build directory after addressing the
cause. A kernel timeout kills the fixture process and reports failure; it never updates a project.
`doctor` reports installed packages and missing adapters; it does not certify CAD or Blender.
Use read-only historical revisions to inspect a prior state. Backup/restore/rollback is a future gate;
do not copy a live WAL database by copying only projects.sqlite.
