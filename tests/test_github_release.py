"""Real Git operations against a disposable local remote. No Azure, GitHub or release required."""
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
    run = subprocess.run

    def offline(cmd, *args, **kwargs):
        if cmd[0] == 'gitleaks':
            return subprocess.CompletedProcess(cmd, 0)
        assert cmd[0] == 'git'
        return run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', offline)
    return ['--deny', str(deny)]


def test_obsolete_release_flags_never_push(repo):
    before = release.git('ls-remote', 'origin')
    for flags in ([], ['--push'], ['--full'], ['--check-branch', '--push']):
        with pytest.raises(SystemExit):
            release.main([*repo, *flags])
    assert release.git('ls-remote', 'origin') == before


def test_missing_list_and_dirty_tree_stop_branch_check(repo):
    git = release.git
    git('switch', '-c', 'fix')
    git('commit', '--allow-empty', '-m', 'A fix')
    with pytest.raises(SystemExit, match='deny-list'):
        release.main(['--check-branch', '--deny', 'missing'])
    release.main([*repo, '--check-branch'])
    Path('unexpected').touch()
    with pytest.raises(SystemExit, match='clean'):
        release.main([*repo, '--check-branch'])


def test_branch_is_checked_not_pushed(repo):
    args = repo
    git = release.git
    before = git('ls-remote', 'origin')
    git('switch', '-c', 'fix')
    Path('change').write_text('Globex')
    Path('.gitattributes').write_text('change export-ignore\n')
    git('add', 'change', '.gitattributes')
    git('commit', '-m', 'A fix')
    with pytest.raises(SystemExit, match='source tree'):
        release.main([*args, '--check-branch'])
    git('commit', '--allow-empty', '-m', 'Another change')
    with pytest.raises(SystemExit):
        release.main([*args, '--check-branch'])
    assert git('ls-remote', 'origin') == before


def test_private_author_stays_local(repo, monkeypatch):
    monkeypatch.setenv('GIT_COMMITTER_EMAIL', 'private@globex.example')
    release.git('switch', '-c', 'fix')
    release.git('commit', '--allow-empty', '-m', 'A fix')
    with pytest.raises(SystemExit, match='commit metadata'):
        release.main([*repo, '--check-branch'])
    assert not release.git('ls-remote', 'origin', 'refs/heads/fix')
