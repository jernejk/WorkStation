# 7 December 2026: Azure signing in the Windows release workflow

## Decision

Use the existing Azure Public Trust certificate profile and Microsoft's maintained Artifact Signing action. Authenticate
with OIDC as a dedicated user-assigned managed identity, scoped to this profile. The exact federated subject names the
GitHub `azure-signing` environment, whose deployment policy permits only `v*` tags. No client secret or exported key.

Build and sign the launcher before creating the installer. Regenerate the app's manifest after signing; otherwise
Update now's hashes would describe the unsigned file. Sign the installer before generating latest.json. Require Windows
signature verification, an expected publisher and a timestamp, and stop on failure. Keep manual draft publication.

## Trade-offs and boundary

A reusable installer-only packaging script preserves unsigned local builds without rebuilding and discarding the signed
launcher in CI. Each signing changes the launcher hash; the runtime binaries remain reproducible and untouched.
Environment tag restrictions do not replace source review: repository writers who can tag code can request signatures.

This replaces the proposed previous signing provider, not the updater's trust model. Separately signed manifests and the
generated uninstaller are out of scope. A configured identity and passing offline tests do not prove a real Windows
release signed successfully; that must be verified separately without publishing a release as a side effect.
