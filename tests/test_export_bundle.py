import errno,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from PIL import Image,ImageCms
import export_bundle as bundle
from check_export_bundle_v049 import run_case
import imaging


class ExportBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.pixels=np.random.default_rng(9209).integers(0,256,(40,60,3),dtype=np.uint8)
        self.profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        self.jid='d'*32;self.recipe={'format':'png','width':60,'height':40}
    def tearDown(self):self.tmp.cleanup()
    def save(self):return bundle.save_export_bundle(self.root,self.jid,self.pixels,self.pixels,self.recipe,{'format':'PNG'},self.profile)

    def test_publication_has_all_three_complete_files_and_no_visible_partial_bundle(self):
        rename=bundle.os.rename;observed=[]
        def publish(source,destination):
            self.assertFalse(Path(destination).exists());self.assertTrue(Path(source).name.startswith('.export-'))
            self.assertEqual(len(list(Path(source).iterdir())),3)
            for p in Path(source).glob('*.png'):
                with Image.open(p) as image:np.testing.assert_array_equal(np.asarray(image),self.pixels)
            self.assertEqual(json.loads(next(Path(source).glob('*.json')).read_text()),self.recipe)
            observed.append(True);return rename(source,destination)
        with patch.object(bundle.os,'rename',publish):out=self.save()
        self.assertEqual(out.parent,self.root/self.jid);self.assertEqual(observed,[True])
        self.assertEqual([p.name for p in self.root.iterdir()],[self.jid])

    def test_prepublication_rename_and_directory_sync_failures_leave_only_unrelated_files(self):
        keep=self.root/'unrelated-original.png';keep.write_bytes(b'keep')
        for point in ['rename','sync']:
            with self.subTest(point=point):
                target=patch.object(bundle.os,'rename',side_effect=OSError(errno.EIO,'rename failed')) if point=='rename' else patch.object(bundle,'sync_directory',side_effect=OSError(errno.EIO,'sync failed'))
                with target,self.assertRaises(OSError):self.save()
                self.assertEqual([p.name for p in self.root.iterdir()],[keep.name]);self.assertEqual(keep.read_bytes(),b'keep')

    def test_existing_or_late_conflicting_destination_never_overwritten(self):
        destination=self.root/self.jid
        for kind in ['file','directory','symlink']:
            with self.subTest(kind=kind):
                if kind=='file':destination.write_bytes(b'original')
                elif kind=='directory':destination.mkdir();(destination/'keep').write_bytes(b'original')
                else:destination.symlink_to(self.root/'missing')
                with self.assertRaises(FileExistsError):self.save()
                if kind=='directory':self.assertEqual((destination/'keep').read_bytes(),b'original');(destination/'keep').unlink();destination.rmdir()
                elif kind=='file':self.assertEqual(destination.read_bytes(),b'original');destination.unlink()
                else:self.assertTrue(destination.is_symlink());destination.unlink()
        writer=bundle.atomic_json
        def conflict(path,data):
            writer(path,data);destination.mkdir();(destination/'keep').write_bytes(b'late original')
        with patch.object(bundle,'atomic_json',conflict),self.assertRaises(FileExistsError):self.save()
        self.assertEqual((destination/'keep').read_bytes(),b'late original');self.assertFalse(list(self.root.glob('.export-*')))

    def test_postpublication_durability_failure_retains_complete_bundle(self):
        sync=bundle.sync_directory
        def fail_root(path):
            if Path(path)==self.root:raise OSError(errno.EIO,'root sync failed')
            return sync(path)
        with patch.object(bundle,'sync_directory',fail_root),self.assertRaises(OSError):self.save()
        self.assertEqual(len(list((self.root/self.jid).iterdir())),3)
        self.assertFalse(list(self.root.glob('.export-*')))

    def test_composer_write_failures_release_lock_preserve_sources_and_remove_only_stage(self):
        for fault in ['result','reference','recipe']:
            with self.subTest(fault=fault):
                row=run_case(imaging,fault,seed=9227)
                self.assertEqual(row['remaining_files'],0);self.assertTrue(row['originals_unchanged']);self.assertTrue(row['compose_lock_released'])
