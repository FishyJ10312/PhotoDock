"""Prepare the portable interpreter offline from verified cached downloads.

Fetch the URL in python-runtime.json and the seven wheels in dependency-
provenance.json beforehand. The pyftpdlib wheel was locally built from the
recorded official source archive; its exact tested wheel hash is pinned.
Never uses a user's site-packages, existing venv, or system pip installation.
"""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import posixpath
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''): h.update(block)
    return h.hexdigest()


def prepare(archive, output, profile='legacy'):
    if profile not in ('legacy', 'no-ffmpeg'):
        raise ValueError('Unknown dependency profile')
    pins = ROOT/'packaging' if profile == 'legacy' else ROOT/'packaging/profiles'/profile
    spec = json.loads((ROOT/'packaging/python-runtime.json').read_text())
    if sha(archive) != spec['digest'].split(':', 1)[1]:
        raise ValueError('Runtime archive SHA differs from the pinned official asset')
    if output.exists(): raise ValueError('Output exists; choose a new directory')
    for item in json.loads((pins/'wheels-macos-arm64.json').read_text()):
        if sha(ROOT/'packaging/cache/wheels'/item['file']) != item['sha256']:
            raise ValueError('Dependency wheel SHA mismatch')
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar.getmembers():
            path = PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or path.parts[0] != 'python':
                raise ValueError('Unsafe interpreter archive path')
            if not (member.isfile() or member.isdir() or member.issym()):
                raise ValueError('Only normal runtime files, directories and internal symlinks permitted')
            if member.issym():
                target = posixpath.normpath(posixpath.join(str(path.parent), member.linkname))
                if member.linkname.startswith('/') or not target.startswith('python/'):
                    raise ValueError('Interpreter symlink leaves the runtime tree')
        output.mkdir(parents=True)
        # Every path/type/link validated above, in a newly created directory.
        tar.extractall(output)
    runtime = output/'python'
    subprocess.run([str(runtime/'bin/python3'), '-I', '-B', '-m', 'pip', '--isolated',
                    'install', '--no-cache-dir', '--no-compile', '--no-index',
                    '--find-links', str(ROOT/'packaging/cache/wheels'), '--require-hashes',
                    '-r', str(pins/'requirements-macos-arm64.lock')], check=True)
    print(runtime)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--dependency-profile', choices=('legacy', 'no-ffmpeg'), default='legacy')
    args = parser.parse_args()
    prepare(args.archive.resolve(), args.output.resolve(), args.dependency_profile)
