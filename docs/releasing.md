# Releasing WorkStation

GitHub is the source for development and releases. A release tags a tested commit already on `main`.
It never pushes a branch. The old private repository has different history: **do not change its remote,
merge its history, run its publishing scripts or copy its tree over GitHub**. Use a fresh GitHub clone.

## Once per computer

- Install Git, Python 3.12 or newer and GitHub CLI. Sign in with `gh auth login` for GitHub.com.
- **gitleaks**: `winget install Gitleaks.Gitleaks` and make sure `gitleaks` is on PATH.
- **The deny-list**: `%LOCALAPPDATA%\WorkStation-build\public-denylist.txt`, outside the repo because it names the
  real organisations, people and tenants that must never be published. One regular expression per line, matched
  case-insensitively; start a line with `case:` to match it as written, and `#` for a comment. Without it nothing
  is published.

## Before pushing a branch

Maintainers: work in a clean HTTPS clone of `https://github.com/loryanstrant/WorkStation.git`.
Make one commit directly on current GitHub `main` in a new branch. Run `python desktop/github_release.py --check-branch`
from the repository root. This checks the committed contents and metadata against the private list and scans
for secrets. Review the diff, filenames, author details and every changed binary manually. Never push an
unchecked commit, even temporarily. Recheck after edits. If the tools or list are missing, stop and have a
maintainer with the checks run them privately. Never upload the list. Check the PR text separately.

Review workflows, dependencies, installer and signing changes carefully. Keep `v*` tag creation restricted
to release maintainers and protect tags from updates and deletion. Check the signing environment rules below
before releasing. Local checks alone cannot prevent another writer from pushing a tag.

## Each release

1. On GitHub, merge a PR that sets the version in `saw/__init__.py` and gives it a numbered section in
   `CHANGELOG.md` (with its highlights in `saw/data/whats_new.md`). In the same PR, for a release with something
   to see:
   - **Pictures for the release page**: `docs/releases/<version>.md`. Each `### <title>` names a changelog item by
     its bold title, and the demo-data screenshots under it (relative paths, usually in `docs/images/`) go straight
     under that item on the GitHub release page, shown small and linked full size. Anything before the first heading,
     such as the video's address, goes at the top. A title that isn't in the changelog stops the release. Leave the
     file out and the page has the notes alone.
   - **A short video**: record the demo world with `scripts/demo/record.py <version>` (add a scenes function for the
     version first), which writes `frontend/public/whats-new/<version>.webm` (keep it under 4 MB). Add
     `Video: <version>.webm` under the version's heading in `saw/data/whats_new.md`: What's new plays it after the
     update, muted, and About → Version and updates offers it again. It also writes
     `desktop/dist/whats-new-<version>.mp4`: drop that into any GitHub comment box (signed in, without posting) and
     put the `https://github.com/user-attachments/assets/…` address it gives on its own line at the top of
     `docs/releases/<version>.md`, so the release page plays it. GitHub only plays videos it hosts itself.
     When the features came from pull requests with their own short videos, `scripts/demo/compose.py <version>` joins
     those (title card, each clip, closing card) into the same two files instead.
2. On a clean GitHub `main`, pull with `git pull --ff-only`. Review the exact commit and run
   `python desktop/github_release.py`. This dry run requires successful GitHub Tests for that commit,
   checks the version and notes and repeats the privacy checks. Review the listed binary changes.
3. Run `python desktop/github_release.py --push` and confirm the commit. Add `--full` for an update that
   needs the installer. This creates and pushes only an annotated `v<version>` tag. If a push fails, check
   the tag on GitHub before doing anything else. Do not move or overwrite a tag.
4. The tag starts the **Release** workflow (`.github/workflows/release.yml`). It builds the app on Windows, signs
   and verifies the app, regenerates the manifest, builds the installer from the signed app, and signs and verifies
   the installer. Only then it runs `desktop/release.py pack` against the last published release's `manifest.json` and
   `release.py latest`. It leaves a **draft** release with:
   - the installer
   - the changelog PDF
   - `collect-diagnostics.ps1`
   - Update now's files: `latest.json`, `manifest.json`, `files.zip` and `files-from-<previous>.zip`
