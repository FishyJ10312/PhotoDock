"""Build PhotoDock's pinned OpenCV wheel without FFmpeg, offline.

Uses a dedicated build interpreter and verified cached source/tool wheels.
Never installs into the app, a user's Python, or an existing build directory.
The local version distinguishes this recipe from the upstream binary wheel.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shlex
import subprocess
import tarfile
import time

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / 'packaging/opencv-build.json'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def build(args):
    spec = json.loads(SPEC.read_text())
    recipe_hash = sha(SPEC)
    if args.work.exists() or args.output.exists():
        raise ValueError('Use new work and output directories; old builds are retained')
    if sha(args.archive) != spec['source']['sha256']:
        raise ValueError('OpenCV source archive hash mismatch')
    for item in spec['build_wheels']:
        if sha(args.tools / item['file']) != item['sha256']:
            raise ValueError('Build dependency hash mismatch: ' + item['file'])
    args.work.mkdir(parents=True)
    args.output.mkdir(parents=True)
    # Python 3.12 data filter rejects archive traversal and unsafe links.
    with tarfile.open(args.archive) as tar:
        tar.extractall(args.work, filter='data')
    source = args.work / spec['source']['directory']
    version = source / 'cv2/version.py'
    before = version.read_text()
    if before.count(spec['upstream_version']) != 1:
        raise ValueError('Unexpected upstream package version file')
    version.write_text(before.replace(spec['upstream_version'], spec['local_version']))
    # Keep diagnostic build info, but do not embed developer home/tool paths.
    # This changes diagnostic strings only; image algorithms are unmodified.
    utils = source / 'opencv/cmake/OpenCVUtils.cmake'
    status = utils.read_text()
    marker = 'macro(ocv_finalize_status)\n'
    if status.count(marker) != 1:
        raise ValueError('Unexpected upstream build-info generator')
    prefixes = sorted({str(ROOT), str(args.work), str(args.python.parent.parent),
                       '/Library/Developer/CommandLineTools'}, key=len, reverse=True)
    replacements = ''
    for prefix in prefixes:
        escaped = prefix.replace('\\', '\\\\').replace('"', '\\"')
        replacements += '  string(REPLACE "' + escaped + '" "<build-root>" OPENCV_BUILD_INFO_STR "${OPENCV_BUILD_INFO_STR}")\n'
    utils.write_text(status.replace(marker, marker + replacements))
    tool_lock = args.work / 'build-tools.lock'
    tool_lock.write_text('\n'.join(str((args.tools / w['file']).resolve()) +
        ' --hash=sha256:' + w['sha256'] for w in spec['build_wheels']) + '\n')
    subprocess.run([str(args.python), '-I', '-B', '-m', 'pip', '--isolated',
        'install', '--no-index', '--no-compile', '--require-hashes',
        '-r', str(tool_lock)], check=True)
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(('CMAKE_', 'CONDA_', 'DYLD_', 'PYTHON', 'PKG_CONFIG')) or key == 'LD_LIBRARY_PATH':
            env.pop(key)
    flags = [s.replace('@ROOT@', str(ROOT)) for s in spec['cmake_args']]
    env.update(CMAKE_ARGS=shlex.join(flags),
               CMAKE_BUILD_PARALLEL_LEVEL=str(args.jobs), ENABLE_HEADLESS='1',
               MACOSX_DEPLOYMENT_TARGET='14.0', PIP_NO_INDEX='1',
               PATH=str(args.python.parent) + ':/usr/bin:/bin:/usr/sbin:/sbin')
    started = time.monotonic()
    command = [str(args.python), '-I', '-B', '-m', 'pip', '--isolated', 'wheel',
        '--no-deps', '--no-build-isolation', '--no-cache-dir', '--no-index',
        '--wheel-dir', str(args.output), str(source)]
    subprocess.run(command, check=True, env=env)
    wheels = list(args.output.glob('*.whl'))
    if len(wheels) != 1:
        raise ValueError('Expected exactly one output wheel')
    receipt = dict(recipe_sha256=recipe_hash, builder_sha256=sha(Path(__file__)), source=spec['source'],
        version=spec['local_version'], cmake_args=spec['cmake_args'],
        build_tools=spec['build_wheels'], wheel=wheels[0].name,
        wheel_sha256=sha(wheels[0]), bytes=wheels[0].stat().st_size,
        build_seconds=round(time.monotonic() - started, 3), jobs=args.jobs,
        source_modifications=['cv2/version.py: explicit local version suffix',
            'opencv/cmake/OpenCVUtils.cmake: redact host prefixes in diagnostic build information'],
        public_release_admitted=False)
    (args.output / 'build-receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('python', 'archive', 'tools', 'work', 'output'):
        p.add_argument('--'+key, type=lambda s: Path(s).resolve(), required=True)
    p.add_argument('--jobs', type=int, choices=range(1, 9), default=6)
    build(p.parse_args())
