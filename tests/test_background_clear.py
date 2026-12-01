import json,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer,linear,encode
from clean_background import BackgroundStack
from people_mask import PersonMasker


def fuse(frames,masks,valids=None):
    with tempfile.TemporaryDirectory() as tmp:
        stack=BackgroundStack(tmp,len(frames),frames[0].shape)
        try:
            for i,(f,m) in enumerate(zip(frames,masks)):
                stack.add(i,f,valids[i] if valids is not None else np.ones(f.shape[:2],bool),m)
            return stack.finish()
        finally:stack.close()

class ClearBackgroundTests(unittest.TestCase):
    def test_only_one_clear_observation_recovers_real_texture_for_five_and_thirty_frames(self):
        rng=np.random.default_rng(42301);truth=rng.integers(15,220,(35,43,3),dtype=np.uint8)
        for n in (5,30):
            frames=[linear(truth) for _ in range(n)];masks=[np.zeros(truth.shape[:2],bool) for _ in frames]
            for i in range(n):
                if i==n-2:continue
                frames[i][8:29,4:25]=linear(np.full((21,21,3),[40,10,15],np.uint8));masks[i][8:29,4:25]=True
            original=[f.copy() for f in frames];result,report=fuse(frames,masks)
            np.testing.assert_array_equal(encode(result),truth)
            self.assertEqual(report['single_clear_observation_pixels'],441);self.assertEqual(report['fallback_pixels'],0)
            for a,b in zip(frames,original):np.testing.assert_array_equal(a,b)

    def test_never_invents_unseen_background_and_invalid_geometry_is_not_a_clear_sample(self):
        frames=[np.full((17,21,3),[.1+i*.1,.2,.3],np.float32) for i in range(6)]
        masks=[np.zeros((17,21),bool) for _ in frames];valid=[np.ones((17,21),bool) for _ in frames]
        for m in masks:m[4:9,3:8]=True
        for v in valid[1:]:v[:2]=False
        frames[0][4,3,0]=np.nan
        result,report=fuse(frames,masks,valid)
        self.assertEqual(report['fallback_pixels'],25)
        np.testing.assert_array_equal(result[5:9,3:8],frames[0][5:9,3:8].astype(np.float16).astype(np.float32))
        np.testing.assert_array_equal(result[4,3],frames[1][4,3].astype(np.float16).astype(np.float32))
        np.testing.assert_array_equal(result[:2],frames[0][:2].astype(np.float16).astype(np.float32))
        for v in valid:v[16,20]=False
        with self.assertRaisesRegex(ValueError,'有效采样'):fuse(frames,masks,valid)

    def test_cache_corruption_disk_failure_and_callback_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('clean_background.shutil.disk_usage') as disk:
                disk.return_value.free=0
                with self.assertRaisesRegex(ValueError,'空间'):BackgroundStack(tmp,5,(17,21,3))
            for corrupt in (False,True):
                stack=BackgroundStack(tmp,5,(17,21,3))
                try:
                    for i in range(5):stack.add(i,np.full(stack.shape,.3,np.float32),np.ones((17,21),bool),np.zeros((17,21),bool))
                    if corrupt:
                        p=stack.exclusions[2];p.write_bytes(p.read_bytes()[:-1])
                        with self.assertRaisesRegex(ValueError,'缓存'):stack.finish()
                    else:
                        def fail(_):raise RuntimeError('cancel')
                        with self.assertRaisesRegex(RuntimeError,'cancel'):stack.finish(fail)
                        result,_=stack.finish();self.assertTrue(np.isfinite(result).all())
                finally:stack.close()
                self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_static_details_and_dynamic_unmasked_regions_are_exactly_legacy(self):
        from stacking import TemporalStack
        rng=np.random.default_rng(42317)
        frames=[rng.uniform(.04,.8,(33,29,3)).astype(np.float32) for _ in range(8)]
        masks=[np.zeros((33,29),bool) for _ in frames]
        for i in range(4):masks[i][4:11,6:13]=True
        output,_=fuse(frames,masks)
        with tempfile.TemporaryDirectory() as tmp:
            old=TemporalStack(tmp,len(frames),frames[0].shape)
            try:
                for i,f in enumerate(frames):old.add(i,f,np.ones((33,29),bool))
                baseline,_=old.finish()
            finally:old.close()
        untouched=~np.any(masks,axis=0)
        np.testing.assert_array_equal(output[untouched],baseline[untouched])

    def test_model_missing_or_modified_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.onnx'
            with self.assertRaisesRegex(ValueError,'缺少'):PersonMasker(p)
            p.write_bytes(b'bad-model')
            with self.assertRaisesRegex(ValueError,'校验失败'):PersonMasker(p)

    def test_real_model_runs_in_isolated_process_and_cleans_up(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        def infer():
            model=PersonMasker();folder=Path(model.temp.name);proc=model.process
            try:
                rgb=np.full((80,120,3),128,np.uint8)
                a=model.predict(rgb);b=model.predict(rgb)
                np.testing.assert_array_equal(a,b);self.assertEqual(a.shape,(80,120));self.assertEqual(a.dtype,bool)
                self.assertIsNone(proc.poll())
            finally:model.close()
            self.assertIsNotNone(proc.poll());self.assertFalse(folder.exists())
        with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(infer).result(timeout=30)

    def test_native_worker_exit_and_timeout_do_not_kill_parent_or_leak(self):
        import subprocess
        real_popen=subprocess.Popen
        for script,message in [("print('ready',flush=True);input();raise SystemExit(13)",'异常退出'),("import time;print('ready',flush=True);input();time.sleep(60)",'超时')]:
            with patch('people_mask.subprocess.Popen',side_effect=lambda args,**kw:real_popen([sys.executable,'-u','-c',script],**kw)):
                model=PersonMasker();proc=model.process;folder=Path(model.temp.name);model.timeout=.1
                with self.assertRaisesRegex(ValueError,message):model.predict(np.full((8,8,3),128,np.uint8))
                self.assertIsNotNone(proc.poll());self.assertFalse(folder.exists());model.close()

    def test_composer_local_cleanup_keeps_water_mean_originals_and_failure_releases_job(self):
        rng=np.random.default_rng(42309);truth=rng.integers(50,160,(96,128,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i in range(7):
                    im=truth.copy();im[25:50,10+i*10:18+i*10]=[240,0,0]
                    im[65:]=np.roll(truth[65:],i*4,axis=1)
                    p=lib.root/'inbox'/f'{i}.png';Image.fromarray(im).save(p);lib.enqueue(p,p.name,'generated moving foreground and water control')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid');sha=[digest(a['path']) for a in assets];comp=Composer(lib)
                payload={'ids':[a['id'] for a in assets],'fusion':'clean','align':False,'format':'png','remove_people':True,'clean_roi':[.02,.15,.8,.6],'feather':0}
                for bad in ({'small_people':1},{'small_people':True,'remove_people':False},{'remove_people':1},{'fusion':'smooth'},{'fusion':'deghost'},{'protect_roi':[.2,.2,.4,.4]},{'clean_roi':[0,0,float('nan'),.8]}):
                    with self.assertRaises(ValueError):comp.submit(dict(payload,**bad))
                def render(args):
                    jid=comp.submit(args);deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if row['status'] in ('done','error') and not comp.busy.locked():return row
                        time.sleep(.01)
                    self.fail('composition timed out')
                smooth=render(dict(payload,fusion='smooth',remove_people=False,clean_roi=None));self.assertEqual(smooth['status'],'done',smooth['error']);average=np.array(Image.open(smooth['output']))
                with patch('people_mask.PersonMasker') as mock:
                    mock.return_value.predict.side_effect=lambda rgb:(rgb[:,:,0]>230)&(rgb[:,:,1]<5)
                    mock.return_value.recipe.return_value={'test':'generated mask, not model accuracy'}
                    for feather in (0,.2):
                        row=render(dict(payload,feather=feather));self.assertEqual(row['status'],'done',row['error']);result=np.array(Image.open(row['output']))
                        np.testing.assert_array_equal(result[58:],average[58:]);np.testing.assert_array_equal(result[:14],average[:14]);np.testing.assert_array_equal(result[:,103:],average[:,103:])
                        np.testing.assert_array_equal(result[30:46,22:65],truth[30:46,22:65])
                        recipe=json.loads(Path(row['output']).with_suffix('.json').read_text());self.assertEqual(recipe['clean_roi'],payload['clean_roi']);self.assertTrue(recipe['remove_people'])
                    with patch('clean_background.np.save',side_effect=OSError('disk full')):
                        row=render(payload);self.assertEqual(row['status'],'error');self.assertIn('disk full',row['error'])
                with patch('people_mask.PersonMasker',side_effect=ValueError('model unavailable')):
                    row=render(payload);self.assertEqual(row['status'],'error');self.assertIn('model unavailable',row['error'])
                self.assertFalse(comp.busy.locked());self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
                self.assertEqual([digest(a['path']) for a in assets],sha)
            finally:lib.close()

if __name__=='__main__':unittest.main()
