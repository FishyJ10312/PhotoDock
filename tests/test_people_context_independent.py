"""Independent generated controls; no claims about learned model accuracy.

Calls production predict()/geometry/parking code with controlled infer outputs.
No model workers, private material or hardware are used by this regression.
"""
import unittest
from unittest.mock import patch
import numpy as np
from people_mask import PersonMasker
from rider_guard import ParkedCycleGuard
from small_people import refinement_crop,refinement_mask,scale_aware_base_mask,rider_refinement_crop


class RecordingGuard(ParkedCycleGuard):
    def filter(self,core,boxes,transform,**kwargs):
        self.received=[list(box) for box in boxes]
        return super().filter(core,boxes,transform,**kwargs)


class PeopleContextIndependentTests(unittest.TestCase):
    def model(self,enabled=True,guard=None):
        model=PersonMasker.__new__(PersonMasker)
        model.detail_frames=model.detail_boxes=model.detail_limited=0
        model.enable_detail=enabled;model.cycle_guard=guard
        model.reference_transform=None
        return model

    def person_predict(self,boxes,base=None,old_probability=0.,context_probability=0.,enabled=True):
        rgb=np.arange(900*1200*3,dtype=np.uint8).reshape(900,1200,3)
        original=rgb.copy();base=np.zeros(rgb.shape[:2],np.float32) if base is None else base
        probability_calls=[]
        def probability(image):
            probability_calls.append(image.shape)
            if image.shape==rgb.shape:return base.copy()
            extra=min(image.shape[:2])>=320
            return np.full(image.shape[:2],context_probability if extra else old_probability,np.float32)
        model=self.model(enabled=enabled)
        with patch.object(model,'probability',side_effect=probability),\
                patch.object(model,'_detect',return_value=[]) as detector,\
                patch('small_people.detail_windows',return_value=[(0,0,1200,900)]),\
                patch('small_people.merge_small_boxes',return_value=(boxes,0)):
            result=model.predict(rgb)
        np.testing.assert_array_equal(rgb,original)
        return result,model,probability_calls,detector.call_count

    def cycle_predict(self,full_boxes,local_boxes,*,human=True,guard=None,base_core=None):
        rgb=np.arange(900*1200*3,dtype=np.uint8).reshape(900,1200,3);original=rgb.copy()
        base=np.zeros(rgb.shape[:2],np.float32)
        if base_core is not None:base[base_core]=.95
        elif human:base[180:310,430:490]=.95
        calls=[]
        def detector(image,classes=(0,)):
            if classes==(0,):return []
            calls.append(image.shape)
            return full_boxes if image.shape==rgb.shape else local_boxes
        model=self.model(guard=guard)
        with patch.object(model,'probability',side_effect=lambda image:base.copy() if image.shape==rgb.shape else np.zeros(image.shape[:2],np.float32)),\
                patch.object(model,'_detect',side_effect=detector),\
                patch('small_people.detail_windows',return_value=[(0,0,1200,900)]):
            result=model.predict(rgb)
        np.testing.assert_array_equal(rgb,original)
        return result,model,calls

    def test_added_context_only_unions_old_mask_and_preserves_unrelated_semantics(self):
        box=[300,300,30,60,.9];base=np.zeros((900,1200),np.float32);base[50:90,50:90]=.9
        before=base.copy();crop=refinement_crop(box,900,1200);x0,y0,x1,y1=crop
        expected=scale_aware_base_mask(base,[box])
        expected[y0:y1,x0:x1]|=refinement_mask(np.zeros((y1-y0,x1-x0),np.float32),box,crop)
        result,_,calls,_=self.person_predict([box],base,context_probability=.9)
        self.assertTrue(np.all(result[expected]));self.assertTrue(result[350,315])
        self.assertFalse(result[500,800]);self.assertEqual(len(calls),3)
        np.testing.assert_array_equal(base,before)

    def test_empty_context_semantics_never_turns_a_detection_into_a_body(self):
        result,_,calls,_=self.person_predict([[300,300,30,60,.99]])
        self.assertFalse(result.any());self.assertEqual(len(calls),3)

    def test_person_budget_counts_failed_attempts_and_skips_covered_or_taller_bodies(self):
        boxes=[[200+(i%6)*130,250+(i//6)*250,30,60,.9] for i in range(12)]
        result,_,calls,_=self.person_predict(boxes)
        self.assertFalse(result.any())
        self.assertEqual(len(calls),1+len(boxes)+8)
        for box,old in [([300,300,30,60,.9],.9),([300,300,30,101,.9],0.)]:
            with self.subTest(box=box,old=old):
                _,_,calls,_=self.person_predict([box],old_probability=old,context_probability=.9)
                self.assertEqual(len(calls),2)

    def test_default_opt_out_uses_only_original_probability_no_detail_inference(self):
        base=np.zeros((900,1200),np.float32);base[300:340,300:340]=.9
        result,model,calls,detector_calls=self.person_predict([[300,300,30,60,.9]],base,context_probability=.9,enabled=False)
        np.testing.assert_array_equal(result,scale_aware_base_mask(base,[]))
        self.assertEqual(len(calls),1);self.assertEqual(detector_calls,0)
        self.assertEqual(model.detail_frames,0)

    def test_weak_cycle_requires_real_local_score_then_original_parking_filter(self):
        box=[350,280,260,200,.55];crop=rider_refinement_crop(box,900,1200)
        local=[350-crop[0],280-crop[1],260,200,.91];guard=RecordingGuard()
        result,model,calls=self.cycle_predict([box],[local],guard=guard)
        self.assertEqual(len(calls),2);self.assertTrue(result[460,370])
        self.assertEqual(guard.received,[[350,280,260,200,.91]])
        self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],1)
        # A reference parked cycle still defeats a subsequently rechecked box.
        guard=RecordingGuard();guard.filter(np.zeros((900,1200),bool),[[350,280,260,200,.9]],None)
        result,model,calls=self.cycle_predict([box],[local],guard=guard)
        self.assertFalse(result[460,370]);self.assertEqual(guard.blocked,1)
        self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],0)

    def test_weak_cycle_rejects_low_actual_score_nonmatch_cut_and_no_human(self):
        box=[350,280,260,200,.55];crop=rider_refinement_crop(box,900,1200)
        x,y=350-crop[0],280-crop[1]
        variants={'low_score':[x,y,260,200,.599],
                  'different_vehicle':[x,y-80,260,200,.99],
                  'internal_left_cut':[0,y,260,200,.99],
                  'internal_right_cut':[crop[2]-crop[0]-260,y,260,200,.99]}
        for name,local in variants.items():
            with self.subTest(name=name):
                result,model,calls=self.cycle_predict([box],[local])
                self.assertEqual(len(calls),2);self.assertFalse(result[460,370])
                self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],0)
        result,model,calls=self.cycle_predict([box],[[x,y,260,200,.99]],human=False)
        self.assertEqual(len(calls),1);self.assertFalse(result.any())
        # The original proposal has genuine geometry, but a matching shifted
        # local box must be rejected if ITS upper centre has no strong person.
        local=[400-crop[0],280-crop[1],240,200,.99]
        result,model,calls=self.cycle_predict([box],[local],base_core=(slice(180,310),slice(390,415)))
        self.assertEqual(len(calls),2);self.assertFalse(result[460,370])
        self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],0)

    def test_cycle_failed_attempt_budget_and_first_sixteen_are_real_limits(self):
        rgb=np.zeros((900,1200,3),np.uint8);base=np.ones((900,1200),np.float32)
        eligible=[[350,280,260,200,.55] for _ in range(16)]
        for full_boxes,expected_local in [(eligible,4),([[350,280,260,200,.49]]*16+eligible[:1],0)]:
            model=self.model();cycle_calls=[]
            def detect(image,classes=(0,)):
                if classes==(0,):return []
                cycle_calls.append(image.shape)
                return full_boxes if image.shape==rgb.shape else []
            with patch.object(model,'probability',side_effect=lambda image:base.copy() if image.shape==rgb.shape else np.zeros(image.shape[:2],np.float32)),\
                    patch.object(model,'_detect',side_effect=detect),\
                    patch('small_people.detail_windows',return_value=[(0,0,1200,900)]):
                model.predict(rgb)
            self.assertEqual(len(cycle_calls),1+expected_local)

    def test_image_border_is_allowed_when_only_internal_crop_cuts_are_rejected(self):
        rgb=np.zeros((900,1200,3),np.uint8);base=np.zeros((900,1200),np.float32);base[180:310,80:140]=.95
        box=[10,280,260,200,.55];crop=rider_refinement_crop(box,900,1200)
        self.assertEqual(crop[0],0)
        local=[0,280-crop[1],260,200,.91];guard=RecordingGuard();model=self.model(guard=guard)
        def detect(image,classes=(0,)):
            if classes==(0,):return []
            return [box] if image.shape==rgb.shape else [local]
        with patch.object(model,'probability',side_effect=lambda image:base.copy() if image.shape==rgb.shape else np.zeros(image.shape[:2],np.float32)),\
                patch.object(model,'_detect',side_effect=detect),\
                patch('small_people.detail_windows',return_value=[(0,0,1200,900)]):
            result=model.predict(rgb)
        self.assertTrue(result[460,20]);self.assertEqual(guard.received[0][4],.91)

    def test_high_iou_local_cycle_cannot_drift_to_a_neighboring_footprint(self):
        box=[350,280,260,200,.55];crop=rider_refinement_crop(box,900,1200)
        for fraction,accepted in [(.13,False),(.11,True)]:
            with self.subTest(fraction=fraction):
                shifted_x=box[0]+box[2]*fraction
                local=[shifted_x-crop[0],box[1]-crop[1],260,200,.91]
                result,model,calls=self.cycle_predict([box],[local])
                self.assertEqual(len(calls),2)
                # Both candidates have >.75 IoU, remain inside the crop, and
                # have strong-human geometry. Only the centre guard differs.
                self.assertEqual(bool(result[460,400]),accepted)
                self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],int(accepted))


if __name__=='__main__':unittest.main()
