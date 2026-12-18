# Design authority and evidence

For the live build index, guides 01–07 and the current vehicle or software queue,
follow the [shared startup instructions](../../codex.md).

Reviewed 11 December 2026 through native Google Drive tools before implementation.
Local P17/P17.1 text mirrors preserve paragraph/table text and source revision, not Google formatting.

| Source | Scope |
| --- | --- |
| [P00](https://docs.google.com/document/d/1-I3LgVklGDaSyMy_4LvP3AXB5BInR2N7L9cXCwAHtCM/edit) | Handbook index and standalone route |
| [P17](https://docs.google.com/document/d/1svbUWnXSPcOREguSeMYMYNiiv-Vg2HloP8FCyrNjRjo/edit) | Product, geometry/input requirements and service boundary |
| [P17.1](https://docs.google.com/document/d/1a7eg9qtDpIK1ZLxwOom5GemIDy9nm-aTOx58_V8Pqds/edit) | Milestones, interchangeable implementers and handoff gates |
| [P06](https://docs.google.com/document/d/1Ow2OVMztFqn8r6f4QN0XbUtd33AHz_wndvrwjyjCwBc/edit) | Existing road/rail dimension and frame contracts, historic candidates |
| [P09](https://docs.google.com/document/d/1BjRte3dfccgXYTavUjKvXI5dxNXi1WS-szM_uCY5KvI/edit) | Asset sources, frames, pivots and fit requirements |
| [Master GDD](https://docs.google.com/document/d/1b1o9xe6EoMuh4Bfl9Ia15F_ZGKM-h2dPwAQbJkve9z0/edit) | Common World authority; optional consumer only |

The kickoff authorizes a standalone repository and initial production within these requirements.
It does not certify reference provenance, unresolved dimensions, new engine support, commercial
licenses or a production release. Any approved baseline changes require explicit review.

External implementation references: [build123d](https://build123d.readthedocs.io/en/stable/),
[official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk),
[uv locking](https://docs.astral.sh/uv/concepts/projects/sync/).
Exact installed versions and actual executed evidence, rather than current documentation labels,
govern this prototype's qualification. The MCP dependency is explicitly constrained to the SDK 1.x
API used here; SDK 2.x changes require an explicit migration and interoperability test.
