"""Bind the model-free installer payload to its source and reviewed libraries."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PICKER = 'Contents/Helpers/PhotoDockFolderPicker.app'


def inspect(app):
    scanner = runpy.run_path(str(ROOT/'qa/v0490-package-artifact-scanner-v2.py'))
    scan = scanner['scan']
    source_payload = scan.__globals__['source_payload']
    scan.__globals__['source_payload'] = lambda source: {
        key: digest for key, digest in source_payload(source).items() if not key.startswith('models/')
    }
    record = scan(app, ROOT)
    files = record['files_sha256']
    assert record['private_package_structure_pass'], record['blockers']
    assert not record['FFmpeg_actual_binary_markers']
    assert not any(Path(key).suffix in {'.onnx', '.pt', '.pth', '.safetensors'} for key in files)
    manifest = json.loads((app/'Contents/Resources/build-manifest.json').read_text())
    notices = 'Contents/Resources/Notices/distribution/manifest.json'
    assert manifest['distribution_notices_sha256'] == files[notices]
    assert manifest['person_models_bundled'] is False
    assert 'deeplab-weight-terms' not in manifest['distribution_release_blockers']
    picker = manifest['folder_picker']
    assert picker['source_sha256'] == hashlib.sha256((ROOT/'native/FolderPicker.swift').read_bytes()).hexdigest()
    assert picker['executable_sha256'] == files[PICKER+'/Contents/MacOS/PhotoDockFolderPicker']
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(app)], check=True)
    subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(app/PICKER)], check=True)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = inspect(args.app)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2)
    print(f"Verified {len(result['files_sha256'])} files.")
