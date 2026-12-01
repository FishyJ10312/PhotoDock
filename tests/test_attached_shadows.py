"""Generated shadow/water controls; these are not real-scene quality claims."""
import json
import io
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from PIL import Image
from attached_shadows import (AttachedShadowCleanup, clean_supports, person_foot_support,
                              map_supports, choose_tiles, tile_exclusions, _motion_links)
from people_motion import PersonExcludedMean
from people_mask import PersonMasker
from imaging import Composer, linear, encode
from core import Library, digest


def scene(*, water=False, flat=False, colored=False, detached=False, global_dim=False, attenuation=.6):
    n,h,w=7,320,720
    yy,xx=np.mgrid[:h,:w]
    luminance=np.full((h,w),.3,np.float32) if flat else np.clip(
        .3+.07*np.sin(xx*.3)+.05*np.sin(yy*.4)+.025*np.sin((xx+yy)*.21),.1,.6).astype(np.float32)
    truth=np.stack([luminance,luminance*.95,luminance*.85],-1)
    truth[175:245,270:285]*=.35  # stationary parked/background object
    frames=[];masks=[];supports=[];shadows=[]
    for i in range(n):
        pixels=truth.copy();fx=180+i*10;fy=220
        person=(xx>=fx-4)&(xx<fx+5)&(yy>=151)&(yy<221)
        shift=38 if detached else 10
        shadow=((xx-fx-shift)**2/16**2+(yy-fy-8)**2/14**2)<=1
        if water:
            wave=.32+.17*np.sin(xx*.2+i*1.3)+.08*np.cos(yy*.33-i*.9)
            pixels[232:260]=np.stack([wave[232:260]*.75,wave[232:260],wave[232:260]*1.1],-1)
        if global_dim:
            if i<3:pixels*=.6
        elif colored:
            pixels[shadow,1]*=.4
        else:
            pixels[shadow]*=attenuation
        pixels[person]=[.9,.01,.01]
        frames.append(pixels);masks.append(person);shadows.append(shadow&~person)
        supports.append([{'box':(fx-4,151,9,70),'foot':(fx,220)}])
    return truth,frames,masks,supports,shadows


def fuse(frames,masks,supports,*,enabled=True,loader=None):
    with tempfile.TemporaryDirectory() as tmp:
        stack=PersonExcludedMean(len(frames),frames[0].shape,shadow_cleanup=enabled,parent=tmp)
        progress=[]
        try:
            for i,(pixels,mask) in enumerate(zip(frames,masks)):
                stack.add(i,pixels,np.ones(mask.shape,bool),mask,support=supports[i])
            callback=loader if loader is not None else lambda i:(frames[i],np.ones(masks[i].shape,bool))
            result,report=stack.finish(progress.append,shadow_loader=callback)
            assert all(a<=b for a,b in zip(progress,progress[1:]))
            return result.copy(),report
        finally:
            stack.close()
            assert not list(Path(tmp).glob('.shadow-*'))


