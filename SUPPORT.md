# Getting help

WorkStation is a personal project, shared as is. It comes with no support agreement, but questions and reports are
welcome.

- **Setting it up:** start with the [installation guide](docs/install.md). Its last section, "If something goes
  wrong", covers the usual problems.
- **Using it:** see [Getting started](docs/getting-started.md), or **Help** in WorkStation's menu.
- **Something's broken:** [open a bug report](https://github.com/loryanstrant/WorkStation/issues/new/choose). Say
  which version (**About**) and what you saw.
- **An idea:** [suggest a feature](https://github.com/loryanstrant/WorkStation/issues/new/choose).
- **A change of your own:** see [CONTRIBUTING.md](CONTRIBUTING.md).
- **A security problem:** don't open an issue; follow [SECURITY.md](SECURITY.md).

## Diagnostics

Each release includes `collect-diagnostics.ps1`. It asks the running WorkStation what it knows about its AI model,
updates and recent runs, and saves a zip on your Desktop. It changes nothing and sends nothing. The zip doesn't hold
messages, but log lines can name a chat, notebook or topic.

Issues on GitHub are public. **Never post your data, logs or screenshots without checking them first**: remove
names, email addresses, client names and anything from your messages or files.
