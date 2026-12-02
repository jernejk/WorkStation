# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org).

> WorkStation has applied to SignPath Foundation. Until signing is in place, releases are unsigned, and Windows may
> say "Windows protected your PC" when you run the installer.

## What is signed

Each [release](https://github.com/loryanstrant/WorkStation/releases) is built by GitHub Actions
([`.github/workflows/release.yml`](.github/workflows/release.yml)) from the tagged source in this repository. Only
WorkStation's own files are signed:

- `WorkStation-Setup-<version>.exe`, the installer
- `WorkStation.exe`, the app

The Python runtime, Postgres and other bundled components are distributed as their publishers built them.

## Team roles

| Role | Who |
| --- | --- |
| Committers and reviewers | [Loryan Strant](https://github.com/loryanstrant) |
| Approvers | [Loryan Strant](https://github.com/loryanstrant) |

Every release is approved before it's published. The workflow leaves each build as a draft, and it's published by
hand.

## Privacy

WorkStation sends an anonymous daily usage summary to its author unless you turn it off in Settings. The installer
shows the privacy policy and says how. It sends nothing else beyond what's needed to work with your own Microsoft 365,
Azure and GitHub accounts. See [PRIVACY.md](PRIVACY.md) for exactly what is sent, to where, and how to turn it off.
