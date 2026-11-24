"""Binary sample-coverage regression; generated sources, no recognition model."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

import imaging
from core import Library,digest
from brush_mask import validate_brush,rasterize_frame
from detail_fusion import sample_region,DetailRegion


class ExclusionCoverageTests(unittest.TestCase):
    def test_four_signed_subpixel_corners_keep_true_1_over_1024(self):
        source=np.zeros((7,9),bool);source[3,4]=True
        for dx in (-1,1):
            for dy in (-1,1):
                with self.subTest(dx=dx,dy=dy):
                    matrix=np.float64([[1,0,dx/32],[0,1,dy/32]])
                    before=source.copy();mat_before=matrix.copy()
                    actual=imaging.warp_exclusion_mask(source,matrix,(7,9,3))
                    coverage=cv2.warpAffine(source.astype(np.float32),matrix,(9,7),flags=cv2.INTER_LINEAR)
                    self.assertEqual(float(coverage[3+dy,4+dx]),1/1024)
                    self.assertTrue(actual[3+dy,4+dx])
                    self.assertEqual(int(actual.sum()),4)
                    self.assertEqual(int((coverage>.001).sum()),3,'Old sampler loses the real corner')
                    self.assertTrue(np.array_equal(actual,coverage>0))
                    self.assertTrue(np.array_equal(source,before));self.assertTrue(np.array_equal(matrix,mat_before))

    def test_identity_and_none_preserve_zero_and_true_pixels_exactly(self):
        source=np.zeros((23,31),bool);source[0,0]=source[11,16]=source[-1,-1]=True
        identity=np.float64([[1,0,0],[0,1,0]])
        for matrix in (None,identity):
            actual=imaging.warp_exclusion_mask(source,matrix,source.shape)
            self.assertTrue(np.array_equal(actual,source));self.assertEqual(actual.dtype,np.bool_)

    def test_integer_translations_clip_without_wrapping_or_new_border(self):
        source=np.zeros((11,13),bool);source[0,0]=source[4,5]=source[-1,-1]=True
        for dx,dy in ((3,-2),(-3,2),(20,0),(0,-20)):
            expected=np.zeros_like(source)
            for y,x in zip(*np.where(source)):
                if 0<=y+dy<11 and 0<=x+dx<13:expected[y+dy,x+dx]=True
            actual=imaging.warp_exclusion_mask(source,np.float64([[1,0,dx],[0,1,dy]]),source.shape)
            self.assertTrue(np.array_equal(actual,expected))

    def test_empty_mask_stays_empty_at_requested_reference_grid(self):
        source=np.zeros((11,13),bool)
        actual=imaging.warp_exclusion_mask(source,np.float64([[1,0,.03125],[0,1,-.03125]]),(17,19,3))
        self.assertEqual(actual.shape,(17,19));self.assertFalse(actual.any())

    def test_one_pixel_wheel_ring_has_no_positive_coverage_holes(self):
        source=np.zeros((81,97),np.uint8);cv2.circle(source,(49,40),23,1,1);source=source.astype(bool)
        matrix=np.float64([[1,0,1/32],[0,1,1/32]])
        coverage=cv2.warpAffine(source.astype(np.float32),matrix,(97,81),flags=cv2.INTER_LINEAR)
        actual=imaging.warp_exclusion_mask(source,matrix,source.shape)
        self.assertTrue(np.array_equal(actual,coverage>0))
        self.assertGreater(int((actual&~(coverage>.001)).sum()),0)
        self.assertFalse(actual[0].any());self.assertFalse(actual[-1].any())

    def test_soft_probabilities_and_invalid_geometry_are_not_reinterpreted(self):
        source=np.zeros((7,9),bool)
        with self.assertRaises(ValueError):imaging.warp_exclusion_mask(np.full((7,9),.01,np.float32),None,source.shape)
        # A finite identity homography is now supported; a singular one is not.
        for matrix in (np.zeros((3,3)),np.float64([[1,0,float('nan')],[0,1,0]])):
            with self.assertRaises(ValueError):imaging.warp_exclusion_mask(source,matrix,source.shape)
        with self.assertRaises(ValueError):imaging.warp_exclusion_mask(source,None,(8,9))


class ComposerCoverageTests(unittest.TestCase):
    def _compose(self,dx,dy,mode):
        with tempfile.TemporaryDirectory(prefix='photodock-binary-coverage-generated-') as tmp:
            lib=Library(Path(tmp)/'data');h,w=100,160;source_y,source_x=40,60
            try:
                paths=[];originals=[]
                for index in range(5):
                    rgb=np.zeros((h,w,3),np.uint8)
                    rgb[10:20,130:145]=[40,80,120]
                    rgb[80:90,120:140]=[10+index*20,40+index*17,100+index*21]
                    if index==1:rgb[source_y,source_x]=255
                    p=lib.root/'inbox'/f'coverage-{index}.png';Image.fromarray(rgb).save(p)
                    paths.append(p);originals.append(rgb);lib.enqueue(p,p.name,'generated exclusion coverage')
                lib.pending.join();ids=[r['id'] for r in lib.rows('SELECT id FROM assets ORDER BY rowid')]
                self.assertEqual(len(ids),5)
                originals_sha={r['path']:digest(r['path']) for r in lib.rows('SELECT path FROM assets')}
                settings_sha=digest(lib.config_path)
                seed={'version':1,'confirmed':True,'reference_id':ids[0],'selection_ids':ids,
                    'frames':[{'id':ids[1],'strokes':[{'mode':'add','radius':.0005,
                    'points':[[source_x/w,source_y/h]]}]}]}
                brush=validate_brush(seed,ids);native=rasterize_frame(brush,ids[1],(h,w))
                self.assertEqual(int(native.sum()),1,'Generated brush covers precisely one true source pixel')
                matrix=np.float64([[1,0,dx/32],[0,1,dy/32]])
                def align(reference,rgb,**kwargs):
                    if kwargs.get('diagnostics') is not None:kwargs['diagnostics']['method']='generated fixed affine coverage control'
                    pixels=imaging.linear(rgb)
                    warped=cv2.warpAffine(pixels,matrix,(w,h),flags=cv2.INTER_LINEAR)
                    valid=cv2.warpAffine(np.ones((h,w),np.float32),matrix,(w,h),flags=cv2.INTER_LINEAR)>.999
                    return warped,valid,matrix.tolist()
                class BinaryMasker:
                    def __init__(self,**kwargs):pass
                    def set_reference_transform(self,m):pass
                    def predict(self,rgb):return np.all(rgb==255,axis=2)
                    def recipe(self):return {'test_binary_output_stub':True,'model_inference':False}
                    def close(self):pass
                params={'ids':ids,'mode':'long','fusion':'clean','align':True,'preserve_motion':True,
                    'shadow_cleanup':False,'format':'png'}
                if mode in ('manual','union'):params['remove_brush']=seed
                if mode in ('binary_model','union'):params['remove_people']=True
                composer=imaging.Composer(lib)
                with patch.object(imaging,'align_to',side_effect=align),patch('people_mask.PersonMasker',BinaryMasker):
                    jid=composer.submit(params);deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if row['status'] in ('done','error') and not composer.busy.locked():break
                        time.sleep(.01)
                self.assertEqual(row['status'],'done',row['error'])
                out=Path(row['output']);result=np.asarray(Image.open(out).convert('RGB'))
                recipe=json.loads(out.with_suffix('.json').read_text())
                # This is a real positive RGB contribution: source1's diagonal
                # 1/1024 weight reaches this black sample under the same matrix.
                px,py=source_x+dx,source_y+dy
                warped=cv2.warpAffine(imaging.linear(originals[1]),matrix,(w,h),flags=cv2.INTER_LINEAR)
                self.assertEqual(float(warped[py,px,0]),1/1024)
                old_leak=imaging.encode(np.full((1,1,3),1/(1024*5),np.float32))[0,0]
                self.assertTrue(np.array_equal(old_leak,[1,1,1]))
                self.assertTrue(np.array_equal(result[py,px],[0,0,0]),
                    f'{mode}: selected 1/1024 source RGB leaked into measured background mean')
                expected=imaging.linear(originals[0]).copy();count=np.ones((h,w),np.float32)
                for rgb in originals[1:]:
                    pixels,valid,_=align(originals[0],rgb)
                    expected+=np.where(valid[...,None],pixels,0);count+=valid
                expected=imaging.encode(expected/count[...,None])
                for ys,xs in ((slice(10,20),slice(130,145)),(slice(80,90),slice(120,140))):
                    self.assertTrue(np.array_equal(result[ys,xs],expected[ys,xs]),'Unselected background/water temporal mean changed')
                self.assertEqual(recipe['input_resampling'],'linear_area_v1')
                self.assertEqual(recipe['fusion_report']['exclusion_sampling'],'linear_positive_coverage_v1')
                if mode in ('manual','union'):
                    r=next(x for x in recipe['fusion_report']['manual_brush']['per_frame'] if x['id']==ids[1])
                    self.assertEqual(r['source_selected_pixels'],1);self.assertEqual(r['aligned_selected_pixels'],4)
                self.assertEqual(digest(lib.config_path),settings_sha)
                self.assertTrue(all(digest(p)==v for p,v in originals_sha.items()))
            finally:lib.close()

    def test_actual_composer_manual_strokes_four_signed_fractional_shifts(self):
        for dx in (-1,1):
            for dy in (-1,1):
                with self.subTest(dx=dx,dy=dy):self._compose(dx,dy,'manual')

    def test_actual_composer_binary_detector_output_same_coverage(self):
        self._compose(1,1,'binary_model')

    def test_actual_composer_union_does_not_reintroduce_tiny_contribution(self):
        self._compose(-1,1,'union')


class DetailCoverageTests(unittest.TestCase):
    def test_local_bounds_four_signed_corners_exclude_actual_positive_RGB(self):
        h,w=79,101;y,x=41,53;bounds=(20,15,80,70)
        raw=np.zeros((h,w,3),np.uint8);raw[y,x]=255
        mask=np.zeros((h,w),bool);mask[y,x]=True
        before=raw.copy();mask_before=mask.copy()
        for dx in (-1,1):
            for dy in (-1,1):
                matrix=np.float64([[1,0,dx/32],[0,1,dy/32]]);matrix_before=matrix.copy()
                pixels,valid,excluded=sample_region(raw,mask,matrix,bounds)
                px=x-bounds[0]+dx;py=y-bounds[1]+dy
                self.assertEqual(float(pixels[py,px,0]),1/1024)
                self.assertTrue(valid[py,px]);self.assertTrue(excluded[py,px])
                self.assertEqual(int(excluded.sum()),4)
                self.assertTrue(np.array_equal(matrix,matrix_before))
        self.assertTrue(np.array_equal(raw,before));self.assertTrue(np.array_equal(mask,mask_before))

    def test_local_five_real_samples_do_not_leak_selected_diagonal(self):
        h,w=79,101;y,x=41,53;bounds=(20,15,80,70)
        frames=[];masks=[];sum_pixels=None;counts=None
        for i in range(5):
            rgb=np.zeros((h,w,3),np.uint8);rgb[50:60,65:75]=[20+i*17,80+i*11,120+i*13]
            selected=np.zeros((h,w),bool)
            if i==1:rgb[y,x]=255;selected[y,x]=True
            frames.append(rgb);masks.append(selected)
        stream=DetailRegion((h,w,3),bounds,0,5)
        try:
            for i,(rgb,mask) in enumerate(zip(frames,masks)):
                matrix=np.float64([[1,0,1/32 if i else 0],[0,1,1/32 if i else 0]])
                pixels,valid,excluded=sample_region(rgb,mask,matrix,bounds)
                stream.add(i,pixels,valid,excluded,matrix,{'generated':True})
                if sum_pixels is None:sum_pixels=np.zeros_like(pixels);counts=np.zeros(valid.shape,np.float32)
                sum_pixels+=np.where(valid[...,None],pixels,0);counts+=valid
            global_pixels=np.zeros((h,w,3),np.float32);report=stream.finish(global_pixels)
            self.assertTrue(np.array_equal(global_pixels[y+1,x+1],[0,0,0]))
            expected=imaging.encode(sum_pixels/counts[...,None])
            actual=imaging.encode(global_pixels)
            self.assertTrue(np.array_equal(actual[50:60,65:75],expected[50-bounds[1]:60-bounds[1],65-bounds[0]:75-bounds[0]]))
            self.assertEqual(report['minimum_nonexcluded_observations'],3)
        finally:stream.close()


if __name__=='__main__':unittest.main()
