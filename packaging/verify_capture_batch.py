"""Create a read-only source manifest, or reconcile it against an isolated archive."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

VIDEO_EXTENSIONS = {'.mp4', '.mov', '.crm', '.nev'}


def fingerprint(path):
    def version(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not before.st_size:
            raise ValueError(f'需要非空普通文件：{path.name}')
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
        if version(before) != version(os.fstat(stream.fileno())) or version(before) != version(path.lstat()):
            raise ValueError(f'读取期间文件发生变化：{path.name}')
    return before.st_size, digest.hexdigest()


def capture(root, relative_paths, day):
    if not isinstance(relative_paths, list) or not relative_paths:
        raise ValueError('文件清单需要是非空的 JSON 路径数组')
    root = root.resolve(strict=True)
    files = []
    seen = set()
    for name in relative_paths:
        if not isinstance(name, str) or not name:
            raise ValueError('每项都需要是相对于源目录的文件名')
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError(f'只允许来源目录内的相对路径：{name}')
        path = root / relative
        if relative in seen or path.resolve(strict=True) != path:
            raise ValueError(f'文件重复或路径经过符号链接：{name}')
        seen.add(relative)
        size, sha = fingerprint(path)
        files.append(dict(source=relative.as_posix(), bytes=size, sha256=sha,
                          group='Videos' if relative.suffix.lower() in VIDEO_EXTENSIONS else 'Photos',
                          day=day))
    return dict(schema=1, files=files)


def placement(relative, expected):
    if len(relative.parts) != 4:
        return False
    year, day, group, _ = relative.parts
    try:
        date = dt.date.fromisoformat(day)
    except ValueError:
        return False
    return (f'{date.year:04d}' == year and group == expected['group']
            and (expected['day'] is None or expected['day'] == day))


def fail_walk(error):
    raise error


def verify(archive, manifest):
    if (not isinstance(manifest, dict) or manifest.get('schema') != 1
            or not isinstance(manifest.get('files'), list) or not manifest['files']):
        raise ValueError('源卡基准清单无效')
    archive = archive.resolve(strict=True)
    expected = {}
    for row in manifest['files']:
        key = row['bytes'], row['sha256']
        expected.setdefault(key, []).append(row)
    matches = {}
    extras = []
    misplaced = []
    for directory, subdirs, files in os.walk(archive, onerror=fail_walk):
        folder = Path(directory)
        subdirs[:] = [name for name in subdirs if not name.startswith('.')]
        for name in list(subdirs):
            if (folder / name).is_symlink():
                extras.append((folder / name).relative_to(archive).as_posix())
                subdirs.remove(name)
        for name in files:
            if name.startswith('.'):
                continue
            path = folder / name
            relative = path.relative_to(archive)
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                extras.append(relative.as_posix())
                continue
            key = fingerprint(path)
            if key not in expected:
                extras.append(relative.as_posix())
                continue
            matches.setdefault(key, []).append(relative.as_posix())
            if any(not placement(relative, entry) for entry in expected[key]):
                misplaced.append(relative.as_posix())
    missing = [row['source'] for key, rows in expected.items() if key not in matches for row in rows]
    duplicates = [sorted(paths) for paths in matches.values() if len(paths) > 1]
    return dict(passed=not (missing or extras or duplicates or misplaced),
                selected_files=len(manifest['files']), unique_contents=len(expected),
                matched_contents=len(matches), missing_selected_files=sorted(missing),
                unexpected_files=sorted(extras), duplicate_archive_copies=duplicates,
                misplaced_files=sorted(misplaced))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    source = sub.add_parser('capture')
    source.add_argument('source', type=Path)
    source.add_argument('selection_json', type=Path, help='JSON array of selected paths relative to source')
    source.add_argument('--day', type=dt.date.fromisoformat, help='Require this capture date in the archive')
    target = sub.add_parser('verify')
    target.add_argument('archive', type=Path, help='Isolated archive containing only this batch')
    target.add_argument('manifest_json', type=Path)
    args = parser.parse_args()
    try:
        if args.operation == 'capture':
            result = capture(args.source, json.loads(args.selection_json.read_text()),
                             args.day.isoformat() if args.day else None)
        else:
            result = verify(args.archive.resolve(strict=True), json.loads(args.manifest_json.read_text()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f'{error}\n')
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    if result.get('passed') is False:
        raise SystemExit(1)
