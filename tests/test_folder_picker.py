import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import make_server
from backup import browse_folders, create_folder, directory_identity
from core import Library
from receiver import Receiver

class FolderPickerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.lib=Library(self.root/'data')
        self.server=make_server(self.lib,Receiver(self.lib),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(self.url) as r:self.token=r.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.lib.close();self.tmp.cleanup()
    def post(self,body,token=True,endpoint="/api/folders"):
        req=urllib.request.Request(self.url+endpoint,json.dumps(body).encode(),headers={'X-PhotoDock-Token':self.token if token else ''},method='POST')
        with urllib.request.urlopen(req) as r:return json.load(r)
    def test_directory_selection_is_read_only_and_hides_files(self):
        parent=self.root/'choose';parent.mkdir();(parent/'A photo folder').mkdir();(parent/'文件夹').mkdir();(parent/'.hidden').mkdir();(parent/'not-a-folder.jpg').write_bytes(b'private bytes')
        before=dict(self.lib.config);settings=self.lib.config_path.read_bytes()
        result=self.post({'target':'library','path':str(parent)})
        self.assertEqual({e['name'] for e in result['folders']},{'A photo folder','文件夹'})
        self.assertTrue(result['selectable']);self.assertEqual(result['path'],str(parent));self.assertEqual(result['parent'],str(self.root))
        self.assertEqual(self.lib.config,before);self.assertEqual(self.lib.config_path.read_bytes(),settings)
        self.assertEqual((parent/'not-a-folder.jpg').read_bytes(),b'private bytes')
    def test_internal_and_nested_destination_not_selectable(self):
        result=self.post({'target':'library','path':str(self.lib.root/'inbox')});self.assertFalse(result['selectable'])
        result=self.post({'target':'nas','path':self.lib.config['library']});self.assertFalse(result['selectable'])
        link=self.root/'alias';link.symlink_to(self.lib.root/'spool',target_is_directory=True)
        result=self.post({'target':'library','path':str(link)});self.assertFalse(result['selectable'])
    def test_local_session_required_and_bad_requests_do_not_change_settings(self):
        before=dict(self.lib.config)
        with patch.object(self.lib,'_storage_process') as worker:
            with self.assertRaises(urllib.error.HTTPError) as e:self.post({'target':'library'},token=False)
            self.assertEqual(e.exception.code,403);worker.assert_not_called()
        for body in ({'target':'password'},{'target':'library','path':'relative'},{'target':'library','path':str(self.root/'missing')}):
            with self.assertRaises(urllib.error.HTTPError) as e:self.post(body)
            self.assertEqual(e.exception.code,400)
        self.assertEqual(self.lib.config,before)
    def test_timeout_is_bounded_and_does_not_change_storage(self):
        before=dict(self.lib.config)
        with patch.object(self.lib,'_storage_process',side_effect=subprocess.TimeoutExpired('browse',5)) as worker:
            with self.assertRaises(urllib.error.HTTPError) as e:self.post({'target':'nas','path':'/Volumes/offline'})
            message=json.load(e.exception)['error'];self.assertIn('响应超时',message);self.assertEqual(worker.call_args.args[1],5)
        self.assertEqual(self.lib.config,before)
    def test_folder_list_is_bounded_and_picker_asset_is_served(self):
        parent=self.root/'many';parent.mkdir()
        for i in range(302):(parent/str(i)).mkdir()
        result=browse_folders({'target':'library','path':str(parent),'root':str(self.lib.root)})
        self.assertEqual(len(result['folders']),300);self.assertTrue(result['truncated'])
        with urllib.request.urlopen(self.url+'/settings.js') as r:self.assertIn(b'PhotoDockStorage',r.read())

    def create(self, parent, name, token=True, **extra):
        body={'target':'library','path':str(parent),'name':name,'identity':directory_identity(parent)}
        body.update(extra)
        return self.post(body,token=token,endpoint='/api/folders/create')

    def test_create_unicode_folder_leaves_configuration_and_existing_files_untouched(self):
        parent=self.root/'choose';parent.mkdir();original=parent/'original.jpg';original.write_bytes(b'keep me')
        settings=self.lib.config_path.read_bytes()
        result=self.create(parent,'旅行 作品')
        self.assertTrue(result['created']);self.assertEqual(list(Path(result['path']).iterdir()),[])
        self.assertEqual(original.read_bytes(),b'keep me');self.assertEqual(self.lib.config_path.read_bytes(),settings)
        self.assertEqual(self.post({'target':'library','path':result['path']})['path'],result['path'])

    def test_create_rejects_path_traversal_existing_file_directory_and_symlink(self):
        parent=self.root/'choose';parent.mkdir();(parent/'existing').write_bytes(b'keep')
        (parent/'directory').mkdir();(parent/'alias').symlink_to(parent/'existing')
        for name in ('../outside','a/b','a\\b','.hidden','..','', ' space ', 'bad:name', 'bad\nname', '现'*100,'existing','directory','alias'):
            with self.subTest(name=name),self.assertRaises(urllib.error.HTTPError):self.create(parent,name)
        self.assertEqual((parent/'existing').read_bytes(),b'keep')
        self.assertEqual({p.name for p in parent.iterdir()},{'existing','directory','alias'})

    def test_create_requires_token_and_rejects_protected_or_overlapping_directories(self):
        with patch.object(self.lib,'_storage_process') as worker:
            with self.assertRaises(urllib.error.HTTPError) as e:self.create(self.root,'unauthorized',token=False)
            self.assertEqual(e.exception.code,403);worker.assert_not_called()
        for parent in (self.lib.root,self.lib.root/'inbox',self.lib.root/'spool',self.lib.root/'exports'):
            with self.subTest(parent=parent),self.assertRaises(urllib.error.HTTPError):self.create(parent,'bad')
            self.assertFalse((parent/'bad').exists())
        with self.assertRaises(urllib.error.HTTPError):self.create(Path(self.lib.config['library']),'bad',target='nas')
        self.assertFalse((Path(self.lib.config['library'])/'bad').exists())
        # Reject missing NAS mounts before any mkdir; never create parents.
        with self.assertRaises(FileNotFoundError):create_folder({'target':'nas','path':str(self.root/'offline'/'share'),'name':'new','root':str(self.lib.root)})
        self.assertFalse((self.root/'offline').exists())

    def test_create_rejects_parent_identity_change(self):
        parent=self.root/'choose';parent.mkdir();identity=directory_identity(parent)
        parent.rename(self.root/'old');parent.mkdir()
        with self.assertRaises(urllib.error.HTTPError):self.create(parent,'wrong',identity=identity)
        self.assertFalse((parent/'wrong').exists());self.assertFalse((self.root/'old'/'wrong').exists())

    def test_create_timeout_reports_unknown_outcome_without_retry(self):
        before=self.lib.config_path.read_bytes()
        with patch.object(self.lib,'_storage_process',side_effect=subprocess.TimeoutExpired('mkdir',5)) as worker:
            with self.assertRaises(urllib.error.HTTPError) as e:self.create(self.root,'new')
            self.assertIn('结果尚未确认',json.load(e.exception)['error']);self.assertEqual(worker.call_count,1)
        self.assertEqual(self.lib.config_path.read_bytes(),before)


class FolderPickerUIStateTests(unittest.TestCase):
    def test_draft_changes_and_stale_directory_results(self):
        subprocess.run(['node',str(Path(__file__).with_name('storage_ui.cjs'))],check=True,capture_output=True,text=True)
