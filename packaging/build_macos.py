"""Build a local, self-contained Apple Silicon PhotoDock application.

Offline after the pinned interpreter/wheels have been fetched. Never reads the
user's library, changes login items, or installs into /Applications. A private
SDK build is deliberately distinct from permission to publish third-party code.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT/'version.py'))['APP_VERSION']
VISION_FACES_HELPER = 'PhotoDockVisionFaces'  # name vision_faces.HELPER_NAME expects in Contents/Helpers


def build_number(value):
    """A deliberate monotonically increasing build, distinct from app version."""
    if not isinstance(value, str) or re.fullmatch(r'[1-9][0-9]{0,3}', value) is None:
        raise ValueError('Build number must be an explicit integer from 1 to 9999')
    return value


def bundle_identity(version, number, private_sdk):
    number = build_number(number)
    if not isinstance(version, str) or re.fullmatch(r'\d+\.\d+\.\d+', version) is None:
        raise ValueError('Application version must contain three numeric components')
    return dict(version=version, build_number=number,
                edition='private-sony-sdk' if private_sdk else 'base',
                private_sdk=bool(private_sdk))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def run(*args):
    subprocess.run([str(x) for x in args], check=True, cwd=ROOT)


def validate_vendor_notices(runtime, notice_root):
    """Bind supplemental notices to the exact rawpy native payload, offline.

    A changed wheel needs a provenance review, not a silent reuse of old text.
    Validate all inputs before any bundle/output is created.
    """
    manifest = json.loads((notice_root/'manifest.json').read_text())
    rows = manifest['components']
    required = {'IJG JPEG', 'JasPer', 'Little CMS', 'LibRaw'}
    if manifest.get('schema') != 1 or len(rows) != len(required) or {r['name'] for r in rows} != required:
        raise ValueError('Incomplete or duplicate vendor notice inventory')
    files = set()
    for row in rows:
        relative = Path(row['runtime_relative'])
        name = row['notice_file']
        if (relative.is_absolute() or '..' in relative.parts or
                not relative.as_posix().startswith('lib/python3.12/site-packages/rawpy/.dylibs/') or
                Path(name).name != name or name in ('', '.', '..') or name in files):
            raise ValueError('Unsafe or duplicate vendor notice path')
        files.add(name)
        for root, sub, expected in ((runtime, relative, row['runtime_input_sha256']),
                                    (notice_root, Path(name), row['notice_sha256'])):
            p = root/sub
            if (not p.is_file() or not p.resolve().is_relative_to(root.resolve()) or
                    sha(p) != expected):
                raise ValueError('Vendor binary or license content changed: '+str(sub))
    return manifest


def copy_vendor_notices(runtime, notice_root, destination):
    manifest = validate_vendor_notices(runtime, notice_root)
    destination.mkdir(exist_ok=False)
    for row in manifest['components']:
        shutil.copy2(notice_root/row['notice_file'], destination/row['notice_file'])
    shutil.copy2(notice_root/'manifest.json', destination/'manifest.json')
    return manifest


def validate_distribution_notices(runtime, models, notice_root, *, without_person_models=False):
    """Require a complete reviewed notice set bound to runtime/model bytes."""
    manifest = json.loads((notice_root/'manifest.json').read_text())
    expected = {'python/LICENSE.'+n+'.txt' for n in (
        'bzip2','cpython','expat','libedit','libffi','liblzma','libuuid',
        'mpdecimal','ncurses','openssl-1.1','openssl-3','sqlite','tcl','zlib','itcl','thread')}
    expected.update(['python/BUILD-LICENSE-INDEX.json','libraw/LICENSE.LGPL.txt',
        'libraw/LICENSE.CDDL.txt','libraw/x3f_tools-COPYRIGHT.txt','libraw/dcb_demosaic-COPYRIGHT.txt',
        'models/YOLOX-MODEL-NOTICE.txt','models/DEEPLAB-MODEL-NOTICE.txt'])
    if (manifest.get('schema') != 1 or set(manifest.get('files', {})) != expected or
            manifest.get('public_release_admitted') is not False or
            'deeplab-weight-terms' not in manifest.get('release_blockers', [])):
        raise ValueError('Incomplete distribution notice review or unsupported release clearance')
    if without_person_models:
        for field in ('files', 'origins', 'bindings'):
            manifest[field] = {name: value for name, value in manifest[field].items()
                               if not name.startswith('models/')}
        manifest['model_review'] = {}
        manifest['release_blockers'].remove('deeplab-weight-terms')
    native = [runtime/'bin/python3.12',
              *(p for p in runtime.glob('lib/**/*.dylib') if 'site-packages' not in p.parts),
              *runtime.glob('lib/python3.12/lib-dynload/*.so')]
    bindings = {'runtime/'+p.relative_to(runtime).as_posix(): p for p in native}
    if not without_person_models:
        bindings.update({'models/'+n: models/n for n in ('person-deeplabv3-mobilenet-v3.onnx',
            'person-detector-yolox.onnx','person-model.json','yolox-provenance.json','torchvision-LICENSE','yolox-LICENSE')})
    if set(bindings) != set(manifest.get('bindings', {})):
        raise ValueError('Changed runtime/model inventory requires a new notice review')
    for name, path in bindings.items():
        root = runtime if name.startswith('runtime/') else models
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve())
                or sha(path) != manifest['bindings'][name]):
            raise ValueError('Distribution notice input changed: '+name)
    for name, expected_sha in manifest['files'].items():
        path = notice_root/name
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(notice_root.resolve())
                or sha(path) != expected_sha):
            raise ValueError('Distribution notice missing or changed: '+name)
    return manifest


def copy_distribution_notices(runtime, models, notice_root, destination, *, without_person_models=False):
    manifest = validate_distribution_notices(runtime, models, notice_root,
                                             without_person_models=without_person_models)
    destination.mkdir(exist_ok=False)
    for name in manifest['files']:
        target = destination/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(notice_root/name, target)
    if without_person_models:
        (destination/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    else:
        shutil.copy2(notice_root/'manifest.json', destination/'manifest.json')
    return manifest


def validate_video_backend(info, profile, ffmpeg_available=None):
    if profile not in ('legacy', 'no-ffmpeg'):
        raise ValueError('Unknown dependency profile')
    # OpenCV omits the FFMPEG row entirely when compiled without the backend.
    # Require the actual backend registry too; missing text alone is not proof.
    if profile == 'no-ffmpeg' and (ffmpeg_available is not False or
            re.search(r'^\s*FFMPEG:\s+YES', info, re.M)):
        raise ValueError('No-FFmpeg profile requires an unavailable actual FFmpeg backend')


def build_native_helpers(contents, module_cache):
    """Compile PhotoDock's own helpers into Contents/Helpers and ad-hoc sign each one."""
    common = ('-O', '-target', 'arm64-apple-macos14.0', '-module-cache-path', module_cache,
              '-file-prefix-map', str(ROOT)+'=PhotoDockSource')
    picker_source = ROOT/'native/FolderPicker.swift'
    picker = contents/'Helpers/PhotoDockFolderPicker.app'
    picker_executable = picker/'Contents/MacOS/PhotoDockFolderPicker'
    picker_executable.parent.mkdir(parents=True)
    shutil.copy2(ROOT/'native/FolderPicker-Info.plist', picker/'Contents/Info.plist')  # what build-folder-picker.sh copies
    run('xcrun', 'swiftc', *common, picker_source, '-o', picker_executable)
    run('/usr/bin/codesign', '--sign', '-', '--timestamp=none', picker)
    # Closed-eye detection (system Vision only, no model files). vision_faces.helper_path()
    # looks for it here; without it the app silently hides the feature.
    faces_source = ROOT/'native/VisionFaces.swift'
    faces = contents/'Helpers'/VISION_FACES_HELPER
    run('xcrun', 'swiftc', *common, faces_source, '-o', faces)
    run('/usr/bin/codesign', '--sign', '-', '--timestamp=none', faces)
    return dict(folder_picker=dict(source_sha256=sha(picker_source), executable_sha256=sha(picker_executable)),
                vision_faces=dict(source_sha256=sha(faces_source), executable_sha256=sha(faces)))


