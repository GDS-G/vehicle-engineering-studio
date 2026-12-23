# Vehicle Engineering Studio

**Building a vehicle or resuming a task?** Start with the [build documents and task guide](codex.md).
It maps the vehicle process, software milestones, corrections and handoffs to the shared records.
AI production requires live Google Drive reads and verified checkpoint writes, including
for local models using a connected host. Standalone manual operation remains offline-capable.

Standalone vehicle authoring for human operators, ChatGPT, Claude and other compatible clients.
Common World is an optional future consumer. The application runs locally without an AI account.

Production has started with a bounded foundation prototype. This is not a finished vehicle editor.
It supplies a revisioned project store, typed planning and assembly commands, durable jobs, local REST
and MCP adapters, CAD recipes and a Blender GLB export. CAD and Blender work on synthetic test parts only.

## Start

Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```powershell
git clone https://github.com/GDS-G/vehicle-engineering-studio.git
cd vehicle-engineering-studio
git switch claude/tooling/ves-0011-integration   # until this work is merged to main
uv sync --locked --extra cad
uv run --locked ves doctor
uv run --locked pytest --basetemp=Build/test-tmp
uv run --locked ves cad-smoke --output Build/first-cad-smoke
```

Python 3.12 and all resolved packages are pinned by `.python-version` and `uv.lock`.
The optional CAD extra is needed for STEP/BREP smoke tests, not for project editing.
Use a fresh output directory for each CAD run; previous evidence is never overwritten.
Local CAD smoke qualification does not prove Blender, GLB, vehicle surfaces or engine imports.
See the [CAD](docs/runbooks/cad.md) and [Blender](docs/runbooks/blender.md) runbooks for those tools.

```powershell
uv run ves create-project --name "First vehicle" --key first-vehicle-create
uv run ves get-project <project-uuid>
uv run ves command path/to/command.json
```

Commands use millimetres and the canonical right-handed X-forward, Y-left, Z-up frame.
`set_vehicle_spec` records a draft specification; `create_checkpoint` preserves a revision pointer.
The [contracts](contracts/foundation-v1.json) and [operator runbook](docs/runbooks/operators.md)
describe the actual request format, jobs and rollback. No vehicle generation is available.

## Connect an operator

Local stdio MCP: `uv run ves mcp`. See the [connection runbook](docs/runbooks/operators.md).
REST: set a random `VES_API_TOKEN` of at least 32 characters, then `uv run ves serve`.
It binds to `127.0.0.1:8765` and requires the bearer token, including for OpenAPI discovery.
There is no public deployment, remote MCP/OAuth integration or verified ChatGPT/Claude setup yet.

Project databases and generated geometry stay in ignored `Build/`. No credentials, references,
private worlds or generated CAD belong in Git. The synthetic box is a test fixture, never an
approved vehicle input. Original approved references or qualifying AI-authored CAD will be required
before vehicle construction when M04 intake is implemented.

## Continue development

Read [AGENTS.md](AGENTS.md), [HANDOFF.md](HANDOFF.md), [architecture](docs/architecture.md) and
[roadmap](docs/roadmap.md). [Issue 1](https://github.com/GDS-G/vehicle-engineering-studio/issues/1)
tracks this first slice. The live [P17](https://docs.google.com/document/d/1svbUWnXSPcOREguSeMYMYNiiv-Vg2HloP8FCyrNjRjo/edit)
and [P17.1](https://docs.google.com/document/d/1a7eg9qtDpIK1ZLxwOom5GemIDy9nm-aTOx58_V8Pqds/edit)
govern the product and its milestone gates. See [design authority](docs/design/authority.md) for
revisioned local mirrors and related documents. M00–M03 remain partial. The desktop
studio is on a separate branch. Source intake, two-provider qualification and owner acceptance are outstanding.

## Shared development state

Both ChatGPT/Codex and Claude log work immediately after meaningful actions or halts, before
continuing. [Live status/branches/milestones](https://docs.google.com/document/d/1YjSy60aFNs8r-zTcb84ORXoNkUYKxmAJ_kuB820xUbM/edit)
and the [incremental log](https://docs.google.com/document/d/1ijW1q-Aem_y93p4rUjbQBDxuasdUtDMEt53NnKT00ek/edit)
are shared. Month folders organize storage; they are not a logging schedule.
Read [the coordination runbook](docs/runbooks/development-coordination.md), then use
`uv run python tools/coordination.py status --live` for the captured milestone snapshot plus observed
remote branch heads. This does not mutate Drive or notify another model. Follow the runbook's
guarded claim/checkpoint/readback procedure and preserve earlier source receipts and handoffs.
