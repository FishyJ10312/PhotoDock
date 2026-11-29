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
  images=[{'faces':[face(.3,.3,left=.05,right=.05)]},{'faces':[face(.3,.3,left=.04,right=.02)]}]
  self.assertEqual(vf.plan(images)[0]['status'],'no_open_source')
 def test_unmatched_positions_are_not_paired(self):
  images=[{'faces':[face(.1,.1,left=.05,right=.05)]},{'faces':[face(.7,.7)]}]
  p=vf.plan(images)[0];self.assertEqual(p['frames'],[0]);self.assertEqual(p['status'],'no_open_source')
 def test_missing_landmarks_are_unknown(self):
  images=[{'faces':[{'box':[.2,.2,.1,.1]}]},{'faces':[{'box':[.2,.2,.1,.1]}]}]
  self.assertEqual(vf.plan(images)[0]['status'],'unknown')
 def test_people_are_numbered_left_to_right(self):
  images=[{'faces':[face(.6,.2),face(.1,.2,left=.05,right=.05)]},{'faces':[face(.1,.2),face(.6,.2)]}]
  p=vf.plan(images);self.assertEqual([x['box'][0] for x in p],[.1,.6]);self.assertEqual(p[0]['status'],'replace')
 def test_measured_closed_and_squint_values(self):
  # Values from the 2026-11-29 public group-burst acceptance (S2 P2, S6 P3).
  self.assertEqual(vf.eye_state({'left_eye':.154,'right_eye':.162}),'closed')
  self.assertEqual(vf.eye_state({'left_eye':.146,'right_eye':.204}),'uncertain')
  self.assertEqual(vf.eye_state({'left_eye':.149,'right_eye':.195}),'uncertain')
  self.assertEqual(vf.eye_state({'left_eye':.25,'right_eye':.3}),'open')
 def test_squint_is_not_replaced_automatically_but_gets_a_suggestion(self):
  images=[{'faces':[face(.3,.3,left=.146,right=.204)]},{'faces':[face(.3,.3)]}]
  p=vf.plan(images)[0]
  self.assertEqual(p['status'],'uncertain');self.assertIsNone(p['recommended_frame']);self.assertEqual(p['suggested_frame'],1)
 def test_lowered_or_turned_heads_and_half_open_eyes_are_not_sources(self):
  down=dict(face(.3,.3,quality=.9),pitch=.6);turned=dict(face(.3,.3,quality=.9),yaw=-.8)
  half=face(.3,.3,left=.2,right=.3,quality=.9);good=face(.3,.3,quality=.2)
  images=[{'faces':[face(.3,.3,left=.05,right=.05)]},{'faces':[down]},{'faces':[turned]},{'faces':[half]},{'faces':[good]}]
  p=vf.plan(images)[0]
  self.assertEqual(p['recommended_frame'],4);self.assertEqual(p['usable_frames'],[4]);self.assertEqual(p['frames'],[0,1,2,3,4])
  images=images[:4]
  self.assertEqual(vf.plan(images)[0]['status'],'no_open_source')
 def test_pose_is_compared_with_the_main_face(self):
  # A whole group at 3/4 profile (measured yaw -0.72..-0.84) can still swap faces.
  main=dict(face(.3,.3,left=.05,right=.05),yaw=-.84,pitch=.0)
  similar=dict(face(.3,.3),yaw=-.73,pitch=.05);frontal=dict(face(.3,.3,quality=.9),yaw=.0,pitch=.0)
  p=vf.plan([{'faces':[main]},{'faces':[frontal]},{'faces':[similar]}])[0]
  self.assertEqual(p['usable_frames'],[2]);self.assertEqual(p['recommended_frame'],2)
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
