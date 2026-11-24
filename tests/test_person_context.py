"""Generated geometry and controlled inference regressions, not field accuracy."""
import unittest
from unittest.mock import patch
import numpy as np
from people_mask import PersonMasker
from person_context import (valid_box,valid_crop,body_coverage,
                            person_context_crop,weak_cycle_proposal,
                            best_cycle_match,box_iou)
from small_people import refinement_crop,rider_refinement_crop


class PersonContextTests(unittest.TestCase):
    def model(self,enabled=True):
        model=PersonMasker.__new__(PersonMasker)
        model.enable_detail=enabled
        model.detail_frames=model.detail_boxes=model.detail_limited=0
        return model

    def test_invalid_geometry_never_becomes_an_exclusion(self):
        valid=[350,280,260,200,.55]
        malformed=[None,np.array(1),np.zeros((1,5)),valid[:4],
                   [True,280,260,200,.55],[-1,280,260,200,.55],
                   [350,280,0,200,.55],[350,280,260,200,float('nan')],
                   [350,280,260,200,float('inf')],[350,280,260,200,1.1],
                   [350,280,10**1000,200,.55],[1100,280,260,200,.55]]
        core=np.zeros((900,1200),bool)
        for box in malformed:
            with self.subTest(box=str(box)[:80]):
                self.assertIsNone(valid_box(box,900,1200))
                self.assertFalse(weak_cycle_proposal(core,box))
                self.assertEqual(box_iou(valid,box,900,1200),0)
        self.assertIsNone(valid_box(valid,True,1200))
        self.assertFalse(valid_crop((0,0,100,100),True,1200))
        self.assertFalse(valid_crop((0,0,100.,100),900,1200))
        self.assertIsNone(best_cycle_match(None,(0,0,600,600),valid,core))

    def test_weak_context_is_from_full_body_and_keeps_original_gates(self):
        box=[300,300,30,60,.3];crop=refinement_crop(box,900,1200)
        x0,y0,x1,y1=crop;empty=np.zeros((y1-y0,x1-x0),bool)
        self.assertEqual(body_coverage(empty,box,crop,900,1200),0)
        wider=person_context_crop(box,empty,crop,900,1200)
        self.assertGreaterEqual(min(wider[2]-wider[0],wider[3]-wider[1]),320)
        self.assertIsNone(person_context_crop(box,np.ones_like(empty),crop,900,1200))
        self.assertIsNone(person_context_crop(box[:4]+[.2999],empty,crop,900,1200))
        tall=box[:3]+[101,.9]
        tallcrop=refinement_crop(tall,900,1200)
        self.assertIsNone(person_context_crop(tall,np.zeros((tallcrop[3]-tallcrop[1],tallcrop[2]-tallcrop[0]),bool),tallcrop,900,1200))
        # Do not infer weak full-body coverage from an arbitrary clipped crop.
        clipped=(305,300,330,361)
        self.assertIsNone(body_coverage(np.zeros((61,25),bool),box,clipped,900,1200))
        full=np.zeros((wider[3]-wider[1],wider[2]-wider[0]),bool)
        self.assertIsNone(person_context_crop(box,full,wider,900,1200))

    def cycle_fixture(self):
        core=np.zeros((900,1200),bool);core[180:310,430:490]=True
        proposal=[350,280,260,200,.55]
        crop=rider_refinement_crop(proposal,900,1200)
        local=[proposal[0]-crop[0],proposal[1]-crop[1],260,200,.91]
        return core,proposal,crop,local

    def test_local_match_keeps_actual_confidence_and_does_not_change_inputs(self):
        core,proposal,crop,local=self.cycle_fixture()
        before=core.copy();oldproposal=list(proposal);oldlocal=list(local)
        self.assertTrue(weak_cycle_proposal(core,proposal))
        matched=best_cycle_match([local,local[:4]+[.99]],crop,proposal,core)
        self.assertEqual(matched,[350,280,260,200,.99])
        self.assertEqual(proposal,oldproposal);self.assertEqual(local,oldlocal)
        np.testing.assert_array_equal(core,before)
        self.assertEqual(box_iou(matched,proposal,900,1200),1)
        self.assertIsNone(best_cycle_match([local[:4]+[.599]],crop,proposal,core))
        self.assertIsNone(best_cycle_match([local],crop,proposal,np.zeros_like(core)))

    def test_local_candidate_budget_includes_rejected_boxes(self):
        core,proposal,crop,local=self.cycle_fixture()
        rejected=[local[:4]+[.59] for _ in range(16)]
        self.assertIsNone(best_cycle_match(rejected+[local],crop,proposal,core))
        self.assertEqual(best_cycle_match(rejected[:15]+[local],crop,proposal,core)[4],.91)

    def test_high_overlap_must_not_shift_to_a_neighbouring_parked_vehicle(self):
        core,proposal,crop,local=self.cycle_fixture()
        for axis in (0,1):
            candidate=list(local);candidate[axis]+=proposal[axis+2]*.13
            mapped=[candidate[0]+crop[0],candidate[1]+crop[1],*candidate[2:]]
            self.assertGreater(box_iou(mapped,proposal,900,1200),.5)
            self.assertIsNone(best_cycle_match([candidate],crop,proposal,core))
        # The actual public river recheck has different extents but a nearby
        # centre (about 7.5% / 4.8%), and remains eligible for the original guard.
        river=[2495.23058,1233.49460,319.15189,337.69441,.57545364]
        river_mapped=[2434.02132,1259.11386,393.24124,319.58650,.91995507]
        river_core=np.zeros((2160,3840),bool);river_core[1130:1310,2560:2660]=True
        river_crop=rider_refinement_crop(river,2160,3840)
        river_local=[river_mapped[0]-river_crop[0],river_mapped[1]-river_crop[1],*river_mapped[2:]]
        accepted=best_cycle_match([river_local],river_crop,river,river_core)
        self.assertIsNotNone(accepted);self.assertEqual(accepted[4],river_mapped[4])

    def test_top_bottom_and_side_internal_cuts_are_not_full_vehicle_proofs(self):
        core,proposal,crop,local=self.cycle_fixture()
        for candidate in ([0,local[1],260,200,.99],
                          [local[0],0,260,200,.99],
                          [crop[2]-crop[0]-260,local[1],260,200,.99],
                          [local[0],crop[3]-crop[1]-200,260,200,.99]):
            with self.subTest(candidate=candidate):
                self.assertIsNone(best_cycle_match([candidate],crop,proposal,core))

    def test_context_counts_attempts_and_only_new_source_pixels(self):
        rgb=np.zeros((900,1200,3),np.uint8);original=rgb.copy()
        box=[300,300,30,60,.9];model=self.model();calls=[]
        def probability(image):
            calls.append(image.shape)
            widened=image.shape[:2]==(320,416)
            return np.full(image.shape[:2],.3 if widened else 0.,np.float32)
        # Duplicate refined boxes deliberately exercise overlapping added pixels.
        with patch.object(model,'probability',side_effect=probability),\
                patch.object(model,'_detect',return_value=[]),\
                patch('small_people.detail_windows',return_value=[(0,0,1200,900)]),\
                patch('small_people.merge_small_boxes',return_value=([box,box],0)):
            mask=model.predict(rgb)
        self.assertTrue(mask[350,315]);self.assertFalse(mask[700,700])
        recheck=model.recipe()['small_people']['local_context_recheck']
        self.assertEqual(recheck['person_attempts'],2)
        self.assertEqual(recheck['added_source_pixels'],int(mask.sum()))
        self.assertEqual(recheck['cycle_rechecks'],0)
        self.assertEqual(recheck['maximum_mapped_centre_shift_fraction'],.12)
        self.assertFalse(recheck['trained_by_photodock'])
        self.assertEqual(len(calls),5)
        np.testing.assert_array_equal(rgb,original)

    def test_short_image_keeps_existing_path_and_getattr_recipe_compatibility(self):
        rgb=np.zeros((700,1000,3),np.uint8);prob=np.zeros((700,1000),np.float32)
        prob[50:70,50:70]=.9;model=self.model()
        with patch.object(model,'probability',return_value=prob) as probability,\
                patch.object(model,'_detect') as detector:
            result=model.predict(rgb)
        self.assertTrue(result[60,60]);probability.assert_called_once();detector.assert_not_called()
        recheck=model.recipe()['small_people']['local_context_recheck']
        self.assertEqual(recheck['person_attempts'],0)
        self.assertEqual(recheck['cycle_matches'],[])
        self.assertEqual(model.detail_frames,0)


if __name__=='__main__':unittest.main()
