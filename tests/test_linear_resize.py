"""Independent radiometric ground truth for input reduction, not visual judgement."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image, ImageCms
from imaging import read_rgb, Composer
from core import Library, digest
from pixels import srgb_image


class LinearResizeTests(unittest.TestCase):
    def test_equal_black_white_light_is_preserved_at_multiple_sizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            grid=((np.indices((240,360)).sum(axis=0)%2)*255).astype(np.uint8)
            p=Path(tmp)/'grid.png';Image.fromarray(grid).convert('RGB').save(p)
            for side in (180,90,60):
                with self.subTest(side=side):
                    actual=read_rgb(p,side)
                    # All output footprints have exactly half black/white area.
                    self.assertTrue(np.all(actual==188))

    def test_odd_pixel_footprints_use_their_actual_area_not_uniform_gray(self):
        with tempfile.TemporaryDirectory() as tmp:
            grid=((np.indices((240,360)).sum(axis=0)%2)*255).astype(np.uint8)
            p=Path(tmp)/'odd-grid.png';Image.fromarray(grid).convert('RGB').save(p)
            # A 3x3 footprint has 4 or 5 white pixels, rather than half white.
            energy=(grid/255).reshape(80,3,120,3).mean(axis=(1,3))
            expected=np.rint(255*(1.055*energy**(1/2.4)-.055)).astype(np.uint8)
            actual=read_rgb(p,120)
            np.testing.assert_array_equal(actual[...,0],expected)

    def test_color_energy_and_constant_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=np.zeros((240,360,3),np.uint8)
            a[::2,:,0]=255;a[1::2,:,2]=255;a[:,:,1]=73
            p=Path(tmp)/'color.png';Image.fromarray(a).save(p)
            actual=read_rgb(p,60)
            np.testing.assert_array_equal(actual,np.broadcast_to([188,73,188],actual.shape))

    def test_no_reduction_preserves_every_pixel_and_does_not_upscale(self):
        a=np.random.default_rng(83).integers(0,256,(81,121,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'native.png';Image.fromarray(a).save(p)
            for side in (121,4000):np.testing.assert_array_equal(read_rgb(p,side),a)

    def test_orientation_applied_before_resize_and_one_pixel_axis_remains_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'oriented.png';im=Image.new('RGB',(180,90),(70,120,210))
            exif=Image.Exif();exif[274]=6;im.save(p,exif=exif)
            actual=read_rgb(p,60)
            self.assertEqual(actual.shape,(60,30,3));self.assertEqual(tuple(actual[15,15]),(70,120,210))
            p=Path(tmp)/'narrow.png';Image.new('RGB',(1000,1),'white').save(p)
            self.assertEqual(read_rgb(p,10).shape,(1,10,3))

    def test_color_profile_is_applied_before_area_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=np.zeros((120,180,3),np.uint8);a[::2]=[255,0,0];a[1::2]=[0,0,255]
            srgb=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
            lab=ImageCms.ImageCmsProfile(ImageCms.createProfile('LAB'))
            image=ImageCms.profileToProfile(Image.fromarray(a),srgb,lab,outputMode='LAB')
            p=Path(tmp)/'lab.tif';image.save(p,icc_profile=lab.tobytes())
            actual=read_rgb(p,30)
            decoded=ImageCms.profileToProfile(image,lab,srgb,outputMode='RGB')
            colors=np.array([decoded.getpixel((0,0)),decoded.getpixel((0,1))],dtype=float)/255
            energy=np.where(colors<=.04045,colors/12.92,((colors+.055)/1.055)**2.4).mean(axis=0)
            expected=np.rint(np.where(energy<=.0031308,energy*12.92,1.055*energy**(1/2.4)-.055)*255)
            np.testing.assert_allclose(actual[10,10],expected,atol=1)

    def test_gallery_thumbnail_decoding_remains_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            grid=((np.indices((240,360)).sum(axis=0)%2)*255).astype(np.uint8)
            p=Path(tmp)/'grid.png';Image.fromarray(grid).convert('RGB').save(p)
            with Image.open(p) as src:
                display=srgb_image(src,60)
                self.assertEqual(display.size,(60,40))
                self.assertTrue(126<=display.getpixel((30,20))[0]<=129)
                self.assertEqual(srgb_image(src,None).size,(360,240))

    def test_preview_composer_reference_and_recipe_match_new_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                grid=((np.indices((1600,2800)).sum(axis=0)%2)*255).astype(np.uint8)
                for i in range(2):
                    a=np.repeat(grid[...,None],3,axis=2)
                    a[:2,:2]=i*255
                    p=lib.root/'inbox'/f'grid-{i}.png';Image.fromarray(a).save(p);lib.enqueue(p,p.name,'generated resize fixture')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                before=[digest(a['path']) for a in assets]
                comp=Composer(lib);jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','align':False,'preview':True})
                until=time.monotonic()+15
                while time.monotonic()<until:
                    job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                    if job['status'] in ('done','error') and not comp.busy.locked():break
                    time.sleep(.02)
                self.assertEqual(job['status'],'done',job['error'])
                with Image.open(job['output']) as output:
                    self.assertEqual(output.size,(1400,800));self.assertEqual(output.getpixel((700,400)),(188,188,188))
                with Image.open(Path(job['output']).with_name(jid+'.reference.png')) as ref:
                    self.assertEqual(ref.getpixel((700,400)),(188,188,188))
                recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertEqual(recipe['input_resampling'],'linear_area_v1')
                self.assertEqual([digest(a['path']) for a in assets],before)
            finally:lib.close()
