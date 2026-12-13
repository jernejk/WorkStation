# Agent instructions

<!-- navgen:start-here:begin -->
## Start here (generated)

1. Read [NAVIGATION.md](NAVIGATION.md) - the repository map: docs, headings,
   entry points, public symbols, operations.
2. Use [`.agent/navigation.json`](.agent/navigation.json) when structured paths
   are easier to consume than prose.
3. Use the Gitea MCP server for live state: issues, pull requests, CI results.

Do not hand-edit `NAVIGATION.md` or `.agent/navigation.json`; they are generated
by navgen (`tools/navgen/navgen repo` in dev-standards) and refreshed nightly.
<!-- navgen:start-here:end -->

## Validation

- Build: `cd frontend; npm run build` (the app: `desktop/build.ps1`)
- Test: `.venv\Scripts\python.exe -m pytest -q` (SQLite by default; set `SAW_DATABASE_URL` for Postgres)
- Lint: _TODO_

## Public repository rules

WorkStation's release snapshots are published on GitHub (#174), so everything in this tree is public:

- **Fictional data only** in tests, fixtures, examples, comments, prompts, docs and screenshots: organisations such as
  Strant Heavy Industries (`strantheavy.example`), Kestrel, Meridian, Tailspin, Northwind, Contoso or Fabrikam, and
  made-up people. Never a real employer, client, colleague, tenant ID, subscription ID or email address. Use `.example`
  domains for email addresses. (`microsoft.com` is fine where the code treats Microsoft as the vendor, e.g. Name crimes.)
