import copy
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'research'))
from evidence_review import run_review, ReviewError


class EvidenceReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='photodock-evidence-test-')
        self.root = Path(self.tmp.name); inputs = self.root/'inputs'; inputs.mkdir()
        self.workspace = self.root/'review'
        n,h,w=8,40,80; rng=np.random.default_rng(611)
        bg=rng.integers(20,60,(h,w,3),dtype=np.uint8)
        rgb=np.stack([bg.copy() for _ in range(n)])
        selected=np.zeros((n,h,w),bool)
        for i in range(n):
            x=5+4*i;rgb[i,12:26,x:x+12]=np.arange(12)[None,:,None]*6+130
            selected[i,12:26,x:x+12]=True
            rgb[i,2:6,60:64]=[40+9*i,60+3*i,190-7*i]
        selected[3,16:20,21:23]=False
        proposals=np.zeros_like(selected);proposals[:,2:6,60:64]=True
        self.manifest={'version':1,'selection':{'ids':[f'f{i}' for i in range(n)],'reference_id':'f3'},
            'sources':[{'id':f'f{i}','sha256':hashlib.sha256(rgb[i].tobytes()).hexdigest()} for i in range(n)],
            'geometry':{'canvas_shape':[h,w],'roi':[0,0,w,h],'binding_sha256':'a'*64},
            'selection_state':'research-unconfirmed','arrays':{},'flow_pairs':[]}
        for name,arr in [('rgb',rgb),('selected',selected),('proposals',proposals)]:
            self.add_array(name,arr)
        for i in range(n-1):
            f=np.zeros((h,w,2),np.float32);f[...,0]=4
            p=inputs/f'flow-{i}.npz';np.savez(p,forward=f,backward=-f)
            self.manifest['flow_pairs'].append(self.descriptor(p))
        self.originals={p:self.sha(p) for p in inputs.iterdir()}

    def tearDown(self):self.tmp.cleanup()
    def sha(self,p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    def descriptor(self,p):return {'path':str(p),'sha256':self.sha(p)}
    def add_array(self,name,arr):
        p=self.root/'inputs'/(name+'.npy');np.save(p,arr)
        self.manifest['arrays'][name]=self.descriptor(p)
    def run_job(self,**kwargs):return run_review(self.manifest,self.workspace,**kwargs)
    def unchanged(self):
        for p,sha in self.originals.items():self.assertEqual(self.sha(p),sha)

    def test_whole_missing_region_recovered_and_water_suggestion_rejected(self):
        result=self.run_job();report=json.loads(Path(result['report_path']).read_text())
        extra=np.load(Path(result['report_path']).parent/'extra.npy')
        self.assertTrue(extra[3,16:20,21:23].all())
        self.assertFalse(extra[:,2:6,60:64].any())
        self.assertFalse(report['automatic_application_permitted']);self.assertFalse(report['quality_accepted'])
        self.assertTrue(report['review_required']);self.unchanged()

    def test_order_main_and_unconfirmed_state_are_frozen(self):
        report=json.loads(Path(self.run_job()['report_path']).read_text())
        self.assertEqual(report['selection'],self.manifest['selection'])
        self.assertEqual(report['selection_state'],'research-unconfirmed')
        self.assertEqual([r['id'] for r in report['frames']],self.manifest['selection']['ids'])

    def test_manual_protection_rejects_the_whole_addition(self):
        protected=np.zeros((8,40,80),bool);protected[3,18,22]=True;self.add_array('protected',protected)
        result=self.run_job();extra=np.load(Path(result['report_path']).parent/'extra.npy')
        self.assertFalse(extra[3,16:20,21:23].any())

    def test_repeat_verifies_and_reuses_without_new_workspace_growth(self):
        first=self.run_job();before={str(p):p.stat().st_size for p in self.workspace.rglob('*') if p.is_file()}
        second=self.run_job();after={str(p):p.stat().st_size for p in self.workspace.rglob('*') if p.is_file()}
        self.assertTrue(second['cached']);self.assertEqual(first['job_id'],second['job_id']);self.assertEqual(before,after)

    def test_selected_scope_change_gets_an_independent_recipe(self):
        first=self.run_job();self.manifest['selection']['reference_id']='f4';second=self.run_job()
        self.assertNotEqual(first['job_id'],second['job_id']);self.assertFalse(second['cached'])

    def test_cancel_during_ownership_cleans_owned_stage_and_can_retry(self):
        stop=threading.Event()
        def progress(phase,index):
            if phase=='ownership' and index==2:stop.set()
        result=self.run_job(cancel=stop,progress=progress)
        self.assertEqual(result['status'],'cancelled');self.assertEqual(result['cleanup_pending'],[])
        self.assertFalse(list(self.workspace.rglob('.stage-*')))
        self.assertEqual(self.run_job()['status'],'completed');self.unchanged()

    def test_cancel_at_ready_does_not_leave_or_publish_a_partial_result(self):
        stop=threading.Event()
        def progress(phase,index):
            if phase=='ready':stop.set()
        result=self.run_job(cancel=stop,progress=progress)
        self.assertEqual(result['status'],'cancelled');self.assertEqual(result['cleanup_pending'],[])
        self.assertFalse(list(self.workspace.rglob('result')))
        self.assertFalse(list(self.workspace.rglob('.stage-*')))

    def test_cancel_leaves_unknown_added_file_intact(self):
        stop=threading.Event();saved=[]
        def progress(phase,index):
            if phase=='ownership' and index==1:
                stage=next(self.workspace.rglob('.stage-*'));path=stage/'user-note.txt';path.write_text('keep me');saved.append(path);stop.set()
        result=self.run_job(cancel=stop,progress=progress)
        self.assertEqual(result['status'],'cancelled');self.assertEqual(saved[0].read_text(),'keep me')
        self.assertIn('user-note.txt',result['cleanup_pending']);self.unchanged()

    def test_input_changed_before_or_during_run_is_not_committed(self):
        def progress(phase,index):
            if phase=='ownership' and index==2:
                p=Path(self.manifest['arrays']['rgb']['path']);arr=np.load(p,mmap_mode='r+');arr[0,0,0]=255;arr.flush();arr._mmap.close()
        with self.assertRaises(ReviewError):self.run_job(progress=progress)
        self.assertFalse(list(self.workspace.rglob('result')))

    def test_input_changed_at_final_review_checkpoint_is_not_committed(self):
        def progress(phase,index):
            if phase=='ready':
                p=Path(self.manifest['arrays']['rgb']['path'])
                arr=np.load(p,mmap_mode='r+');arr[0,0,0]=255;arr.flush();arr._mmap.close()
        with self.assertRaises(ReviewError):self.run_job(progress=progress)
        self.assertFalse(list(self.workspace.rglob('result')))

    def test_valid_result_repairs_state_after_interrupted_final_state_write(self):
        result=self.run_job();job=Path(result['report_path']).parent.parent
        (job/'state.json').write_text(json.dumps({'status':'running'}))
        repeated=self.run_job()
        self.assertTrue(repeated['cached'])
        self.assertEqual(json.loads((job/'state.json').read_text()),
                         {'status':'completed','request_sha256':result['job_id']})

    def test_output_corruption_is_not_silently_recomputed_or_overwritten(self):
        result=self.run_job();p=Path(result['report_path']).parent/'extra.npy'
        old=p.read_bytes();p.write_bytes(old[:-1]+bytes([old[-1]^1]))
        with self.assertRaises(ReviewError):self.run_job()
        self.assertEqual(p.read_bytes(),old[:-1]+bytes([old[-1]^1]))

    def test_report_cannot_be_changed_into_automatic_approval(self):
        result=self.run_job();p=Path(result['report_path']);report=json.loads(p.read_text());report['quality_accepted']=True;p.write_text(json.dumps(report))
        with self.assertRaises(ReviewError):self.run_job()

    def test_same_job_concurrent_run_is_rejected(self):
        entered=threading.Event();release=threading.Event();errors=[]
        def progress(phase,index):
            if phase=='ownership' and index==0:entered.set();release.wait(3)
        def first():
            try:self.run_job(progress=progress)
            except BaseException as error:errors.append(error)
        thread=threading.Thread(target=first);thread.start();self.assertTrue(entered.wait(3))
        try:
            with self.assertRaises(ReviewError):self.run_job()
        finally:release.set();thread.join(5)
        self.assertFalse(thread.is_alive());self.assertFalse(errors)

    def test_stale_lock_can_resume_without_overwriting_prior_unknown_files(self):
        stop=threading.Event()
        def progress(phase,index):
            if phase=='ownership' and index==0:stop.set()
        result=self.run_job(cancel=stop,progress=progress);job=self.workspace/result['job_id']
        lock=job/'running.lock';lock.write_text(json.dumps({'pid':99999999,'token':'stale'}))
        old=job/'.stage-prior-interrupted';old.mkdir();(old/'unknown.txt').write_text('keep')
        self.assertEqual(self.run_job()['status'],'completed');self.assertEqual((old/'unknown.txt').read_text(),'keep')

    def test_workspace_does_not_take_over_a_nonempty_user_directory(self):
        self.workspace.mkdir();p=self.workspace/'original.jpg';p.write_bytes(b'original')
        with self.assertRaises(ReviewError):self.run_job()
        self.assertEqual(list(self.workspace.iterdir()),[p]);self.assertEqual(p.read_bytes(),b'original')

    def test_symlink_job_directory_does_not_redirect_writes(self):
        result=self.run_job();job=self.workspace/result['job_id']
        saved=self.root/'saved-job';job.rename(saved)
        outside=self.root/'outside';outside.mkdir();(outside/'original.jpg').write_bytes(b'original')
        job.symlink_to(outside,target_is_directory=True)
        before={p.name:p.read_bytes() for p in outside.iterdir()}
        with self.assertRaises(ReviewError):self.run_job()
        self.assertEqual({p.name:p.read_bytes() for p in outside.iterdir()},before)

    def test_low_disk_and_workspace_quota_do_not_publish_outputs(self):
        with patch('evidence_review.shutil.disk_usage',return_value=type('Usage',(),{'free':0})()):
            with self.assertRaises(ReviewError):self.run_job()
        self.assertFalse(list(self.workspace.rglob('result')))
        self.manifest['limits']={'workspace_bytes':32768,'scratch_bytes':32768}
        with self.assertRaises(ReviewError):self.run_job()

    def test_workspace_filling_at_final_checkpoint_stops_commit_and_keeps_unknown_file(self):
        self.manifest['limits']={'workspace_bytes':32*1024**2,'scratch_bytes':64*1024**2}
        def progress(phase,index):
            if phase=='ready':
                with (self.workspace/'user-file.bin').open('wb') as stream:
                    stream.truncate(32*1024**2)
        with self.assertRaises(ReviewError):self.run_job(progress=progress)
        self.assertFalse(list(self.workspace.rglob('result')))
        self.assertEqual((self.workspace/'user-file.bin').stat().st_size,32*1024**2)

    def test_duplicate_ids_wrong_shape_and_unknown_flags_rejected(self):
        bad=copy.deepcopy(self.manifest);bad['selection']['ids'][1]='f0'
        with self.assertRaises(ReviewError):run_review(bad,self.workspace)
        bad=copy.deepcopy(self.manifest);bad['force_approved']=True
        with self.assertRaises(ReviewError):run_review(bad,self.workspace)
        self.add_array('rgb',np.zeros((8,39,80,3),np.uint8))
        with self.assertRaises(ReviewError):self.run_job()
        self.assertFalse(list(self.workspace.rglob('result')))

    def test_bad_flow_cache_is_rejected_without_output(self):
        p=self.root/'inputs/bad.npz';np.savez(p,forward=np.zeros((2,2,2),np.float32),backward=np.zeros((2,2,2),np.float32))
        self.manifest['flow_pairs'][0]=self.descriptor(p)
        with self.assertRaises(ReviewError):self.run_job()
        self.assertFalse(list(self.workspace.rglob('result')))


if __name__=='__main__':unittest.main()
