# Azure release signing

> Historical specification. The [Windows release workflow](windows-release.md) replaces the tag trigger and
> tag-only signing rule. Follow [Releasing WorkStation](../releasing.md) for the current approval settings.

## Problem and users

WorkStation's publisher needs every new Windows release signed with the existing Azure Public Trust profile and
an RFC 3161 timestamp. The publisher must not manage short-lived certificates manually. Existing releases stay unchanged.

## Flow

1. The existing checked source snapshot and version tag start the Windows Release job.
2. A tag-only GitHub environment authenticates through OIDC as a dedicated Azure managed identity. Only the
   WorkStation certificate profile grants that identity signing access. No client secret or exported key is used.
3. Build the app, sign and verify WorkStation.exe, and regenerate its manifest before building the installer.
4. Build the installer with that signed app, sign and verify the installer, then package Update now from the signed bytes.
5. Leave the existing draft release for manual publication. Any signing or verification failure stops the job.

## Acceptance criteria

- [ ] The Windows release job authenticates without a password, restricted to release tags and this profile.
- [x] Only WorkStation.exe and WorkStation-Setup-<version>.exe are signed; bundled vendor binaries are unchanged.
- [ ] Both signatures use SHA-256 and Microsoft's RFC 3161 timestamp service, and Windows verifies both signatures
      and the presence of their timestamp certificates before packaging or drafting.
- [x] The installer embeds the signed app and the manifest hashes the signed bytes. Update packs and installer
      metadata remain consistent after signing.
- [x] Missing configuration or signing/verification failures cannot silently produce an unsigned release.
- [x] Ordinary local builds remain unsigned; signing runs only in the release workflow.
- [x] Documentation names Azure, explains timestamping, and distinguishes configured signing from a signed release.
- [ ] Regression tests exercise ordering, failure guards, and post-signing hashes. Live Windows signing is verified
      before claiming end-to-end success; blocked checks are reported explicitly.

## Integration and non-goals

No application screen or mobile layout changes; visual previews and screen QA do not apply. No version bump, public
snapshot push, release tag, publication, manifest/catalog signing or updater trust-model change. Inno Setup's generated
uninstaller remains unsigned in this change. Shared services are not restarted. Signing requests use the existing account
and tier. Azure keys stay managed by Azure. Public docs use configuration variable names, not subscription or tenant IDs.

## Decision and test plan

Use Microsoft's maintained signing action and Azure login with OIDC rather than storing a client secret or exporting a
certificate. The publisher approved creating the restricted identity and GitHub connection. GitHub uses the
`azure-signing` environment, restricted to `v*` tags, with a matching exact federated subject.

Tests will parse workflow YAML, assert exact signing targets and digest/timestamp inputs, check build-hook ordering and
failure propagation, and simulate signing changing executable bytes before manifest generation and packaging. Run the
full Python suite and frontend build for regressions. A live signing check needs a Windows runner and this branch's
workflow without publishing a release; if unavailable, retain that boundary explicitly.

## Verification status

Offline signing-order/hash tests and PowerShell guard execution pass, and the frontend builds. The Azure identity and
federation and GitHub tag restriction/configuration were read back. Profile-level signer-role assignment was denied:
the publisher must grant that role. Actual Windows signature verification and a signed release run remain unchecked.
The full Python suite reports 608 passed, 5 failed and 4 skipped. All five failures reproduce against unchanged main:
two meeting-count checks and three saved-credential protection checks in this environment. The signing-specific tests
pass with the isolated PowerShell runtime. Independent review found no code defects, but real Azure authentication,
Windows signatures and installer extraction remain unchecked. No release was published.
