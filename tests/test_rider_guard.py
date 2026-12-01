import unittest,tempfile,time,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from rider_guard import ParkedCycleGuard
from small_people import rider_refinement_crop
from people_mask import PersonMasker
from core import Library,digest
from imaging import Composer,linear

class RiderGuardTests(unittest.TestCase):
    def setUp(self):
        self.box=[350,280,260,200,.9];self.blank=np.zeros((900,1200),bool)
        self.core=self.blank.copy();self.core[180:310,430:490]=True

    def test_reference_unridden_cycle_survives_passing_person(self):
        guard=ParkedCycleGuard();self.assertEqual(guard.filter(self.blank,[self.box],None),[])
        self.assertEqual(guard.filter(self.core,[self.box],None),[])
        self.assertEqual(guard.recipe()['blocked_vehicle_extensions'],1)
        self.assertEqual(guard.recipe()['reference_candidates'],1)

    def test_weaker_reference_is_protected_only_if_unoccupied(self):
        weak=self.box[:4]+[.55]
        guard=ParkedCycleGuard();guard.filter(self.blank,[weak],None)
        self.assertEqual(guard.filter(self.core,[self.box],None),[])
        guard=ParkedCycleGuard();guard.filter(self.core,[weak],None)
        self.assertEqual(guard.filter(self.core,[self.box],None),[self.box])

    def test_camera_translation_is_not_vehicle_motion_but_departure_is(self):
        guard=ParkedCycleGuard();guard.filter(self.blank,[self.box],None)
        shifted=[430,310,260,200,.9];p=np.zeros_like(self.core);p[210:340,510:570]=True
        self.assertEqual(guard.filter(p,[shifted],[[1,0,-80],[0,1,-30]]),[])
        self.assertEqual(guard.filter(p,[shifted],None),[shifted])

    def test_already_ridden_reference_and_new_arrival_remain_removable(self):
        guard=ParkedCycleGuard();self.assertEqual(guard.filter(self.core,[self.box],None),[self.box])
        self.assertEqual(guard.filter(self.core,[self.box],None),[self.box])
        guard=ParkedCycleGuard();guard.filter(self.blank,[],None)
        self.assertEqual(guard.filter(self.core,[self.box],None),[self.box])
        with self.assertRaises(ValueError):guard.filter(self.core,[self.box],[[1,0,float('nan')],[0,1,0]])

    def test_confirmed_rider_local_contour_recovers_arm_outside_vehicle(self):
        model=PersonMasker.__new__(PersonMasker);model.detail_frames=model.detail_boxes=model.detail_limited=0;model.enable_detail=True
        rgb=np.zeros((900,1200,3),np.uint8);p=self.core.astype(np.float32)*.95
        crop=rider_refinement_crop(self.box,900,1200);x0,y0,x1,y1=crop
        def probability(im):
            if im.shape==rgb.shape:return p
            local=np.zeros(im.shape[:2],np.float32);local[200-y0:225-y0,375-x0:405-x0]=.9;return local
        with patch.object(model,'probability',side_effect=probability),patch.object(model,'_detect',side_effect=lambda im,classes=(0,):[self.box] if classes==(1,3) else []):
            mask=model.predict(rgb)
        self.assertTrue(mask[210,385]);self.assertFalse(mask[600:800].any());self.assertEqual(model.recipe()['small_people']['rider_vehicles']['local_rider_refinements'],1)

    def test_composer_supplies_geometry_before_masking_and_preserves_rgb_originals(self):
        instances=[]
        class FakeMasker:
            def __init__(self,**kwargs):self.index=0;self.transform=None;self.closed=False;instances.append(self)
            def set_reference_transform(self,mat):self.transform=mat
            def predict(self,rgb):
                assert rgb.dtype==np.uint8
                if self.index:assert self.transform==[[1.,0.,2.],[0.,1.,-1.]]
                self.index+=1;return np.zeros(rgb.shape[:2],bool)
            def recipe(self):return {'generated_control':True}
            def close(self):self.closed=True
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i in range(5):
                    p=lib.root/'inbox'/f'{i}.png';Image.fromarray(np.full((96,128,3),90+i,np.uint8)).save(p);lib.enqueue(p,p.name,'generated geometry control')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');hashes=[digest(a['path']) for a in assets]
                with patch('people_mask.PersonMasker',FakeMasker),patch('imaging.align_to',side_effect=lambda ref,rgb,**kw:(linear(rgb),np.ones(rgb.shape[:2],bool),[[1.,0.,2.],[0.,1.,-1.]])):
                    comp=Composer(lib);jid=comp.submit(dict(ids=[a['id'] for a in assets],fusion='clean',remove_people=True,small_people=True,preserve_motion=True,format='png',align=True));deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not comp.busy.locked():break
                        time.sleep(.01)
                self.assertEqual(job['status'],'done',job['error']);self.assertEqual(instances[0].index,5);self.assertTrue(instances[0].closed)
                self.assertEqual(hashes,[digest(a['path']) for a in assets])
            finally:lib.close()
