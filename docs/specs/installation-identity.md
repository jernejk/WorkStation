# Stable installation identity in usage reports

## Problem

WorkStation already reports daily usage, including whether the app was used or only collected in the background. Its daily random report ID prevents retry duplicates but cannot link usage across days. Give each saved installation a stable random identity now; dashboard changes wait for verified incoming data.

## Users and scope

People using the Windows desktop app retain Settings > Privacy and About > Usage summary. No new screen, reset button or setting. Desktop only (1440 x 1000), per `.agent/screens.yaml`; no mobile counterpart. All screenshots and tests use fictional demo data.

The three answered planning rounds and the owner's Small adjustment confirmation are retained. The plan tool marked the continuation unattended: screen proposals are reviewable but not human-approved.

## Flow

1. With reporting enabled, prepare the daily summary as before.
2. Create a random UUIDv4 in the existing database's `sync_state`, under a dedicated key, if absent. Commit before the identity is exposed or transmitted. Concurrent first readers must agree on the winning stored value.
3. Include `installation_id` alongside `id`, which remains a separate per-day retry identifier. Ordinary upgrades, restarts and retries keep the installation identity.
4. Settings and About show the identity with a plain label, and explain cross-day linkage. Setup and installer explain the same reporting behaviour.
5. Turning reporting off discards pending counts/reports and sends nothing. Keep any existing installation identity locally; switching reporting back on reuses it without sending days that were partly off.
6. The compatible Website-analytics receiver accepts an optional UUID field and stores it in the existing daily row. Legacy reports remain accepted. Deploy receiver support before releasing the sender.
7. Verify actual receipt before any dashboard change. Local tests and a successful response alone are not live receipt.

## Acceptance criteria

- [x] One random UUIDv4 is persisted per saved installation before use; no names, accounts, tenants, hardware or content derive the ID.
- [x] Two independent databases get different identities; simultaneous initialisation in independent database sessions returns one committed identity.
- [x] A second process/session, later reporting days and changed app versions reuse the identity; separate daily report IDs and retry semantics remain unchanged.
- [x] An identity persistence failure prevents transmission. Invalid persisted identity fails closed rather than silently splitting the installation's history. Privacy status remains available with an explanation, no next-report preview, and a usable reporting-off control.
- [x] Reporting off neither creates an identity nor sends reports; off/on preserves a previous identity, discards pending reports and keeps existing no-backfill behaviour.
- [x] Daily activity, background-only distinction, payload limits and retention stay unchanged.
- [x] Current privacy explanations disclose the random identifier, cross-day linkage, local retention while off, and the difference from daily retry IDs.
- [x] Settings, About and Setup use existing styling and controls; the shared report display distinguishes Installation ID from Daily report ID and handles old reports without the new field.
- [x] Real affected web screens are checked at 1440 x 1000 with fictional data; Windows installer UI/update verification is reported separately if unavailable.
- [x] Python gate is run; new regression tests and frontend build pass. Baseline failures are reproduced on unchanged main and disclosed. Independent diff review is complete; its damaged-ID opt-out finding is fixed and checked through API tests and the running desktop demo. Receiver verification belongs to its separate PR.

## Identity lifecycle and decision

Use a dedicated `sync_state` key, not rolling daily counts or retry state. The existing database survives normal updater file swaps and installer upgrades. Retaining this key when reporting is off avoids inflating future installation counts after an off/on cycle. A new database gets a new identity; copying/restoring the database also copies/restores the identity. This counts saved installations, not verified people or physical PCs. No clone detection or hardware fingerprinting.

The primary key plus database-native conflict-safe insert settles concurrent initialisation across the API and worker. Read the committed winner, not a losing candidate or a cached missing value. Keep existing database transactions intact; no identity is used before a successful commit. Reject an invalid saved identity rather than rotating silently.

## Test plan

- Extend existing sender contract tests for the optional receiver field and stable sender field.
- Reopen an on-disk SQLite database from new engines/sessions, change the app version, send different days and retry after failure. Compare identity reuse and separate daily IDs.
- Race independent sessions against an empty on-disk state table. Verify the single stored UUID and every returned value agree. Cover the database-native SQL path for supported Postgres as well as SQLite where an isolated test database is available.
- Inject persistence failures and invalid stored state; assert no network request. Test unused days do not need identity generation.
- Exercise preview while reporting is off, failed sends followed by opt-out, off/on, first-run/no-backfill and rolling count pruning.
- Run the full pytest suite using the repository's development environment and `npm --prefix frontend run build`.
- Exercise Settings privacy toggle and report details, About usage summary and Setup privacy text in the existing fictional demo harness. Capture desktop screenshots and inspect overflow.
- Inspect installer and updater preservation boundaries; run the real swap/rollback against an app folder separate from an on-disk identity database. Do not claim this is a real Windows installer test.

## Design preview

Keep the existing privacy card and report details. Recommended: a short cross-day linkage explanation and human-readable labels for the two ID fields. Alternatives rejected for scope: adding a separate identity card duplicates the existing report details; adding an identity reset control changes counting semantics unnecessarily.

Preview images and built-screen evidence are linked in the session and PR. Unattended design: not yet approved by the owner.

The static renderer rejects the real compiled CSS; browser fallback is used without simplifying styling. An explicit browser capture region is needed to get a real 1440 x 1000 PNG rather than the default 800-pixel capture. Settings reporting on/off, About light/dark, Setup and damaged-ID recovery are checked on fictional demo data. Legacy summaries without installation identity still render.

The full Python gate finishes with 596 passing, five failing and four skipped tests. The same five failures reproduce on unchanged main: three Windows-encryption expectations under Linux and two time-sensitive meeting-count expectations. Focused sender/updater checks pass; the actual Postgres path and simultaneous initialisation are also exercised against a disposable Postgres 16 database. Frontend build passes. Windows installer rendering and a real installed Windows upgrade were not run; the installer privacy RTF is generated offline and real file-swap/rollback plus database-reopen tests pass.

## Non-goals

Dashboard/exporter changes, retained installation index, new retention policy, historical reconstruction, recognising people across PCs, telemetry redesign, release promotion or production deployment. Do not change historical release descriptions into claims about the new version.

## Release and verification boundary

A source merge does not mean users are reporting the new field. Website-analytics deployment and WorkStation release use their existing workflows and production approvals. Until released incoming reports are inspected, live receipt remains unverified and dashboard work remains deferred. Daily summaries currently expire after 400 days; later since-counting-began work must account for that boundary rather than assume indefinite daily history.
