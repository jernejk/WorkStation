"""Real Git operations against a disposable local remote. No Azure, GitHub or release required."""
import json
import subprocess
from pathlib import Path

import pytest

from desktop import github_release as release


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    remote = tmp_path / 'upstream.git'
    git = release.git
    git('init', '--bare', str(remote))
    git('init', '-b', 'main', 'local')
    monkeypatch.chdir(tmp_path / 'local')
    git('config', 'user.name', 'Example')
    git('config', 'user.email', 'test@contoso.example')
    git('remote', 'add', 'origin', str(remote))
    monkeypatch.setattr(release, 'URL', str(remote))
    git('commit', '--allow-empty', '-m', 'First release')
    git('tag', '-a', 'v1.0.0', '-m', 'Previous release')
    Path('saw/data').mkdir(parents=True)
    Path('saw/__init__.py').write_text('APP_VERSION = "1.0.1"\n')
    Path('CHANGELOG.md').write_text('## 1.0.1 - 23 December 2026\n- Fix\n')
    Path('saw/data/whats_new.md').write_text('## 1.0.1\n- Fix\n')
    git('add', '.')
    git('commit', '-m', 'Next release')
    git('push', 'origin', 'main', 'v1.0.0')
    deny = tmp_path / 'deny.txt'
    deny.write_text('globex\n')
    checks = {'head_sha': git('rev-parse', 'HEAD'), 'conclusion': 'success'}
    run = subprocess.run

    def offline(cmd, *args, **kwargs):
        if cmd[0] == 'gh':
            assert cmd[1] == 'api' and checks['head_sha'] in cmd[-1]
            return subprocess.CompletedProcess(cmd, 0, json.dumps({'workflow_runs': [checks]}).encode())
        if cmd[0] == 'gitleaks':
            return subprocess.CompletedProcess(cmd, 0)
        assert cmd[0] == 'git'
        return run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', offline)
    return ['--deny', str(deny)], checks


def test_release_only_adds_the_annotated_tag(repo, monkeypatch):
    args, checks = repo
    git = release.git
    before = git('ls-remote', 'origin')
    release.main(args)
    assert git('ls-remote', 'origin') == before and not git('tag', '-l', 'v1.0.1')
    monkeypatch.setattr('builtins.input', lambda _: 'no')
    with pytest.raises(SystemExit, match='Cancelled'):
        release.main([*args, '--push'])
    monkeypatch.setattr('builtins.input', lambda _: 'v1.0.1')
    release.main([*args, '--push', '--full'])
    added = set(git('ls-remote', 'origin').splitlines()) - set(before.splitlines())
    assert added == {git('rev-parse', 'v1.0.1') + '\trefs/tags/v1.0.1', checks['head_sha'] + '\trefs/tags/v1.0.1^{}'}
    assert set(before.splitlines()) <= set(git('ls-remote', 'origin').splitlines())
    assert 'full: true' in git('tag', '-l', '--format=%(contents)', 'v1.0.1')
    with pytest.raises(SystemExit, match='already exists'):
        release.main(args)


def test_failed_tests_dirty_tree_or_missing_list_stop_the_release(repo):
    args, checks = repo
    checks['conclusion'] = 'failure'
    with pytest.raises(SystemExit, match='GitHub Tests'):
        release.main(args)
    checks['conclusion'] = 'success'
    with pytest.raises(SystemExit, match='deny-list'):
        release.main(['--deny', 'missing'])
    Path('unexpected').touch()
    with pytest.raises(SystemExit, match='clean'):
        release.main(args)


def test_branch_is_checked_not_pushed(repo):
    args, _ = repo
    git = release.git
    before = git('ls-remote', 'origin')
    git('switch', '-c', 'fix')
    Path('change').write_text('Globex')
    Path('.gitattributes').write_text('change export-ignore\n')
    git('add', 'change', '.gitattributes')
    git('commit', '-m', 'A fix')
    with pytest.raises(SystemExit, match='source tree'):
        release.main([*args, '--check-branch'])
    with pytest.raises(SystemExit, match='main branch'):
        release.main(args)
    git('commit', '--allow-empty', '-m', 'Another change')
    with pytest.raises(SystemExit):
        release.main([*args, '--check-branch'])
    assert git('ls-remote', 'origin') == before


def test_private_tagger_stays_local(repo, monkeypatch):
    args, _ = repo
    monkeypatch.setenv('GIT_COMMITTER_EMAIL', 'private@globex.example')
    monkeypatch.setattr('builtins.input', lambda _: 'v1.0.1')
    with pytest.raises(SystemExit, match='tag metadata'):
        release.main([*args, '--push'])
    assert not release.git('ls-remote', 'origin', 'refs/tags/v1.0.1')
