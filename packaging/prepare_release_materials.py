"""Offline, non-destructive release materials bound to an independently scanned app.

Does not sign, submit, install, launch, fetch, or grant redistribution permission.
"""
import argparse
from email.parser import Parser
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NOTICE = re.compile(r'(^|[-_.])(licen[sc]e|notice|copying|copyright)($|[-_.])', re.I)


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            digest.update(block)
    return digest.hexdigest()


def contained(root, relative):
    p = Path(relative)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise ValueError('Unsafe material path')
    path = root/p
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Missing or escaping material: '+relative)
    return path


def notice_paths(files):
    # IJG places its license in README, so filename heuristics alone miss it.
    return [name for name in files if NOTICE.search(Path(name).name) or
            (name.startswith('Contents/Resources/backend/web/vendor/') and name.endswith('-LICENSE.txt')) or
            (name.startswith('Contents/Resources/Notices/vendor/') and name.endswith('.txt')) or
            name.startswith('Contents/Resources/Notices/distribution/')]


def component_inventory(app, scan):
    """Map every actual native payload to retained notices, without loading it."""
    files=scan['files_sha256'];notices=notice_paths(files)
    prefix='Contents/Resources/runtime/lib/python3.12/site-packages/'
    packages=[]
    for path in sorted((app/prefix).glob('*.dist-info/METADATA')):
        meta=Parser().parsestr(path.read_text())
        base=path.parent.relative_to(app).as_posix()+'/'
        packages.append(dict(name=meta['Name'],version=meta['Version'],
            declared_license=meta.get('License-Expression') or meta.get('License'),
            notice_paths=[n for n in notices if n.startswith(base)]))
    mapping=[]
    for record in scan.get('all_MachO_inspected',[]):
        path=record['path']
        if path in ('Contents/MacOS/PhotoDock',
                    'Contents/Helpers/PhotoDockFolderPicker.app/Contents/MacOS/PhotoDockFolderPicker',
                    'Contents/Helpers/PhotoDockVisionFaces'):
            owner='PhotoDock';selected=['Contents/Resources/Notices/NOTICE.txt']
        elif '/site-packages/' not in path:
            owner='CPython runtime';selected=[n for n in notices if '/Notices/distribution/python/' in n or n.endswith('python3.12/LICENSE.txt')]
        else:
            owner=path.split('/site-packages/',1)[1].split('/')[0]
            stems={'PIL':('pillow-',),'numpy':('numpy-',),'cv2':('opencv_python_headless-',),'rawpy':('rawpy-',)}
            if owner not in stems:raise ValueError('Unreviewed native package: '+path)
            selected=[n for n in notices if n.startswith(prefix+owner+'/') or any(n.startswith(prefix+s) for s in stems[owner])]
            if owner=='rawpy':selected += [n for n in notices if '/Notices/vendor/' in n or '/Notices/distribution/libraw/' in n]
        if not selected or any(n not in files for n in selected):raise ValueError('Native component lacks retained notice: '+path)
        mapping.append(dict(path=path,sha256=files[path],component=owner,notice_paths=sorted(set(selected)),
            system_or_linked_dependencies=record.get('dependencies',[])))
    review=app/'Contents/Resources/Notices/distribution/manifest.json'
    distribution=json.loads(review.read_text()) if review.exists() else None
    return dict(schema=1,scope='actual shipped files and retained upstream statements; not a blanket legal clearance',
        packages=packages,native_components=mapping,
        pip_vendored_notices=[n for n in notices if '/pip/_vendor/' in n],
        model_review=None if distribution is None else distribution['model_review'],
        release_blockers=None if distribution is None else distribution['release_blockers'],
        public_release_admitted=False)


def archive_path(output):
    # A dotted version in the directory name is not an extension to replace.
    return Path(str(output)+'.zip')


def verify_app(app, scan):
    if not scan.get('private_package_structure_pass') or scan.get('blockers') or scan.get('FFmpeg_actual_binary_markers'):
        raise ValueError('A passing independent base-package scan is required')
    actual = {p.relative_to(app).as_posix(): sha(p) for p in app.rglob('*') if p.is_file() and not p.is_symlink()}
    if actual != scan['files_sha256']:
        raise ValueError('App differs from the independently scanned files')
    links = {}
    for p in app.rglob('*'):
        if p.is_symlink() and (not p.exists() or not p.resolve().is_relative_to(app.resolve())):
            raise ValueError('Escaping or dangling app link')
        if p.is_symlink():
            links[p.relative_to(app).as_posix()] = os.readlink(p)
    if links != {r['path']: r['target'] for r in scan['symlinks']}:
        raise ValueError('App links differ from the independently scanned links')
    manifest = json.loads(contained(app, 'Contents/Resources/build-manifest.json').read_text())
    if (manifest['edition'] != 'base' or manifest['private_sdk'] or
            manifest['dependency_profile'] != 'no-ffmpeg' or manifest.get('sdk_source_sha256')):
        raise ValueError('Only the reviewed no-FFmpeg base edition is supported')
    return manifest, actual


