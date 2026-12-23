"""Offline Windows release checks. No sign-in, signing, tags or publication."""

import json
from pathlib import Path

import pytest

from desktop import release, release_checks as checks, windows_draft as win

SHA = 'a' * 40
HEAD = 'b' * 40
V = '0.9.6'
OLD = 'v0.9.5'


def write(name, data):
    path = Path(name)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def test_select_merge_not_later_main(monkeypatch):
    pr = {'merged': True, 'base': {'ref': 'main', 'repo': {'full_name': checks.REPO}},
          'merge_commit_sha': SHA, 'head': {'sha': HEAD}, 'title': 'Version ' + V, 'body': ''}
    history = {('rev-list', '--first-parent', 'dispatch'): 'later\n' + SHA,
               ('show', '-s', '--format=%P', SHA): 'before ' + HEAD,
               ('show', 'before:saw/__init__.py'): 'APP_VERSION = "0.9.5"',
               ('show', SHA + ':saw/__init__.py'): 'APP_VERSION = "0.9.6"'}
    monkeypatch.setattr(checks, 'git', lambda *args: history[args])
    assert checks.select(pr, 'dispatch', False) == (SHA, V)
    for change in [{'merged': False}, {'title': 'A feature'}, {'merge_commit_sha': HEAD},
                   {'head': {'sha': SHA}}, {'body': 'Fixes only: no video'}]:
        with pytest.raises(SystemExit):
            checks.select(pr | change, 'dispatch', False)
    pr['body'] = 'Fixes only: no video'
    assert checks.select(pr, 'dispatch', True) == (SHA, V)
    history['show', 'before:saw/__init__.py'] = 'APP_VERSION = "0.9.6"'
    with pytest.raises(SystemExit, match='raised'):
        checks.select(pr, 'dispatch', True)


@pytest.fixture
def github(monkeypatch):
    env = 'environments/azure-signing'
    result = {'branches/main': {'protected': True},
              env: {'can_admins_bypass': False,
                    'deployment_branch_policy': {'protected_branches': False, 'custom_branch_policies': True},
                    'protection_rules': [{'type': 'required_reviewers', 'prevent_self_review': False,
                                          'reviewers': [{'type': 'User', 'reviewer': {'id': 51473494}}]}]},
              env + '/deployment-branch-policies': {'total_count': 1, 'branch_policies': [{'type': 'branch', 'name': 'main'}]},
              f'actions/workflows/test.yml/runs?branch=main&event=push&head_sha={SHA}': {
                  'workflow_runs': [{'head_sha': SHA, 'conclusion': 'success'}]},
              'releases/latest': {'tag_name': OLD}, 'releases?per_page=100': [], 'git/matching-refs/tags/v' + V: []}
    monkeypatch.setattr(checks, 'api', lambda path, **kw: result[path])
    result['git/ref/tags/v' + V] = {'object': {'type': 'commit', 'sha': SHA}}
    monkeypatch.setattr(win, 'api', checks.api)
    return result


@pytest.mark.parametrize('bad', ['branch', 'reviewer', 'self', 'bypass', 'tag', 'tests', 'published', 'draft', 'moved'])
def test_refuse_unsafe_release(github, bad):
    assert checks.eligible(SHA, V) == (OLD, False)
    env = github['environments/azure-signing']
    if bad == 'branch':
        github['branches/main']['protected'] = False
    if bad == 'reviewer':
        env['protection_rules'][0]['reviewers'].append({'type': 'User', 'reviewer': {'id': 1}})
    if bad == 'self':
        env['protection_rules'][0]['prevent_self_review'] = True
    if bad == 'bypass':
        env['can_admins_bypass'] = True
    if bad == 'tag':
        github['environments/azure-signing/deployment-branch-policies']['total_count'] = 2
    if bad == 'tests':
        github[next(k for k in github if k.startswith('actions/'))]['workflow_runs'] = []
    if bad == 'published':
        github['releases/latest']['tag_name'] = 'v0.10.0'
    if bad == 'draft':
        github['releases?per_page=100'].append({'tag_name': 'v' + V, 'draft': True})
    if bad == 'moved':
        github['git/matching-refs/tags/v' + V].append({'ref': 'refs/tags/v' + V, 'object': {'type': 'commit', 'sha': HEAD}})
    with pytest.raises(SystemExit):
        checks.eligible(SHA, V)


@pytest.fixture
def candidate(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    write('candidate/saw/__init__.py', 'APP_VERSION = "0.9.6"')
    write('candidate/CHANGELOG.md', '## 0.9.6 \u2013 23 December 2026\n- **One**: First.\n- **Two**: Second.')
    write('candidate/saw/data/whats_new.md', '## 0.9.6\n- **Two changes.** Details.')
    return Path('candidate')


def test_video_must_match(candidate):
    assert checks.check_notes(candidate, V, True).startswith('Fixes only')
    with pytest.raises(SystemExit):
        checks.check_notes(candidate, V, False)
    write('candidate/docs/releases/0.9.6.md', 'https://github.com/user-attachments/assets/abcd-1234\n')
    note = write('candidate/saw/data/whats_new.md', '## 0.9.6\nVideo: 0.9.6.webm\n- **Two.** Details.')
    clip = write('candidate/frontend/public/whats-new/0.9.6.webm', b'\x1aE\xdf\xa3video')
    assert checks.check_notes(candidate, V, False).endswith('abcd-1234')
    with pytest.raises(SystemExit):
        checks.check_notes(candidate, V, True)
    clip.write_bytes(b'')
    with pytest.raises(SystemExit):
        checks.check_notes(candidate, V, False)
    note.write_text('## 0.9.5\n- **Old.** Details.')
    with pytest.raises(SystemExit, match='highlights'):
        checks.check_notes(candidate, V, False)


@pytest.mark.parametrize('full', [False, True])
def test_draft_only_and_retry_on_same_tag(candidate, github, monkeypatch, full):
    app = candidate / 'desktop/dist/WorkStation'
    write(app / '_internal/base_library.zip', b'runtime')
    write('previous/manifest.json', json.dumps(release.manifest(app, OLD[1:])))
    write(app / 'WorkStation.exe', b'signed app')
    write(app / release.MANIFEST, json.dumps(release.manifest(app, V)))
    write(app.parent / win.PDF, b'pdf')
    write('candidate/scripts/collect-diagnostics.ps1', 'diagnostics')
    exe = write('app/WorkStation.exe', b'signed app')
    setup = write('setup/WorkStation-Setup-0.9.6.exe', b'signed setup')
    win.pack(V, OLD, full)
    commands = []
    monkeypatch.setattr(win.subprocess, 'run', lambda args, check: commands.append(args))
    win.draft(V, OLD, SHA, full, True)
    assert len(commands) == 2 and 'sha=' + SHA in commands[0]
    assert '--draft' in commands[1] and '--verify-tag' in commands[1]
    latest = json.loads(Path('out/latest.json').read_bytes())
    assert latest['full'] == full and latest['sha256'] == release.sha256(setup)
    github['git/matching-refs/tags/v' + V].append({'ref': 'refs/tags/v' + V, 'object': {'type': 'commit', 'sha': SHA}})
    win.draft(V, OLD, SHA, full, True)
    assert len(commands) == 3 and commands[1] == commands[2]
    github['git/ref/tags/v' + V]['object']['sha'] = HEAD
    with pytest.raises(SystemExit, match='approved source'):
        win.draft(V, OLD, SHA, full, True)
    exe.write_bytes(b'changed')
    with pytest.raises(SystemExit, match='Signed app'):
        win.draft(V, OLD, SHA, full, True)
    assert len(commands) == 3
