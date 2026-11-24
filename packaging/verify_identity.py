"""Read-only package identity check. Does not launch, sign, approve or publish."""
import argparse
import json
from pathlib import Path
import plistlib
import re


def inspect(app, expected_version, expected_build, edition):
    app = Path(app).resolve()
    errors = []
    try:
        info = plistlib.loads((app/'Contents/Info.plist').read_bytes())
        manifest = json.loads((app/'Contents/Resources/build-manifest.json').read_text())
        if not isinstance(info, dict) or not isinstance(manifest, dict):
            raise ValueError('Expected object metadata')
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        return {'identity_passed': False, 'errors': ['Cannot read package identity: '+str(error)],
                'public_release_admitted': False, 'app_launched': False}
    if not isinstance(expected_build, str) or re.fullmatch(r'[1-9][0-9]{0,3}', expected_build) is None:
        errors.append('Invalid expected internal build number')
    if edition not in ('base', 'private-sony-sdk'):
        errors.append('Invalid expected edition')
    checks = [
        ('bundle identifier', info.get('CFBundleIdentifier'), 'com.photodock.desktop'),
        ('display version', info.get('CFBundleShortVersionString'), expected_version),
        ('backend version', info.get('PhotoDockBackendVersion'), expected_version),
        ('manifest version', manifest.get('version'), expected_version),
        ('internal build number', info.get('CFBundleVersion'), expected_build),
        ('manifest build number', manifest.get('build_number'), expected_build),
        ('bundle edition', info.get('PhotoDockEdition'), edition),
        ('manifest edition', manifest.get('edition'), edition),
    ]
    for name, actual, expected in checks:
        if actual != expected:
            errors.append(name+' differs from requested identity')
    private = edition == 'private-sony-sdk'
    if manifest.get('private_sdk') is not private:
        errors.append('SDK declaration differs from edition')
    sdk_inventory = manifest.get('sdk_source_sha256')
    helper = app/'Contents/Resources/backend/sdk/build/photodock_sony_readonly'
    if not isinstance(sdk_inventory, dict):
        errors.append('SDK inventory missing or invalid')
    elif private:
        if not sdk_inventory or not helper.is_file():
            errors.append('Private SDK edition lacks its recorded SDK payload')
    elif sdk_inventory or (app/'Contents/Resources/backend/sdk').exists() or any(
            p.name == 'photodock_sony_readonly' or p.name.startswith('libCr_')
            for p in app.rglob('*')):
        errors.append('Base edition contains unexpected Sony SDK payload')
    # This tool intentionally cannot grant distribution permission, even when
    # a manifest claims it or its identity agrees with the expected values.
    return {'identity_passed': not errors, 'errors': errors,
            'version': expected_version, 'build_number': expected_build, 'edition': edition,
            'public_release_admitted': False, 'app_launched': False,
            'scope': 'Version/build/edition binding only; not signature, licensing or hardware acceptance'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--expected-version', required=True)
    parser.add_argument('--expected-build', required=True)
    parser.add_argument('--edition', choices=['base', 'private-sony-sdk'], required=True)
    args = parser.parse_args()
    result = inspect(args.app, args.expected_version, args.expected_build, args.edition)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['identity_passed'] else 1)
