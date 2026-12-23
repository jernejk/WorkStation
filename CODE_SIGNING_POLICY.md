# Code signing policy

WorkStation's Windows releases are signed with Azure Artifact Signing, using a Public Trust certificate issued to
**Strant Consulting Pty Ltd**. Azure holds the certificate and its private key; nobody downloads them. Each signature is
timestamped (RFC 3161), so it stays valid after the certificate is renewed. Releases from 0.9.3 on are signed; earlier
ones aren't.

The release workflow stops, without making a release, if signing fails, Windows doesn't accept a signature, the
publisher isn't Strant Consulting Pty Ltd, or a timestamp is missing. A signature says who published a file; it doesn't
stop Windows SmartScreen warning about a new download until it has seen enough of them. See
[releasing](docs/releasing.md#code-signing) for how it's set up.

## What is signed

Each [release](https://github.com/loryanstrant/WorkStation/releases) is built by GitHub Actions
([`.github/workflows/release.yml`](.github/workflows/release.yml)) from the selected version PR merge in this repository. The draft job tags that exact source. Only
WorkStation's own files are signed:

- `WorkStation-Setup-<version>.exe`, the installer
- `WorkStation.exe`, the app

The app is signed before the installer is built around it, and before Update now's manifest records its hash, so both
carry the signed file. The installer is signed before its hash goes into `latest.json`. The Python runtime, Postgres
and other bundled components are distributed as their publishers built them. The uninstaller Inno Setup generates
isn't signed. Update now's files are checked against the hashes in the release's manifest, downloaded over HTTPS from
GitHub; the manifest itself isn't separately signed.

## Team roles

| Role | Who |
| --- | --- |
| Committers and reviewers | [Loryan Strant](https://github.com/loryanstrant) |
| Approvers | [Loryan Strant](https://github.com/loryanstrant) |

The publisher reviews the selected changes and approves the app and installer signing jobs separately in the
protected `azure-signing` environment, including for their own runs. Build jobs have no Azure signing access.
After checking both signatures and the installed app, the workflow creates a draft. Publication is manual.

## Privacy

WorkStation sends an anonymous daily usage summary to its author unless you turn it off in Settings. The installer
shows the privacy policy and says how. It sends nothing else beyond what's needed to work with your own Microsoft 365,
Azure and GitHub accounts. See [PRIVACY.md](PRIVACY.md) for exactly what is sent, to where, and how to turn it off.
