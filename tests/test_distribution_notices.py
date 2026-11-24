"""Packaging rejects stale, incomplete or escaping license/model provenance."""
import importlib.util,json,shutil,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('notice_builder',ROOT/'packaging/build_macos.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)

class DistributionNoticesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.notices=self.root/'notices';shutil.copytree(ROOT/'packaging/distribution-notices',self.notices)
        self.manifest=json.loads((self.notices/'manifest.json').read_text())
        self.runtime=self.root/'runtime';self.models=self.root/'models'
        for i,name in enumerate(self.manifest['bindings']):
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(('generated '+str(i)).encode())
            self.manifest['bindings'][name]=builder.sha(p)
        self.save()
    def tearDown(self):self.tmp.cleanup()
    def save(self):(self.notices/'manifest.json').write_text(json.dumps(self.manifest))
    def validate(self):
        self.save();return builder.validate_distribution_notices(self.runtime,self.models,self.notices)
    def test_valid_copy_and_no_overwrite(self):
        out=self.root/'out';builder.copy_distribution_notices(self.runtime,self.models,self.notices,out)
        self.assertEqual(builder.sha(out/'manifest.json'),builder.sha(self.notices/'manifest.json'))
        self.assertEqual(len(list(out.rglob('*.txt'))),22)
        with self.assertRaises(FileExistsError):builder.copy_distribution_notices(self.runtime,self.models,self.notices,out)
    def test_changed_model_or_runtime_requires_review(self):
        for name in ['models/person-deeplabv3-mobilenet-v3.onnx','runtime/bin/python3.12']:
            p=self.root/name;data=p.read_bytes();p.write_bytes(b'changed')
            with self.assertRaises(ValueError):self.validate()
            p.write_bytes(data)
    def test_new_native_module_cannot_bypass_inventory(self):
        for name in ['lib/python3.12/lib-dynload/new.so','lib/extension/new.dylib']:
            p=self.runtime/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'new')
            with self.assertRaises(ValueError):self.validate()
            p.unlink()
    def test_missing_or_edited_notice_before_copy(self):
        p=self.notices/'python/LICENSE.openssl-3.txt';p.write_bytes(b'tampered')
        out=self.root/'out'
        with self.assertRaises(ValueError):builder.copy_distribution_notices(self.runtime,self.models,self.notices,out)
        self.assertFalse(out.exists())
    def test_manifest_cannot_omit_notice_or_clear_public_release(self):
        old=self.manifest['files'].pop('python/LICENSE.tcl.txt')
        with self.assertRaises(ValueError):self.validate()
        self.manifest['files']['python/LICENSE.tcl.txt']=old
        self.manifest['public_release_admitted']=True
        with self.assertRaises(ValueError):self.validate()
    def test_manifest_cannot_drop_weight_hold(self):
        self.manifest['release_blockers'].remove('deeplab-weight-terms')
        with self.assertRaises(ValueError):self.validate()
    def test_notice_symlink_escape_even_if_hash_matches(self):
        p=self.notices/'python/LICENSE.tcl.txt';outside=self.root/'external';outside.write_bytes(p.read_bytes())
        p.unlink();p.symlink_to(outside)
        with self.assertRaises(ValueError):self.validate()
    def test_runtime_symlink_escape_even_if_hash_matches(self):
        p=self.runtime/'bin/python3.12';outside=self.root/'external';outside.write_bytes(p.read_bytes())
        p.unlink();p.symlink_to(outside)
        with self.assertRaises(ValueError):self.validate()

if __name__=='__main__':unittest.main()
