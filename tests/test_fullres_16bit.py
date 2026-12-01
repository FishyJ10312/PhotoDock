"""Full-size 16-bit TIFF long exposure: precision, ICC, orientation, display copy and scope."""
import struct,tempfile,time,unittest
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageCms
import hidepth
from core import Library,digest
from imaging import Composer

SRGB=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()

def gamma22_profile():
 """sRGB primaries with a pure 2.2 'curv' TRC, built by patching the lcms sRGB profile."""
 p=bytearray(SRGB);n=struct.unpack_from('>I',p,128)[0];curv=b'curv'+b'\0'*4+struct.pack('>IH',1,int(2.2*256))+b'\0\0'
 off=len(p);p+=curv
 for i in range(n):
  sig=bytes(p[132+12*i:136+12*i])
  if sig in (b'rTRC',b'gTRC',b'bTRC'):struct.pack_into('>II',p,136+12*i,off,len(curv))
 struct.pack_into('>I',p,0,len(p));return bytes(p)

def write16(path,rgb16,profile=SRGB):
 with open(path,'wb') as f:hidepth.write_tiff16(f,rgb16,profile)

class HiDepthUnitTests(unittest.TestCase):
 def test_writer_round_trip_and_icc(self):
  rgb=(np.random.default_rng(1).random((37,53,3))*65535).astype(np.uint16)
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'x.tif';write16(p,rgb)
   self.assertTrue(np.array_equal(cv2.imread(str(p),cv2.IMREAD_UNCHANGED)[...,::-1],rgb))
   with Image.open(p) as im:self.assertEqual(im.info['icc_profile'],SRGB);self.assertEqual(im.size,(53,37))
 def test_matrix_trc_profiles(self):
  x=np.linspace(0,1,101)[:,None,None].repeat(3,2).astype(np.float32)
  self.assertLess(np.abs(hidepth.to_linear_srgb(x,SRGB)-hidepth.srgb_decode(x)).max(),1e-3)
  self.assertLess(np.abs(hidepth.to_linear_srgb(x,gamma22_profile())-x**2.2).max(),2e-3)
  with self.assertRaisesRegex(ValueError,'色彩配置'):hidepth.to_linear_srgb(x,b'junk'*40)
 def test_profile_conversion_ignores_spurious_fp_flags_but_rejects_nonfinite(self):
  import warnings
  profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
  data=np.random.default_rng(1).random((300,8,3))
  with warnings.catch_warnings():
   warnings.simplefilter('error')
   with np.errstate(all='raise'):hidepth.to_linear_srgb(data,profile)
  curves,matrix=hidepth.profile_to_linear_srgb(profile)
  bad=lambda p:(curves,matrix*np.nan)
  orig=hidepth.profile_to_linear_srgb
  try:
   hidepth.profile_to_linear_srgb=bad
   with self.assertRaises(hidepth.UnsupportedProfile):hidepth.to_linear_srgb(data,profile)
  finally:hidepth.profile_to_linear_srgb=orig
 def test_encode16_inverts_decode(self):
  lin=np.linspace(0,1,4097,dtype=np.float32)[None,:,None].repeat(3,2)
  back=hidepth.srgb_decode(hidepth.encode16(lin).astype(np.float64)/65535)
  self.assertLess(np.abs(back-lin).max(),3e-5)

class FullSizeComposerTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.tmp.name)/'library');self.comp=Composer(self.lib)
 def tearDown(self):self.lib.close(timeout=8);self.tmp.cleanup()
 def add(self,name,writer):
  p=Path(self.tmp.name)/name;writer(p);aid='a-'+name
  self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
   (aid,digest(p),p.name,str(p),p.stat().st_size,'','','generated 16-bit control','photo','disabled'));return aid
 def run_job(self,ids,**kw):
  jid=self.comp.submit(dict(ids=ids,format='tiff16',**kw));deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   row=self.lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
   if row['status'] in ('done','error') and not self.comp.busy.locked():return row
   time.sleep(.02)
  self.fail('job did not finish')
 def test_gradient_keeps_16bit_levels_at_full_size(self):
  # 4600 px wide: above the old 4000 px cap. A shallow ramp has far more than 256 levels.
  w,h=4600,24;ramp=np.linspace(20000,22000,w)[None,:,None].repeat(h,0).repeat(3,2)
  ids=[self.add('g%d.tif'%i,lambda p,i=i:write16(p,np.round(ramp+i*3).astype(np.uint16))) for i in range(3)]
  before=[digest(Path(self.lib.asset(i)['path'])) for i in ids]
  row=self.run_job(ids,align=False);self.assertEqual(row['status'],'done',row['error'])
  out=Path(row['output']);self.assertEqual(out.suffix,'.tif')
  pixels=cv2.imread(str(out),cv2.IMREAD_UNCHANGED);self.assertEqual(pixels.dtype,np.uint16);self.assertEqual(pixels.shape,(h,w,3))
  self.assertGreater(len(np.unique(pixels[0,:,1])),1500)
  self.assertLess(np.abs(pixels[0,:,1].astype(float)-(ramp[0,:,0]+3)).max(),3)
  with Image.open(out) as im:self.assertEqual(ImageCms.getProfileName(ImageCms.ImageCmsProfile(__import__('io').BytesIO(im.info['icc_profile']))).strip()[:4],'sRGB')
  display=out.with_name(out.stem+'.display.jpg');self.assertTrue(display.is_file())
  with Image.open(display) as im:self.assertEqual(im.size,(w,h))
  import json;recipe=json.loads(out.with_suffix('.json').read_text())
  self.assertEqual((recipe['output_bits'],recipe['input_bits'],recipe['full_size']),(16,16,True))
  self.assertEqual([digest(Path(self.lib.asset(i)['path'])) for i in ids],before)
 def test_aligned_8bit_and_oriented_inputs(self):
  rng=np.random.default_rng(5);base=np.kron((rng.random((60,80,3))*255).astype(np.uint8),np.ones((4,4,1),np.uint8))
  def jpg(shift):
   def w(p):
    ex=Image.Exif();ex[274]=6
    Image.fromarray(np.rot90(np.roll(base,shift,axis=1),1)).save(p,quality=97,exif=ex.tobytes())
   return w
  ids=[self.add('j%d.jpg'%i,jpg(i)) for i in range(3)]
  row=self.run_job(ids,align=True);self.assertEqual(row['status'],'done',row['error'])
  pixels=cv2.imread(row['output'],cv2.IMREAD_UNCHANGED)[...,::-1]
  self.assertEqual(pixels.shape,(240,320,3))
  # Same alignment and fusion as the established 8-bit path, at higher precision.
  jid=self.comp.submit(dict(ids=ids,format='png',align=True));deadline=time.monotonic()+60
  while self.lib.rows('SELECT status FROM jobs WHERE id=?',(jid,))[0]['status'] not in ('done','error') and time.monotonic()<deadline:time.sleep(.02)
  while self.comp.busy.locked():time.sleep(.02)
  eight=np.array(Image.open(self.lib.rows('SELECT output FROM jobs WHERE id=?',(jid,))[0]['output']))
  self.assertLess(np.abs(pixels.astype(float)/257-eight)[8:-8,8:-8].mean(),1.0)
 def test_scope_and_preview(self):
  ids=[self.add('s%d.tif'%i,lambda p,i=i:write16(p,np.full((40,50,3),30000+i,np.uint16))) for i in range(5)]
  with self.assertRaisesRegex(ValueError,'连续拖影'):self.comp.submit(dict(ids=ids,format='tiff16',fusion='clean'))
  with self.assertRaisesRegex(ValueError,'连续拖影'):self.comp.submit(dict(ids=ids[:2],format='tiff16',mode='portrait',roi=[.1,.1,.5,.5]))
  row=self.run_job(ids[:2],align=False,preview=True);self.assertEqual(row['status'],'done',row['error']);self.assertTrue(row['output'].endswith('.jpg'))

if __name__=='__main__':unittest.main()
