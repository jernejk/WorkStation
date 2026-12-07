# 4 December 2026: persist a random identity for the saved installation

## Decision

Keep one random UUIDv4 in the existing database, under `sync_state` key
`telemetry.installation`. Include it as `installation_id` in daily usage reports,
separately from the daily `id` used for retry protection. The API preview and worker
use the same committed value. A database-native conflict-safe insert settles
simultaneous first readers on SQLite and Postgres; no candidate is sent before its
commit succeeds. Invalid saved state stops reporting rather than silently changing
the installation's identity. Privacy status and the reporting-off action remain
available when identity validation or persistence fails; the report preview shows
a plain warning rather than exposing a candidate or failing the whole screen.

## Trade-offs

The database survives ordinary app-file upgrades, installer upgrades and restarts.
A fresh database gets a new identity, while a copied/restored database carries its
identity with it. This measures saved installations, not verified people or
physical PCs. No account information or hardware fingerprint is used.

Turning reporting off keeps an existing identity locally, but deletes pending
counts/reports and sends nothing. Turning reporting back on reuses the identity
without backfilling partly-off days. Keeping the identity avoids counting an off/on
cycle as another installation. Turning reporting off does not erase summaries
already received.

The identity makes reports linkable across days. Current privacy text must no
longer promise unlinked daily reports or no identifiers. Daily report retention
remains 400 days; this change adds no permanent installation register. A later
since-counting-began dashboard must account for that retention boundary.

## Delivery boundary

Deploy compatible Website-analytics receiver support before releasing this sender.
A source merge is not a release, receiver deployment or evidence of live receipt.
Verify stored incoming reports before changing the dashboard. Windows installer
rendering and an installed Windows upgrade require their own verification; Linux
file-swap/rollback and database-reopen tests do not substitute for those checks.

Lesson: persist installation identity with saved data, not replaceable program
files, rolling counts or daily retry state, and test the update boundary directly.
