"""Choose an actual, three-observation-supported reference before darkness tests.

A single bright outlier must not veto an otherwise coherent background group.
No averaging or relighting of output RGB, and no weaker clear/texture gate.
"""
import numpy as np


def coherent_reference(codes, luminance, eligible, *, clear_codes=6., min_views=3):
    if codes.ndim!=4 or codes.shape[-1]!=3 or luminance.shape!=codes.shape[:3] or eligible.shape!=luminance.shape or eligible.dtype!=bool:
        raise ValueError('Matching observed RGB code stack required')
    n,h,w=luminance.shape
    if n>30 or min_views<3 or clear_codes>6 or clear_codes<0:
        raise ValueError('Bounded references with unchanged minimum evidence required')
    if not np.isfinite(codes).all() or not np.isfinite(luminance).all():
        raise ValueError('Finite observed samples required')
    fallback=np.where(eligible,luminance,-1).argmax(0)
    result=fallback.copy();brightness=np.full((h,w),-1.,dtype=np.float32)
    for i in range(n):
        group=(np.max(np.abs(codes-codes[i]),axis=-1)<=clear_codes)&eligible
        supported=(group.sum(0)>=min_views)&eligible[i]
        better=supported&(luminance[i]>brightness)
        result[better]=i;brightness[better]=luminance[i][better]
    return result
