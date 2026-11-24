from pathlib import Path
import sys,time,unittest
Q=Path(__file__).resolve().parent
sys.path[:0]=[str(Q.parent/'v0616-visible-background-surfaces'),str(Q.parent/'v0613-shared-surfaces')]
import numpy as np
from control_fixtures import fixtures
from native_path_trace import trace_native_path
from path_certificate import certify


def setup():
    c=fixtures()[0];points=c['reference']['points'];shape=c['reference']['gray'].shape
    nodes={i:{'gray':c['reference']['gray'].copy(),'visible':np.ones(shape,bool)} for i in [23,16,8,0]}
    return points,nodes,np.ones(shape,np.int16),np.full(shape,101,np.int16)


class NativePathTraceTest(unittest.TestCase):
    def run_path(self,p,nodes,labels,components):
        return trace_native_path([23,16,8,0],p,np.arange(len(p),dtype=np.int32),np.ones(len(p),np.int16),np.full(len(p),101,np.int16),nodes,labels,components,deadline=time.monotonic()+10)

    def test_static_light_changes_are_measured_with_native_closures(self):
        p,n,l,c=setup();gray=n[23]['gray']
        n[16]['gray']=np.rint(gray*.7+25).astype(np.uint8);n[8]['gray']=np.rint(gray*.9+9).astype(np.uint8)
        rows,a=self.run_path(p,n,l,c);r=rows[0]
        self.assertEqual(r['measured_queries'],len(p));self.assertLess(r['maximum_walk_length_bound_px'],.5)
        self.assertLess(r['maximum_reverse_closure_px'],.3);self.assertLess(r['maximum_direct_native_closure_px'],.3)
        self.assertEqual(a['forward_positions'].shape,(4,len(p),2))

    def test_real_one_pixel_hops_accumulate_even_when_each_loop_closes(self):
        p,n,l,c=setup();gray=n[23]['gray']
        for shift,i in enumerate([23,16,8,0]):n[i]['gray']=np.roll(gray,shift,axis=1)
        rows,a=self.run_path(p,n,l,c);r=rows[0]
        self.assertEqual(r['measured_queries'],len(p))
        self.assertAlmostEqual(float(np.median(a['terminal_displacement_px'])),3,places=2)
        self.assertLess(r['maximum_reverse_closure_px'],.3)
        edges=[{'whole_role_accepted':True,'maximum_complete_geometry_error_px':.08,'maximum_observed_cycle_px':.02}]*3
        self.assertFalse(certify(edges,r,material_identity_verified=True)['accepted_geometry'])

    def test_actual_middle_visibility_loss_preserves_fixed_queries_and_fails(self):
        p,n,l,c=setup();x,y=np.rint(p[20]).astype(int)
        n[16]['visible'][y-10:y+11,x-10:x+11]=False
        rows,a=self.run_path(p,n,l,c);r=rows[0]
        self.assertEqual(r['predeclared_visible_queries'],len(p));self.assertLess(r['measured_queries'],len(p))
        self.assertIn(20,r['unresolved_query_ids']);self.assertIsNone(r['maximum_terminal_displacement_px'])
        self.assertEqual(len(a['fixed_query_ids']),len(p))


if __name__=='__main__':unittest.main()