def build(args):
    identity = bundle_identity(VERSION, args.build_number, args.private_sdk)
    runtime = args.runtime.resolve()
    output = args.output.resolve()
    if output.exists():
        raise ValueError('Output already exists; choose a new build directory')
    if not (runtime/'bin/python3').is_file():
        raise ValueError('A prepared real, relocatable Python interpreter is required')
    vendor_root = ROOT/'packaging/vendor-notices'
    validate_vendor_notices(runtime, vendor_root)
    distribution_root = ROOT/'packaging/distribution-notices'
    without_person_models = args.without_person_models
    validate_distribution_notices(runtime, ROOT/'models', distribution_root,
                                  without_person_models=without_person_models)
    profile = args.dependency_profile
    if profile not in ('legacy', 'no-ffmpeg'):
        raise ValueError('Unknown dependency profile')
    pins = ROOT/'packaging' if profile == 'legacy' else ROOT/'packaging/profiles'/profile
    lock = json.loads((pins/'wheels-macos-arm64.json').read_text())
    versions = json.loads(subprocess.check_output([str(runtime/'bin/python3'), '-I', '-B', '-c',
        'import json,importlib.metadata as m; print(json.dumps({x:m.version(x) for x in '+repr([w['name'] for w in lock])+'}))'], text=True))
    if versions != {w['name']: w['version'] for w in lock}:
        raise ValueError('Prepared runtime does not match the pinned dependency versions')
    for wheel in lock:
        if sha(ROOT/'packaging/cache/wheels'/wheel['file']) != wheel['sha256']:
            raise ValueError('Pinned wheel content changed')
    opencv = json.loads(subprocess.check_output([str(runtime/'bin/python3'), '-I', '-B', '-c',
        'import cv2,json; print(json.dumps(dict(info=cv2.getBuildInformation(),'
        'ffmpeg_available=cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG))))'], text=True))
    opencv_info = opencv['info']
    validate_video_backend(opencv_info, profile, opencv['ffmpeg_available'])
    if profile == 'no-ffmpeg':
        forbidden = ('libavcodec', 'libavdevice', 'libavfilter', 'libavformat',
                     'libavutil', 'libswresample', 'libswscale', 'libx264', 'libx265')
        if any(p.name.lower().startswith(forbidden) for p in runtime.rglob('*')):
            raise ValueError('Unexpected FFmpeg/codec payload in no-FFmpeg runtime')
    app = output/'Photo Quay.app'
    contents = app/'Contents'
    resources = contents/'Resources'
    backend = resources/'backend'
    (contents/'MacOS').mkdir(parents=True)
    backend.mkdir(parents=True)
    shutil.copytree(runtime, resources/'runtime', symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store'))
    # Package-generated CLI entrypoints have build-machine absolute shebangs.
    # The application only uses the real interpreter; do not ship stale wrappers.
    for p in (resources/'runtime/bin').iterdir():
        if p.name not in ('python', 'python3', 'python3.12'):
            if p.is_dir() and not p.is_symlink(): shutil.rmtree(p)
            else: p.unlink()
    transforms = []
    macho = {b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xcf\xfa\xed\xfe',
             b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca', b'\xca\xfe\xba\xbf', b'\xbf\xba\xfe\xca'}
    for p in (resources/'runtime').rglob('*'):
        if not p.is_file() or p.is_symlink(): continue
        with p.open('rb') as f: magic = f.read(4)
        if magic not in macho: continue
        commands = subprocess.check_output(['/usr/bin/otool', '-l', str(p)], text=True).splitlines()
        pending = False
        unwanted = []
        for line in commands:
            if line.strip() == 'cmd LC_RPATH': pending = True
            elif pending and line.strip().startswith('path '):
                path = line.strip()[5:].split(' (offset', 1)[0]; pending = False
                if path.startswith('/') and not path.startswith(('/usr/lib/', '/System/Library/')):
                    unwanted.append(path)
        if unwanted:
            before = sha(p)
            for path in unwanted: run('/usr/bin/install_name_tool', '-delete_rpath', path, p)
            run('/usr/bin/codesign', '--force', '--sign', '-', p)
            transforms.append(dict(path=str(p.relative_to(app)), before_sha256=before,
                                   after_sha256=sha(p),
                                   # Full native-tool logs stay in external QA.
                                   # These deleted paths are not runtime data.
                                   removed_build_machine_rpaths=['<external-build-path>' for _ in unwanted],
                                   local_adhoc_resigned=True))
    sources = {}
    for p in sorted(ROOT.glob('*.py')):
        shutil.copy2(p, backend/p.name)
        sources[p.name] = sha(p)
    folders = ('web',) if without_person_models else ('web', 'models')
    for folder in folders:
        for p in sorted((ROOT/folder).rglob('*')):
            if p.is_file() and not p.is_symlink() and not p.name.startswith('.'):
                target = backend/p.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, target)
                sources[str(p.relative_to(ROOT))] = sha(p)
    sdk_sources = {}
    sdk_rebuild = None
    if args.private_sdk:
        sdk_root = args.sdk_build.resolve()
        if args.sdk_receipt:
            receipt = json.loads(args.sdk_receipt.read_text())
            sdk_rebuild = receipt['sdk_helper_rebuild']
            if sdk_rebuild['source_sha256'] != sha(ROOT/'sdk/sony_readonly.mm') or sdk_rebuild['output_sha256'] != sha(sdk_root/'photodock_sony_readonly'):
                raise ValueError('Prepared Sony helper does not match its source/build receipt')
            # Full compiler argv stays in the external audit receipt. Shipping
            # it would disclose host paths and imply a build-machine dependency.
            sdk_rebuild = {k: sdk_rebuild[k] for k in ('source_relative', 'source_sha256',
                'output_relative', 'output_sha256', 'architecture', 'deployment_target')}
            sdk_rebuild['receipt_sha256'] = sha(args.sdk_receipt)
        for p in sorted(sdk_root.rglob('*')):
            if p.is_file() and not p.is_symlink() and (p.name == 'photodock_sony_readonly' or p.suffix == '.dylib'):
                relative = Path('sdk/build')/p.relative_to(sdk_root)
                target = backend/relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, target)
                sdk_sources[str(relative)] = sha(p)
        if not (backend/'sdk/build/photodock_sony_readonly').is_file():
            raise ValueError('Requested private SDK helper was not found')
    info = {
        'CFBundleName': 'Photo Quay', 'CFBundleDisplayName': 'Photo Quay',
        'CFBundleIdentifier': 'com.photodock.desktop', 'CFBundleExecutable': 'PhotoDock',
        'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': VERSION,
        'CFBundleVersion': identity['build_number'], 'PhotoDockBackendVersion': VERSION,
        'PhotoDockEdition': identity['edition'],
        'LSUIElement': True, 'LSMultipleInstancesProhibited': True,
        'LSMinimumSystemVersion': '14.0', 'NSHighResolutionCapable': True,
        'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
        'NSLocalNetworkUsageDescription': '接收同一局域网内相机发送的照片和视频。',
        'NSHumanReadableCopyright': 'Photo Quay — local test build',
        'CFBundleIconFile': 'AppIcon',
    }
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    module_cache = ROOT/'packaging/cache/swift-module-cache'
    module_cache.mkdir(parents=True, exist_ok=True)
    run('xcrun', 'swiftc', '-O', '-parse-as-library', '-swift-version', '5', '-target', 'arm64-apple-macos14.0',
        '-module-cache-path', module_cache, '-file-prefix-map', str(ROOT)+'=PhotoDockSource',
        '-framework', 'AppKit', '-framework', 'ServiceManagement', '-framework', 'CryptoKit', '-framework', 'WebKit',
        ROOT/'desktop/PhotoDockApp.swift', ROOT/'desktop/AppIcon.swift', '-o', contents/'MacOS/PhotoDock')
    # App icon: rendered from the same Swift drawing, so no image files are kept in git.
    with tempfile.TemporaryDirectory() as icon_tmp:
        icon_tmp = Path(icon_tmp)
        run('xcrun', 'swiftc', '-O', '-parse-as-library', '-swift-version', '5', '-target', 'arm64-apple-macos14.0',
            '-module-cache-path', module_cache, ROOT/'desktop/AppIcon.swift', ROOT/'desktop/RenderAppIcon.swift',
            '-o', icon_tmp/'render-icon')
        run(icon_tmp/'render-icon', icon_tmp/'AppIcon.iconset')
        run('iconutil', '-c', 'icns', icon_tmp/'AppIcon.iconset', '-o', resources/'AppIcon.icns')
    helpers = build_native_helpers(contents, module_cache)
    notices = resources/'Notices'
    notices.mkdir()
    vendor = copy_vendor_notices(runtime, vendor_root, notices/'vendor')
    distribution = copy_distribution_notices(runtime, ROOT/'models', distribution_root, notices/'distribution',
                                             without_person_models=without_person_models)
    for row in vendor['components']:
        row['bundled_binary_sha256'] = sha(resources/'runtime'/row['runtime_relative'])
    for filename in ('requirements-macos-arm64.lock', 'wheels-macos-arm64.json', 'dependency-provenance.json'):
        shutil.copy2(pins/filename, notices/filename)
    (notices/'opencv-build-information.txt').write_text(opencv_info)
    if profile == 'no-ffmpeg':
        shutil.copy2(ROOT/'packaging/opencv-build.json', notices/'opencv-build-recipe.json')
    shutil.copy2(ROOT/'packaging/python-runtime.json', notices/'python-runtime-origin.json')
    (notices/'NOTICE.txt').write_text(
        'Photo Quay '+VERSION+' (build '+identity['build_number']+', '+identity['edition']+') — PRIVATE LOCAL TEST BUILD\n\n'
        'This bundle includes CPython python-build-standalone, NumPy, Pillow, '
        'OpenCV, rawpy/LibRaw, pyftpdlib, pyasyncore and pyasynchat. Their license '
        'texts are retained in runtime/lib/python3.12/LICENSE.txt and the installed '
        'site-packages dist-info/licenses and cv2 LICENSE files.\n\n'
        'Supplemental rawpy native-library notices and exact source references '
        'are in Notices/vendor (IJG JPEG, JasPer, Little CMS, LibRaw). '
        'This software is based in part on the work of the Independent JPEG Group.\n\n'
        'Additional CPython build/embedded-library and LibRaw contributor notices '
        'are in Notices/distribution. Web UI notices are in backend/web/vendor.\n\n'
        + ('This package provides manual region and brush editing. It contains no pretrained model weights.\n\n'
           if without_person_models else
           'Model provenance and upstream notices are in backend/models and Notices/distribution. '
           'DeepLab weight redistribution remains on hold.\n\n')
        + ('This OpenCV wheel was built from the pinned official source with '
        'WITH_FFMPEG=OFF. Its local package version, source hash, recipe, build '
        'dependencies and original license texts are retained. No FFmpeg, '
        'x264 or x265 runtime is included by this profile. Other dependencies '
        '(including rawpy/LibRaw) and pretrained model redistribution still '
        'require review; this is not a blanket license clearance.\n\n' if profile == 'no-ffmpeg' else
        'The macOS OpenCV wheel contains FFmpeg binaries whose actual license '
        'marker is GPL version 3 or later (including x264/x265). Do not describe '
        'the complete bundle as solely Apache/BSD/LGPL. Public distribution '
        'requires a deliberate dependency/source/license-compliance review.\n\n')
        + ('This private build additionally contains the user-provided Sony SDK '
           'runtime and read-only helper. Sony accepted-version/region and '
           'third-party redistribution terms must be checked before any publication.\n\n' if args.private_sdk else '')
        + 'Local ad-hoc signing only. No Apple Developer ID, notarization or '
        'public-release approval is claimed. No photo library, settings, '
        'connection password, benchmark data or user media is bundled.\n', encoding='utf-8')
    manifest = dict(**identity, architecture='arm64', minimum_macos='14.0',
                    source_sha256=sources,
                    sdk_source_sha256=sdk_sources,
                    sdk_helper_rebuild=sdk_rebuild,
                    native_source_sha256=sha(ROOT/'desktop/PhotoDockApp.swift'),
                    icon_source_sha256={p: sha(ROOT/'desktop'/p) for p in ('AppIcon.swift', 'RenderAppIcon.swift')},
                    runtime_asset=json.loads((ROOT/'packaging/python-runtime.json').read_text()),
                    dependencies=lock, dependency_profile=profile,
                    supplemental_vendor_notices=vendor,
                    distribution_notices_sha256=sha(notices/'distribution/manifest.json'),
                    distribution_release_blockers=distribution['release_blockers'],
                    person_models_bundled=not without_person_models,
                    **helpers,
                    ffmpeg_backend_available=opencv['ffmpeg_available'],
                    opencv_build_information_sha256=sha(notices/'opencv-build-information.txt'),
                    runtime_relocation_transforms=transforms, public_release_admitted=False,
                    library_bundled=False, login_registration_changed=False,
                    signing='local ad-hoc; not notarized')
    (resources/'build-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    # Verify actual arm64 slice minimums, not just Info.plist claims. Compiler
    # defaults on newer macOS must not silently raise a nested helper's target.
    abi = []
    for p in app.rglob('*'):
        if not p.is_file() or p.is_symlink(): continue
        with p.open('rb') as f: magic = f.read(4)
        if magic not in macho: continue
        arch = subprocess.check_output(['/usr/bin/lipo', '-archs', str(p)], text=True).split()
        if 'arm64' not in arch: raise ValueError('A bundled native component has no arm64 slice')
        commands = subprocess.check_output(['/usr/bin/otool', '-arch', 'arm64', '-l', str(p)], text=True).splitlines()
        command = ''
        minimums = []
        for line in commands:
            words = line.strip().split()
            if len(words) == 2 and words[0] == 'cmd': command = words[1]
            if len(words) == 2 and ((command == 'LC_BUILD_VERSION' and words[0] == 'minos') or
                                    (command == 'LC_VERSION_MIN_MACOSX' and words[0] == 'version')):
                minimums.append(words[1])
        if not minimums or any(tuple(int(x) for x in v.split('.')[:2]) > (14, 0) for v in minimums):
            raise ValueError('Native component exceeds macOS14 target: '+str(p.relative_to(app)))
        abi.append(dict(path=str(p.relative_to(app)), architectures=arch, minimums=minimums))
    manifest['native_abi'] = abi
    (resources/'build-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    # Preserve existing third-party signatures, then seal our host and container.
    # --deep here signs only unsigned nested items, never force-rewrites libraries.
    run('/usr/bin/codesign', '--deep', '--sign', '-', app)
    run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
    print(app)
    return app


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runtime', type=Path, default=ROOT/'packaging/cache/runtime-ready')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--build-number', required=True,
                   help='Explicit increasing internal build number, 1..9999; never reuse for different package contents')
    p.add_argument('--dependency-profile', choices=('legacy', 'no-ffmpeg'), default='legacy')
    p.add_argument('--private-sdk', action='store_true', help='Local private test only; never implies public distribution permission')
    p.add_argument('--without-person-models', action='store_true',
                   help='Omit both experimental person model weights and their metadata')
    p.add_argument('--sdk-build', type=Path, default=ROOT/'sdk/build')
    p.add_argument('--sdk-receipt', type=Path)
    try:
        build(p.parse_args())
    except (ValueError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))
