# VES-0001 local verification, 11 December 2026

Contributor: Codex through ChatGPT. Independent Claude/human review pending.
Base: `c0cad12ff13e66a2d2a64591412d3dcc50af6577`; source identity is the enclosing task commit.
These checks ran before source publication on the dirty task tree; publication handoff identifies
the actual resulting full commit. No merge, release or actual provider-client acceptance implied.

Host: Windows 11 10.0.22631 x86_64; Python 3.12.16, uv 0.13.10, build123d 0.14.0,
cadquery-ocp-novtk/proxy 8.0.1.1.0, Pydantic 2.14.4, FastAPI 0.167.0, MCP SDK 1.30.0.
All transitive versions and distribution hashes are in uv.lock.

| Check executed | Result |
| --- | --- |
| uv sync --python 3.12 --extra cad | Passed; isolated environment and uv.lock generated |
| uv run --locked ruff check . | Passed after formatting and FastAPI annotation correction |
| uv run --locked ruff format --check . | Passed |
| uv run --locked python tools/check_contracts.py | Passed |
| uv run --locked pytest --basetemp=Build/test-tmp-final --tb=short | 32 passed, one warning, 8.59 s |
| uv run --locked ves doctor | Executed, reports actual installed packages and unavailable features |
| uv run --locked ves cad-smoke --output Build/ves-0001-cad-evidence | Passed: real STEP/BREP validity, 6000 mm³ volume and 10×20×30 mm bounds |
| git diff --check | Passed |

Tests cover restart replay, stale/conflicting writes, concurrent writers/retries, historical snapshot
immutability, dry-run no-write, stable identity, dimension rejection, artifact corruption/traversal/size,
REST authorization and contract routes/body limits, CLI JSON, a real local MCP subprocess and CAD
roundtrip. MCP uses the SDK client, not a live ChatGPT or Claude application. No GUI exists yet.

CAD evidence is local ignored data in Build/ves-0001-cad-evidence. STEP: 15,430 bytes,
SHA-256 `1da99ef4c95d9f6a4268fde3c128c809ed26ade832940225dbe915858a0d1d41`.
BREP: 2,783 bytes, SHA-256 `8968ae41a567b4314346a895cf3d7de7d09ecdab0ee9d342fe32cea99d5deac8`.
STEP byte identity is not promised across fresh exports. No Blender/GLB/engine/vehicle output exists.

Retained failures: restricted-shell startup failed with Windows 1223 and authorized escalation worked;
first lint pass had 14 remaining findings before formatter correction; first pytest run had 9 passes
and 23 setup errors because Build/ was absent; corrected suite then had 31 passes and one MCP
failure because bare dict annotations yielded no structuredContent. An isolated MCP rerun reproduced
that failure. Explicit Pydantic return models fixed it and the complete 32-test run passed.
Starlette's warning about deprecated HTTPX TestClient support remains disclosed; compatibility
migration is a future dependency task. uv copied packages across volumes after cache hardlink fallback.

Remaining gates: independent review/CI, both real clients and takeover, clean-machine reproduction,
Blender, source-input admission, complete M02 contracts/jobs, desktop, vehicle surfaces/components,
export/engine profiles, license/redistribution audit, installers and human production acceptance.
No Common World files, saves, player process or ports were changed.

Publication: source `90f989fd15b72e5dce64b18725fc1f93a7c7698d`, draft PR2; both Linux and Windows CI passed in
https://github.com/GDS-G/vehicle-engineering-studio/actions/runs/48867144676 . Main protection was read back after setup. The initial staged diff check found
two trailing blank lines in the requirement mirrors; the first shell sequence continued to commit.
This docs-only follow-up removes those lines and requires a successful staged check before commit.
The earlier working-tree diff check did not include those untracked files. Failures remain evidence.
