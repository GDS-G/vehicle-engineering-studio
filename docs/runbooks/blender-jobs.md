# Export a project to GLB as a job

The `blender-export` job type exports every placed part of one project revision. `VES_BLENDER_PATH` and
`VES_GLTF_VALIDATOR_PATH` are both required, as full paths, in the environment of the server or of `ves run-jobs`. See
[blender.md](blender.md) for the installation. Example for `ves submit-job`:

```json
{
  "schema_version": "1.2",
  "project_id": "<uuid>",
  "base_revision": 4,
  "idempotency_key": "export-r4",
  "job_type": "blender-export",
  "params": {"tolerance": {"chordal_mm": 0.5, "angular_rad": 0.2}},
  "timeout_s": 600
}
```

`params` can be left out. The finest tolerance is 0.001 mm and 0.01 rad. The job succeeds only if every check passes, and then keeps `assembly.glb`
and the full `report.json`. The GLB itself carries no label, so keep the two together: the report names
the base revision and the provenance of every part, and `preliminary_parts` counts those marked
`PRELIMINARY TEST.` The job does not change the project. A failed attempt keeps its files under
`jobs/`; see [ADR-007](../adr/007-durable-jobs.md).

| Code | Meaning |
| --- | --- |
| `not_exportable` | Refused at submission: nothing is placed, or a placed part does not have exactly one BREP file, or it has several material slots |
| `adapter_unavailable` | Refused at submission: build123d or a setting is missing, or a path is not a full path |
| `artifact_missing`, `artifact_corrupt` | A BREP file is lost or damaged in the store |
| `invalid_geometry` | The CAD kernel cannot load or mesh a shape |
| `export_check_failed` | The GLB differs from the source, or the validator found errors |
| `toolchain_error` | Blender or the validator is not the pinned version or did not run |
| `blender_failed`, `file_error` | Blender crashed, or a file could not be written. Retried |
| `artifact_limit` | A file is over 16 MiB. Use a coarser tolerance |

The other codes are those of `BridgeError` in [blender.md](blender.md). Parts with several
material slots are refused because a part does not record which face uses which slot. Split such a part
into one part per material, or define a new revision of it with one slot.
