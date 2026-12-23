# Release Windows from a version PR

The publisher needs to release several changes together, without a particular PC or a second repository.
Contributors prepare one `Version X.Y.Z` PR, including the finished demo. The publisher selects its number
in GitHub Actions, checks the release, approves signing and reviews the draft. There is no new app or mobile UI.

## Acceptance and test plan

- [x] Offline tests: select a merged version on main even after another merge. Reject a feature PR,
      missing checks, a stale or conflicting version, and notes or media for a different version.
- [x] Verify the explicit fixes-only exception and the full installer option separately.
- [x] Offline tests: reject unsafe reviewer settings. Check that build jobs lack signing access and verification precedes
      draft creation. Never replace an existing release. Test retry behaviour and incorrect hashes.
- [x] Validate the workflow, run the Python suite and build the production frontend.

## Publisher check on the next authorised release

- [ ] Choose Actions > Release > Run workflow on main. Enter the merged version PR number.
- [ ] Check the summary against the changes, notes and video. Only the publisher can approve signing.
- [ ] Check the draft installer and installed app show the expected publisher and timestamps. Verify the
      installer hash, update files and video. No release is public yet.
- [ ] After separate publication approval, update a real copy and check What's new.

Pass: the selected version, not later work, reaches the app. If any check fails, stop, disable signing access
and leave the previous release current. No automated publication, video creation or other platform builds.
See [Releasing WorkStation](../releasing.md).