def prepare(app, scan_path, source_cache, opencv_cache, output):
    if output.exists() or archive_path(output).exists():
        raise ValueError('Choose a new output; previous materials are immutable')
    scan = json.loads(scan_path.read_text())
    manifest, files = verify_app(app, scan)
    components = component_inventory(app, scan)
    sources = json.loads((ROOT/'packaging/release-sources.json').read_text())
    ready = []
    names = set()
    for row in sources['sources']:
        name = row['file']
        if Path(name).name != name or name in names:
            raise ValueError('Unsafe or duplicate source archive name')
        names.add(name)
        if not row['bundle_archive']:
            continue
        cache = opencv_cache if row['name'] == 'OpenCV Python' else source_cache
        path = contained(cache, name)
        if sha(path) != row['sha256'] or path.stat().st_size != row['bytes']:
            raise ValueError('Source archive checksum/size mismatch: '+name)
        ready.append((path, 'sources/'+name))
    # Validate all inputs before writing the new directory.
    notices = notice_paths(files)
    for name in notices:
        ready.append((contained(app, name), 'notices/'+name))
    rebuild = ['packaging/build_opencv.py', 'packaging/opencv-build.json',
               'packaging/upstream/rawpy-0.25.1-build-macos.sh',
               'packaging/release-sources.json', 'packaging/python-runtime.json',
               'packaging/SIGNING.md', 'packaging/RELEASE_MATERIALS.md']
    rebuild += ['packaging/USER_SIGNING_SETUP.md', 'packaging/DISTRIBUTION_REVIEW.md',
                'packaging/RELEASE_NOTES.md']
    rebuild += [p.relative_to(ROOT).as_posix() for p in (ROOT/'packaging/profiles/no-ffmpeg').iterdir() if p.is_file()]
    rebuild += [p.relative_to(ROOT).as_posix() for p in (ROOT/'packaging/vendor-notices').iterdir() if p.is_file()]
    for name in rebuild:
        ready.append((contained(ROOT, name), 'rebuild/'+name))
    output.mkdir(parents=True)
    for source, name in ready:
        dest = output/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
    (output/'app-build-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    (output/'app-files-sha256.json').write_text(json.dumps(files, indent=2)+'\n')
    notice_rows = [dict(bundle_path=n, sha256=files[n], material_path='notices/'+n) for n in notices]
    (output/'notices.json').write_text(json.dumps(notice_rows, indent=2)+'\n')
    (output/'component-inventory.json').write_text(json.dumps(components,indent=2)+'\n')
    (output/'README.txt').write_text(
        'PhotoDock '+manifest['version']+' build '+manifest['build_number']+' — LOCAL RELEASE PREPARATION\n\n'
        'Exact app hashes, original notice bytes, selected pinned native sources, and OpenCV rebuild recipe.\n'
        'This is not a signed/public release or a blanket license clearance. See rebuild/packaging/RELEASE_MATERIALS.md.\n'
        'The rawpy full test-media archive is intentionally referenced, not redistributed here.\n'
        'No user photos, settings, passwords, Sony SDK, or model weights are in this materials directory.\n'
        + ('The companion app contains no pretrained model weights.\n'
           if manifest.get('person_models_bundled') is False else
           'The companion app includes pretrained models pending separate distribution review.\n'))
    inventory = {p.relative_to(output).as_posix(): sha(p) for p in output.rglob('*') if p.is_file()}
    (output/'SHA256SUMS.json').write_text(json.dumps(inventory, indent=2)+'\n')
    archive = archive_path(output)
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_STORED) as z:
        for p in sorted(output.rglob('*')):
            if p.is_file():
                z.write(p, p.relative_to(output).as_posix())
    return dict(version=manifest['version'], build=manifest['build_number'],
                notices=len(notices), source_archives=len(ready)-len(notices)-len(rebuild),
                app_files_verified=len(files), zip_sha256=sha(archive), zip_bytes=archive.stat().st_size,
                public_release_admitted=False, app_launched=False, signing_performed=False)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app', type=Path, required=True)
    p.add_argument('--scan', type=Path, required=True)
    p.add_argument('--source-cache', type=Path, required=True)
    p.add_argument('--opencv-cache', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a=p.parse_args()
    print(json.dumps(prepare(a.app, a.scan, a.source_cache, a.opencv_cache, a.output), indent=2))
