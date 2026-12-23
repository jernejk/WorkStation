"""Check a branch before publication, or tag the tested WorkStation commit on GitHub."""
import argparse
import json
import os
import re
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


def require_tests(head):
    path = f'repos/{SLUG}/actions/workflows/test.yml/runs?event=push&branch=main&head_sha={head}&per_page=1'
    runs = json.loads(subprocess.check_output(['gh', 'api', '--hostname', 'github.com', path]))['workflow_runs']
    if not runs or runs[0]['head_sha'] != head or runs[0]['conclusion'] != 'success':
        raise SystemExit('GitHub Tests must pass on this exact main commit.')


def version_tag(head):
    match = re.fullmatch(r'APP_VERSION\s*=\s*"(\d+\.\d+\.\d+)"', git('show', f'{head}:saw/__init__.py'))
    if not match:
        raise SystemExit('Invalid WorkStation version.')
    version = match[1]
    for path in ('CHANGELOG.md', 'saw/data/whats_new.md'):
        heading = re.search(r'^## (.+)$', git('show', f'{head}:{path}'), re.M)
        if not heading or heading[1].split()[0] != version:
            raise SystemExit(f'Expected {version} at the top of {path}.')
    tag = f'v{version}'
    if git('tag', '--list', tag) or git('ls-remote', '--tags', 'origin', f'refs/tags/{tag}'):
        raise SystemExit(f'{tag} already exists. Do not move it.')
    return tag


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-branch', action='store_true', help='Check one new commit without pushing.')
    parser.add_argument('--push', action='store_true', help='Confirm and push the tag only.')
    parser.add_argument('--full', action='store_true', help='Require the installer.')
    default = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'WorkStation-build' / 'public-denylist.txt'
    parser.add_argument('--deny', type=Path, default=default)
    args = parser.parse_args(argv)
    if git('rev-parse', '--show-prefix'):
        parser.error('Run from the repository root.')
    base, head = checked_head()
    if args.check_branch:
        # No intermediate commits, merged private history or deleted secrets can slip into a branch push.
        if args.push or args.full or git('show', '-s', '--format=%P', head) != base:
            parser.error('Check one new commit directly on current GitHub main, without release flags.')
        privacy(base, head, args.deny)
        print(f'Checked {head}. Review binaries and the diff before pushing. Nothing pushed.')
        return
    if head != base or git('branch', '--show-current') != 'main':
        raise SystemExit('Use the current GitHub main branch to release.')
    tag = version_tag(head)
    require_tests(head)
    git('fetch', 'origin', '--tags')
    previous = git('describe', '--first-parent', '--abbrev=0', '--match', 'v[0-9]*', head)
    patterns = privacy(previous, head, args.deny)
    print(f'{tag} on {head}. Installer required: {args.full}.')
    if not args.push:
        print('Dry run. Nothing pushed.')
        return
    if input(f'After reviewing the commit and binary files, type {tag} to push the tag only: ') != tag:
        raise SystemExit('Cancelled.')
    if checked_head() != (head, head):
        raise SystemExit('The commit changed. Start again.')
    require_tests(head)
    notes = ['-m', 'full: true'] if args.full else []
    git('tag', '-a', tag, head, '-m', f'WorkStation {tag[1:]}', *notes)
    tag_id = git('rev-parse', f'refs/tags/{tag}')
    if any(p.search(line) for line in git('cat-file', 'tag', tag_id).splitlines() for p in patterns):
        raise SystemExit('Private tag metadata. Tag created locally only; do not push.')
    git('push', '--no-follow-tags', URL, f'{tag_id}:refs/tags/{tag}')
    print('Tag pushed. Check the signed draft on GitHub before publishing.')


if __name__ == '__main__':
    main()
