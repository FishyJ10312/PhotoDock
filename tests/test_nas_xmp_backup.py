"""Generated local NAS fixtures; no actual shared drives or photographer files."""
from pathlib import Path
import hashlib
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from core import Library, digest
from asset_catalog import asset_details
from xmp_backup import summary


class NasXmpTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name).resolve()
        self.lib=Library(self.root/'data')
        self.lib.stop.set()
        self.lib.backup_wake.set()
        self.lib.thread.join()
        self.lib.backup_thread.join()
        self.nas=self.root/'generated-nas';self.nas.mkdir()
        self.lib.settings({'nas':str(self.nas),'archive_layout':'date_media'})
        incoming=self.lib.root/'inbox'/'fixture.part'
        incoming.write_bytes(b'Generated opaque RAW container, not a decodable image')
        rid=self.lib.enqueue(incoming,'FRAME.ARW','generated fixture')
        self.lib._ingest(rid)
        self.asset=self.lib.rows('SELECT * FROM assets')[0]
        self.raw=Path(self.asset['path'])
        self.sidecar=self.raw.with_suffix('.xmp')
        self.a=b'<xmp>generated original edit and rating 4</xmp>'
        self.sidecar.write_bytes(self.a)

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def details(self):
        return asset_details(self.lib,{'id':self.asset['id']})

    def test_first_backup_verifies_raw_and_adjacent_xmp_without_modifying_sources(self):
        original=digest(self.raw)
        self.lib.backup_pending()
        row=self.lib.asset(self.asset['id'])
        self.assertEqual(row['backup'],'done')
        remote=Path(row['backup_path'])
        self.assertEqual(digest(remote),original)
        self.assertEqual(remote.with_suffix('.xmp').read_bytes(),self.a)
        status=self.details()['xmp_backup']
        self.assertEqual(status['status'],'done')
        self.assertEqual(Path(status['snapshot_path']).read_bytes(),self.a)
        self.assertEqual(digest(self.raw),original)
        self.assertEqual(self.sidecar.read_bytes(),self.a)

    def remote_raw(self):
        return Path(self.lib.asset(self.asset['id'])['backup_path'])

    def test_external_edit_is_versioned_without_overwriting_adjacent_or_prior_version(self):
        self.lib.backup_pending()
        old=self.details()['xmp_backup']
        remote=self.remote_raw().with_suffix('.xmp')
        self.b=b'<xmp>latest Lightroom edit rating 5</xmp>'
        self.sidecar.write_bytes(self.b)
        self.lib.backup_pending()
        current=self.details()['xmp_backup']
        self.assertEqual(current['status'],'versioned')
        self.assertEqual(remote.read_bytes(),self.a)
        self.assertEqual(Path(old['snapshot_path']).read_bytes(),self.a)
        self.assertEqual(Path(current['snapshot_path']).read_bytes(),self.b)
        self.assertEqual(current['source_sha'],hashlib.sha256(self.b).hexdigest())
        before={str(p.relative_to(self.nas)):digest(p) for p in self.nas.rglob('*') if p.is_file()}
        self.lib.backup_pending()
        self.assertEqual({str(p.relative_to(self.nas)):digest(p) for p in self.nas.rglob('*') if p.is_file()},before)
        # A photographer can explicitly install an edited version on NAS.
        remote.write_bytes(self.b)
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'done')

    def test_preexisting_different_nas_xmp_is_preserved(self):
        self.lib.backup_pending()
        remote=self.remote_raw().with_suffix('.xmp')
        third_party=b'generated NAS-side Lightroom edit'
        remote.write_bytes(third_party)
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'versioned')
        self.assertEqual(remote.read_bytes(),third_party)
        self.assertEqual(Path(self.details()['xmp_backup']['snapshot_path']).read_bytes(),self.a)

    def test_corrupted_raw_target_blocks_sidecar_success_even_same_size(self):
        self.lib.backup_pending()
        remote=self.remote_raw()
        corrupt=b'X'*remote.stat().st_size
        remote.write_bytes(corrupt)
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.assertIn('SHA-256',self.details()['xmp_backup']['message'])
        self.assertEqual(self.lib.asset(self.asset['id'])['backup'],'error')
        self.assertEqual(remote.read_bytes(),corrupt)
        self.assertEqual(self.sidecar.read_bytes(),self.a)

    def test_missing_local_xmp_does_not_delete_nas_versions(self):
        self.lib.backup_pending()
        saved=Path(self.details()['xmp_backup']['snapshot_path'])
        remote=self.remote_raw().with_suffix('.xmp')
        self.sidecar.unlink()  # Only the generated test source.
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'absent')
        self.assertEqual(saved.read_bytes(),self.a)
        self.assertEqual(remote.read_bytes(),self.a)

    def test_disconnected_and_wrong_nas_directory_never_receive_sidecars(self):
        self.lib.backup_pending()
        original=self.nas.with_name('held-original-nas')
        self.nas.rename(original)
        self.sidecar.write_bytes(b'latest source edit')
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.nas.mkdir()
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.assertFalse(list(self.nas.iterdir()))
        self.nas.rmdir()  # Empty generated wrong target.
        original.rename(self.nas)
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'versioned')
        self.assertEqual(Path(self.details()['xmp_backup']['snapshot_path']).read_bytes(),b'latest source edit')

    def test_changed_history_content_is_not_silently_overwritten(self):
        self.lib.backup_pending()
        snapshot=Path(self.details()['xmp_backup']['snapshot_path'])
        snapshot.write_bytes(b'changed version fixture')
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.assertEqual(snapshot.read_bytes(),b'changed version fixture')
        self.assertEqual(self.remote_raw().with_suffix('.xmp').read_bytes(),self.a)

    def test_symlinked_nas_xmp_cannot_modify_other_file(self):
        self.lib.backup_pending()
        target=self.remote_raw().with_suffix('.xmp')
        other=self.root/'unrelated.xmp'
        other.write_bytes(b'untouched user fixture')
        target.unlink()
        target.symlink_to(other)
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.assertTrue(target.is_symlink())
        self.assertEqual(other.read_bytes(),b'untouched user fixture')

    def test_timeout_cleans_only_proven_owned_part_and_recovers(self):
        self.lib.backup_pending()
        self.sidecar.write_bytes(b'latest revision')
        unrelated=self.remote_raw().parent/'.user-unrelated.part'
        unrelated.write_bytes(b'user fixture')
        self.lib.backup_timeout=.3
        original=self.lib._copy_process
        script=("import sys,time;sys.path.insert(0,sys.argv[1]);import xmp_backup,backup;"
                "xmp_backup._publish=lambda *a:time.sleep(3);backup.main()")
        def stall(command,request,timeout,lease):
            if request.get('artifact')=='xmp':
                command=[sys.executable,'-c',script,str(Path(__file__).resolve().parents[1])]
            return original(command,request,timeout,lease)
        with patch.object(self.lib,'_copy_process',side_effect=stall):
            self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'error')
        self.assertEqual(self.remote_raw().with_suffix('.xmp').read_bytes(),self.a)
        self.assertEqual(list(self.nas.rglob('*.part')),[unrelated])
        self.assertEqual(unrelated.read_bytes(),b'user fixture')
        self.assertFalse(list((self.lib.root/'backup-attempts').glob('*.json')))
        self.lib.backup_timeout=15
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'versioned')
        self.assertEqual(Path(self.details()['xmp_backup']['snapshot_path']).read_bytes(),b'latest revision')

    def test_actual_auto_rating_save_invalidates_and_updates_nas_version(self):
        from xmp_sidecar import patch_rating,parse_rating
        from review_workspace import set_rating,asset_info
        from xmp_auto import AutoXmpService
        source,_=patch_rating(None,2)
        self.sidecar.write_bytes(source)
        self.lib.backup_pending()
        self.assertEqual(summary(self.lib),{'done':1})
        auto=AutoXmpService(self.lib)
        try:
            note=asset_info(self.lib,{'id':self.asset['id']})
            set_rating(self.lib,{'id':self.asset['id'],'rating':5,'revision':note['rating_revision']})
            deadline=time.monotonic()+10
            while self.details()['xmp_backup']['status']!='pending' and time.monotonic()<deadline:
                time.sleep(.02)
            self.assertEqual(self.details()['xmp_backup']['status'],'pending')
            self.assertEqual(summary(self.lib),{'pending':1})
            self.lib.backup_pending()
            latest=self.details()['xmp_backup']
            self.assertEqual(latest['status'],'versioned')
            self.assertEqual(summary(self.lib),{'versioned':1})
            self.assertEqual(parse_rating(Path(latest['snapshot_path']).read_bytes())[1][0]['value'],5)
            self.assertEqual(self.remote_raw().with_suffix('.xmp').read_bytes(),source)
        finally:auto.close()

    def test_change_nas_root_resets_evidence_and_preserves_previous_files(self):
        self.lib.backup_pending()
        old=self.details()['xmp_backup']
        old_raw=self.remote_raw()
        second=self.root/'other-nas';second.mkdir()
        self.lib.settings({'nas':str(second)})
        self.assertEqual(self.details()['xmp_backup']['status'],'pending')
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'done')
        self.assertTrue(Path(self.details()['xmp_backup']['snapshot_path']).is_relative_to(second))
        self.assertEqual(old_raw.with_suffix('.xmp').read_bytes(),self.a)
        self.assertEqual(Path(old['snapshot_path']).read_bytes(),self.a)

    def test_new_local_edit_during_completion_cannot_publish_stale_done_status(self):
        from xmp_backup import invalidate
        self.lib.backup_pending()
        self.sidecar.write_bytes(b'next version')
        attempt=self.lib._backup_attempt
        def concurrent(request):
            response=attempt(request)
            if request.get('artifact')=='xmp':
                self.sidecar.write_bytes(b'newer version')
                invalidate(self.lib,self.asset['id'])
            return response
        with patch.object(self.lib,'_backup_attempt',side_effect=concurrent):
            self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'pending')
        self.lib.backup_pending()
        self.assertEqual(self.details()['xmp_backup']['status'],'versioned')
        self.assertEqual(Path(self.details()['xmp_backup']['snapshot_path']).read_bytes(),b'newer version')


if __name__=='__main__':
    unittest.main()