class AttachedShadowsTests(unittest.TestCase):
    def test_rounded_negative_texture_energy_is_inert_without_invalid_arithmetic(self):
        from attached_shadows import _texture_details
        image=np.full((24,24),.3,np.float32)
        real_filter=cv2.boxFilter;calls=[]
        def rounded(value,*args,**kwargs):
            calls.append(1)
            if len(calls)==1:return np.full_like(value,-1e-12)
            if len(calls)==2:return np.full_like(value,1e-4)
            return real_filter(value,*args,**kwargs)
        with patch('attached_shadows.cv2.boxFilter',side_effect=rounded),np.errstate(invalid='raise'):
            details=_texture_details(image,image)
        self.assertFalse(details['magnitude'].any())
        self.assertFalse(details['matched'].any())

    def test_real_sample_exclusion_improves_generated_shadow_without_changing_other_pixels(self):
        truth,frames,masks,supports,known=scene()
        original=[v.copy() for v in frames]
        before,_=fuse(frames,masks,supports,enabled=False)
        after,report=fuse(frames,masks,supports)
        tiles,links,_=choose_tiles(supports,truth.shape)
        added=np.zeros(truth.shape[:2],bool)
        for tile in tiles:
            x0,y0,x1,y1=tile
            extra,_=tile_exclusions(np.stack(frames)[:,y0:y1,x0:x1],
                np.ones((7,y1-y0,x1-x0),bool),np.stack(masks)[:,y0:y1,x0:x1],supports,links,tile)
            added[y0:y1,x0:x1]=extra.any(0)
            self.assertFalse((extra & ~np.stack(known)[:,y0:y1,x0:x1]).any())
        target=np.stack(known).any(0)
        old_error=np.abs(before-truth)[target].mean();new_error=np.abs(after-truth)[target].mean()
        self.assertLess(new_error,old_error*.75)
        self.assertGreater(report['attached_shadow_cleanup']['accepted_shadow_samples'],100)
        np.testing.assert_array_equal(after[~added],before[~added])
        np.testing.assert_array_equal(after[175:245,270:285],before[175:245,270:285])
        self.assertNotIn('outside_person_regions',report)
        self.assertEqual(report['person_excluded_fraction'],round(sum(int(m.sum()) for m in masks)/(7*320*720),6))
        self.assertGreater(report['person_and_shadow_excluded_fraction'],report['person_excluded_fraction'])
        self.assertGreater(report['shadow_excluded_fraction'],0)
        self.assertEqual(report['outside_person_and_confirmed_shadow_regions'],'bit-identical to continuous linear mean')
        for a,b in zip(frames,original):np.testing.assert_array_equal(a,b)

    def test_mild_compressed_shadow_keeps_real_detail_and_pair_budget(self):
        truth,frames,masks,supports,known=scene(attenuation=.8)
        compressed=[]
        for f in frames:
            stream=io.BytesIO();Image.fromarray(encode(f)).save(stream,format='JPEG',quality=91,subsampling=0)
            with Image.open(io.BytesIO(stream.getvalue())) as im:compressed.append(linear(np.asarray(im)))
        before,_=fuse(compressed,masks,supports,enabled=False)
        after,report=fuse(compressed,masks,supports)
        target=np.stack(known).any(0)
        self.assertLess(np.abs(after-truth)[target].mean(),np.abs(before-truth)[target].mean()*.9)
        self.assertGreater(report['attached_shadow_cleanup']['accepted_shadow_samples'],0)
        for tile in report['attached_shadow_cleanup']['tiles']:
            self.assertLessEqual(tile['texture_pair_checks'],7*7)
            self.assertLessEqual(tile['texture_reference_frames'],7)
        # This region is in the candidate tile but was never shaded.
        np.testing.assert_array_equal(after[175:210,270:285],before[175:210,270:285])

    def test_water_in_candidate_tile_preserves_the_actual_time_average(self):
        _,frames,masks,supports,_=scene(water=True)
        before,_=fuse(frames,masks,supports,enabled=False)
        after,_=fuse(frames,masks,supports)
        np.testing.assert_array_equal(after[232:260],before[232:260])
        self.assertGreater(float(np.std(np.stack(frames)[:,240:250])),.04)

    def test_uncertain_flat_color_detached_object_and_global_dimming_keep_original_mean(self):
        for options in ({'flat':True},{'colored':True},{'detached':True},{'global_dim':True}):
            with self.subTest(options=options):
                _,frames,masks,supports,_=scene(**options)
                before,_=fuse(frames,masks,supports,enabled=False)
                after,report=fuse(frames,masks,supports)
                np.testing.assert_array_equal(after,before)
                self.assertEqual(report['attached_shadow_cleanup']['accepted_shadow_samples'],0)

    def test_no_support_never_rereads_or_changes_the_old_fusion(self):
        _,frames,masks,supports,_=scene()
        before,_=fuse(frames,masks,supports,enabled=False)
        def forbidden(_):raise AssertionError('no-foot path must not reread')
        after,report=fuse(frames,masks,[[] for _ in frames],loader=forbidden)
        np.testing.assert_array_equal(after,before)
        self.assertEqual(report['attached_shadow_cleanup']['budget']['tile_count'],0)

    def test_foot_metadata_adds_no_inference_and_never_changes_returned_mask(self):
        rgb=np.zeros((320,720,3),np.uint8);prob=np.zeros(rgb.shape[:2],np.float32)
        prob[100:180,200:220]=.95
        outputs=[]
        for enabled in (False,True):
            model=PersonMasker.__new__(PersonMasker);model.enable_detail=False;model.enable_shadow_support=enabled
            with patch.object(model,'probability',return_value=prob) as probability,patch.object(model,'_detect') as detector:
                outputs.append(model.predict(rgb))
            probability.assert_called_once();detector.assert_not_called()
            self.assertEqual(bool(model.last_shadow_support),enabled)
        np.testing.assert_array_equal(*outputs)
        # Reject a detection whose semantics end at its waist; the component
        # fallback must not relabel that truncated torso as a complete body.
        strong=np.zeros((320,720),bool);strong[100:145,200:220]=True
        self.assertFalse(person_foot_support(strong,strong,[[200,100,20,100,.99]]))

    def test_stationary_neighbours_and_ambiguous_correspondences_are_not_motion(self):
        stationary=[[{'box':(x-5,100,10,100),'foot':(x,199)} for x in (180,220)] for _ in range(7)]
        self.assertEqual(_motion_links(stationary),{})
        one=[[{'box':(175,100,10,100),'foot':(180,199)}],
             [{'box':(170,100,10,100),'foot':(175,199)}, {'box':(180,100,10,100),'foot':(185,199)}]]
        self.assertEqual(_motion_links(one),{})

    def test_budget_cells_are_unique_and_caller_metadata_cannot_mutate_the_record(self):
        _,_,_,supports,_=scene();snapshot=[[{'box':tuple(s['box']),'foot':tuple(s['foot'])} for s in row] for row in supports]
        # Another person in the same grid cell must not create a second tile.
        for i,row in enumerate(supports):row.append({'box':(270+i*2,151,9,70),'foot':(274+i*2,220)})
        tiles,_,budget=choose_tiles(supports,(320,720,3))
        self.assertEqual(len(tiles),len(set(tiles)));self.assertLessEqual(budget['candidate_fraction'],.1)
        for a in tiles:
            for b in tiles:
                if a!=b:self.assertEqual(max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1])),0)
        clean=clean_supports(snapshot[0],(320,720,3));snapshot[0][0]['foot']=(True,220)
        self.assertEqual(clean[0]['foot'],(180.,220.))
        self.assertFalse(clean_supports([{'box':(175,151,9,70),'foot':(float('nan'),220)}],(320,720,3)))
        shifted=map_supports(clean,[[1,0,10],[0,1,5]],(320,720,3))
        self.assertEqual(shifted[0]['foot'],(190.,225.))
        large=[]
        for i in range(30):
            large.append([{'box':(256*a+60+i*12,100,10,100),'foot':(256*a+65+i*12,199)} for a in range(16)])
        many,_,budget=choose_tiles(large,(9000,9000,3))
        self.assertLessEqual(len(many),32);self.assertLessEqual(budget['candidate_fraction'],.1)

    def test_error_stop_cleans_private_cache_and_does_not_publish_a_partial_result(self):
        _,frames,masks,supports,_=scene()
        with tempfile.TemporaryDirectory() as tmp:
            stack=PersonExcludedMean(7,frames[0].shape,shadow_cleanup=True,parent=tmp)
            for i,(f,m) in enumerate(zip(frames,masks)):stack.add(i,f,np.ones(m.shape,bool),m,support=supports[i])
            def interrupted(index):
                if index==2:raise RuntimeError('generated interruption')
                return frames[index],np.ones(masks[index].shape,bool)
            try:
                with self.assertRaisesRegex(RuntimeError,'generated interruption'):stack.finish(shadow_loader=interrupted)
                self.assertTrue(list(Path(tmp).glob('.shadow-*')))
            finally:stack.close()
            self.assertFalse(list(Path(tmp).glob('.shadow-*')))
            with self.assertRaises(ValueError):AttachedShadowCleanup(tmp,5.5,(320,720,3))

    def test_composer_rereads_verified_sources_and_reuses_alignment_without_new_model_calls(self):
        _,frames,masks,supports,_=scene()
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,f in enumerate(frames):
                    source=lib.root/'inbox'/f'generated-{i}.png'
                    Image.fromarray(encode(f)).save(source);lib.enqueue(source,source.name,'generated shadow control')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                before=[digest(a['path']) for a in assets];calls=[]
                class GeneratedMasker:
                    def __init__(self,**options):self.index=0;self.last_shadow_support=();self.options=options
                    def predict(self,rgb):
                        i=self.index;self.index+=1;calls.append(i);self.last_shadow_support=tuple(supports[i]);return masks[i]
                    def set_reference_transform(self,matrix):pass
                    def close(self):pass
                    def recipe(self):return {'generated_masks':True,'training':False}
                def identity(ref,image,**kwargs):
                    return linear(image),np.ones(image.shape[:2],bool),[[1.,0.,0.],[0.,1.,0.]]
                composer=Composer(lib)
                with patch('people_mask.PersonMasker',GeneratedMasker),patch('imaging.align_to',side_effect=identity) as align:
                    jid=composer.submit({'ids':[a['id'] for a in assets],'fusion':'clean','remove_people':True,
                        'preserve_motion':True,'shadow_cleanup':True,'align':True,'format':'png','feather':0})
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not composer.busy.locked():break
                        time.sleep(.01)
                    self.assertEqual(job['status'],'done',job['error'])
                    self.assertEqual(calls,list(range(7)));self.assertEqual(align.call_count,6)
                recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertTrue(recipe['fusion_report']['shadow_cleanup'])
                self.assertGreater(recipe['fusion_report']['attached_shadow_cleanup']['accepted_shadow_samples'],0)
                self.assertEqual([digest(a['path']) for a in assets],before)
                self.assertFalse(list((lib.root/'exports').glob('.shadow-*')))
            finally:lib.close()


if __name__=='__main__':unittest.main()
