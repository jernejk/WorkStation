# Releasing WorkStation

GitHub is the source for development and releases. A release tags a tested commit already on `main`.
It never pushes a branch. The old private repository has different history: **do not change its remote,
merge its history, run its publishing scripts or copy its tree over GitHub**. Use a fresh GitHub clone.

## Once per contributor computer (not needed to start a release)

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

Review workflows, dependencies, installer and signing changes carefully. Protect `v*` tags against updates
and deletion without bypass. The draft job must be able to create a new tag with its repository token.
Do not push tags manually. Configure the [signing rules](#one-time-password-free-connection) before releasing.

## Each release

1. Merge feature PRs first. They add notes under **Next version** without changing the app version.
   Prepare one `Version X.Y.Z` PR. Normally increment the last number once, not once per feature or build.
   Update the date and version in `tests/test_release_notes.py`, help and roadmap. Set `saw/__init__.py` and add a dated section in
   `CHANGELOG.md` (with its highlights in `saw/data/whats_new.md`). In the same PR, for a release with something
   to see:
   - **Pictures for the release page**: `docs/releases/<version>.md`. Each `### <title>` names a changelog item by
     its bold title, and the demo-data screenshots under it (relative paths, usually in `docs/images/`) go straight
     under that item on the GitHub release page, shown small and linked full size. Anything before the first heading,
     such as the video's address, goes at the top. A title that isn't in the changelog stops the release. For fixes alone, omit the file if there is no media.
   - **A short video**: record the demo world with `scripts/demo/record.py <version>` (add a scenes function for the
     version first), which writes `frontend/public/whats-new/<version>.webm` (keep it under 4 MB). Add
     `Video: <version>.webm` under the version's heading in `saw/data/whats_new.md`. What's new starts the video
     muted after an update. For videos with audio, check that **Play from the start with sound** and
     **Watch what's new** in About → Version and updates both play the opening with sound. The script also writes
     `desktop/dist/whats-new-<version>.mp4`: drop that into any GitHub comment box (signed in, without posting) and
     put the `https://github.com/user-attachments/assets/…` address it gives on its own line at the top of
     `docs/releases/<version>.md`, so the release page plays it. GitHub only plays videos it hosts itself.
     When the features came from pull requests with their own short videos, `scripts/demo/compose.py <version>` joins
     those (title card, each clip, closing card) into the same two files instead.
   - For fixes without a video, include `Fixes only: no video` on a line by itself in the PR description.
2. Review all changes, including anything added while preparing the version. Use **Create a merge commit**
   on GitHub, not squash or rebase. Wait for **Tests** to pass on the merge itself. If a newer push cancelled
   those tests, rerun the cancelled Tests run on the version merge. Merging does not start a release.
3. Choose **Actions > Release > Run workflow**, select `main` and enter the merged version PR number.
   Confirm **Fixes only** only if declared in the PR. Choose **Require the full installer** only if Update now
   cannot apply the change, such as a Python upgrade. Start the run. The workflow uses the selected merge,
   not the latest source on main. The release tools and checks come from main at the time you start the run.
4. Read the summary. Check the complete comparison, release notes, screenshots, video and update mode.
   Only the publisher approves signing. Use **Review deployments** for the app, then again for the installer.
   Reject a request that does not match this run. The workflow verifies both signatures, checks the installed
   app on a separate Windows runner, checks update files and tags the selected merge. The draft contains:
   - the installer
   - the changelog PDF
   - `collect-diagnostics.ps1`
   - Update now's files: `latest.json`, `manifest.json`, `files.zip` and `files-from-<previous>.zip`
5. Check the draft, then **Publish release**. Every WorkStation finds it within a day: each one reads
   `releases/latest/download/latest.json`, which skips drafts and pre-releases. Before publishing, compare the draft's
   `manifest.json` with the last release's: `_internal/base_library.zip` and `_internal/python*.dll` should be
   unchanged unless this release changes Python on purpose (G#229).

If the run fails before a draft exists, start a fresh run with the same version PR and options. Approve
signing again. The number stays the same. A matching lightweight tag is reused only on that exact merge.
Never move a tag. An existing draft or published release stops the workflow. Inspect an incomplete draft
before deciding how to recover. A change to already tagged source needs a new version.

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
3. Before switching, pause releases and check for pending runs. In **Settings > Environments > azure-signing**
   set **Required reviewers** to `loryanstrant` alone. Leave **Prevent self-review** off so the publisher can
   approve their own run. Turn off **Allow administrators to bypass configured protection rules**. Save and verify
   before changing refs. Under **Selected branches and tags**, remove the old `v*` tag rule. Keep access blocked
   until the manual workflow is merged and protected. Under **Settings > Rules > Rulesets**, require PRs, passing
   `python` and `frontend` checks and code owner review on `main`. Dismiss stale approvals, prevent force pushes
   and deletion, and protect the release tags as described above. Review all workflows with signing access.
   Only then allow **Branch: main** alone in the environment, with no tag rules. Check the effective rules,
   not just the workflow file. If any protection is unavailable, stop and do not enable signing.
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
`azure-signing` environment. The original tag-only setup is superseded by the reviewer rules above.
0.9.3 was the first signed release.

### Ordering and failure checks

`build.ps1` still supports unsigned local `-Installer` builds. The release workflow builds the app without the installer,
signs it, calls `verify-signature.ps1`, regenerates the app manifest, then calls `build-installer.ps1`. The installer thus
contains the signed launcher and matching manifest. `release.py pack` uses the signed app. After installer signing and
verification, `latest` records the signed installer hash. Re-signing changes the launcher hash, so Update now includes the new signed launcher.
There is no unsigned fallback and no automatic publication.

`verify-signature.ps1` requires Windows Authenticode status **Valid**, a signing certificate, a timestamp certificate,
and an exact publisher-name match. Before publishing, download the installer from the draft to a clean Windows
test account. Open PowerShell in the download folder, replace `<version>` with the release number and check:

```powershell
Get-AuthenticodeSignature .\WorkStation-Setup-<version>.exe | Format-List Status,SignerCertificate,TimeStamperCertificate
```

Only run the installer if the status is **Valid**, the publisher is **Strant Consulting Pty Ltd** and a timestamp
certificate is present. Then check the installed app, which is not a separate download:

```powershell
Get-AuthenticodeSignature "$env:LOCALAPPDATA\Programs\WorkStation\WorkStation.exe" | Format-List Status,SignerCertificate,TimeStamperCertificate
```

Require the same status, publisher and timestamp check for the app. Azure supplies current short-lived certificates;
do not pin a thumbprint or test certificate expiry against today's date for previously timestamped releases.
Existing releases are unchanged. Update manifests are not separately signed and the updater still trusts GitHub HTTPS
and recorded hashes; executable signing does not authenticate all update contents. Inno Setup's generated uninstaller
remains unsigned. SmartScreen can still warn about a signed download.
