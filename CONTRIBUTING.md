# Contributing to WorkStation

Thanks for helping. WorkStation is a personal project, so replies can take a few days.

## Issues

- **Bugs, ideas and questions**: [open an issue](https://github.com/loryanstrant/WorkStation/issues/new/choose).
  GitHub is where all of WorkStation's issues are tracked.
- **Check before you post**: issues are public. Remove names, email addresses, client names and anything from your
  messages or files from logs and screenshots ([SUPPORT.md](SUPPORT.md)).
- **Security problems**: don't open an issue; follow [SECURITY.md](SECURITY.md).

## Pull requests

Open your pull request against `main` on GitHub. Tests run here, and review and merges happen here too.
Keep author credit and any `Co-authored-by` lines when combining commits. A linked issue closes on merge,
not when the next release ships. Keep private data out of **every commit**, including on your own branch.

For anything bigger than a small fix, open an issue first so we can agree on the approach.

## What a good pull request has

- **One change**, with what it does and why. Link the issue it fixes: `Fixes #12`.
- **Passing tests**: `python -m pip install -e ".[dev]"`, then `python -m pytest -q`. If you changed the frontend,
  `npm --prefix frontend ci` and `npm --prefix frontend run build`.
- **Fictional data only** in code, tests, docs and screenshots: made-up people and organisations, and `.example`
  email domains. Never real names, addresses, tenants or anything from your own Microsoft 365.
- **Screenshots** for anything you can see, taken from the demo data
  ([Building and developing](docs/development.md#demo-data)).
- **Plain, short wording** in anything people read in the app ([Writing update notes](docs/development.md#writing-update-notes)).
- **The same Python and PyInstaller versions**: they're pinned (`desktop/python-version.txt`) so updates stay small.

By contributing, you agree that your contribution is licensed under the [MIT licence](LICENSE).
