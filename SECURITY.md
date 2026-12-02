# Security

## Reporting a vulnerability

Please don't report security problems in a public issue. Use GitHub's private reporting instead: on the
[Security tab](https://github.com/loryanstrant/WorkStation/security), choose **Report a vulnerability**. Say what you
found, how to reproduce it and what it affects.

WorkStation is maintained by one person in his own time. You'll get a reply within a week. A fix goes out in the next
release, and you'll be credited in the changelog unless you'd rather not be.

## Supported versions

Only the latest release is supported. WorkStation updates itself, so a fix reaches people within a day or two of its
release.

## What matters most

WorkStation holds a copy of someone's work email, chats and files, so these matter most:

- anything that lets another user, process or machine read WorkStation's data or its encrypted keys (the database
  and app listen only on `127.0.0.1`)
- anything that makes WorkStation write to Microsoft 365 beyond saving a draft or posting a reply the user has clicked
- the Logic App proxy URL, which grants access to the user's Microsoft 365 data
- the update path: `latest.json`, the release packs and their SHA-256 checks
- the usage summary sending anything that identifies a person, an organisation or content (see [PRIVACY.md](PRIVACY.md))
