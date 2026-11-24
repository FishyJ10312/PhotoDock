"""End-to-end read-only card imports with generated RAW metadata and XMP."""
from pathlib import Path
import threading
import unittest

from test_import_selection import (SelectionFixtures, raw_metadata_bytes, image_bytes,
                                   selection, tree_hashes, wait_for, CAPTURE_DAY)
from review_workspace import asset_info, set_rating
from core import Library
from import_service import ImportService


def xmp(rating=4, exposure='+0.75'):
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
            f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
            f'xmp:Rating="{rating}" crs:Exposure2012="{exposure}"/>'
            f'</rdf:RDF></x:xmpmeta>\n').encode()


class CardSidecarTests(SelectionFixtures):
    def setUp(self):
        super().setUp()
        self.card = self.root / 'generated-card'
        self.card.mkdir()
        (self.card / 'Frame.ARW').write_bytes(raw_metadata_bytes())
        (self.card / 'frame.XMP').write_bytes(xmp())
        (self.card / 'Frame.JPG').write_bytes(image_bytes())

    def card_scan(self):
        return self.scan(backend='card', source=str(self.card), scope='date',
                         day=CAPTURE_DAY, auth={})

    def start_raw(self, sid):
        page = self.service.entries({'scan_id': sid})
        chosen = [entry['selection_index'] for entry in page['entries'] if entry['kind']=='raw']
        return self.service.start({'scan_id': sid, 'selection': selection(page['total'],chosen)})['id']

    def asset_row(self):
        rows = self.lib.rows('SELECT id, path FROM assets')
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_selected_raw_import_preserves_companion_bytes_and_adopts_rating(self):
        before = tree_hashes(self.card)
        sid = self.card_scan()
        self.assertEqual(self.service.entries({'scan_id':sid})['total'],2)
        tid = self.start_raw(sid)
        self.wait_done(tid)
        raw = self.asset_row()
        path = Path(raw['path'])
        self.assertEqual(path.read_bytes(), (self.card/'Frame.ARW').read_bytes())
        self.assertEqual(path.with_suffix('.xmp').read_bytes(),xmp())
        self.assertEqual(asset_info(self.lib, {'id':raw['id']})['rating'],4)
        self.assertEqual(self.public_task(tid)['done'],1)
        self.assertEqual(tree_hashes(self.card),before)

    def test_identical_pair_reimport_uses_same_archive_and_preserves_existing_rating(self):
        first = self.start_raw(self.card_scan())
        self.wait_done(first)
        raw = self.asset_row()
        path = Path(raw['path'])
        # A prior library-only rating must also survive duplicate import.
        set_rating(self.lib,{'id':raw['id'],'rating':2,
                            'revision':asset_info(self.lib,{'id':raw['id']})['rating_revision']})
        before = tree_hashes(Path(self.lib.config['library']))
        second = self.start_raw(self.card_scan())
        self.wait_done(second)
        self.assertEqual(self.public_task(second)['duplicates'],1)
        self.assertEqual(self.asset_row(),raw)
        self.assertEqual(asset_info(self.lib,{'id':raw['id']})['rating'],2)
        self.assertEqual(tree_hashes(Path(self.lib.config['library'])),before)
        self.assertEqual(path.with_suffix('.xmp').read_bytes(), xmp())

    def test_duplicate_raw_with_different_target_xmp_pauses_without_overwriting_either(self):
        first = self.start_raw(self.card_scan())
        self.wait_done(first)
        raw = self.asset_row()
        archived = Path(raw['path']).with_suffix('.xmp')
        archived.write_bytes(xmp(2,'-0.25'))
        before = tree_hashes(Path(self.lib.config['library']))
        source_before = tree_hashes(self.card)
        second = self.start_raw(self.card_scan())
        wait_for(lambda:self.public_task(second)['status']=='paused')
        task = self.public_task(second)
        self.assertEqual(task['done']+task['duplicates'],0)
        self.assertIn('不同内容的 XMP',task['error'])
        self.assertEqual(tree_hashes(Path(self.lib.config['library'])),before)
        self.assertEqual(tree_hashes(self.card),source_before)
        self.assertEqual(self.asset_row(),raw)
        entries=self.service.task_entries({'id':second,'filter':'error'})['entries']
        self.assertEqual(len(entries),1)
        self.assertIn('不同内容的 XMP',entries[0]['error'])
        # The photographer resolves the conflict explicitly outside import.
        archived.write_bytes(xmp())
        wait_for(lambda:not self.public_task(second)['worker_active'])
        self.service.control({'id':second,'action':'resume'})
        self.wait_done(second)
        self.assertEqual(self.public_task(second)['duplicates'],1)
        self.assertEqual(archived.read_bytes(),xmp())

    def test_fixed_selection_rejects_changed_companion_instead_of_expanding_scope(self):
        sid=self.card_scan()
        (self.card/'frame.XMP').write_bytes(xmp(1,'+3.00'))
        before=tree_hashes(self.card)
        tid=self.start_raw(sid)
        wait_for(lambda:self.public_task(tid)['status']=='paused')
        self.assertIn('手选的来源文件已变化',self.public_task(tid)['error'])
        self.assertFalse(self.lib.rows('SELECT id FROM assets'))
        self.assertEqual(tree_hashes(self.card),before)

    def test_ambiguous_same_stem_multiple_raws_are_not_associated(self):
        (self.card/'Frame.NEF').write_bytes(raw_metadata_bytes()+b'NEF fixture')
        before=tree_hashes(self.card)
        sid=self.card_scan()
        self.assertTrue(any('不唯一' in w for w in self.service.scans[sid]['warnings']))
        page=self.service.entries({'scan_id':sid})
        chosen=[e['selection_index'] for e in page['entries'] if e['name']=='Frame.ARW']
        tid=self.service.start({'scan_id':sid,'selection':selection(page['total'],chosen)})['id']
        wait_for(lambda:self.public_task(tid)['status']=='paused')
        self.assertIn('不唯一',self.public_task(tid)['error'])
        self.assertEqual(self.public_task(tid)['done'],0)
        self.assertFalse(list(Path(self.lib.config['library']).rglob('*.xmp')))
        self.assertEqual(tree_hashes(self.card),before)

    def test_same_basename_in_separate_folders_preserves_each_matching_pair(self):
        second=self.card/'another'
        second.mkdir()
        (second/'Frame.ARW').write_bytes(raw_metadata_bytes()+b'distinct raw fixture')
        (second/'Frame.xmp').write_bytes(xmp(5,'-1.00'))
        (self.card/'Unrelated.xmp').write_bytes(xmp(1))
        before=tree_hashes(self.card)
        tid=self.start_raw(self.card_scan())
        self.wait_done(tid)
        assets=self.lib.rows('SELECT id,path FROM assets')
        self.assertEqual(len(assets),2)
        expected={(self.card/'Frame.ARW').read_bytes():xmp(),
                  (second/'Frame.ARW').read_bytes():xmp(5,'-1.00')}
        for row in assets:
            raw=Path(row['path'])
            self.assertEqual(raw.with_suffix('.xmp').read_bytes(),expected[raw.read_bytes()])
        self.assertEqual(len(list(Path(self.lib.config['library']).rglob('*.xmp'))),2)
        self.assertEqual(tree_hashes(self.card),before)

    def test_uninterpretable_xmp_is_copied_unchanged_without_inventing_rating(self):
        opaque=b'<opaque>unsupported application metadata</opaque>'
        (self.card/'frame.XMP').write_bytes(opaque)
        before=tree_hashes(self.card)
        tid=self.start_raw(self.card_scan())
        self.wait_done(tid)
        raw=self.asset_row()
        self.assertEqual(Path(raw['path']).with_suffix('.xmp').read_bytes(),opaque)
        self.assertEqual(asset_info(self.lib,{'id':raw['id']})['rating'],0)
        self.assertEqual(tree_hashes(self.card),before)

    def test_pause_after_raw_archive_then_restart_resumes_companion_only(self):
        entered=threading.Event()
        runner=self.service.card_runner
        def stalled(action,payload,cancel=None,timeout=300):
            # External I/O boundary: simulate a blocked companion worker.
            if action=='import_companion':
                entered.set()
                if cancel.wait(8):raise InterruptedError('generated card disconnected')
                raise AssertionError('pause test did not cancel stalled I/O')
            return runner(action,payload,cancel,timeout)
        self.service.card_runner=stalled
        before=tree_hashes(self.card)
        tid=self.start_raw(self.card_scan())
        self.assertTrue(entered.wait(8))
        raw=self.asset_row()
        path=Path(raw['path'])
        self.assertTrue(path.exists())
        self.assertFalse(path.with_suffix('.xmp').exists())
        self.assertEqual(self.public_task(tid)['done'],0)
        self.pause(tid)
        self.service.close()
        self.lib.close()
        self.lib=Library(self.root/'data')
        self.service=ImportService(self.lib,self.camera)
        self.service.control({'id':tid,'action':'resume'})
        self.wait_done(tid)
        self.assertEqual(self.asset_row(),raw)
        self.assertEqual(path.with_suffix('.xmp').read_bytes(),xmp())
        self.assertEqual(path.read_bytes(),(self.card/'Frame.ARW').read_bytes())
        self.assertEqual(tree_hashes(self.card),before)

    def test_new_ambiguous_companion_after_scan_cannot_be_published(self):
        runner=self.service.card_runner
        def added(action,payload,cancel=None,timeout=300):
            if action=='import_companion':
                (self.card/'Frame.NEF').write_bytes(raw_metadata_bytes()+b'new fixture')
            return runner(action,payload,cancel,timeout)
        self.service.card_runner=added
        tid=self.start_raw(self.card_scan())
        wait_for(lambda:self.public_task(tid)['status']=='paused')
        self.assertIn('配对已变化',self.public_task(tid)['error'])
        raw=self.asset_row()
        self.assertFalse(Path(raw['path']).with_suffix('.xmp').exists())
        self.assertEqual(self.public_task(tid)['done'],0)

    def test_target_sidecar_symlink_never_writes_external_file(self):
        first=self.start_raw(self.card_scan())
        self.wait_done(first)
        raw=self.asset_row()
        archived=Path(raw['path']).with_suffix('.xmp')
        external=self.root/'unrelated.xmp'
        external.write_bytes(xmp(1,'-5.00'))
        archived.unlink()
        archived.symlink_to(external)
        second=self.start_raw(self.card_scan())
        wait_for(lambda:self.public_task(second)['status']=='paused')
        self.assertEqual(external.read_bytes(),xmp(1,'-5.00'))
        self.assertTrue(archived.is_symlink())
        self.assertEqual(self.public_task(second)['duplicates'],0)


if __name__ == '__main__':
    unittest.main()
