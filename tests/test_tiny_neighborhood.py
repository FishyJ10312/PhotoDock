"""Generated geometry and controlled real-path regressions, not model accuracy."""
import copy
import unittest
from unittest.mock import patch

import numpy as np

from people_mask import PersonMasker
from small_people import refinement_crop, merge_small_boxes as original_merge
from tiny_neighborhood import (confirmed_seed, native_windows, mapped_boxes,
                               append_neighborhood, MAX_WINDOWS, MAX_LOCAL_BOXES)


class TinyNeighborhoodTests(unittest.TestCase):
    def fixture(self):
        rgb=np.zeros((1024,2048,3),np.uint8)
        excluded=np.zeros(rgb.shape[:2],bool);strong=np.zeros_like(excluded)
        seeds=[[900,500,25,60,.9]]
        return rgb,excluded,strong,seeds

    def test_seed_needs_actual_full_body_semantics_and_original_score(self):
        h,w=1024,2048;box=[900,500,25,60,.4];region=refinement_crop(box,h,w)
        shape=(region[3]-region[1],region[2]-region[0])
        self.assertIsNotNone(confirmed_seed(np.full(shape,.3,np.float32),box,region,h,w))
        for values,candidate in [(np.zeros(shape,np.float32),box),
                (np.full(shape,.2,np.float32),box),
                (np.full(shape,.95,np.float32),box[:4]+[.3999]),
                (np.full(shape,.95,np.float32),box[:3]+[101,.9])]:
            self.assertIsNone(confirmed_seed(values,candidate,region,h,w))
        clipped=(905,500,927,561)
        self.assertIsNone(confirmed_seed(np.ones((61,22),np.float32),box,clipped,h,w))

    def test_invalid_seed_and_probability_cannot_schedule_windows(self):
        box=[900,500,25,60,.9];region=refinement_crop(box,1024,2048)
        shape=(region[3]-region[1],region[2]-region[0])
        for value in (None,np.array(1),np.full(shape,float('nan'),np.float32),
                      np.full(shape,float('inf'),np.float32),np.ones(shape,bool),
                      np.full(shape,1.01,np.float32)):
            self.assertIsNone(confirmed_seed(value,box,region,1024,2048))
        malformed=[None,[True,500,25,60,.9],[-1,500,25,60,.9],
                   [900,500,0,60,.9],[900,500,25,60,float('nan')]]
        self.assertEqual(native_windows(malformed,1024,2048),[])
        self.assertEqual(native_windows([box],True,2048),[])
        self.assertEqual(native_windows([box],1024,False),[])

    def test_density_windows_are_deterministic_bounded_and_deduplicated(self):
        seeds=[[100+x*900,100+y*900,25,60,.9]for y in range(3)for x in range(4)]
        previous=copy.deepcopy(seeds)
        windows=native_windows(seeds,3000,4000)
        self.assertEqual(windows,native_windows(seeds,3000,4000))
        self.assertEqual(len(windows),MAX_WINDOWS);self.assertEqual(len(set(windows)),len(windows))
        self.assertTrue(all(x1-x0==768 and y1-y0==768 for x0,y0,x1,y1 in windows))
        duplicate=native_windows([seeds[0]]*48,3000,4000)
        self.assertEqual(len(duplicate),1);self.assertEqual(seeds,previous)
        self.assertEqual(native_windows([[100,100,30,101,.95]],3000,4000),[])

    def test_mapping_rejects_internal_cuts_and_keeps_actual_confidence(self):
        crop=(200,200,968,968);good=[100,100,25,60,.3]
        bad=[[0,100,25,60,.9],[100,0,25,60,.9],[743,100,25,60,.9],
             [100,708,25,60,.9],[100,100,25,101,.9],[100,100,25,60,.299],
             [100,100,25,60,float('nan')]]
        mapped,limited=mapped_boxes([good]+bad,crop,1500,2000)
        self.assertEqual(mapped,[[300,300,25,60,.3]]);self.assertEqual(limited,0)
        # Touching the source-image edge is permitted; internal crop cuts are not.
        edge,_=mapped_boxes([[0,100,25,60,.9]],(0,0,768,768),1500,2000)
        self.assertEqual(edge,[[0,100,25,60,.9]])

    def test_rejected_boxes_still_use_the_per_window_candidate_limit(self):
        rejected=[[10,10,25,60,.299]]*MAX_LOCAL_BOXES
        mapped,limited=mapped_boxes(rejected+[[100,100,25,60,.99]],(200,200,968,968),1500,2000)
        self.assertEqual(mapped,[]);self.assertEqual(limited,1)

    def test_no_seeds_makes_no_inference_and_preserves_arrays(self):
        rgb,excluded,strong,_=self.fixture();excluded[12,34]=True;strong[9,8]=True
        previous=[a.copy()for a in (rgb,excluded,strong)]
        with patch('tiny_neighborhood.merge_small_boxes')as nms:
            stats,confirmed=append_neighborhood(rgb,excluded,strong,[],lambda _:self.fail('detected'),
                lambda _:self.fail('refined'),context_remaining=8)
        nms.assert_not_called();self.assertEqual(confirmed,[])
        self.assertEqual(stats['window_calls'],stats['refinement_calls'])
        for array,old in zip((rgb,excluded,strong),previous):np.testing.assert_array_equal(array,old)

    def test_confident_boxes_with_empty_semantics_never_fill_background(self):
        rgb,excluded,strong,seeds=self.fixture();calls=[]
        boxes=[[70+i*60,100,20,40,.99]for i in range(10)]
        def probability(image):
            calls.append(image.shape);return np.zeros(image.shape[:2],np.float32)
        stats,confirmed=append_neighborhood(rgb,excluded,strong,seeds,lambda _:boxes,
            probability,context_remaining=8)
        self.assertEqual(len(calls),8);self.assertEqual(stats['refinement_calls'],8)
        self.assertEqual(stats['wide_context_calls'],4)
        self.assertFalse(excluded.any());self.assertFalse(strong.any());self.assertEqual(confirmed,[])

    def test_exhausted_original_wide_budget_still_caps_total_extra_calls(self):
        rgb,excluded,strong,seeds=self.fixture();calls=[]
        boxes=[[70+i*60,100,20,40,.99]for i in range(10)]
        def probability(image):
            calls.append(image.shape);return np.zeros(image.shape[:2],np.float32)
        stats,_=append_neighborhood(rgb,excluded,strong,seeds,lambda _:boxes,
            probability,context_remaining=0)
        self.assertEqual(len(calls),8);self.assertEqual(stats['wide_context_calls'],0)
        self.assertTrue(all(min(shape[:2])<320 for shape in calls))

    def test_real_refinement_only_ors_old_mask_and_strong_semantics(self):
        rgb,excluded,strong,seeds=self.fixture();excluded[12,34]=True;strong[9,8]=True
        old=excluded.copy();oldstrong=strong.copy();imagecopy=rgb.copy()
        stats,confirmed=append_neighborhood(rgb,excluded,strong,seeds,lambda _:[[90,100,20,40,.9]],
            lambda image:np.full(image.shape[:2],.95,np.float32),context_remaining=8)
        self.assertTrue(np.all(excluded[old]));self.assertTrue(np.all(strong[oldstrong]))
        self.assertGreater(stats['added_source_pixels'],0);self.assertEqual(len(confirmed),1)
        self.assertFalse(excluded[900,1900]);self.assertFalse(strong[900,1900])
        np.testing.assert_array_equal(rgb,imagecopy)

    def model(self,enabled=True,shadow=False):
        model=PersonMasker.__new__(PersonMasker);model.enable_detail=enabled
        model.enable_shadow_support=shadow;model.cycle_guard=None;model.reference_transform=None
        model.detail_frames=model.detail_boxes=model.detail_limited=0
        return model

    def test_original_pool_is_not_replaced_and_fine_counts_are_separate(self):
        rgb,_,_,seeds=self.fixture();seed=seeds[0];original=copy.deepcopy(seeds)
        model=self.model();calls=[]
        def detect(image,classes=(0,)):
            calls.append((image.shape,classes))
            if classes!=(0,):return []
            return original if image.shape==rgb.shape else [[90,100,20,40,.9]]
        probability=lambda image:np.zeros(image.shape[:2],np.float32)if image.shape==rgb.shape else np.full(image.shape[:2],.95,np.float32)
        with patch.object(model,'probability',side_effect=probability),patch.object(model,'_detect',side_effect=detect),\
                patch('small_people.detail_windows',return_value=[(0,0,2048,1024)]),\
                patch('small_people.merge_small_boxes',wraps=original_merge)as oldnms:
            result=model.predict(rgb)
        self.assertEqual(oldnms.call_count,1);self.assertEqual(oldnms.call_args.args[0],original)
        self.assertTrue(result[530,912]);self.assertEqual(model.detail_boxes,1)
        self.assertEqual(seeds,original)
        counts=model.recipe()['small_people']['tiny_neighborhood']['counts']
        self.assertEqual(counts['window_calls'],1);self.assertEqual(counts['refinement_calls'],1)
        self.assertEqual(model.recipe()['small_people']['maximum_refinements_per_frame'],48)

    def test_optout_and_low_resolution_do_not_add_detector_work(self):
        for shape,enabled in [((900,1600,3),False),((700,1000,3),True)]:
            model=self.model(enabled);rgb=np.zeros(shape,np.uint8)
            with patch.object(model,'probability',return_value=np.zeros(shape[:2],np.float32))as prob,\
                    patch.object(model,'_detect')as detector:
                model.predict(rgb)
            prob.assert_called_once();detector.assert_not_called()
            self.assertEqual(model.recipe()['small_people']['tiny_neighborhood']['counts'],{})

    def test_shadow_support_uses_final_union_once_without_another_model_call(self):
        rgb,_,_,seeds=self.fixture();model=self.model(shadow=True);prob_calls=[]
        def probability(image):
            prob_calls.append(image.shape)
            return np.zeros(image.shape[:2],np.float32)if image.shape==rgb.shape else np.full(image.shape[:2],.95,np.float32)
        def detect(image,classes=(0,)):
            if classes!=(0,):return []
            return seeds if image.shape==rgb.shape else [[90,100,20,40,.9]]
        with patch.object(model,'probability',side_effect=probability),patch.object(model,'_detect',side_effect=detect),\
                patch('small_people.detail_windows',return_value=[(0,0,2048,1024)]),\
                patch('attached_shadows.person_foot_support',return_value=({'checked':True},))as supports:
            final=model.predict(rgb)
        supports.assert_called_once();core,mask,boxes=supports.call_args.args
        np.testing.assert_array_equal(mask,final);self.assertTrue(core[530,912])
        self.assertEqual(len(boxes),2);self.assertEqual(boxes[0],seeds[0]);self.assertEqual(len(prob_calls),3)
        self.assertEqual(model.last_shadow_support,({'checked':True},))


if __name__=='__main__':unittest.main()
