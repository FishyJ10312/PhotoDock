"""Independent generated controls; no real footage or learned accuracy claims."""
import copy,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
from PIL import Image
from attached_shadows import person_foot_support,map_supports,_motion_links,tile_exclusions,AttachedShadowCleanup
from people_motion import PersonExcludedMean
from core import Library
from imaging import Composer


class AttachedShadowIndependentTests(unittest.TestCase):
    def fixture(self,kind='attached'):
        n,h,w=7,256,256;y,x=np.indices((h,w))
        g=(.3+.04*((x//4+y//5)%2)).astype(np.float32)
        truth=np.stack([g,g*.85,g*.7],axis=2)
        pixels=np.repeat(truth[None],n,axis=0);valid=np.ones((n,h,w),bool)
        excluded=np.zeros_like(valid);supports=[]
        for i in range(n):
            left=70+i*10;strong=np.zeros((h,w),bool);strong[80:141,left:left+20]=True
            excluded[i,80:145,left:left+20]=True
            support=person_foot_support(strong,excluded[i],[[left,80,20,61,.9]])
            self.assertEqual(len(support),1);supports.append(support)
            if kind=='attached' and i<2:
                fx,fy=support[0]['foot'];shadow=np.zeros((h,w),np.uint8)
                cv2.circle(shadow,(round(fx+8),round(fy+14)),10,1,-1)
                pixels[i,shadow.astype(bool)]*=.65
            elif kind=='global' and i<2:pixels[i]*=.65
            elif kind=='water':
                wave=(.32+.09*np.sin(x*.24+i*.8)*np.cos(y*.3+i*.6)).astype(np.float32)
                pixels[i]=np.stack([wave,wave*.85,wave*.7],axis=2)
            pixels[i,excluded[i]]=[.9,.03,.04]
        return truth,pixels,valid,excluded,supports

    def test_top_only_known_body_cannot_reenter_component_fallback_as_a_foot(self):
        strong=np.zeros((256,256),bool);strong[30:70,83:97]=True;original=strong.copy()
        box=[80,30,20,100,.9]
        self.assertEqual(person_foot_support(strong,strong,[box]),())
        np.testing.assert_array_equal(strong,original)
        strong[30:130,83:97]=True
        support=person_foot_support(strong,strong,[box])
        self.assertEqual(len(support),1);self.assertGreaterEqual(support[0]['foot'][1],90)

    def test_static_nearby_people_do_not_become_motion_by_swapping_neighbors(self):
        a={'box':(30,30,20,80),'foot':(40,109)}
        b={'box':(70,30,20,80),'foot':(80,109)}
        stationary=[(copy.deepcopy(a),copy.deepcopy(b)) for _ in range(7)]
        self.assertEqual(_motion_links(stationary),{})

    def test_frame_zero_uses_measured_lower_body_support_and_maps_without_clipping(self):
        _,_,_,_,supports=self.fixture()
        self.assertTrue(supports[0]);self.assertIn((0,0),_motion_links(supports))
        original=copy.deepcopy(supports[0]);mapped=map_supports(supports[0],[[1,0,10],[0,1,-2]],(256,256,3))
        self.assertEqual(mapped[0]['foot'],(original[0]['foot'][0]+10,original[0]['foot'][1]-2))
        self.assertEqual(supports[0],original)
        self.assertEqual(map_supports(supports[0],[[1,0,-200],[0,1,0]],(256,256,3)),[])
        with self.assertRaises(ValueError):map_supports(supports[0],[[1,0,np.nan],[0,1,0]],(256,256,3))

    def test_real_clear_samples_support_first_frame_attached_shadow_without_writing_inputs(self):
        _,pixels,valid,excluded,supports=self.fixture();before=pixels.copy();masks=excluded.copy()
        shadow,report=tile_exclusions(pixels,valid,excluded,supports,_motion_links(supports),(0,0,256,256))
        self.assertGreater(int(shadow[0].sum()),0);self.assertGreater(int(shadow[1].sum()),0)
        self.assertFalse(shadow[2:].any());self.assertFalse((shadow&excluded).any())
        self.assertGreater(report['accepted_shadow_samples'],0)
        np.testing.assert_array_equal(pixels,before);np.testing.assert_array_equal(excluded,masks)

    def test_global_dimming_and_changing_water_geometry_keep_their_real_samples(self):
        for kind in ('global','water'):
            with self.subTest(kind=kind):
                _,pixels,valid,excluded,supports=self.fixture(kind)
                shadow,report=tile_exclusions(pixels,valid,excluded,supports,_motion_links(supports),(0,0,256,256))
                self.assertFalse(shadow.any())
                if kind=='global':
                    self.assertGreater(report['raw_dark_samples'],0)
                    self.assertGreater(report['exposure_support_rejections'],0)

    def test_no_clear_background_returns_reference_and_removes_temporary_records(self):
        shape=(64,96,3);first=np.full(shape,.3,np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            stack=PersonExcludedMean(5,shape,shadow_cleanup=True,parent=tmp)
            try:
                for i in range(5):stack.add(i,first+i*.05,np.ones(shape[:2],bool),np.ones(shape[:2],bool),support=())
                result,report=stack.finish(shadow_loader=lambda _:self.fail('no evidence must not reread'))
                np.testing.assert_array_equal(result,first)
                self.assertEqual(report['fallback_pixels'],64*96)
                self.assertEqual(report['attached_shadow_cleanup']['accepted_shadow_samples'],0)
                self.assertFalse(report['inpainting'])
            finally:stack.close()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_short_cached_exclusion_bits_are_rejected_not_silently_zero_padded(self):
        _,pixels,valid,excluded,supports=self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            cleanup=AttachedShadowCleanup(tmp,7,pixels.shape[1:])
            try:
                for i in range(7):cleanup.record(i,valid[i],excluded[i],supports[i])
                def loader(i):
                    if i==6:
                        cache=cleanup.folder/'0-0.npz'
                        with np.load(cache,allow_pickle=False) as stored:contents={key:stored[key].copy() for key in stored.files}
                        contents['excluded']=contents['excluded'][:-1]
                        with cache.open('wb') as stream:np.savez(stream,**contents)
                    return pixels[i].copy(),valid[i].copy()
                with self.assertRaisesRegex(ValueError,'缓存'):
                    cleanup.finish(np.zeros_like(pixels[0]),loader,np.zeros(valid.shape[1:],np.float32),np.zeros(valid.shape[1:],bool))
            finally:cleanup.close()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_reloaded_coverage_change_fails_before_claiming_shadow_cleanup(self):
        _,pixels,valid,excluded,supports=self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            stack=PersonExcludedMean(7,pixels.shape[1:],shadow_cleanup=True,parent=tmp)
            try:
                for i in range(7):stack.add(i,pixels[i],valid[i],excluded[i],support=supports[i])
                def loader(i):
                    changed=valid[i].copy();changed[0,0]=False
                    return pixels[i].copy(),changed
                with self.assertRaisesRegex(ValueError,'有效背景'):stack.finish(shadow_loader=loader)
            finally:stack.close()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_composer_rereads_full_sha_and_cleans_up_if_archive_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'library');instances=[]
            try:
                for i in range(5):
                    rgb=np.full((256,256,3),140,np.uint8);rgb[50:111,30+i*10:50+i*10]=[250,1,1]
                    incoming=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(rgb).save(incoming)
                    lib.enqueue(incoming,incoming.name,'generated shadow SHA control')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                class ControlledMasker:
                    def __init__(self,**options):
                        assert options.get('shadow_support') is True
                        self.index=0;self.last_shadow_support=();self.closed=False;instances.append(self)
                    def set_reference_transform(self,matrix):pass
                    def predict(self,rgb):
                        strong=(rgb[:,:,0]>230)&(rgb[:,:,1]<10)
                        self.last_shadow_support=person_foot_support(strong,strong)
                        self.index+=1
                        if self.index==5:
                            # Only an isolated generated archive is damaged.
                            Path(assets[0]['path']).write_bytes(b'changed generated archive after first pass')
                        return strong
                    def close(self):self.closed=True
                    def recipe(self):return {'generated_semantic_control':True}
                with patch('people_mask.PersonMasker',ControlledMasker):
                    composer=Composer(lib)
                    jid=composer.submit({'ids':[a['id'] for a in assets],'fusion':'clean','remove_people':True,
                                         'preserve_motion':True,'shadow_cleanup':True,'align':False,'format':'png'})
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not composer.busy.locked():break
                        time.sleep(.01)
                self.assertEqual(job['status'],'error',job.get('error'))
                self.assertIn('原片内容已变化',job['error']);self.assertTrue(instances[0].closed)
                self.assertFalse(list((lib.root/'exports').glob('.shadow-*')))
                self.assertFalse(list((lib.root/'exports').iterdir()))
            finally:lib.close()


if __name__=='__main__':unittest.main()
