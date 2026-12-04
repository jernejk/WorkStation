# Releasing WorkStation

WorkStation is worked on in a private Gitea repo. GitHub (`loryanstrant/WorkStation`) gets one commit per release:
the source at that version, without the history. GitHub Actions builds each release from that commit, so the
installer is built from public source (which code signing needs).

## Once per computer

- **Git and the GitHub CLI**, signed in with permission to push workflow files:
  `gh auth login`, then `gh auth refresh -h github.com -s workflow`.
- **gitleaks**: `winget install Gitleaks.Gitleaks`, or `gitleaks.exe` in `%LOCALAPPDATA%\WorkStation-build`.
- **The deny-list**: `%LOCALAPPDATA%\WorkStation-build\public-denylist.txt`, outside the repo because it names the
  real organisations, people and tenants that must never be published. One regular expression per line, matched
  case-insensitively; start a line with `case:` to match it as written, and `#` for a comment. Without it nothing
  is published.

## Each release

1. On Gitea, merge a PR that sets the version in `saw/__init__.py` and gives it a numbered section in
   `CHANGELOG.md` (with its highlights in `saw/data/whats_new.md`). In the same PR, for a release with something
   to see:
   - **Pictures for the release page**: `docs/releases/<version>.md`, a short "In pictures" section of demo-data
     screenshots under `docs/screenshots/`. The Release workflow adds it after the changelog notes and points its
     images at the tag, so they show on GitHub. Leave it out and the page has the notes alone.
   - **A short video**: record the demo world with `scripts/demo/record.py <version>` (add a scenes function for the
     version first), which writes `frontend/public/whats-new/<version>.webm` (keep it under 4 MB). Add
     `Video: <version>.webm` under the version's heading in `saw/data/whats_new.md`: What's new plays it after the
     update, muted, and About → Version and updates offers it again. It also writes
     `desktop/dist/whats-new-<version>.mp4`: drop that into any GitHub comment box (signed in, without posting) and
     put the `https://github.com/user-attachments/assets/…` address it gives on its own line at the top of
     `docs/releases/<version>.md`, so the release page plays it. GitHub only plays videos it hosts itself.
2. Make and check the snapshot without publishing anything:

   ```powershell
   .\desktop\publish-github.ps1 -WhatIf
   ```

   It takes Gitea's `main`, checks it against the deny-list (`desktop\public_check.py`) and gitleaks, and lists the
   images and other binary files that are new or changed since the last release. Neither check can read those, so
   look at each one.
3. Publish it:

   ```powershell
   .\desktop\publish-github.ps1          # add -Full if this version needs the installer rather than Update now
   ```

   After you confirm, it pushes the commit and the tag `v<version>` to GitHub together, and tags the same commit on
   Gitea.
4. The tag starts the **Release** workflow (`.github/workflows/release.yml`). It builds the app and installer on
   Windows, then runs `desktop/release.py pack` against the last published release's `manifest.json` and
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

Releases are unsigned until SignPath Foundation signs them (#174). Signing will become a step in the release workflow,
between the build and the draft.
