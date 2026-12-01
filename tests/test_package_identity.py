"""Generated bundle metadata controls; no app launch or user data access."""
import importlib.util
import json
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT/'packaging'/filename)
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
builder = load('photodock_package_builder', 'build_macos.py')
verifier = load('photodock_package_identity', 'verify_identity.py')

class PackageIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = Path(self.temp.name)/'PhotoDock.app'
        self.resources = self.app/'Contents/Resources'
        self.resources.mkdir(parents=True)
        self.info = dict(CFBundleIdentifier='com.photodock.desktop',
                         CFBundleShortVersionString='0.4.61',PhotoDockBackendVersion='0.4.61',
                         CFBundleVersion='461',PhotoDockEdition='base')
        self.manifest = dict(version='0.4.61',build_number='461',edition='base',
                             private_sdk=False,sdk_source_sha256={})
    def tearDown(self):self.temp.cleanup()
    def check(self, edition='base'):
        (self.app/'Contents/Info.plist').write_bytes(plistlib.dumps(self.info))
        (self.resources/'build-manifest.json').write_text(json.dumps(self.manifest))
        return verifier.inspect(self.app, '0.4.61', '461', edition)
    def test_valid_base_does_not_imply_public_release(self):
        self.manifest['public_release_admitted'] = True
        r=self.check();self.assertTrue(r['identity_passed']);self.assertFalse(r['public_release_admitted'])
        self.assertFalse(r['app_launched'])
    def test_old_hardcoded_build_is_rejected(self):
        self.info['CFBundleVersion']='458'
        self.assertFalse(self.check()['identity_passed'])
    def test_display_and_backend_drift_are_rejected(self):
        for key in ['CFBundleShortVersionString','PhotoDockBackendVersion']:
            with self.subTest(key=key):
                old=self.info[key];self.info[key]='0.4.60'
                self.assertFalse(self.check()['identity_passed']);self.info[key]=old
    def test_manifest_build_or_edition_drift_rejected(self):
        for key,value in [('build_number','462'),('edition','private-sony-sdk'),('private_sdk',True)]:
            with self.subTest(key=key):
                old=self.manifest[key];self.manifest[key]=value
                self.assertFalse(self.check()['identity_passed']);self.manifest[key]=old
    def test_base_rejects_hidden_sdk_payload(self):
        p=self.resources/'unrelated/libCr_Core.dylib';p.parent.mkdir();p.write_bytes(b'generated')
        self.assertFalse(self.check()['identity_passed'])
    def test_base_rejects_sdk_inventory_without_files(self):
        self.manifest['sdk_source_sha256']={'sdk/build/photodock_sony_readonly':'0'*64}
        self.assertFalse(self.check()['identity_passed'])
    def test_private_edition_requires_payload(self):
        self.info['PhotoDockEdition']='private-sony-sdk'
        self.manifest.update(edition='private-sony-sdk',private_sdk=True)
        self.assertFalse(self.check('private-sony-sdk')['identity_passed'])
        helper=self.resources/'backend/sdk/build/photodock_sony_readonly'
        helper.parent.mkdir(parents=True);helper.write_bytes(b'generated')
        self.manifest['sdk_source_sha256']={'sdk/build/photodock_sony_readonly':'0'*64}
        self.assertTrue(self.check('private-sony-sdk')['identity_passed'])
    def test_missing_or_malformed_metadata_is_rejected(self):
        self.assertFalse(verifier.inspect(self.app,'0.4.61','461','base')['identity_passed'])
        self.check();(self.resources/'build-manifest.json').write_text('[]')
        self.assertFalse(verifier.inspect(self.app,'0.4.61','461','base')['identity_passed'])
    def test_explicit_build_number_validation(self):
        for value in [None,461,True,'0','-1','0461','1.2','10000','461\n','']:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):builder.build_number(value)
        self.assertEqual(builder.build_number('461'),'461')
    def test_invalid_build_fails_before_subprocess_or_output(self):
        with patch.object(builder.subprocess,'check_output') as command:
            with self.assertRaises(ValueError):builder.build(SimpleNamespace(build_number='invalid',private_sdk=False))
            command.assert_not_called()
    def test_no_ffmpeg_profile_checks_actual_backend_instead_of_package_name(self):
        builder.validate_video_backend('  Video I/O:\n    FFMPEG: NO\n', 'no-ffmpeg', False)
        builder.validate_video_backend('  Video I/O:\n    AVFoundation: YES\n', 'no-ffmpeg', False)
        for info,available in [('FFMPEG: YES',False),('FFMPEG: NO',True),('',None),('',0)]:
            with self.subTest(info=info,available=available):
                with self.assertRaises(ValueError):builder.validate_video_backend(info, 'no-ffmpeg', available)
    def test_legacy_profile_remains_available_without_claiming_no_ffmpeg(self):
        builder.validate_video_backend('FFMPEG: YES', 'legacy')
    def test_app_bundles_the_closed_eye_helper_where_the_backend_looks_for_it(self):
        import hashlib
        import vision_faces
        calls=[]
        def fake_run(*args):
            args=[str(a) for a in args];calls.append(args)
            if '-o' in args:Path(args[args.index('-o')+1]).write_bytes(('generated native payload '+args[-3]).encode())
        with patch.object(builder,'run',fake_run):
            helpers=builder.build_native_helpers(self.app/'Contents',Path(self.temp.name)/'module-cache')
        with patch.object(vision_faces,'__file__',str(self.resources/'backend/vision_faces.py')):
            expected=vision_faces.helper_path().resolve()
        self.assertTrue(expected.is_file(),'closed-eye detection would be hidden in the packaged app')
        compiled=[c for c in calls if c[:2]==['xcrun','swiftc'] and Path(c[-1]).resolve()==expected]
        self.assertEqual(len(compiled),1)
        self.assertIn(str(ROOT/'native/VisionFaces.swift'),compiled[0])
        self.assertEqual(compiled[0][compiled[0].index('-target')+1],'arm64-apple-macos14.0')
        self.assertTrue(any(c[0]=='/usr/bin/codesign' and '--sign' in c and Path(c[-1]).resolve()==expected for c in calls))
        digest=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
        self.assertEqual(helpers['vision_faces'],dict(source_sha256=digest(ROOT/'native/VisionFaces.swift'),executable_sha256=digest(expected)))
        picker=self.app/'Contents/Helpers/PhotoDockFolderPicker.app/Contents/MacOS/PhotoDockFolderPicker'
        self.assertEqual(helpers['folder_picker'],dict(source_sha256=digest(ROOT/'native/FolderPicker.swift'),executable_sha256=digest(picker)))
    def test_unknown_dependency_profile_rejected(self):
        with self.assertRaises(ValueError):builder.validate_video_backend('FFMPEG: NO', '../legacy')

if __name__=='__main__':unittest.main()
