import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import cv2
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parent/'baselines'))
from v032_fixtures import moving_scene, corner_chart
from core import Library,digest
from imaging import Composer,align_to


class ImagingV032Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.lib=Library(Path(self.tmp.name)/'data')
        self.comp=Composer(self.lib)

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def seed(self,images):
        ids=[]
        for i,image in enumerate(images):
            p=self.lib.root/'inbox'/f'generated-{i}.png'
            Image.fromarray(image).save(p)
            self.lib.enqueue(p,p.name,'generated fixture')
            self.lib.pending.join()
            ids.append(self.lib.rows('SELECT id FROM assets ORDER BY rowid DESC LIMIT 1')[0]['id'])
        return ids

    def render(self,ids,**options):
        jid=self.comp.submit(dict(ids=ids,format='png',**options))
        until=time.monotonic()+8
        while time.monotonic()<until:
            row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
            if row['status'] in ('done','error'):return row
            time.sleep(.02)
        self.fail('composition did not finish')

    def test_protected_moving_subject_does_not_shift_static_background(self):
        ref,source,roi=moving_scene()
        ids=self.seed([ref,source])
        before=[digest(a['path']) for a in self.lib.rows('SELECT * FROM assets ORDER BY rowid')]
        job=self.render(ids,mode='long',protect_roi=roi,align=True,feather=0)
        self.assertEqual(job['status'],'done',job['error'])
        recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
        mat=np.array(recipe['transforms'][1])
        points=np.array([[80,80,1],[880,80,1],[80,560,1],[880,560,1]])
        errors=np.linalg.norm(points@mat.T-points[:,:2],axis=1)
        self.assertLess(float(errors.max()),1,'A moving subject must not drag the static background')
        self.assertEqual(before,[digest(a['path']) for a in self.lib.rows('SELECT * FROM assets ORDER BY rowid')])
        self.assertTrue(recipe['alignment'][1]['excluded_subject'])
        self.assertEqual(recipe['protect_roi'],roi)

    def test_replacement_roi_uses_background_camera_motion(self):
        ref,source,roi=moving_scene(camera_shift=(5,-3))
        job=self.render(self.seed([ref,source]),mode='portrait',roi=roi,align=True,feather=0)
        self.assertEqual(job['status'],'done',job['error'])
        recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
        mat=np.array(recipe['transforms'][1])
        points=np.array([[85,77,1],[885,77,1],[85,557,1],[885,557,1]])
        expected=points[:,:2]+[-5,3]
        self.assertLess(float(np.linalg.norm(points@mat.T-expected,axis=1).max()),1)
        result=np.array(Image.open(job['output']))
        self.assertTrue(np.array_equal(result[:70],ref[:70]))

    def test_featureless_background_rejects_even_if_subject_has_texture(self):
        ref,source,roi=moving_scene(textured_background=False)
        job=self.render(self.seed([ref,source]),mode='long',protect_roi=roi,align=True)
        self.assertEqual(job['status'],'error')
        self.assertIn('背景',job['error'])
        self.assertFalse(list((self.lib.root/'exports').glob('*.png')))
        retry=self.render([a['id'] for a in self.lib.rows('SELECT * FROM assets ORDER BY rowid')],
                          mode='long',protect_roi=roi,align=False)
        self.assertEqual(retry['status'],'done',retry['error'])

    def test_large_reference_matches_output_coordinates_and_preserves_corners(self):
        ref=corner_chart(1800,900)
        source=ref.copy();source[430:470,870:930]=(255,255,255)
        job=self.render(self.seed([ref,source]),mode='portrait',roi=[.45,.45,.55,.55],align=False)
        self.assertEqual(job['status'],'done',job['error'])
        reference=Path(job['output']).with_name(job['id']+'.reference.png')
        self.assertTrue(reference.is_file(),'Full comparison reference is missing')
        actual=np.array(Image.open(reference))
        output=np.array(Image.open(job['output']))
        self.assertEqual(actual.shape,output.shape)
        self.assertTrue(np.array_equal(actual,ref))
        for y,x in [(0,0),(0,1799),(899,0),(899,1799)]:
            self.assertTrue(np.array_equal(output[y,x],ref[y,x]))
        recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
        self.assertEqual(recipe['reference'],{'format':'png','width':1800,'height':900,'resolution':'output'})

    def test_background_motion_survives_feature_downscale(self):
        ref,source,roi=moving_scene()
        ref=cv2.resize(ref,(2400,1600),interpolation=cv2.INTER_NEAREST)
        source=cv2.resize(source,(2400,1600),interpolation=cv2.INTER_NEAREST)
        source=cv2.warpAffine(source,np.float32([[1,0,9],[0,1,-7]]),(2400,1600))
        diagnostics={}
        _,_,matrix=align_to(ref,source,exclude_roi=roi,diagnostics=diagnostics)
        points=np.array([[200,200,1],[2200,1400,1],[200,1400,1],[2200,200,1]])
        expected=points[:,:2]+[-9,7]
        self.assertLess(float(np.linalg.norm(points@np.array(matrix).T-expected,axis=1).max()),1)
        self.assertTrue(diagnostics['excluded_subject'])


if __name__=='__main__':unittest.main()
