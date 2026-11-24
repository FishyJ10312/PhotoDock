import json
import errno
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image, ImageCms
from core import Library, digest
from imaging import Composer, read_rgb, align_to, linear


class ImagingV03Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'data')
        self.comp = Composer(self.lib)
        self.ids = []
        self.serial = 0

    def tearDown(self):
        until = time.monotonic()+8
        while time.monotonic()<until and self.lib.rows("SELECT id FROM jobs WHERE status IN ('queued','running')"):
            time.sleep(.02)
        self.lib.close()
        self.tmp.cleanup()

    def seed(self, color, size=(160, 120)):
        self.serial += 1
        p = self.lib.root / 'inbox' / (str(self.serial) + '.png')
        Image.new('RGB', size, color).save(p)
        rid = self.lib.enqueue(p, p.name, 'generated imaging fixture')
        self.lib.pending.join()
        receipt = self.lib.rows('SELECT * FROM receipts WHERE id=?', (rid,))[0]
        asset = self.lib.rows('SELECT * FROM assets WHERE path IS NOT NULL ORDER BY rowid DESC LIMIT 1')[0]
        self.assertEqual(receipt['status'], 'done')
        self.ids.append(asset['id'])
        return asset

    def render(self, **params):
        payload = {'ids':list(self.ids),'align':False};payload.update(params)
        jid = self.comp.submit(payload)
        until = time.monotonic() + 8
        while time.monotonic() < until:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error'):
                while self.comp.busy.locked() and time.monotonic()<until:
                    time.sleep(.01)
                return row
            time.sleep(.02)
        self.fail('Render deadline exceeded')

    def test_default_mode_completes_instead_of_failing_after_submission(self):
        self.seed('black'); self.seed('white')
        row = self.render()
        self.assertEqual(row['status'], 'done', row['error'])

    def test_portrait_feather_never_changes_pixels_outside_selected_region(self):
        self.seed('red'); self.seed('blue')
        def edge_warp(ref,candidate,**kwargs):
            valid = np.ones(ref.shape[:2],bool);valid[:,:40]=False
            candidate=candidate.copy();candidate[:,:40]=0
            return candidate,valid,None
        with patch('imaging.align_to',side_effect=edge_warp):
            row = self.render(mode='portrait', roi=[.25,.25,.75,.75], align=True, format='png')
        self.assertEqual(row['status'], 'done', row['error'])
        out = np.asarray(Image.open(row['output']))
        self.assertEqual(tuple(out[29,80]), (255,0,0))
        self.assertEqual(tuple(out[60,39]), (255,0,0))
        self.assertEqual(tuple(out[60,80]), (0,0,255))
        self.assertEqual(Path(row['output']).suffix, '.png')

    def test_long_exposure_protects_reference_region_and_blends_elsewhere(self):
        self.seed('red'); self.seed('blue')
        row = self.render(mode='long', protect_roi=[.25,.25,.75,.75], format='png')
        self.assertEqual(row['status'], 'done', row['error'])
        out = np.asarray(Image.open(row['output']))
        self.assertEqual(tuple(out[60,80]), (255,0,0))
        self.assertEqual(tuple(out[5,5]), (188,0,188))

    def test_typed_parameters_rejected_before_job_is_created(self):
        self.seed('red'); self.seed('blue')
        for extra in [{'align':'false'}, {'preview':1}, {'format':'exe'},
                      {'mode':'portrait','roi':[False,.2,.8,.8]}, {'feather':float('nan')}]:
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError):
                    self.comp.submit(dict(ids=list(self.ids), **extra))
        self.assertEqual(self.lib.rows('SELECT * FROM jobs'), [])

    def test_job_insert_failure_releases_composer_for_retry(self):
        self.seed('red'); self.seed('blue')
        original = self.lib.execute
        def fail_job(sql, params=()):
            if sql.startswith('INSERT INTO jobs'):
                raise sqlite3.OperationalError('injected job insert failure')
            return original(sql, params)
        with patch.object(self.lib, 'execute', side_effect=fail_job):
            with self.assertRaises(sqlite3.OperationalError):
                self.comp.submit({'ids':self.ids,'mode':'long','align':False})
        self.assertFalse(self.comp.busy.locked())
        self.assertEqual(self.render(mode='long')['status'], 'done')

    def test_preview_final_png_and_recipe_preserve_originals(self):
        assets = [self.seed('black',(1800,1200)), self.seed('white',(1800,1200))]
        before = [digest(a['path']) for a in assets]
        preview = self.render(mode='long', preview=True, format='png')
        final = self.render(mode='long', format='png')
        self.assertEqual(preview['status'], 'done', preview['error'])
        self.assertEqual(final['status'], 'done', final['error'])
        with Image.open(preview['output']) as image:
            self.assertEqual(max(image.size), 1400)
        with Image.open(final['output']) as image:
            self.assertEqual(image.size, (1800,1200))
            self.assertTrue(image.info.get('icc_profile'))
        self.assertEqual(Path(final['output']).suffix, '.png')
        self.assertEqual(tuple(np.asarray(Image.open(final['output']))[600,900]), (188,188,188))
        recipe = json.loads(Path(final['output']).with_suffix('.json').read_text())
        self.assertFalse(recipe['preview'])
        self.assertEqual([entry['sha'] for entry in recipe['inputs']], before)
        self.assertEqual([digest(a['path']) for a in assets], before)

    def test_lab_profile_is_applied_before_rgb_conversion(self):
        rgb = Image.new('RGB',(30,20),(80,140,200))
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
        lab_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('LAB'))
        lab = ImageCms.profileToProfile(rgb,srgb,lab_profile,outputMode='LAB')
        p = Path(self.tmp.name)/'lab.tif'
        lab.save(p,icc_profile=lab_profile.tobytes())
        decoded = read_rgb(p)
        self.assertLess(np.abs(decoded[10,10].astype(int)-np.array([80,140,200])).max(), 4)

    def test_16bit_grayscale_keeps_tonal_range_and_exif_rotates(self):
        p = Path(self.tmp.name)/'gray16.tif'
        Image.fromarray(np.array([[0,32768,65535]],np.uint16)).save(p)
        values = read_rgb(p)[0,:,0]
        self.assertEqual(tuple(values), (0,128,255))
        p = Path(self.tmp.name)/'rotated.jpg'
        im = Image.new('RGB',(40,20),'red')
        exif = Image.Exif(); exif[274] = 6
        im.save(p,exif=exif)
        self.assertEqual(read_rgb(p).shape, (40,20,3))

    def test_long_border_averages_all_available_frames(self):
        self.seed('black');self.seed('white');self.seed('red')
        masks=[np.ones((120,160),bool),np.ones((120,160),bool)]
        masks[1][:,:40]=False
        def warp(ref,image,**kwargs):
            return linear(image),masks.pop(0),None
        with patch('imaging.align_to',side_effect=warp):
            row=self.render(mode='long',align=True,format='png')
        self.assertEqual(row['status'],'done',row['error'])
        pixels=np.asarray(Image.open(row['output']))
        self.assertEqual(tuple(pixels[60,10]),(188,188,188))
        self.assertEqual(tuple(pixels[60,100]),(213,156,156))

    def test_dimension_mismatch_is_rejected_before_job_creation(self):
        self.seed('red',(120,80));self.seed('blue',(80,120))
        with self.assertRaisesRegex(ValueError,'尺寸'):
            self.comp.submit({'ids':self.ids,'mode':'long'})
        self.assertEqual(self.lib.rows('SELECT * FROM jobs'),[])

    def test_changed_original_is_not_silently_used_or_overwritten(self):
        original=self.seed('red');self.seed('blue')
        Image.new('RGB',(160,120),'green').save(original['path'])
        changed=digest(original['path'])
        row=self.render(mode='long',format='png')
        self.assertEqual(row['status'],'error')
        self.assertIn('原片内容已变化',row['error'])
        self.assertEqual(digest(original['path']),changed)

    def test_fractional_alignment_excludes_black_padding(self):
        rng=np.random.default_rng(53)
        image=rng.integers(0,256,(160,240,3),dtype=np.uint8)
        def fractional(p,q,**kwargs):
            return np.array([[1.,0.,.4],[0.,1.,0.]]),np.ones((len(p),1),np.uint8)
        with patch('stacking.estimate_alignment',return_value=(np.array([[1.,0.,.4],[0.,1.,0.]]), {})):
            warped,valid,matrix=align_to(image,image)
        self.assertFalse(valid[:,0].any())
        self.assertTrue(valid[:,1:].all())

    def test_cleanup_error_does_not_hold_composer_lock(self):
        from stacking import TemporalStack
        for color in ('red','blue','green','white','black'):self.seed(color)
        close=TemporalStack.close
        def failed_cleanup(stack):
            close(stack)
            raise OSError(errno.EIO,'injected stack cleanup failure')
        with patch.object(TemporalStack,'close',failed_cleanup):
            row=self.render(mode='long',fusion='clean',format='png')
        self.assertEqual(row['status'],'done',row['error'])
        self.assertFalse(self.comp.busy.locked())
        self.assertEqual(self.render(mode='long',format='png')['status'],'done')