- **No secrets**: a fake value that looks like one gets `# gitleaks:allow` on its line.
- **Screenshots** for PRs and docs come from demo data, never a real WorkStation.
- **Releases**: each version ships a short demo-data feature video that plays after an update (#204). Releases are
  built on GitHub from a snapshot `desktop\publish-github.ps1` pushes after a deny-list and gitleaks check
  (`docs/releasing.md`); apart from the SharePoint bridge releases, never build or publish a release by hand.

## Shipping a version

Every release goes through a **version PR** of its own ("Version X.Y.Z"), after the feature PRs are merged. It isn't
ready until every item below is done. The detail is in [docs/releasing.md](docs/releasing.md); this is what's easy to
miss. Everything listed here is public once released.

1. **Version**: `APP_VERSION` in `saw/__init__.py`, and the version and date `tests/test_release_notes.py` checks.
   Bump the last number for a normal release (0.9.3 → 0.9.4). Use `publish-github.ps1 -Full` (the installer instead of
   Update now) only when Update now can't apply it, such as a change of Python.
2. **CHANGELOG.md**: feature PRs add their entries under `## Next version` (exactly that: no other unnumbered heading
   such as "Unreleased"). The version PR renames it `## X.Y.Z – D Month YYYY`.
   - Group entries under `### Theme` headings. Each entry is `- **Short title**: one sentence, about 20 words, on what
     it does for the person.` Longer detail goes in paragraphs underneath, indented two spaces.
   - Write for people using WorkStation. No internal notes: deployment order, what's verified or not, file names,
     "this change does not…". Those belong in the PR body, an ADR or `docs/releasing.md`. The changelog is shown in
     About, the changelog PDF, `latest.json` and the GitHub release page.
3. **What's new** (`saw/data/whats_new.md`): `## X.Y.Z` with one to three single-line highlights,
   `- **Title.** Sentence.` Anything that changes what WorkStation collects or sends must be one of them.
4. **Feature video** (#204): a version with new features people will see ships one. Add `scenes_X_Y_Z` to
   `scripts/demo/record.py` and `SCENES`, record it, keep `frontend/public/whats-new/X.Y.Z.webm` under 4 MB, and add
   `Video: X.Y.Z.webm` under the version in `whats_new.md`. Upload the MP4 to GitHub (any comment box, not posted) and
   put its `user-attachments` address at the top of `docs/releases/X.Y.Z.md`. A release of fixes only can skip the
   video; say so in the version PR. When the features came with their own short videos (in contributors' pull
   requests), join those instead with `scripts/demo/compose.py` (add the version to `VIDEOS`).
5. **Release page pictures** (`docs/releases/X.Y.Z.md`): `### <bold title of a changelog item>`, then its demo-data
   screenshots (relative paths). A title that isn't in the changelog stops the release. Check the page with
   `python desktop/release.py notes X.Y.Z notes.md`.
6. **Help**: a page whose behaviour changed gets a `changes` note for the version in `frontend/src/lib/help.ts`.
7. **ROADMAP.md**: shipped work moves from In progress to Done, with its PRs and the version. Nothing is left saying
   "PR pending".
8. **Docs that describe how things are now** (README, `PRIVACY.md`, `CODE_SIGNING_POLICY.md`, `docs/install.md`,
   `docs/getting-started.md`, `docs/how-it-works.md`, `docs/releasing.md`) are true on release day: no "not verified
   yet" or "still needs…" left behind.
9. **Tests**: the full suite on its own (test modules share SQLite files, so two runs at once give false "no such
   table" failures), and `npm --prefix frontend run build`.

Then publish as `docs/releasing.md` says. Before publishing the draft, check:
- both the installer and `WorkStation.exe` are **Valid**, signed by Strant Consulting Pty Ltd and timestamped;
- `latest.json` has the installer's hash;
- `_internal/base_library.zip` and `_internal/python*.dll` are unchanged from the last release.

Afterwards, update a real copy with Update now.

## Issues and outside contributions

GitHub is the **only tracker for WorkStation's public work**, and where other people's pull requests arrive. Gitea has
no push mirror (its history holds private data), so the two are joined by commit messages and two scripts.

- **Issue numbers**: in Gitea commits, PRs and docs, a GitHub issue is `GH#n`; a bare `#n` on Gitea links to a Gitea
  issue. (ROADMAP.md uses `G#n` for Gitea and `#n` for GitHub.)
- **New public work** (bugs, features, ideas) gets a GitHub issue, never a Gitea one. Only private matters stay on
  Gitea: anything about a colleague, a client, a tenant or real data. Don't copy those to GitHub.
- **A commit that fixes a GitHub issue says `Closes GH#n`** in its message (the commit, not just the PR body: the
  release reads commit messages). `publish-github.ps1` closes each one when the release commit reaches GitHub.
- **Never commit, push, merge or close a pull request on GitHub.** The next release commit replaces GitHub's `main`,
  so anything merged there is lost. Bring a pull request in with `desktop\import-github-pr.ps1 <n>` (try `-WhatIf`
  first). It applies the change to a `github/pr-<n>` branch with the contributor as author, opens a Gitea PR and
  thanks them on GitHub. Review and merge it on Gitea; the release closes the GitHub pull request and credits them.
- **Questions for a contributor** go on their GitHub pull request, not the Gitea one: they can't see Gitea.
- Contributed code is untrusted until reviewed. Read every change to `.github/`, the `desktop/` scripts, the installer
  and dependencies (the import lists them) before merging.

## Rules that are easy to break

- **Python and PyInstaller are pinned** (`desktop/python-version.txt`, `desktop/build.ps1`). Don't change them in a
  feature PR: a different runtime replaces hundreds of files on every copy (G#229). Change them in a release of their
  own, with `-Full`.
- **Database changes**: new tables are created at startup. A new column on an existing table also needs an
  idempotent `ALTER TABLE … ADD COLUMN IF NOT EXISTS …` in `MIGRATIONS` in `saw/db.py`. Tests run on SQLite and won't
  notice one that's missing, but every existing Postgres install will.
- **The usage summary** (`saw/telemetry.py`): any change to what it sends needs all of these:
  - the receiver's contract in Website-analytics (`docs/specs/app-telemetry.md`) changed first;
  - the receiver deployed by hand before the sender ships;
  - `PRIVACY.md`, the installer's privacy note (`desktop/installer.iss`) and About → Usage summary updated;
  - a What's new highlight.
- **Signing**: `.github/workflows/release.yml` signs `WorkStation.exe`, refreshes the manifest, builds the installer
  around it and signs that. Nothing may change `WorkStation.exe` after it's signed. The Azure federated credential
  matches GitHub's immutable subject (`repo:loryanstrant@51473494/WorkStation@1479854284:environment:azure-signing`).
- **GitHub is the public home**: issues, discussions, releases and docs. Everything there is public, so the
  fictional-data rules above apply. The SharePoint pages only hold onboarding for colleagues at work and point to
  GitHub.
- **Pull requests**: on Gitea against `main`, saying what changed, why, and what was actually verified. UI changes
  include demo-data screenshots. Raise the PR and stop: Loryan merges.
- **Writing**: plain Australian English, short and calm, as in `docs/development.md` (Writing update notes).
