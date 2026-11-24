"""Independent geometry and validation controls for source-bound user strokes."""
import copy
import unittest

import numpy as np

from brush_mask import validate_brush, rasterize_frame


IDS = ['first', 'second', 'third', 'fourth', 'fifth']


def brush_for(aid='first', strokes=None):
    return {'version':1, 'confirmed':True, 'reference_id':IDS[0],
            'selection_ids':IDS[:], 'frames':[{'id':aid,'strokes':strokes or [
                {'mode':'add','radius':.05,'points':[[.5,.5]]}]}]}


class BrushMaskTests(unittest.TestCase):
    def test_confirmed_snapshot_is_owned_and_canonical(self):
        request=brush_for();before=copy.deepcopy(request)
        saved=validate_brush(request,IDS)
        self.assertEqual(request,before)
        request['selection_ids'][0]='changed';request['frames'][0]['strokes'][0]['points'][0][0]=0
        self.assertEqual(saved['selection_ids'],IDS)
        self.assertEqual(saved['frames'][0]['strokes'][0]['points'][0],[.5,.5])
        self.assertEqual(validate_brush(saved,IDS),saved)
        self.assertIsNone(validate_brush(None,IDS))

    def test_unconfirmed_changed_reference_order_or_sources_rejected(self):
        cases=[]
        for key,value in [('confirmed',False),('confirmed',1),('version',True),('version',2),
                          ('reference_id','second'),('selection_ids',list(reversed(IDS))),('frames',[])]:
            item=brush_for();item[key]=value;cases.append(item)
        item=brush_for();item['frames'][0]['id']='outside-selection';cases.append(item)
        item=brush_for();item['frames'].append(copy.deepcopy(item['frames'][0]));cases.append(item)
        item=brush_for();item['extra']='unexpected';cases.append(item)
        item=brush_for();item['frames'][0]['extra']=True;cases.append(item)
        item=brush_for();item['frames'][0]['strokes'][0]['extra']=True;cases.append(item)
        for item in cases:
            with self.subTest(item=item):
                with self.assertRaises(ValueError):validate_brush(item,IDS)

    def test_points_radius_modes_and_all_three_size_budgets(self):
        cases=[]
        for key,value in [('mode','replace'),('radius',float('nan')),('radius',True),('radius',0),
                          ('radius',.25001),('points',[]),('points',[[1.01,.5]]),
                          ('points',[[.5,False]]),('points',[[.5,float('inf')]]),('points',[[.5,.5,1]]),
                          ('points',[[.5,.5]]*2001)]:
            item=brush_for();item['frames'][0]['strokes'][0][key]=value;cases.append(item)
        item=brush_for();item['frames'][0]['strokes']*=401;cases.append(item)
        item=brush_for();item['frames'][0]['strokes']=[
            {'mode':'add','radius':.05,'points':[[.5,.5]]*2000} for _ in range(7)];cases.append(item)
        item=brush_for();item['frames'][0]['strokes'][0]['mode']='erase';cases.append(item)
        for i,item in enumerate(cases):
            with self.subTest(case=i):
                with self.assertRaises(ValueError):validate_brush(item,IDS)

    def test_circular_tap_and_capsule_geometry_at_two_output_scales(self):
        payload=validate_brush(brush_for(),IDS)
        for factor in (1,2,5):
            h,w=100*factor,200*factor
            mask=rasterize_frame(payload,'first',(h,w,3))
            self.assertEqual(mask.dtype,np.bool_)
            self.assertTrue(mask[50*factor,100*factor])
            self.assertTrue(mask[50*factor,104*factor])
            self.assertFalse(mask[50*factor,108*factor])
            self.assertFalse(mask[58*factor,100*factor])
        payload=validate_brush(brush_for(strokes=[{'mode':'add','radius':.03,
                                                  'points':[[.2,.3],[.8,.7]]}]),IDS)
        mask=rasterize_frame(payload,'first',(100,200))
        for y,x in ((30,40),(40,70),(50,100),(60,130),(70,160)):
            self.assertTrue(mask[y,x],(y,x))
        self.assertFalse(mask[15,100]);self.assertFalse(mask[85,100])

    def test_eraser_restores_only_manual_selection_and_other_frames_stay_empty(self):
        payload=validate_brush(brush_for(strokes=[
            {'mode':'add','radius':.06,'points':[[.3,.5],[.7,.5]]},
            {'mode':'erase','radius':.02,'points':[[.5,.5]]}]),IDS)
        mask=rasterize_frame(payload,'first',(100,200))
        self.assertFalse(mask[50,100]);self.assertTrue(mask[50,105]);self.assertTrue(mask[50,62])
        self.assertFalse(rasterize_frame(payload,'second',(100,200)).any())
        automatic=np.zeros(mask.shape,bool);automatic[50,100]=True
        self.assertTrue((automatic|mask)[50,100], 'Manual erasing cannot undo independent automatic evidence')

    def test_all_erased_is_observable_and_edge_strokes_are_clipped_to_image(self):
        strokes=[{'mode':'add','radius':.05,'points':[[.5,.5]]},
                 {'mode':'erase','radius':.05,'points':[[.5,.5]]}]
        self.assertFalse(rasterize_frame(validate_brush(brush_for(strokes=strokes),IDS),'first',(100,200)).any())
        payload=validate_brush(brush_for(strokes=[{'mode':'add','radius':.05,'points':[[0,0],[1,0]]}]),IDS)
        mask=rasterize_frame(payload,'first',(100,200))
        self.assertTrue(mask[0].all());self.assertFalse(mask[-1].any())
        with self.assertRaises(ValueError):rasterize_frame(payload,'first',(0,100))
        with self.assertRaises(ValueError):rasterize_frame(payload,'first',(100,4001))


if __name__=='__main__':unittest.main()
