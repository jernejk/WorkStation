# 23 December 2026: select a version PR for Windows releases

Feature PRs share one numbered release. Prepare the number and media before merging the version PR.
Use a merge commit so the before and after versions can be compared unambiguously. A later change to
main must not change what is released. GitHub Actions uses the exact merge as source, with release
controls from protected main. No release starts from a tag or from merging a PR.

This replaces the tag trigger and the tag-only deployment policy in the previous signing decision.
Keep the existing Azure identity. Separate signing jobs require two publisher approvals because the
installer must be built around the already signed app without giving the build Azure access. Only the
draft job can write release assets. A retry never replaces a draft, a publication or a different tag.

Private checks remain a prerequisite for public pushes, not a task for public runners. See
[Releasing WorkStation](../releasing.md) for the settings, checks and recovery steps.