5. Check the draft, then **Publish release**. Every WorkStation finds it within a day: each one reads
   `releases/latest/download/latest.json`, which skips drafts and pre-releases. Before publishing, compare the draft's
   `manifest.json` with the last release's: `_internal/base_library.zip` and `_internal/python*.dll` should be
   unchanged unless this release changes Python on purpose (G#229).

If the workflow fails, fix the cause and re-run it from the Actions tab: it replaces its own draft, never a
published release. Fixing the source itself means a new version.

## Issues and pull requests from other people

Open, review and merge pull requests against `main` on GitHub. Use `Closes #n` to close an issue when the PR
merges. Preserve author and co-author credit. Tests run on PRs and pushes to `main`. Fork PRs get a read-only
token and no secrets. Merging a PR does not publish a release.

## The bridge release

WorkStation 0.8.0 and earlier check a SharePoint folder, not GitHub. A version released on GitHub can also go to that
folder, so those copies update to a version that checks GitHub from then on. 0.9.0 went there first, then 0.9.1 so
that people still on 0.8.0 also get its feature video. Do it again only when it matters for anyone left on 0.8.0:

```powershell
git checkout v<version>
.\desktop\build.ps1 -Installer
.\desktop\publish.ps1 -Folder "<the synced SharePoint folder>"
```

The bridge build is made on this computer, so a few of its files can differ from the GitHub build of the same
version. At the next release, Update now notices that the small pack hasn't got a file such a copy needs and
downloads the full one instead. Its Python must be the one GitHub builds with (`desktop\python-version.txt`):
`build.ps1` checks. The 0.9.0 and 0.9.1 bridge builds used 3.14.5 while GitHub's used 3.12, which stopped Update
now moving them to GitHub's 0.9.1 (G#229).

## Code signing

The workflow uses Microsoft's `azure/login@v3` and `azure/artifact-signing-action@v2`, with SHA-256 file and timestamp
digests and `http://timestamp.acs.microsoft.com` (Microsoft's documented RFC 3161 endpoint). Only the launcher
`WorkStation.exe` and versioned installer are signed, not bundled third-party binaries or the generated uninstaller.

### One-time password-free connection

1. Create a dedicated user-assigned Azure managed identity for release signing, without a client secret. In its
   federated credentials, use issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange`,
   and exact subject `repo:loryanstrant@51473494/WorkStation@1479854284:environment:azure-signing`. GitHub sends this immutable form, with the owner's and repository's IDs (`GET /repos/loryanstrant/WorkStation/actions/oidc/customization/sub` shows the prefix); the older `repo:loryanstrant/WorkStation:…` form fails with AADSTS700213.
2. Give that identity **Artifact Signing Certificate Profile Signer** on the **WorkStation certificate profile only**.
   Do not give subscription Contributor or account-wide signing access. Azure login uses `allow-no-subscriptions`
   because signing uses the profile data endpoint, not subscription management. No subscription ID is required in YAML.
3. In GitHub **Settings > Environments**, create `azure-signing`. Set deployment branches and tags to **Selected branches
   and tags**, and allow **Tags: v*** only. Do not add branch rules: branch and pull-request jobs must not reach signing.
   Restrict release tags and approval of signing jobs to release maintainers: anyone able to change tagged workflow code can
   request signatures through this environment. This setup does not add a separate reviewer approval for signing.
4. In that environment's **Variables**, set the following non-secret configuration. Do not commit tenant or client IDs
   into the public source. No password, PFX file or certificate thumbprint is needed.

   | Variable | Value |
   | --- | --- |
   | `AZURE_SIGNING_CLIENT_ID` | The dedicated managed identity's client ID |
   | `AZURE_SIGNING_TENANT_ID` | Its directory ID |
   | `AZURE_SIGNING_ENDPOINT` | The signing account's region endpoint |
   | `AZURE_SIGNING_ACCOUNT` | The existing signing account name |
   | `AZURE_SIGNING_PROFILE` | `WorkStation` |
   | `AZURE_SIGNING_PUBLISHER` | The exact publisher common name (CN) in the profile's current certificate |

   Identity and federation configuration should have a recovery record in the shared development vault; no private
   signing key leaves Azure. Never reuse the Azure MCP identity for release signing.
5. Before calling signing verified, run the next checked release on Windows and inspect both signed files.
   The connection was configured separately from the source change; a configured connection is not a signed app.

### Current setup status

Set up and verified on 7 December 2026: the managed identity **workstation-release-signing** has **Artifact Signing
Certificate Profile Signer** on the **WorkStation** certificate profile only, its federated credential matches the
`azure-signing` environment, and that environment only allows `v*` tags. 0.9.3 was the first signed release.

### Ordering and failure checks

`build.ps1` still supports unsigned local `-Installer` builds. The release workflow builds the app without the installer,
signs it, calls `verify-signature.ps1`, regenerates the app manifest, then calls `build-installer.ps1`. The installer thus
contains the signed launcher and matching manifest. After installer signing and verification, `release.py pack` and
`latest` hash the final bytes. Re-signing changes the launcher hash, so Update now includes the new signed launcher.
There is no unsigned fallback and no automatic publication.

`verify-signature.ps1` requires Windows Authenticode status **Valid**, a signing certificate, a timestamp certificate,
and an exact publisher-name match. Inspect the resulting executables on Windows with:

```powershell
Get-AuthenticodeSignature .\desktop\dist\WorkStation\WorkStation.exe | Format-List Status,SignerCertificate,TimeStamperCertificate
Get-AuthenticodeSignature .\desktop\dist\WorkStation-Setup-<version>.exe | Format-List Status,SignerCertificate,TimeStamperCertificate
```

Both must show **Valid**, the intended publisher and a timestamp. Azure supplies current short-lived certificates;
do not pin a thumbprint or test certificate expiry against today's date for previously timestamped releases.
Existing releases are unchanged. Update manifests are not separately signed and the updater still trusts GitHub HTTPS
and recorded hashes; executable signing does not authenticate all update contents. Inno Setup's generated uninstaller
remains unsigned. SmartScreen can still warn about a signed download.

After each release, check both files on the draft show **Valid**, Strant Consulting Pty Ltd and a timestamp, as above.
