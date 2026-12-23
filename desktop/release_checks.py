"""Validate a Windows release without importing anything from the selected version."""

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from desktop import release

REPO = 'loryanstrant/WorkStation'
URL = f'https://github.com/{REPO}'
VERSION = r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}'


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def version(text):
    match = re.fullmatch(rf'APP_VERSION\s*=\s*"({VERSION})"', text.strip())
    require(match, 'Expected a single APP_VERSION = "X.Y.Z" in saw/__init__.py.')
    return match[1]


def numbers(v):
    require(re.fullmatch(VERSION, v), 'Invalid version number.')
    return tuple(map(int, v.split('.')))


def check_notes(root, v, fixes):
    require(version((root / 'saw/__init__.py').read_text('utf-8')) == v, 'Wrong app version.')
    changelog = (root / 'CHANGELOG.md').read_text('utf-8')
    title, notes = release.changelog_section(changelog, v)
    headings = re.findall(r'^## (.+)$', changelog, re.M)
    require(headings[0] == title and release.ITEM.search(notes), 'Number the newest changelog section.')
    require(title.startswith(v + ' – '), 'Expected X.Y.Z – D Month YYYY.')
    datetime.strptime(title.split(' – ', 1)[1], '%d %B %Y')
    highlights = (root / 'saw/data/whats_new.md').read_text('utf-8')
    sections = re.split(r'^## (.+)$', highlights, flags=re.M)
    require(len(sections) >= 3 and sections[1] == v and 1 <= len(release.ITEM.findall(sections[2])) <= 3,
            'Add one to three highlights for this version.')
    videos = re.findall(r'^Video:(.*)$', sections[2], re.M)
    clip = root / f'frontend/public/whats-new/{v}.webm'
    page = release.release_page(root, v, REPO)
    link = re.match(r'https://github\.com/user-attachments/assets/[a-fA-F0-9-]+(?=\s|$)', page)
    if fixes:
        require(not videos and not clip.exists() and not link, 'Do not skip a video that is present.')
        return 'Fixes only, no video'
    require(videos == [f' {v}.webm'] and link, 'Check the in-app video reference and GitHub video link.')
    require(clip.is_file() and 0 < clip.stat().st_size < 4_000_000, 'Expected a WebM under 4 MB.')
    require(clip.read_bytes().startswith(b'\x1aE\xdf\xa3'), 'Invalid WebM header.')
    return link[0]


def git(*args):
    return subprocess.check_output(['git', *args], encoding='utf-8').strip()


def api(path, pages=False):
    options = ['--paginate', '--slurp'] if pages else []
    result = json.loads(subprocess.check_output(['gh', 'api', *options, f'repos/{REPO}/{path}']))
    return [entry for page in result for entry in page] if pages else result


def protections():
    require(api('branches/main')['protected'] is True, 'Protect main before releasing.')
    path = 'environments/azure-signing'
    env = api(path)
    reviewers = [r for r in env['protection_rules'] if r['type'] == 'required_reviewers']
    require(env['can_admins_bypass'] is False and len(reviewers) == 1
            and reviewers[0]['prevent_self_review'] is False
            and [(r['type'], r['reviewer']['id']) for r in reviewers[0]['reviewers']] == [('User', 51473494)],
            'Require only the publisher, allow self-review and disable administrator bypass.')
    branches = api(path + '/deployment-branch-policies')
    require(env['deployment_branch_policy'] == {'protected_branches': False, 'custom_branch_policies': True}
            and branches['total_count'] == 1
            and [(p['type'], p['name']) for p in branches['branch_policies']] == [('branch', 'main')],
            'Allow only the main branch in azure-signing, without tag rules.')


def eligible(sha, v):
    protections()
    runs = api(f'actions/workflows/test.yml/runs?branch=main&event=push&head_sha={sha}')['workflow_runs']
    require(runs and runs[0]['head_sha'] == sha and runs[0]['conclusion'] == 'success',
            'Tests must pass on the exact main merge before signing.')
    previous = api('releases/latest')['tag_name']
    require(previous.startswith('v') and numbers(v) > numbers(previous[1:]), 'Version already released or stale.')
    tag = 'v' + v
    releases = api('releases?per_page=100', pages=True)
    require(not any(r['tag_name'] == tag for r in releases), 'A release or draft already exists. Inspect it first.')
    refs = api('git/matching-refs/tags/' + tag)
    existing = [r['object'] for r in refs if r['ref'] == 'refs/tags/' + tag]
    require(not existing or (existing[0]['type'] == 'commit' and existing[0]['sha'] == sha),
            'Version tag already points elsewhere. Never move it.')
    return previous, bool(existing)


def select(pr, dispatch, fixes):
    require(pr['merged'] is True and pr['base']['ref'] == 'main' and pr['base']['repo']['full_name'] == REPO,
            'Choose a version PR already merged into WorkStation main.')
    sha = pr['merge_commit_sha']
    require(re.fullmatch('[a-f0-9]{40}', sha) and sha in git('rev-list', '--first-parent', dispatch).splitlines(),
            'The selected merge is not on main at the start of this run.')
    parents = git('show', '-s', '--format=%P', sha).split()
    require(len(parents) == 2 and parents[1] == pr['head']['sha'], 'Use Create a merge commit for version PRs.')
    before, v = [version(git('show', f'{ref}:saw/__init__.py')) for ref in (parents[0], sha)]
    require(pr['title'] == 'Version ' + v and numbers(v) > numbers(before), 'Choose a PR that raised the version.')
    require(fixes == ('Fixes only: no video' in (pr['body'] or '').splitlines()),
            'Confirm the fixes-only exception in both the PR and Run workflow.')
    return sha, v


def main():
    env = os.environ
    require(env['GITHUB_REPOSITORY'] == REPO and env['GITHUB_REF'] == 'refs/heads/main'
            and env['GITHUB_EVENT_NAME'] == 'workflow_dispatch', 'Run Release manually on main.')
    if sys.argv[1] == 'recheck':
        artifact = env['ARTIFACT_ID']
        require(artifact.isdecimal(), 'Missing build artifact ID.')
        run = api('actions/artifacts/' + artifact)['workflow_run']
        require(str(run['id']) == env['GITHUB_RUN_ID'] and run['head_sha'] == env['GITHUB_SHA'],
                'The executable must come from this release run.')
        previous, _ = eligible(env['SOURCE'], env['VERSION'])
        require(previous == env['PREVIOUS'], 'Published release changed. Start again.')
        return
    number = env['PR_NUMBER']
    require(re.fullmatch('[1-9][0-9]*', number), 'Enter just the version PR number.')
    fixes = env['FIXES'] == 'true'
    sha, v = select(api('pulls/' + number), env['GITHUB_SHA'], fixes)
    previous, _ = eligible(sha, v)
    git('worktree', 'add', '--detach', 'candidate', sha)
    video = check_notes(Path('candidate'), v, fixes)
    with open(env['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
        print(f'source={sha}\nversion={v}\nprevious={previous}', file=out)
    with open(env['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
        print(f'## WorkStation {v}\n[Version PR]({URL}/pull/{number}) · [All changes since {previous}]'
              f'({URL}/compare/{previous}...{sha}) · [Notes]({URL}/blob/{sha}/CHANGELOG.md)\n\n'
              f'Source: `{sha}`  \nFull installer required: {env["FULL"]}  \nVideo: {video}\n\n'
              'Review all changes and media before approving the app, then the installer. Publishing is separate.',
              file=summary)


if __name__ == '__main__':
    main()
