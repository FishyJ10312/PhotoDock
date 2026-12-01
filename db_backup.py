"""Consistent snapshots of library.sqlite3 (ratings, drafts, import ledgers).

Snapshots are read through a separate SQLite connection, so WAL readers do not
hold the library lock and receiving continues.  Only files this module names
(library-<UTC stamp>-<reason>.sqlite3 in db-backups/) are ever pruned.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 2
KEEP = {'daily': 7, 'upgrade': 5, 'manual': 5}
DAILY_SECONDS = 24 * 3600
NAME = re.compile(r'^library-(\d{8}T\d{6}Z)-(daily|upgrade|manual)\.sqlite3$')
_LOCK = threading.Lock()


def folder(root):
    return Path(root) / 'db-backups'


def listing(root):
    found = []
    try:
        names = os.listdir(folder(root))
    except FileNotFoundError:
        return []
    for name in names:
        match = NAME.match(name)
        if match:
            path = folder(root) / name
            try:
                order = path.stat().st_mtime_ns
            except OSError:
                continue
            found.append({'name': name, 'stamp': match.group(1), 'reason': match.group(2),
                          'path': str(path), 'order': order})
    return sorted(found, key=lambda item: (item['stamp'], item['order']), reverse=True)


def marks(db_path):
    """Return (user_version, last_app_version) of an existing database, read-only."""
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True)
    try:
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        try:
            row = connection.execute("SELECT value FROM app_meta WHERE key='last_app_version'").fetchone()
        except sqlite3.OperationalError:
            row = None
        return version, (row[0] if row else None)
    finally:
        connection.close()


def snapshot(root, reason):
    """Write a verified copy of library.sqlite3 and prune older copies of the same reason."""
    if reason not in KEEP:
        raise ValueError('unknown backup reason')
    root = Path(root)
    source = root / 'library.sqlite3'
    if not source.is_file():
        raise ValueError('资料库数据库不存在，未生成备份')
    with _LOCK:
        target_dir = folder(root)
        target_dir.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        final = target_dir / f'library-{stamp}-{reason}.sqlite3'
        if final.exists():
            time.sleep(1.1)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            final = target_dir / f'library-{stamp}-{reason}.sqlite3'
        partial = target_dir / f'.partial-{uuid.uuid4().hex}.sqlite3'
        try:
            reader = sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
            writer = sqlite3.connect(partial)
            try:
                reader.backup(writer, pages=512, sleep=0.005)
                writer.execute('PRAGMA journal_mode=DELETE')
                if writer.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('备份校验未通过')
                writer.commit()
            finally:
                writer.close()
                reader.close()
            with partial.open('rb') as handle:
                os.fsync(handle.fileno())
            os.replace(partial, final)
            directory = os.open(target_dir, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            partial.unlink(missing_ok=True)
        same = [item for item in listing(root) if item['reason'] == reason]
        for old in same[KEEP[reason]:]:
            Path(old['path']).unlink(missing_ok=True)
        return {'name': final.name, 'bytes': final.stat().st_size, 'reason': reason}


def due(root, now=None):
    daily = [item for item in listing(root) if item['reason'] == 'daily']
    if not daily:
        return True
    try:
        mtime = Path(daily[0]['path']).stat().st_mtime
    except OSError:
        return True
    return (now or time.time()) - mtime >= DAILY_SECONDS


def status(root):
    items = listing(root)
    latest = items[0] if items else None
    return {'count': len(items), 'folder': str(folder(root)),
            'latest': None if latest is None else {
                'name': latest['name'], 'reason': latest['reason'],
                'at': datetime.strptime(latest['stamp'], '%Y%m%dT%H%M%SZ')
                      .replace(tzinfo=timezone.utc).isoformat(timespec='seconds')}}
