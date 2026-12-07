"""Release ordering and hash correctness, without Azure credentials or a release."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml

from desktop import release

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / '.github/workflows/release.yml').read_text())
STEPS = WORKFLOW['jobs']['release']['steps']


def step(name):
    return next(s for s in STEPS if s.get('name') == name)


def test_release_signs_before_embedding_and_hashing():
    names = [s.get('name') for s in STEPS]
    ordered = ['Check signing configuration', 'Build the app', 'Azure signing login', 'Sign WorkStation',
               'Verify the app and refresh its manifest', 'Build the installer with the signed app',
               'Sign the installer', 'Verify the installer', 'Pack for Update now', 'Draft the release']
    assert sorted(ordered, key=names.index) == ordered
    assert '-Installer' not in step('Build the app')['run']
    assert 'build.ps1' not in step('Build the installer with the signed app')['run']
    verify = step('Verify the app and refresh its manifest')['run']
    assert verify.index('verify-signature.ps1') < verify.index('release.py manifest')
    assert 'if ($LASTEXITCODE)' in verify
    assert all(not s.get('continue-on-error') and 'if' not in s for s in STEPS)
    assert '--draft' in step('Draft the release')['run']


def test_only_the_two_product_executables_are_signed_and_timestamped():
    signing = [s for s in STEPS if s.get('uses', '').startswith('azure/artifact-signing-action@')]
    assert len(signing) == 2
    assert signing[0]['with']['files'] == '${{ github.workspace }}\\desktop\\dist\\WorkStation\\WorkStation.exe'
    assert signing[1]['with']['files'] == '${{ github.workspace }}\\desktop\\dist\\WorkStation-Setup-${{ steps.version.outputs.version }}.exe'
    for s in signing:
        inputs = s['with']
        assert inputs['timestamp-rfc3161'] == 'http://timestamp.acs.microsoft.com'
        assert inputs['timestamp-digest'] == inputs['file-digest'] == 'SHA256'
        assert inputs['exclude-environment-credential'] is True
        assert inputs['exclude-azure-cli-credential'] is False
        assert inputs['cache-dependencies'] is False
        assert 'files-folder' not in inputs and 'azure-client-secret' not in inputs
        assert inputs['certificate-profile-name'] == '${{ vars.AZURE_SIGNING_PROFILE }}'


def test_oidc_is_environment_scoped_and_configuration_is_required():
    job = WORKFLOW['jobs']['release']
    assert job['environment'] == 'azure-signing'
    assert job['permissions'] == {'contents': 'write', 'id-token': 'write'}
    # PyYAML's YAML 1.1 treats the GitHub Actions "on" key as True.
    assert WORKFLOW.get('on', WORKFLOW.get(True)) == {'push': {'tags': ['v*']}}
    login = step('Azure signing login')
    assert login['uses'] == 'azure/login@v3'
    assert login['with']['allow-no-subscriptions'] is True
    assert 'subscription-id' not in login['with']
    assert set(login['with']) == {'client-id', 'tenant-id', 'allow-no-subscriptions'}
    config = step('Check signing configuration')
    assert set(config['env']) == {'AZURE_CLIENT_ID', 'AZURE_TENANT_ID', 'SIGNING_ENDPOINT', 'SIGNING_ACCOUNT',
                                  'SIGNING_PROFILE', 'SIGNING_PUBLISHER'}
    for key in config['env']:
        assert f'"{key}"' in config['run']
    assert 'throw ' in config['run']


def test_signing_changes_must_be_recorded_before_packing(tmp_path):
    app = tmp_path / 'app'
    app.mkdir()
    exe = app / 'WorkStation.exe'
    exe.write_bytes(b'unsigned fixture')
    before = release.manifest(app, '1.0.0')
    (app / release.MANIFEST).write_text(json.dumps(before))
    exe.write_bytes(b'signed fixture with timestamp')
    with pytest.raises(SystemExit, match='changed since the manifest'):
        release.pack(app, tmp_path / 'stale')
    after = release.manifest(app, '1.0.1')
    (app / release.MANIFEST).write_text(json.dumps(after))
    out = tmp_path / 'out'
    packs = release.pack(app, out, before)
    entry = after['files'][0]
    assert entry['sha256'] != before['files'][0]['sha256']
    for name in ('full', 'delta'):
        with zipfile.ZipFile(out / packs['packs'][name]['name']) as z:
            assert z.read(entry['sha256']) == exe.read_bytes()
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'CHANGELOG.md').write_text('## 1.0.1\n- Signed.\n')
    installer = tmp_path / 'WorkStation-Setup-1.0.1.exe'
    installer.write_bytes(b'signed installer fixture')
    latest = release.latest(repo, '1.0.1', installer, packs)
    assert latest['sha256'] == hashlib.sha256(installer.read_bytes()).hexdigest()
    assert latest['size'] == installer.stat().st_size


def test_local_build_delegates_without_changing_default_signing():
    build = (ROOT / 'desktop/build.ps1').read_text()
    assert 'build-installer.ps1' in build
    assert 'ArtifactSigning' not in build
    installer = (ROOT / 'desktop/build-installer.ps1').read_text()
    assert 'PyInstaller' not in installer and 'build.ps1' not in installer
    assert 'if ($LASTEXITCODE) { throw "Inno Setup failed" }' in installer


def run_powershell(script):
    pwsh = shutil.which('pwsh')
    if pwsh:
        args = [pwsh, '-NoProfile', '-NonInteractive', '-EncodedCommand']
    elif os.environ.get('WORKSTATION_PWSH_CONTAINER'):
        args = ['docker', 'run', '--rm', '-i', '--name', 'rufus-scratch-workstation-signing',
                os.environ['WORKSTATION_PWSH_CONTAINER'], 'pwsh', '-NoProfile', '-NonInteractive', '-EncodedCommand']
    else:
        pytest.skip('PowerShell or WORKSTATION_PWSH_CONTAINER is needed for script execution')
    args.append(base64.b64encode(script.encode('utf-16-le')).decode('ascii'))
    return subprocess.run(args, text=True, capture_output=True, timeout=90)


@pytest.mark.parametrize(('status', 'timestamp', 'publisher', 'exists', 'succeeds'), [
    ('Valid', True, 'Contoso', True, True),
    ('NotSigned', True, 'Contoso', True, False),
    ('HashMismatch', True, 'Contoso', True, False),
    ('Valid', False, 'Contoso', True, False),
    ('Valid', True, 'Fabrikam', True, False),
    ('Valid', True, 'Contoso', False, False),
])
def test_signature_gate_executes(status, timestamp, publisher, exists, succeeds):
    source = (ROOT / 'desktop/verify-signature.ps1').read_text()
    script = f'''
function Test-Path {{ return ${str(exists).lower()} }}
$cert = [pscustomobject]@{{}}
$cert | Add-Member -MemberType ScriptMethod -Name GetNameInfo -Value {{ param($type, $issuer) return "{publisher}" }}
function Get-AuthenticodeSignature {{
    return [pscustomobject]@{{Status="{status}"; StatusMessage="fixture"; SignerCertificate=$cert;
        TimeStamperCertificate=$(if (${str(timestamp).lower()}) {{ $cert }} else {{ $null }})}}
}}
$code = @'
{source}
'@
try {{ & ([scriptblock]::Create($code)) -Path fixture.exe -ExpectedPublisher Contoso; exit 0 }}
catch {{ Write-Output $_; exit 1 }}
'''
    result = run_powershell(script)
    assert (result.returncode == 0) == succeeds, result.stdout + result.stderr
    if succeeds:
        assert 'Verified signature and timestamp' in result.stdout


def test_powershell_scripts_parse():
    scripts = [ROOT / 'desktop' / name for name in ('build.ps1', 'build-installer.ps1', 'verify-signature.ps1')]
    for source in [p.read_text() for p in scripts] + [s['run'] for s in STEPS if 'run' in s]:
        # Replace Actions expressions before parsing, as Actions does at execution time.
        source = re.sub(r'\$\{\{.*?\}\}', 'fixture', source)
        result = run_powershell("$tokens = $null; $errors = $null\n$code = @'\n" + source +
                                "\n'@\n[void][System.Management.Automation.Language.Parser]::ParseInput($code, [ref]$tokens, [ref]$errors)\n"
                                "if ($errors.Count) { Write-Output $errors; exit 1 }; exit 0\n")
        assert result.returncode == 0, result.stdout + result.stderr
