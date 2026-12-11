# ADR-003: Local metadata and immutable blobs

Status: implemented prototype decision; production storage review pending.

Use SQLite WAL and schema version 1, BEGIN IMMEDIATE per write, immutable JSON snapshots and
idempotency receipts. Store SHA-256 blobs separately under a private local root. Atomic hard-link
publication requires a supporting local filesystem. The prototype trusts the OS account and root;
it does not provide remote ACLs, server object storage, source admission or backup/restore.
Default generated/private data remains in ignored Build/. No binary assets are published to Git.
