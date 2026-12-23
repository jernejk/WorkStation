"""Prepare update packs without write access; draft only after both signature checks."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from desktop import release
from desktop.release_checks import REPO, api, check_notes, eligible, require

OUT = Path('out')
ROOT = Path('candidate')
PDF = 'WorkStation-Changelog.pdf'


def runtime(manifest):
    return {f['path']: f['sha256'] for f in manifest['files']
            if re.fullmatch(r'_internal/(base_library\.zip|python[^/]*\.dll)', f['path'], re.I)}


def pack(v, previous, full):
    dist = ROOT / 'desktop/dist'
    app = dist / 'WorkStation'
    old = json.loads(Path('previous/manifest.json').read_bytes())
    current = json.loads((app / release.MANIFEST).read_bytes())
    require(old['version'] == previous[1:] and current['version'] == v, 'Manifest versions disagree.')
    require(runtime(current) and (full or runtime(old) == runtime(current)),
            'Python runtime changed. Check the change before requiring the full installer.')
    packs = release.pack(app, OUT, old)
    (OUT / 'packs.json').write_text(json.dumps(packs), encoding='utf-8')
    shutil.copyfile(dist / PDF, OUT / PDF)


def assets(v, previous, full, fixes):
    check_notes(ROOT, v, fixes)
    packs = json.loads((OUT / 'packs.json').read_bytes())
    manifest = OUT / release.MANIFEST
    data = json.loads(manifest.read_bytes())
    require(data['version'] == v and packs['manifest_sha256'] == release.sha256(manifest), 'Manifest mismatch.')
    hashes = {f['path']: f['sha256'] for f in data['files']}
    require(hashes['WorkStation.exe'] == release.sha256(Path('app/WorkStation.exe')), 'Signed app mismatch.')
    if not fixes:
        clip = f'whats-new/{v}.webm'
        require(hashes[f'_internal/frontend/dist/{clip}'] == release.sha256(ROOT / 'frontend/public' / clip),
                'Video mismatch.')
    files = [manifest, OUT / PDF, ROOT / 'scripts/collect-diagnostics.ps1']
    for kind, name in [('full', release.FULL), ('delta', release.delta_name(previous[1:]))]:
        info = packs['packs'][kind]
        path = OUT / name
        require(info['name'] == name and info['size'] == path.stat().st_size
                and info['sha256'] == release.sha256(path), 'Update pack mismatch.')
        files.append(path)
    setup = Path('setup') / f'WorkStation-Setup-{v}.exe'
    latest = release.latest(ROOT, v, setup, packs, full=full)
    target = OUT / 'latest.json'
    target.write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding='utf-8')
    files.extend([setup, target])
    require(all(f.is_file() and f.stat().st_size > 0 for f in files), 'Missing draft asset.')
    Path('notes.md').write_text(release.release_page(ROOT, v, REPO), encoding='utf-8')
    return latest['title'], files


def draft(v, previous, source, full, fixes):
    title, files = assets(v, previous, full, fixes)
    latest, tagged = eligible(source, v)
    require(latest == previous, 'Another release was published. Start again.')
    tag = 'v' + v
    if not tagged:
        subprocess.run(['gh', 'api', f'repos/{REPO}/git/refs', '-f', 'ref=refs/tags/' + tag,
                        '-f', 'sha=' + source], check=True)
    ref = api('git/ref/tags/' + tag)['object']
    require(ref['type'] == 'commit' and ref['sha'] == source, 'Tag does not match the approved source.')
    subprocess.run(['gh', 'release', 'create', tag, '--repo', REPO, '--draft', '--verify-tag',
                    '--target', source, '--title', 'WorkStation ' + title, '--notes-file', 'notes.md', *files],
                   check=True)


if __name__ == '__main__':
    env = os.environ
    args = env['VERSION'], env['PREVIOUS']
    if sys.argv[1] == 'pack':
        pack(*args, env['FULL'] == 'true')
    elif sys.argv[1] == 'draft':
        draft(*args, env['SOURCE'], env['FULL'] == 'true', env['FIXES'] == 'true')
    else:
        raise SystemExit('Expected pack or draft.')
