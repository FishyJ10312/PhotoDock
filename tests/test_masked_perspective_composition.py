"""Generated moving subjects: real Composer; supplied masks are not model accuracy."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import cv2,numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer,linear,encode
from brush_mask import rasterize_frame
from tests.test_balanced_alignment import fountain_control


def generated_sequence():
    ref,_,_=fountain_control(61357);h,w=ref.shape[:2];K=np.float64([[1000,0,600],[0,1000,400],[0,0,1]])
    frames=[];backgrounds=[];masks=[];truth=[];strokes=[]
    for i,(yaw,pitch) in enumerate(((0,0),(1.1,.8),(-.7,-1.),(.9,-.6),(-1.,.7))):
        base=ref.copy()
        if i:base[400:]=np.random.default_rng(61501+i).integers(0,256,base[400:].shape,np.uint8)
        y,x=np.deg2rad([yaw,pitch]);ry=np.array([[np.cos(y),0,np.sin(y)],[0,1,0],[-np.sin(y),0,np.cos(y)]]);rx=np.array([[1,0,0],[0,np.cos(x),-np.sin(x)],[0,np.sin(x),np.cos(x)]])
        camera=K@rx@ry@np.linalg.inv(K);background=cv2.warpPerspective(base,camera,(w,h),borderMode=cv2.BORDER_REFLECT101)
        mask=np.zeros((h,w),np.uint8);cx=160+i*180;mask[270:510,cx-18:cx+19]=1
        mask=cv2.warpPerspective(mask.astype(np.float32),camera,(w,h))>0
        image=background.copy();image[mask]=[230,20,10]
        points=cv2.perspectiveTransform(np.float64([[cx,yy] for yy in (280,330,380,430,490)])[None],camera)[0]
        strokes.append({'mode':'add','radius':.06,'points':(points/[w,h]).tolist()})
        frames.append(image);backgrounds.append(background);masks.append(mask);truth.append(np.linalg.inv(camera))
    return frames,backgrounds,masks,truth,strokes


class MaskedPerspectiveCompositionTests(unittest.TestCase):
    def run_mode(self,mode,shadows=False):
        frames,backgrounds,masks,truth,strokes=generated_sequence();h,w=frames[0].shape[:2];instances=[]
        class SuppliedMasker:
            def __init__(self,**kwargs):self.index=0;self.last_shadow_support=();self.transforms=[];self.closed=False;instances.append(self)
            def set_reference_transform(self,matrix):self.transforms.append(matrix)
            def predict(self,rgb):
                mask=masks[self.index].copy();self.index+=1;yy,xx=np.nonzero(mask);self.last_shadow_support=({'box':(float(xx.min()),float(yy.min()),float(xx.max()-xx.min()+1),float(yy.max()-yy.min()+1)),'foot':(float(np.median(xx[yy==yy.max()])),float(yy.max()))},);return mask
            def close(self):self.closed=True
            def recipe(self):return {'scope':'generated supplied masks, not neural recognition'}
        with tempfile.TemporaryDirectory() as folder:
            lib=Library(Path(folder)/'data')
            try:
                ids=[];hashes=[]
                for i,pixels in enumerate(frames):
                    path=lib.root/('generated-%d.png'%i);Image.fromarray(pixels).save(path);ids.append('generated-%d'%i);hashes.append(digest(path))
                    lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',(ids[-1],hashes[-1],path.name,str(path),path.stat().st_size,'','','generated supplied subject control','photo','disabled'))
                brush={'version':1,'confirmed':True,'reference_id':ids[0],'selection_ids':ids,'frames':[{'id':aid,'strokes':[stroke]} for aid,stroke in zip(ids,strokes)]}
                params={'ids':ids,'align':True,'fusion':'clean','format':'png','preserve_motion':True,'remove_people':mode=='people','shadow_cleanup':shadows}
                if mode=='brush':params['remove_brush']=brush
                with patch('people_mask.PersonMasker',SuppliedMasker if mode=='people' else lambda **kw:(_ for _ in ()).throw(AssertionError('brush-only must not start a model'))):
                    composer=Composer(lib);jid=composer.submit(params);deadline=time.monotonic()+35
                    while time.monotonic()<deadline:
                        job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if job['status'] in ('done','error') and not composer.busy.locked():break
                        time.sleep(.02)
                self.assertEqual(job['status'],'done',job['error']);recipe=json.loads(Path(job['output']).with_suffix('.json').read_text());actual=np.asarray(Image.open(job['output']).convert('RGB'))
                self.assertGreaterEqual(sum(np.shape(m)==(3,3) for m in recipe['transforms'] if m is not None),3)
                total=np.zeros((h,w,3),np.float32);count=np.zeros((h,w),np.float32)
                for i,(background,matrix) in enumerate(zip(backgrounds,truth)):
                    mask=masks[i] if mode=='people' else rasterize_frame(brush,ids[i],(h,w))
                    excluded=cv2.warpPerspective(mask.astype(np.float32),matrix,(w,h),flags=cv2.INTER_LINEAR)>0
                    valid=cv2.warpPerspective(np.ones((h,w),np.float32),matrix,(w,h),flags=cv2.INTER_LINEAR)>.999
                    pixels=cv2.warpPerspective(linear(background),matrix,(w,h),flags=cv2.INTER_LINEAR);eligible=valid&~excluded
                    total+=pixels*eligible[:,:,None];count+=eligible
                expected=encode(total/np.maximum(count,1)[:,:,None]);region=np.s_[220:560,100:1100]
                self.assertLess(float(np.abs(actual[region].astype(float)-expected[region]).mean()),2.)
                self.assertGreater(float(np.abs(actual[550:700,450:750].astype(float)-frames[0][550:700,450:750]).mean()),10)
                self.assertEqual([digest(lib.root/('generated-%d.png'%i)) for i in range(5)],hashes)
                if instances:self.assertTrue(instances[0].closed)
            finally:lib.close()

    def test_people_masks_use_perspective_without_freezing_dynamic_water(self):self.run_mode('people')
    def test_confirmed_brush_masks_use_perspective_without_starting_recognition(self):self.run_mode('brush')
    def test_shadow_reload_uses_the_same_perspective_as_first_sampling(self):self.run_mode('people',shadows=True)


if __name__=='__main__':unittest.main()
