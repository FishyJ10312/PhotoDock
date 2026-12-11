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
 def test_burst_drift_is_removed_before_matching(self):
  # 2026-12-11 A7M5 group burst: a later frame sat 2.3% lower, more than half a back-row face.
  row=lambda dy,closed=None:[dict(face(.1+.15*i,.3+dy),**({'left_eye':.05,'right_eye':.05} if i==closed else {})) for i in range(5)]
  p=vf.plan([{'faces':row(0,closed=2)},{'faces':row(.06)}])
  self.assertEqual([x['frames'] for x in p],[[0,1]]*5);self.assertEqual(p[2]['recommended_frame'],1)
 def test_blink_is_judged_against_the_same_persons_eyes(self):
  # Smiling, narrow eyes (.12) in every frame are this person's open eyes; a drop to .05 is a blink.
  narrow=lambda v,q=.5:face(.3,.3,left=v,right=v,quality=q)
  p=vf.plan([{'faces':[narrow(.12)]},{'faces':[narrow(.13)]},{'faces':[narrow(.05)]}])[0]
  self.assertEqual(p['status'],'ok');self.assertEqual(p['eye_baseline'],.12)
  p=vf.plan([{'faces':[narrow(.05)]},{'faces':[narrow(.12,.3)]},{'faces':[narrow(.13,.6)]}])[0]
  self.assertEqual(p['status'],'replace');self.assertEqual(p['recommended_frame'],2)
 def test_region_stays_off_a_neighbours_face(self):
  # A face standing just above and behind (2026-12-11 burst) must not be pasted half from another frame.
  front=face(.5,.4);behind=face(.48,.24)
  p=vf.plan([{'faces':[front,behind]},{'faces':[front,behind]}])
  r=[x for x in p if x['box']==front['box']][0]['region']
  self.assertFalse(vf._hits(r,behind['box']));self.assertGreater(r[1],.24+.12*.8)
  self.assertLessEqual(r[0],.5);self.assertGreaterEqual(r[2],.6)
  alone=vf.plan([{'faces':[face(.5,.4)]},{'faces':[face(.5,.4)]}])[0]
  self.assertEqual(alone['region'],vf.face_region([.5,.4,.1,.12],1,1))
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
