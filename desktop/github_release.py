"""Check a branch privately before pushing. Start releases in GitHub Actions."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import public_check
else:
    import public_check

SLUG = 'loryanstrant/WorkStation'
URL = f'https://github.com/{SLUG}.git'


def git(*args):
    return subprocess.check_output(['git', *args], encoding='utf-8').strip()


def checked_head():
    if git('remote', 'get-url', 'origin') != URL or git('remote', 'get-url', '--push', '--all', 'origin') != URL:
        raise SystemExit('Use a fresh HTTPS clone of WorkStation on GitHub.')
    if git('status', '--porcelain'):
        raise SystemExit('Commit your changes and use a clean working tree.')
    git('fetch', '--no-tags', 'origin', 'refs/heads/main:refs/remotes/origin/main')
    return git('rev-parse', 'origin/main'), git('rev-parse', 'HEAD')


def privacy(base, head, deny):
    if not deny.is_file() or not (patterns := public_check.load(deny)):
        raise SystemExit('Missing or empty private deny-list. Do not push.')
    span = f'{base}..{head}'
    metadata = git('log', '--format=raw', span) + '\n' + git('branch', '--show-current')
    if any(p.search(line) for line in metadata.splitlines() for p in patterns):
        raise SystemExit('Private information in commit metadata or branch name. Do not push.')
    with tempfile.TemporaryDirectory() as folder:
        # Inspect actual committed blobs, including export-ignore and normally ignored directories.
        tree = Path(folder)
        entries = git('ls-tree', '-rz', head).split('\0')
        with subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as cat:
            for entry in filter(None, entries):
                desc, name = entry.split('\t', 1)
                mode, kind, oid = desc.split()
                path = tree / name
                if mode not in ('100644', '100755') or not path.resolve().is_relative_to(tree.resolve()):
                    raise SystemExit('Unexpected tree entry. Check the source manually.')
                cat.stdin.write((oid + '\n').encode())
                cat.stdin.flush()
                size = int(cat.stdout.readline().split()[2])
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as f:
                    f.write(cat.stdout.read(size))
                if cat.stdout.read(1) != b'\n':
                    raise SystemExit('Could not read the complete source.')
            cat.stdin.close()
            if cat.wait():
                raise SystemExit('Could not inspect the complete source.')
        hits, unchecked = public_check.check(tree, patterns, tracked=True)
        if hits:
            raise SystemExit('Private information in the source tree. Do not push.')
        subprocess.run(['gitleaks', 'dir', str(tree), '--redact', '--no-banner'], check=True)
    subprocess.run(['gitleaks', 'git', '.', '--log-opts', span, '--redact', '--no-banner'], check=True)
    changed = set(git('diff', '--name-only', '-z', base, head).split('\0'))
    for name in unchecked:
        print('Review binary:' if name in changed else 'Unchanged binary:', name)
    return patterns


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-branch', action='store_true', help='Check one new commit without pushing.')
    default = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'WorkStation-build' / 'public-denylist.txt'
    parser.add_argument('--deny', type=Path, default=default)
    args = parser.parse_args(argv)
    if git('rev-parse', '--show-prefix'):
        parser.error('Run from the repository root.')
    if not args.check_branch:
        parser.error('Use --check-branch before pushing. Start a release with Actions > Release > Run workflow.')
    base, head = checked_head()
    if git('show', '-s', '--format=%P', head) != base:
        parser.error('Check one new commit directly on current GitHub main.')
    privacy(base, head, args.deny)
    print(f'Checked {head}. Review binaries and the diff before pushing. Nothing pushed.')


if __name__ == '__main__':
    main()
