# ADR-004: Provider-neutral operation

Status: implemented adapter boundary; actual ChatGPT/Claude client acceptance pending.

CLI, REST and local MCP invoke the same typed domain service. State lives in the project store and
repository, not private conversations. No provider credentials or mandatory AI runtime dependency.
Both services may take any implementation role when actual tools are available. An SDK protocol
test is separate from real consumer-client/takeover qualification. Human acceptance stays explicit.
