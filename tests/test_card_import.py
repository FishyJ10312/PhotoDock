"""Temporary generated cards: no mounted cards, private assets or real NAS."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from card_import import CardBackend, CardImportError, directory_identity, directory_identity_matches
from core import Library, digest
from test_media_metadata import jpeg, xml_date


def tree(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob('*') if path.is_file() and not path.is_symlink()}


class CardImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.card = self.root / 'generated-card'
        self.card.mkdir()
        self.library = Library(self.root / 'isolated-data')
        self.library.settings({'archive_layout': 'date_media'})
        self.backend = CardBackend(self.library.root, self.library.config['library'])
        self.day = datetime.now().date().isoformat()
        yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()
        (self.card / 'today.JPG').write_bytes(jpeg(captured=self.day.replace('-', ':') + ' 00:10:11'))
        (self.card / 'yesterday.JPG').write_bytes(jpeg(captured=yesterday.replace('-', ':') + ' 23:59:58'))
        (self.card / 'unknown.JPG').write_bytes(jpeg(captured=None))
        (self.card / 'C0001.MP4').write_bytes(b'generated opaque video fixture')
        (self.card / 'C0001M01.XML').write_bytes(xml_date(self.day + 'T00:10:11+11:00'))
        self.before = tree(self.card)

    def tearDown(self):
        self.library.close()
        self.temp.cleanup()

    def entry(self):
        return next(item for item in self.backend.scan(self.card)['selected'] if item['name'] == 'today.JPG')

    def destination(self, name='owned-copy'):
        return self.library.root / 'inbox' / name

    def test_default_today_excludes_unknown_and_yesterday_preserves_source_sha(self):
        scan = self.backend.scan(self.card)
        self.assertEqual({entry['name'] for entry in scan['selected']}, {'today.JPG', 'C0001.MP4'})
        self.assertEqual([entry['name'] for entry in scan['unknown']], ['unknown.JPG'])
        self.assertEqual(scan['ignored_count'], 1)
        self.assertEqual(tree(self.card), self.before)
        self.assertEqual(self.library.rows('SELECT * FROM assets'), [])

    def test_all_and_specific_date_scan(self):
        self.assertEqual(len(self.backend.scan(self.card, 'all')['selected']), 4)
        previous = (datetime.now().date() - timedelta(days=1)).isoformat()
        self.assertEqual([entry['name'] for entry in self.backend.scan(self.card, 'date', previous)['selected']], ['yesterday.JPG'])
        for scope, day in [('invalid', None), ('date', '2025-99-99')]:
            with self.assertRaises(CardImportError):
                self.backend.scan(self.card, scope, day)

    def test_source_key_changes_when_same_name_is_replaced(self):
        first = self.entry()
        path = self.card / first['path']
        replacement = self.card / 'replacement.JPG'
        replacement.write_bytes(jpeg(captured=self.day.replace('-', ':') + ' 12:34:56', rating=5))
        replacement.replace(path)
        second = self.entry()
        self.assertEqual(first['name'], second['name'])
        self.assertNotEqual(first['source_key'], second['source_key'])

    def test_scan_collects_ambiguous_video_warning(self):
        from test_media_metadata import atom
        import struct
        seconds = int((datetime(2025, 6, 6, 13, 10) - datetime(1904, 1, 1)).total_seconds())
        (self.card / 'ambiguous.MOV').write_bytes(atom(b'moov', atom(b'mvhd', b'\x00' * 4 + struct.pack('>I', seconds) + b'\x00' * 8)))
        result = self.backend.scan(self.card)
        self.assertTrue(any('ambiguous.MOV' in warning and '时区' in warning for warning in result['warnings']))
        self.assertIn('ambiguous.MOV', {entry['name'] for entry in result['unknown']})

    def test_copy_owned_inbox_and_repeat_reuse_library_dedup(self):
        entry = self.entry()
        settings_before = digest(self.library.config_path)
        statuses = []
        for name in ('first', 'repeat'):
            copied = self.backend.copy(entry, self.destination(name))
            self.assertEqual(copied['sha256'], digest(self.card / entry['path']))
            rid = self.library.enqueue(copied['path'], entry['name'], 'generated card test')
            self.library.pending.join()
            statuses.append(self.library.rows('SELECT status FROM receipts WHERE id=?', (rid,))[0]['status'])
        self.assertEqual(statuses, ['done', 'duplicate'])
        assets = self.library.rows('SELECT * FROM assets')
        self.assertEqual(len(assets), 1)
        self.assertEqual(Path(assets[0]['path']).parent,
                         Path(self.library.config['library']) / self.day[:4] / self.day / 'Photos')
        self.assertEqual(tree(self.card), self.before)
        self.assertEqual(digest(self.library.config_path), settings_before)

    def test_cancel_removes_only_owned_partial_and_full_retry_succeeds(self):
        entry = self.entry()
        calls = [0]
        def cancel_after_first_chunk():
            calls[0] += 1
            return calls[0] >= 2
        destination = self.destination()
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, destination, cancel_after_first_chunk)
        self.assertFalse(destination.exists())
        self.assertEqual(tree(self.card), self.before)
        self.assertEqual(self.library.rows('SELECT * FROM receipts'), [])
        result = self.backend.copy(entry, destination)
        self.assertEqual(result['bytes'], entry['bytes'])

    def test_changed_after_scan_and_changed_during_copy_rejected(self):
        entry = self.entry()
        source = self.card / entry['path']
        source.write_bytes(source.read_bytes() + b'generated changed source')
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, self.destination())
        entry = self.entry()
        calls = [0]
        def mutate_during_copy():
            calls[0] += 1
            if calls[0] == 2:
                source.write_bytes(source.read_bytes() + b'generated race mutation')
            return False
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, self.destination(), mutate_during_copy)
        self.assertFalse(self.destination().exists())

    def test_source_replaced_at_same_path_does_not_resume_old_entry(self):
        entry = self.entry()
        self.card.rename(self.root / 'original-card')
        self.card.mkdir()
        (self.card / 'today.JPG').write_bytes(jpeg())
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, self.destination())
        self.assertFalse(self.destination().exists())

    def test_symlink_source_parent_escape_and_destination_rejected(self):
        entry = self.entry()
        (self.card / 'link.JPG').symlink_to(self.card / 'today.JPG')
        self.assertNotIn('link.JPG', {item['name'] for item in self.backend.scan(self.card, 'all')['entries']})
        for relative in ('../outside.JPG', '/absolute.JPG', 'link.JPG'):
            altered = dict(entry, path=relative)
            with self.assertRaises((CardImportError, OSError)):
                self.backend.copy(altered, self.destination())
        external = self.root / 'outside'
        external.mkdir()
        for destination in (external / 'file', self.library.root / 'originals' / 'file'):
            with self.assertRaises(CardImportError):
                self.backend.copy(entry, destination)
        existing = self.destination()
        existing.write_bytes(b'generated unrelated owned-path occupant')
        with self.assertRaises(FileExistsError):
            self.backend.copy(entry, existing)
        self.assertEqual(existing.read_bytes(), b'generated unrelated owned-path occupant')

    def test_overlapping_source_and_target_are_rejected(self):
        for source in (self.library.root, self.library.root.parent, Path(self.library.config['library'])):
            with self.assertRaises(CardImportError):
                self.backend.scan(source)
        backend = CardBackend(self.library.root, self.library.config['library'], self.card)
        with self.assertRaises(CardImportError):
            backend.scan(self.card)

    def test_browse_is_read_only_and_cannot_create(self):
        folder = self.card / 'DCIM'
        folder.mkdir()
        before = tree(self.card)
        result = self.backend.browse(self.card)
        self.assertFalse(result['can_create'])
        self.assertTrue(result['selectable'])
        self.assertEqual(result['folders'], [{'name': 'DCIM', 'path': str(folder)}])
        self.assertEqual(tree(self.card), before)
        self.assertFalse(self.backend.browse(self.library.root)['selectable'])

    def test_scan_cancellation_and_worker_cli_generated_source_only(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(CardImportError):
            self.backend.scan(self.card, cancel=cancel)
        request = {'action': 'scan', 'app_root': str(self.library.root),
                   'library_path': self.library.config['library'], 'source': str(self.card)}
        process = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'card_import.py'), '--worker'],
                                 input=json.dumps(request), text=True, capture_output=True, timeout=5)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual({entry['name'] for entry in result['selected']}, {'today.JPG', 'C0001.MP4'})
        self.assertEqual(tree(self.card), self.before)

    def test_diskutil_uuid_requires_matching_mountpoint_without_real_mount(self):
        import plistlib
        import stat
        from types import SimpleNamespace
        fake = Path('/Volumes/GeneratedFixtureCard')
        info = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=123, st_ino=456)
        for mount, expected in [('/Volumes/GeneratedFixtureCard', 'generated-fixture-uuid'),
                                ('/Volumes/AnotherFixtureCard', None)]:
            data = {'MountPoint': mount, 'VolumeUUID': 'generated-fixture-uuid'}
            process = SimpleNamespace(returncode=0, stdout=plistlib.dumps(data))
            with patch('card_import.sys.platform', 'darwin'), patch.object(Path, 'stat', return_value=info), \
                    patch.object(Path, 'resolve', lambda value, **kwargs: value), \
                    patch('card_import.subprocess.run', return_value=process) as run:
                identity = directory_identity(fake)
                self.assertEqual(identity.get('volume_uuid'), expected)
                self.assertEqual(run.call_args.kwargs['timeout'], 2)

    def test_fast_mount_match_rechecks_device_inode_and_expected_uuid(self):
        import stat
        from types import SimpleNamespace
        mount = '/Volumes/GeneratedFixtureCard'
        source = Path(mount) / 'DCIM'
        uuid_value = 'AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE'
        expected = dict(path=str(source), device=123, inode=456,
                        volume_uuid=uuid_value, mount_path=mount)
        current = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=123, st_ino=456)
        changed = SimpleNamespace(st_mode=current.st_mode, st_dev=123, st_ino=777)
        with patch('card_import.sys.platform', 'darwin'), \
                patch('card_import._mounted_uuid', return_value=uuid_value) as native, \
                patch('card_import.directory_identity') as fallback:
            with patch.object(Path, 'stat', return_value=current):
                self.assertTrue(directory_identity_matches(source, expected))
                native.assert_called_once_with(Path(mount), current.st_dev)
                fallback.assert_not_called()
            with patch.object(Path, 'stat', side_effect=[current, changed]):
                self.assertFalse(directory_identity_matches(source, expected))
            with patch.object(Path, 'stat', return_value=changed):
                self.assertFalse(directory_identity_matches(source, expected))
            fallback.assert_not_called()

    def test_missing_native_volume_attribute_preserves_diskutil_fallback(self):
        import stat
        from types import SimpleNamespace
        source = Path('/Volumes/GeneratedFixtureCard')
        expected = dict(path=str(source), device=123, inode=456,
                        volume_uuid='original', mount_path=str(source))
        current = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=123, st_ino=456)
        for native_value in (None, 'different'):
            with self.subTest(native_value=native_value), \
                    patch('card_import.sys.platform', 'darwin'), \
                    patch.object(Path, 'stat', return_value=current), \
                    patch('card_import._mounted_uuid', return_value=native_value), \
                    patch('card_import.directory_identity', return_value=expected) as diskutil:
                self.assertTrue(directory_identity_matches(source, expected))
                diskutil.assert_called_once_with(source)
                diskutil.return_value = dict(expected, volume_uuid='replacement')
                self.assertFalse(directory_identity_matches(source, expected))

    def test_replaced_inbox_during_copy_rejected_without_deleting_new_directory_files(self):
        entry = self.entry()
        calls = [0]
        inbox = self.library.root / 'inbox'
        held = self.library.root / 'held-generated-inbox'
        def replace_after_chunk():
            calls[0] += 1
            if calls[0] == 2:
                inbox.rename(held)
                inbox.mkdir()
                (inbox / 'owned-copy').write_bytes(b'generated unrelated replacement')
            return False
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, self.destination(), replace_after_chunk)
        self.assertEqual((inbox / 'owned-copy').read_bytes(), b'generated unrelated replacement')
        self.assertFalse((held / 'owned-copy').exists())
        self.assertEqual(tree(self.card), self.before)

    def test_uuid_owned_subdirectory_copy_and_unowned_subdirectory_rejection(self):
        entry = self.entry()
        folder = self.library.root / 'inbox' / ('import-' + uuid.uuid4().hex)
        folder.mkdir(mode=0o700)
        destination = folder / 'owned.part'
        result = self.backend.copy(entry, destination)
        self.assertEqual(result['path'], str(destination))
        self.assertEqual(result['sha256'], digest(self.card / entry['path']))
        self.assertEqual(tree(self.card), self.before)
        other = self.library.root / 'inbox' / 'ordinary-folder'
        other.mkdir()
        for destination in (other / 'owned.part', folder / 'arbitrary-file'):
            with self.assertRaises(CardImportError):
                self.backend.copy(entry, destination)

    def test_replaced_uuid_copy_directory_keeps_unrelated_replacement_file(self):
        entry = self.entry()
        folder = self.library.root / 'inbox' / ('import-' + uuid.uuid4().hex)
        folder.mkdir(mode=0o700)
        held = self.library.root / 'inbox' / ('held-' + uuid.uuid4().hex)
        calls = [0]
        def replace_after_chunk():
            calls[0] += 1
            if calls[0] == 2:
                folder.rename(held)
                folder.mkdir()
                (folder / 'owned.part').write_bytes(b'generated unrelated replacement')
            return False
        with self.assertRaises(CardImportError):
            self.backend.copy(entry, folder / 'owned.part', replace_after_chunk)
        self.assertEqual((folder / 'owned.part').read_bytes(), b'generated unrelated replacement')
        self.assertFalse((held / 'owned.part').exists())
        self.assertEqual(tree(self.card), self.before)


if __name__ == '__main__':
    unittest.main()
