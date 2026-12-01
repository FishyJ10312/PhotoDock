import ftplib
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library, digest
from receiver import Receiver


def jpeg(color='red'):
    out = io.BytesIO()
    Image.new('RGB', (180, 120), color).save(out, 'JPEG')
    return out.getvalue()


class FragmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'data')
        # Deterministic manual cleanup in safety tests, without worker timing races.
        self.lib.stop.set(); self.lib.backup_wake.set()
        self.lib.thread.join(); self.lib.backup_thread.join()
        self.data = jpeg()

    def tearDown(self):
        self.lib.close(); self.tmp.cleanup()

    def fragment(self, data=None, register=True):
        p = self.lib.root / 'inbox' / uuid.uuid4().hex / ('transfer-' + uuid.uuid4().hex) / 'TEST.JPG'
        p.parent.mkdir(parents=True)
        p.write_bytes(self.data[:-100] if data is None else data)
        if register:
            self.lib.fragments.register_closed(p)
        return p

    def archive(self, data=None):
        p = self.lib.root / 'inbox' / uuid.uuid4().hex
        p.write_bytes(self.data if data is None else data)
        rid = self.lib.enqueue(p, 'TEST.JPG', 'FTP')
        self.lib._ingest(rid)
        return self.lib.rows('SELECT * FROM assets ORDER BY rowid DESC')[0]

    def test_cleanup_only_registered_fragment_original_unchanged(self):
        p = self.fragment(); unknown = self.fragment(register=False)
        a = self.archive()
        self.assertEqual(len(self.lib.fragments.cleanup()), 1)
        self.assertFalse(p.exists()); self.assertTrue(unknown.exists())
        self.assertEqual(Path(a['path']).read_bytes(), self.data)
        self.assertEqual(self.lib.rows('SELECT status FROM fragments')[0]['status'], 'cleaned')

    def test_no_archive_mismatch_and_complete_file_are_retained(self):
        p = self.fragment(); self.assertEqual(self.lib.fragments.cleanup(), [])
        self.assertTrue(p.exists())
        self.archive(jpeg('blue'))
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        full = self.fragment(self.data); self.archive()
        self.lib.fragments.cleanup()
        self.assertTrue(full.exists())

    def test_changed_fragment_same_length_is_retained(self):
        p = self.fragment(); self.archive()
        p.write_bytes(b'x' * p.stat().st_size)
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_missing_or_modified_archive_retains_fragment(self):
        p = self.fragment(); a = self.archive(); original = Path(a['path'])
        original.write_bytes(b'x' * a['bytes'])
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        original.unlink()
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_active_upload_is_never_cleaned(self):
        p = self.fragment(); self.archive()
        self.lib.fragments.begin(p)
        with self.assertRaises(ValueError): self.lib.fragments.register_closed(p)
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        self.lib.fragments.finish(p, incomplete=True)
        self.assertEqual(len(self.lib.fragments.cleanup()), 1)

    def test_symlink_hardlink_and_symlink_directory_are_retained(self):
        a = self.archive(); original = Path(a['path'])
        for kind in ('symlink', 'hardlink', 'parent_symlink'):
            with self.subTest(kind=kind):
                p = self.fragment(); p.unlink()
                if kind == 'symlink': p.symlink_to(original)
                elif kind == 'hardlink': os.link(original, p)
                else:
                    p.parent.rmdir(); p.parent.symlink_to(original.parent, target_is_directory=True)
                    original.with_name(p.name).write_bytes(self.data[:-100])
                self.assertEqual(self.lib.fragments.cleanup(), [])
                self.assertTrue(p.exists()); self.assertEqual(digest(original), a['sha'])

    def test_registered_path_referenced_as_original_is_protected(self):
        p = self.fragment(); self.archive()
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes) VALUES(?,?,?,?,?)',
                         ('protected', digest(p), 'other.JPG', str(p), p.stat().st_size))
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_shared_prefix_is_ambiguous_and_retained(self):
        p = self.fragment(self.data[:100]); self.archive(); self.archive(jpeg('blue'))
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_sony_numeric_retry_suffix_matches_only_verified_content(self):
        p = self.fragment(); a = self.archive()
        self.lib.execute('UPDATE assets SET name=? WHERE id=?', ('TEST_1.JPG', a['id']))
        self.assertEqual(len(self.lib.fragments.cleanup()), 1)
        self.assertFalse(p.exists()); self.assertEqual(digest(a['path']), a['sha'])

    def test_replaced_fragment_inode_same_content_is_retained(self):
        p = self.fragment(); self.archive()
        replacement = p.with_suffix('.new'); replacement.write_bytes(p.read_bytes()); replacement.replace(p)
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_directory_escape_rejected(self):
        outside = Path(self.tmp.name) / 'TEST.JPG'; outside.write_bytes(self.data)
        with self.assertRaises(ValueError): self.lib.fragments.register_closed(outside)
        invalid = self.lib.root / 'inbox' / ('../originals/TEST.JPG')
        with self.assertRaises(ValueError): self.lib.fragments.register_closed(invalid)
        self.assertEqual(outside.read_bytes(), self.data)

    def test_database_failure_before_removal_keeps_fragment(self):
        p = self.fragment(); self.archive()
        with patch.object(self.lib, 'execute', side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaises(sqlite3.OperationalError): self.lib.fragments.cleanup()
        self.assertTrue(p.exists())

    def test_restart_retains_registry_and_cleans_verified_fragment(self):
        p = self.fragment(); a = self.archive()
        self.lib.close(); self.lib = Library(Path(self.tmp.name) / 'data')
        deadline = time.monotonic() + 3
        while p.exists() and time.monotonic() < deadline: time.sleep(.05)
        self.assertFalse(p.exists()); self.assertEqual(digest(a['path']), a['sha'])

    def test_empty_closed_upload_waits_for_archive_unknown_empty_is_retained(self):
        p = self.fragment(b'', register=False)
        unknown = self.fragment(b'', register=False)
        self.lib.fragments.begin(p)
        self.lib.fragments.finish(p, incomplete=True)
        self.assertEqual(self.lib.rows('SELECT bytes FROM fragments'), [{'bytes': 0}])
        self.assertEqual(self.lib.fragments.cleanup(), [])
        self.assertTrue(p.exists())
        a = self.archive()
        self.assertEqual(len(self.lib.fragments.cleanup()), 1)
        self.assertFalse(p.exists()); self.assertTrue(unknown.exists())
        self.assertEqual(digest(a['path']), a['sha'])

    def test_empty_grown_or_replaced_file_is_retained(self):
        a = self.archive()
        for kind in ('grown', 'replaced'):
            with self.subTest(kind=kind):
                p = self.fragment(b'')
                if kind == 'grown': p.write_bytes(self.data)
                else:
                    replacement = p.with_suffix('.new'); replacement.write_bytes(b''); replacement.replace(p)
                self.assertEqual(self.lib.fragments.cleanup(), [])
                self.assertTrue(p.exists()); self.assertEqual(digest(a['path']), a['sha'])

    def test_empty_active_original_and_linked_files_are_protected(self):
        a = self.archive()
        p = self.fragment(b''); self.lib.fragments.begin(p)
        with self.assertRaises(ValueError): self.lib.fragments.register_closed(p)
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        original = self.fragment(b'')
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes) VALUES(?,?,?,?,?)',
                         ('protected-empty', digest(original), 'original.JPG', str(original), 0))
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(original.exists())
        for kind in ('symlink', 'hardlink', 'parent_symlink'):
            with self.subTest(kind=kind):
                linked = self.fragment(b''); linked.unlink()
                if kind == 'symlink': linked.symlink_to(original)
                elif kind == 'hardlink': os.link(original, linked)
                else:
                    linked.parent.rmdir(); linked.parent.symlink_to(original.parent, target_is_directory=True)
                with self.assertRaises((ValueError, OSError)): self.lib.fragments.register_closed(linked)
                self.assertEqual(self.lib.fragments.cleanup(), [])
                self.assertTrue(linked.exists()); self.assertTrue(original.exists())
        self.assertEqual(digest(a['path']), a['sha'])

    def test_empty_requires_unique_intact_archive(self):
        p = self.fragment(b''); a = self.archive(); original = Path(a['path'])
        original.write_bytes(b'x' * a['bytes'])
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        original.unlink()
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())
        original.write_bytes(self.data)
        self.archive(jpeg('blue'))
        self.assertEqual(self.lib.fragments.cleanup(), []); self.assertTrue(p.exists())

    def test_empty_database_failure_before_removal_retains_file(self):
        p = self.fragment(b''); a = self.archive()
        with patch.object(self.lib, 'execute', side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaises(sqlite3.OperationalError): self.lib.fragments.cleanup()
        self.assertTrue(p.exists()); self.assertEqual(digest(a['path']), a['sha'])

    def test_empty_registered_fragment_survives_restart_then_cleans(self):
        p = self.fragment(b''); a = self.archive()
        self.lib.close(); self.lib = Library(Path(self.tmp.name) / 'data')
        deadline = time.monotonic() + 3
        while p.exists() and time.monotonic() < deadline: time.sleep(.05)
        self.assertFalse(p.exists()); self.assertEqual(digest(a['path']), a['sha'])


class FTPFragmentIntegration(unittest.TestCase):
    def test_closed_abort_then_complete_reupload_automatically_cleans(self):
        self.check_aborted_upload(empty=False)

    def test_empty_abort_then_complete_reupload_automatically_cleans(self):
        self.check_aborted_upload(empty=True)

    def check_aborted_upload(self, empty):
        with tempfile.TemporaryDirectory() as td:
            lib = Library(Path(td) / 'data'); lib.config.update(passive_start=0, passive_end=0); receiver = Receiver(lib); client = ftplib.FTP()
            try:
                receiver.start('127.0.0.1', 0)
                client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
                client.login('camera', lib.config['password']); client.voidcmd('TYPE I')
                body = jpeg(); stream = client.transfercmd('STOR TEST.JPG')
                if not empty: stream.sendall(body[:-100])
                deadline = time.monotonic() + 3
                while not list((lib.root/'inbox').rglob('TEST.JPG')) and time.monotonic() < deadline: time.sleep(.01)
                client.putcmd('ABOR')
                try:
                    # pyftpdlib acknowledges ABOR before the first byte with
                    # 225; a nonempty aborted transfer uses 426 then 226.
                    if empty:
                        self.assertTrue(client.getmultiline().startswith('225'))
                    else:
                        self.assertTrue(client.getmultiline().startswith('426'))
                        self.assertTrue(client.getmultiline().startswith('226'))
                finally:
                    stream.close()
                fragments = list((lib.root/'inbox').rglob('TEST.JPG'))
                self.assertEqual(len(fragments), 1)
                client.storbinary('STOR TEST.JPG', io.BytesIO(body)); client.quit()
                lib.pending.join()
                deadline = time.monotonic() + 8
                while fragments[0].exists() and time.monotonic() < deadline: time.sleep(.05)
                self.assertFalse(fragments[0].exists())
                a = lib.rows('SELECT * FROM assets')[0]
                self.assertEqual(Path(a['path']).read_bytes(), body)
                self.assertEqual(lib.rows('SELECT status FROM fragments')[0]['status'], 'cleaned')
            finally:
                client.close(); receiver.stop(); lib.close()
