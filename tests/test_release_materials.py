"""Generated release snapshots reject stale scans and escaped source inputs."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

spec=importlib.util.spec_from_file_location('release_materials',Path(__file__).resolve().parents[1]/'packaging/prepare_release_materials.py')
materials=importlib.util.module_from_spec(spec);spec.loader.exec_module(materials)


class ReleaseMaterialsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.app=self.root/'PhotoDock.app';self.res=self.app/'Contents/Resources';self.res.mkdir(parents=True)
        self.manifest=dict(edition='base',private_sdk=False,dependency_profile='no-ffmpeg',sdk_source_sha256={})
        self.path=self.res/'build-manifest.json';self.write_manifest()
        self.license=self.res/'LICENSE';self.license.write_text('generated license')
        self.link=self.res/'COPYING';self.link.symlink_to('LICENSE')
        self.scan=dict(private_package_structure_pass=True,blockers=[],FFmpeg_actual_binary_markers=[],
                       files_sha256=self.snapshot(),symlinks=[dict(path='Contents/Resources/COPYING',target='LICENSE')])
    def tearDown(self):self.temp.cleanup()
    def write_manifest(self):self.path.write_text(json.dumps(self.manifest))
    def snapshot(self):return {p.relative_to(self.app).as_posix():materials.sha(p) for p in self.app.rglob('*') if p.is_file() and not p.is_symlink()}
    def test_matching_app_is_read_only(self):
        before=self.snapshot();materials.verify_app(self.app,self.scan);self.assertEqual(before,self.snapshot())
    def test_ijg_license_in_readme_is_not_missed(self):
        expected=['Contents/Resources/Notices/vendor/IJG-JPEG-9d-README.txt','runtime/numpy-LICENSE']
        paths=expected+['backend/README.md','Contents/Resources/Notices/vendor/manifest.json']
        self.assertEqual(materials.notice_paths(paths),expected)
    def test_archive_name_keeps_dotted_version_and_build(self):
        p=Path('/tmp/PhotoDock-0.4.61-build464-release-materials')
        self.assertEqual(str(materials.archive_path(p)),str(p)+'.zip')
    def test_changed_missing_and_added_files_rejected(self):
        self.license.write_text('changed')
        with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
        self.license.unlink()
        with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
        self.license.write_text('generated license');(self.res/'extra').write_text('extra')
        with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
    def test_internal_link_change_rejected(self):
        self.link.unlink();self.link.symlink_to('build-manifest.json')
        with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
    def test_escaping_or_dangling_links_rejected(self):
        outside=self.root/'outside';outside.write_text('generated')
        for target in [outside,self.root/'absent']:
            self.link.unlink();self.link.symlink_to(target)
            with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
    def test_failed_scan_rejected(self):
        for key,value in [('private_package_structure_pass',False),('blockers',['fail']),('FFmpeg_actual_binary_markers',['found'])]:
            before=self.scan[key];self.scan[key]=value
            with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
            self.scan[key]=before
    def test_private_or_legacy_manifest_rejected(self):
        for key,value in [('edition','private-sony-sdk'),('private_sdk',True),('sdk_source_sha256',{'x':'a'}),('dependency_profile','legacy')]:
            before=self.manifest[key];self.manifest[key]=value;self.write_manifest();self.scan['files_sha256']=self.snapshot()
            with self.assertRaises(ValueError):materials.verify_app(self.app,self.scan)
            self.manifest[key]=before
    def test_source_paths_must_remain_inside_declared_root(self):
        for relative in ['../outside','/etc/hosts','missing']:
            with self.assertRaises(ValueError):materials.contained(self.app,relative)
    def test_existing_archive_rejected_before_any_read_or_write(self):
        output=self.root/'materials';output.with_suffix('.zip').write_bytes(b'keep')
        with self.assertRaises(ValueError):materials.prepare(self.app,self.root/'missing',self.root,self.root,output)
        self.assertEqual(output.with_suffix('.zip').read_bytes(),b'keep');self.assertFalse(output.exists())

    def native_fixture(self, relative='Contents/MacOS/PhotoDock'):
        binary=self.app/relative;binary.parent.mkdir(parents=True,exist_ok=True);binary.write_bytes(b'generated native payload')
        notice=self.res/'Notices/NOTICE.txt';notice.parent.mkdir(parents=True,exist_ok=True);notice.write_text('generated notice')
        self.scan['files_sha256']=self.snapshot()
        self.scan['all_MachO_inspected']=[dict(path=relative,dependencies=[])]

    def test_full_materials_archive_contains_bound_inventory_and_hashes(self):
        self.manifest.update(version='0.0.0',build_number='test');self.write_manifest();self.native_fixture()
        scan=self.root/'scan.json';scan.write_text(json.dumps(self.scan))
        repo=self.root/'repo';pack=repo/'packaging';pack.mkdir(parents=True)
        names=['build_opencv.py','opencv-build.json','upstream/rawpy-0.25.1-build-macos.sh',
               'python-runtime.json','SIGNING.md','RELEASE_MATERIALS.md','USER_SIGNING_SETUP.md',
               'DISTRIBUTION_REVIEW.md','RELEASE_NOTES.md','profiles/no-ffmpeg/requirements.lock',
               'vendor-notices/generated.txt']
        for name in names:
            p=pack/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('generated fixture')
        (pack/'release-sources.json').write_text(json.dumps(dict(sources=[])))
        output=self.root/'materials';before=self.snapshot()
        with patch.object(materials,'ROOT',repo):
            result=materials.prepare(self.app,scan,self.root,self.root,output)
        self.assertFalse(result['public_release_admitted']);self.assertEqual(self.snapshot(),before)
        with zipfile.ZipFile(materials.archive_path(output)) as z:
            hashes=json.loads(z.read('SHA256SUMS.json'))
            self.assertEqual(set(z.namelist()),set(hashes)|{'SHA256SUMS.json'})
            for name,digest in hashes.items():self.assertEqual(materials.hashlib.sha256(z.read(name)).hexdigest(),digest)
            inventory=json.loads(z.read('component-inventory.json'))
        native=inventory['native_components'][0]
        self.assertEqual(native['sha256'],before['Contents/MacOS/PhotoDock'])
        self.assertEqual(native['notice_paths'],['Contents/Resources/Notices/NOTICE.txt'])

    def test_closed_eye_helper_is_attributed_to_photodock(self):
        self.native_fixture('Contents/Helpers/PhotoDockVisionFaces')
        native=materials.component_inventory(self.app,self.scan)['native_components'][0]
        self.assertEqual(native['component'],'PhotoDock');self.assertEqual(native['notice_paths'],['Contents/Resources/Notices/NOTICE.txt'])

    def test_unknown_native_component_rejected_before_creating_materials(self):
        self.native_fixture('Contents/Resources/runtime/lib/python3.12/site-packages/new_library/native.so')
        scan=self.root/'scan.json';scan.write_text(json.dumps(self.scan));output=self.root/'materials'
        with self.assertRaisesRegex(ValueError,'Unreviewed native package'):
            materials.prepare(self.app,scan,self.root,self.root,output)
        self.assertFalse(output.exists());self.assertFalse(materials.archive_path(output).exists())

if __name__=='__main__':unittest.main()
