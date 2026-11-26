"""Closed-eye planning for group rescue; the Vision helper itself is exercised on the Mac."""
import json,subprocess,unittest
from unittest.mock import patch
import vision_faces as vf

def face(x,y,left=.3,right=.3,quality=.5):
 return {'box':[x,y,.1,.12],'left_eye':left,'right_eye':right,'quality':quality,'confidence':.99}

class PlanTests(unittest.TestCase):
 def test_closed_eyes_get_best_open_source_and_open_faces_are_left_alone(self):
  images=[{'faces':[face(.1,.2),face(.5,.2,left=.05,right=.06)]},
          {'faces':[face(.51,.21,quality=.4),face(.11,.2,left=.04)]},
          {'faces':[face(.5,.19,quality=.7),face(.1,.21,quality=.9)]}]
  people=vf.plan(images)
  self.assertEqual([p['status'] for p in people],['ok','replace'])
  self.assertIsNone(people[0]['recommended_frame'])
  self.assertEqual(people[1]['recommended_frame'],2)
  self.assertEqual(people[1]['frames'],[0,1,2])
 def test_closed_everywhere_is_reported_not_guessed(self):
  images=[{'faces':[face(.3,.3,left=.05)]},{'faces':[face(.3,.3,right=.02)]}]
  self.assertEqual(vf.plan(images)[0]['status'],'no_open_source')
 def test_unmatched_positions_are_not_paired(self):
  images=[{'faces':[face(.1,.1,left=.05)]},{'faces':[face(.7,.7)]}]
  p=vf.plan(images)[0];self.assertEqual(p['frames'],[0]);self.assertEqual(p['status'],'no_open_source')
 def test_missing_landmarks_are_unknown(self):
  images=[{'faces':[{'box':[.2,.2,.1,.1]}]},{'faces':[{'box':[.2,.2,.1,.1]}]}]
  self.assertEqual(vf.plan(images)[0]['status'],'unknown')
 def test_face_region_stays_inside_frame(self):
  r=vf.face_region([.0,.0,.2,.2],100,100);self.assertEqual(r[:2],[0.,0.]);self.assertTrue(all(0<=v<=1 for v in r))

class HelperTests(unittest.TestCase):
 def test_missing_helper_is_clear(self):
  with patch.object(vf,'helper_path',return_value=vf.Path('/nonexistent/helper')):
   self.assertFalse(vf.available())
   with self.assertRaisesRegex(ValueError,'手动'):vf.analyse(['/x.jpg'])
 def test_runner_output_is_validated(self):
  fake=vf.Path(__file__)
  with patch.object(vf,'helper_path',return_value=fake):
   ok=lambda cmd,**k:subprocess.CompletedProcess(cmd,0,json.dumps({'images':[{'faces':[]}]}),'')
   self.assertEqual(vf.analyse(['/a.jpg'],runner=ok),[{'faces':[]}])
   bad=lambda cmd,**k:subprocess.CompletedProcess(cmd,0,'{"images":[]}','')
   with self.assertRaisesRegex(ValueError,'无效'):vf.analyse(['/a.jpg'],runner=bad)
   failed=lambda cmd,**k:subprocess.CompletedProcess(cmd,1,'','boom')
   with self.assertRaisesRegex(ValueError,'未能完成'):vf.analyse(['/a.jpg'],runner=failed)

if __name__=='__main__':unittest.main()
