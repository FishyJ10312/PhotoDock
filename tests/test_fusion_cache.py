"""Streaming cache correctness, corruption handling, and descriptor lifetime."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import numpy as np
from stacking import TemporalStack
from fusion_baseline_v046 import TemporalStack as Previous
from check_fusion_fallback_v046 import fuse,fixture


class FusionCacheTests(unittest.TestCase):
    def make_stack(self, parent):
        stack=TemporalStack(parent,5,(35,17,3))
        for i in range(5):stack.add(i,np.full(stack.shape,.2+i*.001,np.float32),np.ones(stack.shape[:2],bool))
        return stack

    def test_pixels_and_reports_identical_across_tail_tiles_masks_and_fallback(self):
        rng=np.random.default_rng(7109)
        for shape,n in [((1,3,3),5),((17,29,3),8),((33,47,3),30)]:
            frames=[rng.uniform(0,1,shape).astype(np.float32) for _ in range(n)]
            masks=[np.ones(shape[:2],bool)]+[rng.random(shape[:2])>.2 for _ in range(n-1)]
            frames[-1][0,0,1]=np.nan
            with self.subTest(shape=shape,n=n):
                old,old_report=fuse(Previous,frames,masks);new,report=fuse(TemporalStack,frames,masks)
                np.testing.assert_array_equal(new,old);self.assertEqual(report,old_report)
        old,old_report=fuse(Previous,fixture(7121));new,report=fuse(TemporalStack,fixture(7121))
        np.testing.assert_array_equal(new,old);self.assertEqual(report,old_report)

    def test_one_open_per_frame_closes_descriptors_and_finish_is_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            stack=self.make_stack(tmp);opened=[];original=Path.open;progress=[]
            def track(path,*args,**kw):
                file=original(path,*args,**kw);opened.append(file);return file
            try:
                with patch.object(Path,'open',track):first,report=stack.finish(progress.append)
                self.assertEqual(len(opened),5);self.assertTrue(all(f.closed for f in opened))
                self.assertEqual(progress,[16/35,32/35,1.])
                # Both header versions supported by the reader preserve identical data.
                values=np.load(stack.frames[-1],allow_pickle=False)
                with stack.frames[-1].open('wb') as f:np.lib.format.write_array(f,values,version=(2,0),allow_pickle=False)
                second,report2=stack.finish();np.testing.assert_array_equal(first,second);self.assertEqual(report,report2)
            finally:stack.close()

    def test_rejects_corrupt_header_shape_dtype_order_length_and_closes_readers(self):
        for kind in ['header','unsupported_header','shape','dtype','fortran','short','trailing']:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as tmp:
                stack=self.make_stack(tmp);target=stack.frames[2]
                if kind=='header':target.write_bytes(b'broken')
                elif kind=='unsupported_header':
                    with target.open('wb') as f:np.lib.format.write_array(f,np.zeros(stack.shape,np.float16),version=(3,0),allow_pickle=False)
                elif kind in ('shape','dtype','fortran'):
                    values=np.ones((34,17,3) if kind=='shape' else stack.shape,np.float32 if kind=='dtype' else np.float16)
                    if kind=='fortran':values=np.asfortranarray(values)
                    with target.open('wb') as f:np.save(f,values)
                elif kind=='short':target.write_bytes(target.read_bytes()[:-2])
                else:
                    with target.open('ab') as f:f.write(b'xx')
                opened=[];original=Path.open
                def track(path,*args,**kw):
                    f=original(path,*args,**kw);opened.append(f);return f
                try:
                    with patch.object(Path,'open',track),self.assertRaises((ValueError,EOFError)):stack.finish()
                    self.assertTrue(all(f.closed for f in opened))
                finally:stack.close()
                self.assertFalse(Path(stack.temp.name).exists())

    def test_callback_failure_closes_all_readers_and_cleanup_is_owned(self):
        with tempfile.TemporaryDirectory() as tmp:
            unrelated=Path(tmp)/'keep.npy';unrelated.write_bytes(b'keep')
            stack=self.make_stack(tmp);opened=[];original=Path.open
            def track(path,*args,**kw):
                f=original(path,*args,**kw);opened.append(f);return f
            def fail(progress):raise RuntimeError('cancelled')
            try:
                with patch.object(Path,'open',track),self.assertRaisesRegex(RuntimeError,'cancelled'):stack.finish(fail)
                self.assertEqual(len(opened),5);self.assertTrue(all(f.closed for f in opened))
            finally:stack.close()
            self.assertEqual(unrelated.read_bytes(),b'keep')

    def test_truncation_between_tiles_is_reported_without_partial_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            stack=self.make_stack(tmp)
            def truncate(progress):
                if progress<1:
                    with stack.frames[0].open('r+b') as f:f.truncate(128+16*17*3*2)
            try:
                with self.assertRaisesRegex(ValueError,'读取不完整'):stack.finish(truncate)
            finally:stack.close()
