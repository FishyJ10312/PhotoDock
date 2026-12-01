"""Cross-task read-only duplicate checks with generated opaque media only."""
import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from card_import import CardBackend, CardImportError, proof_current
from core import Library, digest
from import_service import ImportService
from test_import_service import FakeSony, wait_for


def tree(root):
    return {str(p.relative_to(root)):digest(p) for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


def generated(path,size,byte=b'x'):
    path.parent.mkdir(parents=True,exist_ok=True)
    body=b'GENERATED OPAQUE MEDIA, NOT DECODED VIDEO\n'.ljust(size,byte)
    path.write_bytes(body)
    path.with_name(path.stem+'M01.XML').write_text('<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20"><CreationDate value="2020-07-08T12:13:14+11:00"/></NonRealTimeMeta>')
    return body


class ReadonlyVerifyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.lib=Library(self.root/'data');self.card=self.root/'card'
        self.path=self.card/'DCIM'/'100GENERATED'/'VIDEO.MP4'
        self.body=generated(self.path,3*1024*1024)
        self.backend=CardBackend(self.lib.root,self.lib.config['library'])
        self.entry=self.backend.scan(self.card,'all')['entries'][0]
        self.target=Path(self.lib.config['library'])/'generated'/'VIDEO.MP4'
        self.target.parent.mkdir();self.target.write_bytes(self.body)
        self.asset={'path':str(self.target),'sha':hashlib.sha256(self.body).hexdigest(),'bytes':len(self.body)}

    def tearDown(self):
        self.lib.close();self.temp.cleanup()

    def test_full_sha_proofs_and_metadata_only_cache_keep_both_trees_unchanged(self):
        before=tree(self.card);target=digest(self.target)
        result=self.backend.verify_readonly(self.entry,self.asset)
        self.assertTrue(result['match']);self.assertEqual(result['sha256'],target)
        self.assertEqual(result['bytes'],len(self.body))
        with patch('card_import._read_hash',side_effect=AssertionError('proof check must not hash again')):
            self.assertTrue(proof_current(result['asset_proof']))
            self.assertTrue(proof_current(result['source_proof']))
        self.assertEqual(tree(self.card),before);self.assertEqual(digest(self.target),target)
        self.assertEqual(list((self.lib.root/'inbox').iterdir()),[])
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])

    def test_cancel_mid_hash_never_proves_or_changes_files(self):
        calls=[0];before=tree(self.card)
        def cancel():
            calls[0]+=1
            return calls[0]>=3
        with self.assertRaisesRegex(CardImportError,'取消'):self.backend.verify_readonly(self.entry,self.asset,cancel)
        self.assertEqual(tree(self.card),before);self.assertEqual(self.target.read_bytes(),self.body)

    def test_same_size_target_change_restored_mtime_invalidates_proof_and_match(self):
        result=self.backend.verify_readonly(self.entry,self.asset)
        info=self.target.stat();changed=self.body[:-1]+b'z';self.target.write_bytes(changed)
        os.utime(self.target,ns=(info.st_atime_ns,info.st_mtime_ns))
        self.assertFalse(proof_current(result['asset_proof']))
        self.assertFalse(self.backend.verify_readonly(self.entry,self.asset)['match'])
        self.assertEqual(self.target.read_bytes(),changed)

    def test_source_change_and_parent_replacement_during_read_rejected(self):
        for mutation in ('file','directory'):
            with self.subTest(mutation=mutation):
                calls=[0]
                entry=self.backend.scan(self.card,'all')['entries'][0]
                def mutate():
                    calls[0]+=1
                    if calls[0]==3:
                        if mutation=='file':self.path.write_bytes(self.body[:-1]+b'z')
                        else:
                            self.path.parent.rename(self.card/'held')
                            self.path.parent.mkdir()
                            self.path.write_bytes(self.body)
                    return False
                with self.assertRaises(CardImportError):self.backend.verify_readonly(entry,self.asset,mutate)
                self.assertEqual(self.target.read_bytes(),self.body)

    def test_symlink_fifo_escape_and_invalid_sha_are_never_trusted(self):
        source=self.path;held=self.root/'held-generated-source'
        source.rename(held);source.symlink_to(held)
        with self.assertRaises((OSError,CardImportError)):self.backend.verify_readonly(self.entry,self.asset)
        source.unlink();held.rename(source)
        self.entry=self.backend.scan(self.card,'all')['entries'][0]
        self.target.unlink();self.target.symlink_to(source)
        self.assertFalse(self.backend.verify_readonly(self.entry,self.asset)['match'])
        self.target.unlink();os.mkfifo(self.target)
        self.assertFalse(self.backend.verify_readonly(self.entry,self.asset)['match'])
        self.target.unlink();self.target.write_bytes(self.body)
        for altered in (dict(self.asset,path=str(source)),dict(self.asset,sha='bad'),dict(self.asset,path=None)):
            self.assertFalse(self.backend.verify_readonly(self.entry,altered)['match'])
        self.assertFalse(proof_current({'path':str(source),'file':{}}))
        self.assertEqual(source.read_bytes(),self.body)


class ExistingImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.card=self.root/'card'
        self.bodies={}
        for number in (1,2):
            name=f'VIDEO{number}.MP4';self.bodies[name]=generated(self.card/name,number*1024*1024,bytes([number+100]))
        self.before=tree(self.card)
        self.lib=Library(self.root/'data');self.settings_sha=digest(self.lib.config_path)
        self.service=ImportService(self.lib,FakeSony())
        self.actions=[];self.gates=[]
        self.attach_runner()

    def attach_runner(self,hook=None):
        original=self.service._card_process
        def runner(action,payload,cancel=None,timeout=300):
            self.actions.append((action,payload))
            result=original(action,payload,cancel,timeout)
            if hook is not None:hook(action,payload,result,cancel)
            return result
        self.service.card_runner=runner

    def tearDown(self):
        self.service.close()
        for gate in self.gates:gate.set()
        self.assertTrue(self.lib.close()['closed'])
        self.assertEqual(tree(self.card),self.before)
        self.assertEqual(digest(self.lib.config_path),self.settings_sha)
        self.temp.cleanup()

    def scan(self):
        sid=self.service.scan({'backend':'card','source':str(self.card),'scope':'all'})['scan_id']
        wait_for(lambda:self.service.scans[sid]['status']=='ready' and self.service.state()['activity']['scans']==0)
        return sid

    def state(self,tid):
        return next(t for t in self.service.state()['tasks'] if t['id']==tid)

    def settled(self,tid,status='done'):
        wait_for(lambda:self.state(tid)['status']==status and not self.state(tid)['worker_active'])
        return self.state(tid)

    def run_import(self,**kwargs):
        tid=self.service.start(dict(scan_id=self.scan(),**kwargs))['id']
        self.settled(tid);return tid

    def count(self,action):return sum(a==action for a,_ in self.actions)

    def test_first_and_cross_task_reimport_no_copy_receipt_or_weak_cache_proof(self):
        first=self.run_import();self.assertEqual(self.count('copy'),2)
        receipts=len(self.lib.rows('SELECT * FROM receipts'))
        with patch.object(self.service,'_asset_intact',side_effect=AssertionError('new fast decision must not use legacy cache')):
            repeated=self.run_import()
        state=self.state(repeated)
        self.assertEqual((state['done'],state['duplicates']), (0,2))
        self.assertEqual(self.count('copy'),2);self.assertEqual(self.count('verify_readonly'),2)
        self.assertEqual(self.count('verify_asset'),0)
        self.assertEqual(len(self.lib.rows('SELECT * FROM receipts')),receipts)
        items=self.lib.rows('SELECT status,receipt_id,sha FROM import_items WHERE task_id=?',(repeated,))
        self.assertTrue(all(item['status']=='duplicate' and not item['receipt_id'] and len(item['sha'])==64 for item in items))
        self.assertEqual(list((self.lib.root/'inbox').iterdir()),[])
        with patch.object(self.service,'card_runner',side_effect=AssertionError('stable proof must not re-read large videos')):
            for _ in range(3):self.service._reconcile(repeated)

    def test_missing_or_same_size_changed_target_falls_back_and_preserves_changed_file(self):
        self.run_import();self.run_import()
        assets=self.lib.rows('SELECT * FROM assets ORDER BY name')
        missing=Path(assets[0]['path']);missing.unlink()
        changed_path=Path(assets[1]['path']);info=changed_path.stat()
        changed=changed_path.read_bytes()[:-1]+b'z';changed_path.write_bytes(changed)
        os.utime(changed_path,ns=(info.st_atime_ns,info.st_mtime_ns))
        copied=self.count('copy');receipt_count=len(self.lib.rows('SELECT * FROM receipts'))
        tid=self.run_import()
        self.assertEqual(self.count('copy')-copied,2)
        self.assertEqual(len(self.lib.rows('SELECT * FROM receipts'))-receipt_count,2)
        self.assertEqual(self.state(tid)['duplicates'],0)
        self.assertEqual(changed_path.read_bytes(),changed)
        for asset in self.lib.rows('SELECT * FROM assets'):
            self.assertEqual(digest(asset['path']),asset['sha'])
            self.assertEqual(Path(asset['path']).read_bytes(),self.bodies[asset['name']])

    def test_new_version_and_forced_old_key_same_size_content_cannot_skip(self):
        first=self.run_import()
        path=self.card/'VIDEO1.MP4';info=path.stat();changed=self.bodies[path.name][:-1]+b'z'
        path.write_bytes(changed);os.utime(path,ns=(info.st_atime_ns,info.st_mtime_ns));self.before=tree(self.card)
        # A real scan produces a new key; direct worker proof remains decisive
        # even if a malformed source adapter reuses the historical key.
        original=self.service._card_process
        original_entry=next(e for e in self.service.scans[self.scan()]['entries'] if e['name']=='VIDEO1.MP4')
        prior=next(item['source_key'] for item in self.lib.rows('SELECT source_key,entry FROM import_items WHERE task_id=?',(first,)) if json.loads(item['entry'])['name']=='VIDEO1.MP4')
        self.assertNotEqual(original_entry['source_key'],prior)
        def forced(action,payload,cancel=None,timeout=300):
            self.actions.append((action,payload));result=original(action,payload,cancel,timeout)
            if action=='scan':
                for entry in result['entries']:
                    if entry['name']=='VIDEO1.MP4':entry['source_key']=prior
            return result
        self.service.card_runner=forced
        copied=self.count('copy');tid=self.run_import()
        self.assertEqual(self.count('copy')-copied,1)
        self.assertEqual((self.state(tid)['done'],self.state(tid)['duplicates']),(1,1))
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),3)
        self.assertTrue(any(Path(asset['path']).read_bytes()==changed for asset in self.lib.rows('SELECT * FROM assets')))

    def test_invalid_sha_or_non_card_history_does_not_qualify(self):
        first=self.run_import()
        self.lib.execute('UPDATE import_items SET sha=? WHERE task_id=?',('invalid-ledger-sha',first))
        copied=self.count('copy');verified=self.count('verify_readonly')
        self.run_import()
        self.assertEqual(self.count('copy')-copied,2);self.assertEqual(self.count('verify_readonly'),verified)
        self.lib.execute("UPDATE import_tasks SET backend='sony'")
        copied=self.count('copy');self.run_import()
        self.assertEqual(self.count('copy')-copied,2);self.assertEqual(self.count('verify_readonly'),verified)

    def test_restart_reconciles_receiptless_duplicate_with_fresh_target_hash_then_caches(self):
        self.run_import();tid=self.run_import()
        self.service.close();self.service=ImportService(self.lib,FakeSony());self.attach_runner()
        self.assertFalse(self.service.existing_asset_checks)
        copied=self.count('copy');verified=self.count('verify_asset')
        self.service.control({'id':tid,'action':'resume'});self.settled(tid)
        self.assertEqual(self.count('copy'),copied);self.assertEqual(self.count('verify_asset')-verified,2)
        with patch.object(self.service,'card_runner',side_effect=AssertionError('stable reconciled proofs must not hash again')):
            self.service._reconcile(tid)

    def test_fixed_selection_watch_only_checks_original_selected_key(self):
        self.run_import();sid=self.scan()
        generated(self.card/'VIDEO3.MP4',512*1024,b'g');self.before=tree(self.card)
        verified=self.count('verify_readonly');copied=self.count('copy')
        tid=self.service.start({'scan_id':sid,'watch':True,'selection':{'mode':'fixed','total':2,'bits':base64.b64encode(b'\x02').decode()}})['id']
        self.settled(tid)
        self.assertEqual(self.count('verify_readonly')-verified,1);self.assertEqual(self.count('copy'),copied)
        names=[payload['entry']['name'] for action,payload in self.actions if action=='verify_readonly']
        self.assertEqual(names[-1],'VIDEO2.MP4');self.assertEqual(self.state(tid)['total'],1)
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),2)

    def test_cancel_or_pause_after_hash_never_marks_complete_and_pause_can_resume(self):
        self.run_import()
        for action in ('cancel','pause'):
            entered,release=threading.Event(),threading.Event();self.gates.append(release)
            def late_result(kind,payload,result,cancel):
                if kind=='verify_readonly' and not entered.is_set():
                    entered.set();release.wait(8)
            self.attach_runner(late_result)
            tid=self.service.start({'scan_id':self.scan()})['id']
            self.assertTrue(entered.wait(5))
            current=self.state(tid)['current_file']
            self.assertEqual(self.state(tid)['phase'],'checking_existing')
            self.assertIsNone(current['progress']);self.assertIsNone(current['bytes_done']);self.assertIsNone(current['speed_bps'])
            self.assertEqual(current['measurement'],'none')
            self.service.control({'id':tid,'action':action});release.set()
            state=self.settled(tid,'cancelled' if action=='cancel' else 'paused')
            self.assertEqual(state['done']+state['duplicates'],0)
            self.assertIsNone(state['current_file'])
            self.assertEqual(self.count('copy'),2);self.assertEqual(len(self.lib.rows('SELECT * FROM receipts')),2)
            self.attach_runner()
            if action=='pause':
                self.service.control({'id':tid,'action':'resume'});self.settled(tid)
                self.assertEqual(self.state(tid)['duplicates'],2)

    def test_source_replaced_after_verified_reply_pauses_without_skipping(self):
        self.run_import();changed=[False]
        def replace(kind,payload,result,cancel):
            if kind=='verify_readonly' and not changed[0]:
                changed[0]=True
                path=self.card/payload['entry']['path']
                path.write_bytes(path.read_bytes()[:-1]+b'z')
                self.before=tree(self.card)
        self.attach_runner(replace)
        tid=self.service.start({'scan_id':self.scan()})['id']
        self.settled(tid,'paused')
        self.assertEqual(self.state(tid)['duplicates'],0);self.assertEqual(self.count('copy'),2)
        self.assertIn('来源文件已变化',self.state(tid)['error'])

    def test_target_changed_after_reply_falls_back_and_keeps_the_changed_file(self):
        self.run_import();changed_paths=[]
        def replace(kind,payload,result,cancel):
            if kind=='verify_readonly' and not changed_paths:
                path=Path(payload['asset']['path']);info=path.stat()
                body=path.read_bytes()[:-1]+b'z';path.write_bytes(body)
                os.utime(path,ns=(info.st_atime_ns,info.st_mtime_ns))
                changed_paths.append((path,body))
        self.attach_runner(replace)
        tid=self.run_import()
        self.assertEqual((self.state(tid)['done'],self.state(tid)['duplicates']),(1,1))
        self.assertEqual(self.count('copy'),3)
        path,body=changed_paths[0];self.assertEqual(path.read_bytes(),body)
        for asset in self.lib.rows('SELECT * FROM assets'):self.assertEqual(digest(asset['path']),asset['sha'])

    def test_blocked_metadata_proof_keeps_state_and_cancel_responsive(self):
        self.run_import()
        entered,release,controlled=threading.Event(),threading.Event(),threading.Event()
        self.gates.append(release);calls=[0];observed=[]
        def blocked(proof):
            calls[0]+=1
            if calls[0]==1:
                entered.set();release.wait(8)
            return proof_current(proof)
        with patch('import_service.proof_current',blocked):
            tid=self.service.start({'scan_id':self.scan()})['id']
            self.assertTrue(entered.wait(5))
            def control():
                observed.append(self.state(tid))
                self.service.control({'id':tid,'action':'cancel'})
                controlled.set()
            controller=threading.Thread(target=control)
            controller.start()
            try:self.assertTrue(controlled.wait(1),'filesystem proof held the global controller lock')
            finally:release.set();controller.join(5)
            self.settled(tid,'cancelled')
        self.assertEqual(observed[0]['phase'],'checking_existing')
        self.assertEqual(observed[0]['duplicates'],0)
        self.assertEqual(self.state(tid)['duplicates'],0)
        self.assertEqual(self.count('copy'),2)


if __name__=='__main__':unittest.main()
