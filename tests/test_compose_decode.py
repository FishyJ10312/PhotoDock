"""HEIF and Sony ARW composition inputs: LibRaw first, macOS system decoder fallback."""
import subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
import compose_decode
from core import Library,digest
from imaging import Composer,read_rgb

def fake_sips_factory(rgb,orientation_tag=1,calls=None):
 """Mimic sips: `-g` prints stored size (no orientation); PNG output keeps EXIF 274."""
 def fake(cmd,**kwargs):
  if calls is not None:calls.append(cmd)
  if '-g' in cmd:
   h,w=rgb.shape[:2]
   return subprocess.CompletedProcess(cmd,0,stdout='/x\n  pixelWidth: %d\n  pixelHeight: %d\n'%(w,h),stderr='')
  out=Path(cmd[cmd.index('--out')+1]);image=Image.fromarray(rgb)
  if '-Z' in cmd:image.thumbnail((int(cmd[cmd.index('-Z')+1]),)*2)
  exif=Image.Exif();exif[274]=orientation_tag;image.save(out,exif=exif.tobytes())
  return subprocess.CompletedProcess(cmd,0,b'',b'')
 return fake

class ComposeDecodeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.dir=Path(self.tmp.name)
  self.rgb=(np.arange(40*60*3)%251).astype(np.uint8).reshape(40,60,3)
 def tearDown(self):self.tmp.cleanup()
 def touch(self,name,data=b'not-a-real-image'):
  p=self.dir/name;p.write_bytes(data);return p
 def test_supported_and_families(self):
  for name in ('a.JPG','a.png','a.tif','a.HEIC','a.heif','a.HIF','a.ARW'):self.assertTrue(compose_decode.supported(name))
  for name in ('a.CR3','a.NEF','a.mp4','a.dng'):self.assertFalse(compose_decode.supported(name))
  self.assertEqual(compose_decode.format_family('x.HIF'),compose_decode.format_family('y.jpg'))
  self.assertNotEqual(compose_decode.format_family('x.ARW'),compose_decode.format_family('y.jpg'))
 def test_arw_without_system_decoder_uses_libraw_and_half_size_for_previews(self):
  p=self.touch('DSC1.ARW');calls=[]
  def fake_rgb(path,half):calls.append(half);return self.rgb
  with patch.object(compose_decode,'_sips',return_value=None),patch.object(compose_decode,'_rawpy_rgb',side_effect=fake_rgb),patch.object(compose_decode,'_rawpy_size',return_value=(6000,4000)):
   self.assertEqual(read_rgb(p,1400).shape[:2],(40,60))
   self.assertEqual(read_rgb(p,4000).shape[:2],(40,60))
   self.assertEqual(compose_decode.oriented_size(p),(6000,4000))
  self.assertEqual(calls,[True,False])
 def test_unsupported_camera_without_system_decoder_names_the_file(self):
  p=self.touch('DSC9.ARW')
  with patch.object(compose_decode,'_sips',return_value=None),patch.object(compose_decode,'_rawpy_size',side_effect=RuntimeError('unsupported camera')):
   with self.assertRaisesRegex(ValueError,'DSC9.ARW'):read_rgb(p,4000)
 def test_arw_on_macos_uses_system_decoder_first(self):
  p=self.touch('DSC2.ARW');calls=[]
  with patch.object(compose_decode,'_sips',return_value='/usr/bin/sips'), \
       patch.object(compose_decode,'_rawpy_rgb',side_effect=AssertionError('LibRaw must not run')), \
       patch.object(compose_decode.subprocess,'run',side_effect=fake_sips_factory(self.rgb,calls=calls)):
   self.assertTrue(np.array_equal(read_rgb(p,4000),self.rgb))
   self.assertEqual(compose_decode.oriented_size(p),(60,40))
  self.assertEqual(calls[0][:4],['/usr/bin/sips','-s','format','png'])
 def test_tagged_heif_orientation_is_read_from_decoder_output(self):
  p=self.touch('IMG.HIF')
  with patch.object(compose_decode,'_sips',return_value='/usr/bin/sips'), \
       patch.object(compose_decode.subprocess,'run',side_effect=fake_sips_factory(self.rgb,6)):
   self.assertEqual(compose_decode.oriented_size(p),(40,60))
   decoded=read_rgb(p,4000)
  self.assertEqual(decoded.shape[:2],(60,40))
  self.assertTrue(np.array_equal(decoded,np.rot90(self.rgb,-1)))
 def test_untagged_heif_keeps_size(self):
  p=self.touch('IMG.HEIC')
  with patch.object(compose_decode,'_sips',return_value='/usr/bin/sips'), \
       patch.object(compose_decode.subprocess,'run',side_effect=fake_sips_factory(self.rgb)):
   self.assertEqual(compose_decode.oriented_size(p),(60,40))
   self.assertTrue(np.array_equal(read_rgb(p,4000),self.rgb))
 def test_missing_system_decoder_gives_clear_message_and_original_is_untouched(self):
  p=self.touch('IMG.HEIC');before=digest(p)
  with patch.object(compose_decode,'_sips',return_value=None):
   with self.assertRaisesRegex(ValueError,'TIFF 或 JPEG'):read_rgb(p,4000)
  self.assertEqual(digest(p),before)
 def test_decoder_failure_is_reported_with_file_name(self):
  p=self.touch('BAD.HEIC')
  with patch.object(compose_decode,'_sips',return_value='/usr/bin/sips'), \
       patch.object(compose_decode.subprocess,'run',side_effect=subprocess.CalledProcessError(1,'sips')):
   with self.assertRaisesRegex(ValueError,'BAD.HEIC'):read_rgb(p,4000)

class ComposerFormatTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.comp=Composer(self.lib)
  rng=np.random.default_rng(3);self.rgb=(rng.random((48,64,3))*255).astype(np.uint8)
 def tearDown(self):self.lib.close(timeout=8);self.tmp.cleanup()
 def add(self,name):
  p=Path(self.tmp.name)/name;p.write_bytes(b'raw-bytes-'+name.encode());aid='a-'+name
  self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
   (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated format control','raw','disabled'));return aid
 def test_arw_burst_composes_and_original_bytes_are_unchanged(self):
  ids=[self.add('DSC%d.ARW'%i) for i in range(3)];paths=[Path(self.lib.asset(i)['path']) for i in ids];before=[digest(p) for p in paths]
  with patch.object(compose_decode,'_sips',return_value=None),patch.object(compose_decode,'_rawpy_rgb',return_value=self.rgb),patch.object(compose_decode,'_rawpy_size',return_value=(64,48)):
   jid=self.comp.submit(dict(ids=ids,align=False,format='png',preview=True));deadline=time.monotonic()+30
   while time.monotonic()<deadline:
    row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
    if row['status'] in ('done','error') and not self.comp.busy.locked():break
    time.sleep(.02)
  self.assertEqual(row['status'],'done',row['error']);self.assertEqual([digest(p) for p in paths],before)
 def test_mixed_formats_are_rejected_before_any_decode(self):
  ids=[self.add('DSC1.ARW'),self.add('DSC1.HIF')]
  with patch.object(compose_decode,'_sips_size',return_value=(64,48)),patch.object(compose_decode,'_sips',return_value='/usr/bin/sips'):
   with self.assertRaisesRegex(ValueError,'ARW 请单独成组'):self.comp.submit(dict(ids=ids,align=False,format='png',preview=True))
 def test_unsupported_raw_is_rejected(self):
  ids=[self.add('a.CR3'),self.add('b.CR3')]
  with self.assertRaisesRegex(ValueError,'Sony ARW'):self.comp.submit(dict(ids=ids,align=False,format='png'))

if __name__=='__main__':unittest.main()
