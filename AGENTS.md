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
  (`docs/releasing.md`); apart from the one SharePoint bridge release, never build or publish a release by hand.
