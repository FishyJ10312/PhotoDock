"""Generated-only integration controls: source exclusions, water and originals."""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from brush_mask import rasterize_frame
from core import Library, digest
from imaging import Composer, encode, linear


class BrushCompositionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='photodock-brush-control-')
        self.lib=Library(Path(self.tmp.name)/'data')
        self.composer=Composer(self.lib)
        self.assets=[]
        self.frames=[]

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def seed(self,frames,orientation=None):
        for i,pixels in enumerate(frames):
            p=self.lib.root/'inbox'/f'generated-brush-{i}.png'
            image=Image.fromarray(pixels)
            if orientation:
                exif=Image.Exif();exif[274]=orientation;image.save(p,exif=exif)
            else:image.save(p)
            self.lib.enqueue(p,p.name,'generated brush controls only')
        self.lib.pending.join()
        self.assets=self.lib.rows('SELECT * FROM assets ORDER BY rowid')
        self.ids=[a['id'] for a in self.assets]
        self.hashes={a['path']:digest(a['path']) for a in self.assets}
        self.frames=frames

    def brush(self,frames):
        return {'version':1,'confirmed':True,'reference_id':self.ids[0],
                'selection_ids':self.ids[:], 'frames':frames}

    def frame_brush(self,index,points,radius=.07):
        return {'id':self.ids[index],'strokes':[{'mode':'add','radius':radius,'points':points}]}

    def run_job(self,params,expected='done'):
        payload=dict(ids=self.ids[:],mode='long',fusion='clean',remove_people=False,
                     preserve_motion=True,align=False,format='png')
        payload.update(params)
        jid=self.composer.submit(payload)
        until=time.monotonic()+20
        while time.monotonic()<until:
            row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
            if row['status'] in ('done','error') and not self.composer.busy.locked():break
            time.sleep(.01)
        self.assertEqual(row['status'],expected,row['error'])
        if expected=='error':return row,None,None
        path=Path(row['output'])
        recipe=json.loads(path.with_suffix('.json').read_text())
        with Image.open(path) as image:pixels=np.array(image)
        return row,recipe,pixels

    def assert_sources_unchanged(self):
        self.assertEqual(self.hashes,{a['path']:digest(a['path']) for a in self.assets})

    def moving_scene(self):
        y,x=np.indices((72,112))
        background=np.stack((50+x//3,70+y//3,90+x//4),axis=-1).astype(np.uint8)
        # Fixed parked detail, deliberately outside every brush stroke.
        background[3:15,78:105]=np.stack(((x[3:15,78:105]%4)*30+60,
            np.full((12,27),45),np.full((12,27),130)),axis=-1)
        frames=[]
        for i in range(7):
            image=Image.fromarray(background.copy())
            ImageDraw.Draw(image).rectangle((9+i*12,20,13+i*12,35),fill=(245,5,5))
            pixels=np.array(image);pixels[52:]=30 if i<5 else 220
            frames.append(pixels)
        self.seed(frames)
        records=[self.frame_brush(i,[[(11+i*12)/112,20/72],[(11+i*12)/112,35/72]]) for i in range(7)]
        return background,self.brush(records)

    def test_manual_only_removes_moving_parts_preserves_parked_detail_and_water_average(self):
        background,brush=self.moving_scene()
        with patch('people_mask.PersonMasker',side_effect=AssertionError('Manual brush must not load detector')):
            _,recipe,out=self.run_job({'remove_brush':brush})
        np.testing.assert_array_equal(out[:50],background[:50])
        water=encode(sum(linear(frame) for frame in self.frames)/7)
        np.testing.assert_array_equal(out[52:],water[52:])
        np.testing.assert_array_equal(out[3:15,78:105],background[3:15,78:105])
        self.assertEqual(recipe['fusion_report']['fallback_pixels'],0)
        manual=recipe['fusion_report']['manual_brush']
        self.assertEqual(manual['frame_count'],7)
        self.assertEqual([r['id'] for r in manual['per_frame']],self.ids)
        self.assertGreater(sum(r['source_selected_pixels'] for r in manual['per_frame']),0)
        self.assertNotIn('person_model',recipe['fusion_report'])
        self.assert_sources_unchanged()

    def test_single_frame_strokes_do_not_silently_exclude_the_same_region_in_other_sources(self):
        frames=[]
        for i in range(5):
            im=np.full((40,60,3),50,dtype=np.uint8)
            im[10:23,20:33]=[200 if i==0 else 100,20+i,30]
            im[-1,-1]=i
            frames.append(im)
        self.seed(frames)
        brush=self.brush([self.frame_brush(0,[[.43,.4]],.2)])
        _,recipe,out=self.run_job({'remove_brush':brush})
        expected=encode(sum(linear(frame) for frame in self.frames[1:])/4)
        np.testing.assert_array_equal(out[15,25],expected[15,25])
        counts=recipe['fusion_report']['manual_brush']['per_frame']
        self.assertGreater(counts[0]['source_selected_pixels'],0)
        self.assertTrue(all(r['source_selected_pixels']==0 for r in counts[1:]))
        self.assert_sources_unchanged()

    def test_known_alignment_moves_each_source_selection_once_into_common_coordinates(self):
        frames=[]
        for i in range(5):
            pixels=np.full((50,80,3),70,dtype=np.uint8)
            pixels[17:24,17:24]=[240,0,0] if i==1 else [70,70,70]
            pixels[-1,-1]=i
            frames.append(pixels)
        self.seed(frames)
        brush=self.brush([self.frame_brush(1,[[20/80,20/50]],.1)])
        # Source #1's marked object lands at x+10 in the main coordinates.
        def align(ref,candidate,**kwargs):
            pixels=linear(candidate)
            if candidate[-1,-1,0]==1:
                mat=np.array([[1,0,10],[0,1,0]],np.float64)
                import cv2
                pixels=cv2.warpAffine(pixels,mat,(80,50),flags=cv2.INTER_LINEAR)
                valid=np.ones((50,80),bool);valid[:,:10]=False
                return pixels,valid,mat.tolist()
            return pixels,np.ones((50,80),bool),None
        with patch('imaging.align_to',side_effect=align):
            _,recipe,out=self.run_job({'remove_brush':brush,'align':True})
        np.testing.assert_array_equal(out[20,30],[70,70,70])
        np.testing.assert_array_equal(out[20,20],[70,70,70])
        self.assertEqual(recipe['transforms'][1],[[1,0,10],[0,1,0]])
        self.assert_sources_unchanged()

    def test_snapshot_replay_and_orientation_follow_actual_processed_source(self):
        frames=[]
        for i in range(5):
            pixels=np.full((36,60,3),50+i,dtype=np.uint8);pixels[3:11,25:40]=[200,20+i,40]
            frames.append(pixels)
        self.seed(frames,orientation=6)
        brush=self.brush([self.frame_brush(0,[[.8,.5]],.08)])
        request=copy.deepcopy(brush)
        with patch.object(self.lib,'start_task') as start:
            jid=self.composer.submit(dict(ids=self.ids,mode='long',fusion='clean',remove_brush=brush,
                                          preserve_motion=True,align=False,format='png'))
            _,args,_=start.call_args.args
        captured=copy.deepcopy(args[1])
        brush['frames'][0]['strokes'][0]['points'][0][0]=0
        self.assertEqual(captured['remove_brush'],request)
        self.composer._run(*args)
        row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
        self.assertEqual(row['status'],'done',row['error'])
        saved=json.loads(Path(row['output']).with_suffix('.json').read_text())
        self.assertEqual((saved['width'],saved['height']),(36,60))
        _,again,out=self.run_job(saved)
        with Image.open(row['output']) as image:np.testing.assert_array_equal(out,np.array(image))
        self.assertEqual(saved['remove_brush'],again['remove_brush'])
        self.assert_sources_unchanged()

    def test_preview_and_final_share_normalized_source_coordinates(self):
        frames=[]
        for i in range(5):
            pixels=np.full((1200,1800,3),[70,80,90],dtype=np.uint8)
            if i==0:pixels[595:606,895:906]=[240,0,0]
            pixels[-1,-1]=i
            frames.append(pixels)
        self.seed(frames)
        brush=self.brush([self.frame_brush(0,[[.5,.5]],.02)])
        _,small,preview=self.run_job({'remove_brush':brush,'preview':True})
        _,large,final=self.run_job({'remove_brush':brush})
        self.assertEqual(preview.shape,(933,1400,3))
        self.assertEqual(final.shape,(1200,1800,3))
        np.testing.assert_allclose(preview[466,700],[70,80,90],atol=3)
        np.testing.assert_array_equal(final[600,900],[70,80,90])
        self.assertEqual(small['remove_brush'],large['remove_brush'])
        self.assertEqual(small['inputs'],large['inputs'])
        a=small['fusion_report']['manual_brush']['per_frame'][0]['source_selected_pixels']/(933*1400)
        b=large['fusion_report']['manual_brush']['per_frame'][0]['source_selected_pixels']/(1200*1800)
        self.assertLess(abs(a-b),b*.15)
        self.assert_sources_unchanged()

    def test_all_covered_background_falls_back_and_all_erased_selection_fails(self):
        self.seed([np.full((40,60,3),50+i,dtype=np.uint8) for i in range(5)])
        brush=self.brush([self.frame_brush(i,[[.5,.5]],.1) for i in range(5)])
        _,recipe,out=self.run_job({'remove_brush':brush})
        self.assertGreater(recipe['fusion_report']['fallback_pixels'],0)
        np.testing.assert_array_equal(out[20,30],self.frames[0][20,30])
        erased=copy.deepcopy(brush)
        for f in erased['frames']:
            f['strokes'].append(dict(mode='erase',radius=.1,points=[[.5,.5]]))
        previous=len(self.lib.rows('SELECT * FROM jobs'))
        with self.assertRaisesRegex(ValueError,'全部擦除'):
            self.composer.submit(dict(ids=self.ids,mode='long',fusion='clean',align=False,
                                      remove_brush=erased,preserve_motion=True))
        self.assertEqual(len(self.lib.rows('SELECT * FROM jobs')),previous)
        self.assertFalse(self.composer.busy.locked())
        self.assert_sources_unchanged()

    def test_conflicting_modes_and_confirmation_fail_before_any_job_is_created(self):
        _,brush=self.moving_scene()
        cases=[{'remove_brush':dict(brush,confirmed=False)},
               {'remove_brush':dict(brush,selection_ids=list(reversed(self.ids)))},
               {'remove_brush':dict(brush,reference_id=self.ids[1])},
               {'remove_brush':brush,'fusion':'smooth'},
               {'remove_brush':brush,'mode':'portrait'},
               {'remove_brush':brush,'protect_roi':[.1,.1,.5,.5]},
               {'remove_brush':brush,'clean_roi':[.1,.1,.5,.5]},
               {'remove_brush':brush,'detail_roi':[.1,.1,.5,.5]},
               {'remove_brush':brush,'shadow_cleanup':True,'remove_people':False}]
        for item in cases:
            args=dict(ids=self.ids,mode='long',fusion='clean',preserve_motion=True)
            args.update(item)
            with self.subTest(item=list(item)):
                with self.assertRaises(ValueError):self.composer.submit(args)
        self.assertEqual(self.lib.rows('SELECT * FROM jobs'),[])
        self.assertFalse(self.composer.busy.locked())


if __name__=='__main__':unittest.main()
