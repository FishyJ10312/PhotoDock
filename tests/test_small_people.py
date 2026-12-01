import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from people_mask import PersonMasker
from small_people import detector_tensor,decode_boxes,detail_windows,merge_small_boxes,refinement_crop,refinement_mask,scale_aware_base_mask

class SmallPeopleTests(unittest.TestCase):
    def test_decoder_known_anchor_class_and_scale_does_not_mutate_output(self):
        a=np.zeros((1,8400,85),np.float32);i=3*80+2
        a[0,i,:4]=[.5,.5,np.log(2),np.log(4)];a[0,i,4:6]=[.9,.8]
        a[0,100,4:7]=[1.,.5,.9] # other class must not become a person
        copy=a.copy();b=decode_boxes(a,.5)
        self.assertEqual(len(b),1);np.testing.assert_allclose(b[0][:4],[24,24,32,64],atol=1e-5);np.testing.assert_array_equal(a,copy)
        a[0,0,0]=np.nan
        with self.assertRaisesRegex(ValueError,'输出无效'):decode_boxes(a,.5)

    def test_preprocessing_is_rgb_raw_float_letterbox_and_bounded_windows(self):
        rgb=np.zeros((800,1600,3),np.uint8);rgb[:]=[255,30,10];before=rgb.copy();tensor,scale=detector_tensor(rgb)
        self.assertEqual(tensor.shape,(1,3,640,640));self.assertEqual(tensor.dtype,np.float32);self.assertEqual(scale,.4)
        np.testing.assert_array_equal(tensor[0,:,0,0],[255,30,10]);np.testing.assert_array_equal(tensor[0,:,500,0],[114,114,114]);np.testing.assert_array_equal(rgb,before)
        for h,w in [(2160,3840),(4000,2992),(1200,900)]:
            cover=np.zeros((h,w),bool);windows=list(detail_windows(h,w));self.assertEqual(len(windows),9)
            for x0,y0,x1,y1 in windows:cover[y0:y1,x0:x1]=True
            self.assertTrue(cover.all())

    def test_nms_small_scale_gate_and_dense_crowd_limit(self):
        boxes=[[10,20,30,60,.9],[11,20,30,60,.8],[100,100,100,800,.99]]
        b,limited=merge_small_boxes(boxes,2160,3840);self.assertEqual(len(b),1);self.assertEqual(limited,0)
        boxes=[[20+(i%15)*100,20+(i//15)*140,20,60,.9-i*.001] for i in range(60)]
        b,limited=merge_small_boxes(boxes,2160,3840);self.assertEqual(len(b),48);self.assertEqual(limited,12)

    def test_refinement_does_not_turn_detector_rectangle_into_a_mask(self):
        box=[300,300,30,60,.35];crop=refinement_crop(box,900,1200);x0,y0,x1,y1=crop
        p=np.zeros((y1-y0,x1-x0),np.float32);p[:10,:10]=1.;p[315-y0:345-y0,309-x0:321-x0]=.9
        result=refinement_mask(p,box,crop);self.assertTrue(result[330-y0,315-x0]);self.assertFalse(result[:10,:10].any());self.assertFalse(result[305-y0,301-x0])
        self.assertLess(result.sum(),30*60)

    def test_small_margin_releases_real_background_but_keeps_unmatched_large_person(self):
        p=np.zeros((2160,3840),np.float32);p[1000:1100,1000:1040]=1.;p[500:1200,2000:2250]=1.
        old=scale_aware_base_mask(p,[]);new=scale_aware_base_mask(p,[[998,998,44,104,.9]])
        self.assertTrue(old[1050,1060]);self.assertFalse(new[1050,1060]);self.assertTrue(new[1050,1020])
        np.testing.assert_array_equal(old[:,1900:2400],new[:,1900:2400])
        self.assertFalse(new[100,100])

    def test_confirmed_tiny_body_covers_missed_legs_but_empty_semantics_does_not(self):
        box=[300,300,30,60,.8];crop=refinement_crop(box,900,1200);x0,y0,x1,y1=crop
        p=np.zeros((y1-y0,x1-x0),np.float32)
        self.assertFalse(refinement_mask(p,box,crop).any())
        p[310-y0:340-y0,305-x0:325-x0]=.9
        m=refinement_mask(p,box,crop)
        self.assertTrue(m[355-y0,310-x0]);self.assertFalse(m[380-y0,350-x0])

    def test_high_resolution_adds_small_contour_and_keeps_legacy_mask(self):
        model=PersonMasker.__new__(PersonMasker);model.detail_frames=model.detail_boxes=model.detail_limited=0;model.enable_detail=True
        rgb=np.zeros((900,1200,3),np.uint8)
        def probability(im):
            p=np.zeros(im.shape[:2],np.float32)
            if im.shape==rgb.shape:p[100:120,100:120]=1
            else:p[:]=.9
            return p
        # A fixed returned box is isolated from detector/model accuracy here.
        with patch.object(model,'probability',side_effect=probability),patch.object(model,'_detect',return_value=[]),patch('small_people.merge_small_boxes',return_value=([[300,300,30,60,.9]],0)):
            mask=model.predict(rgb)
        self.assertTrue(mask[110,110]);self.assertTrue(mask[330,315]);self.assertFalse(mask[200,200]);self.assertEqual(model.recipe()['small_people']['refined_boxes'],1)

    def test_distant_body_above_old_cutoff_is_refined_without_loosening_large_subject_gate(self):
        boxes=[[300,300,78,186,.88],[800,100,180,470,.95]]
        selected,_=merge_small_boxes(boxes,1080,1920)
        self.assertEqual(selected,[boxes[0]])
        box=boxes[0];crop=refinement_crop(box,1080,1920);x0,y0,x1,y1=crop
        p=np.zeros((y1-y0,x1-x0),np.float32);p[310-y0:405-y0,305-x0:375-x0]=.9
        m=refinement_mask(p,box,crop)
        self.assertTrue(m[479-y0,340-x0])
        weaker=box.copy();weaker[4]=.5
        self.assertFalse(refinement_mask(p,weaker,crop)[479-y0,340-x0])
        self.assertFalse(refinement_mask(p*0,box,crop).any())

    def test_detector_integrity_failure_is_explicit(self):
        model=PersonMasker.__new__(PersonMasker);model.detector_verified=False
        with tempfile.TemporaryDirectory() as tmp,patch('people_mask.MODEL_PATH',Path(tmp)/'person.onnx'):
            with self.assertRaisesRegex(ValueError,'缺少'):model._detect(np.zeros((10,10,3),np.uint8))
            (Path(tmp)/'person-detector-yolox.onnx').write_bytes(b'incorrect')
            with self.assertRaisesRegex(ValueError,'校验失败'):model._detect(np.zeros((10,10,3),np.uint8))

    def test_both_real_models_remain_in_worker_and_cleanup(self):
        model=PersonMasker(small_people=True);proc=model.process;folder=Path(model.temp.name)
        try:
            rgb=np.full((900,1200,3),128,np.uint8);copy=rgb.copy();m=model.predict(rgb)
            self.assertEqual(m.shape,(900,1200));np.testing.assert_array_equal(rgb,copy);self.assertIsNone(proc.poll());self.assertTrue(model.detector_verified)
            self.assertEqual(model.recipe()['small_people']['frames'],1)
        finally:model.close()
        self.assertFalse(folder.exists());self.assertIsNotNone(proc.poll())
