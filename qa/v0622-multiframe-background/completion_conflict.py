"""Keep native completion proposals unless actual static background conflicts.

This does not admit RGB background samples or label unknown pixels as truth.
Three exposed background sources remain required by the separate sampler.
"""
import numpy as np
def complete_with_conflicts(semantic,native_proposal,static_background,keep=None):
    if semantic.dtype!=bool or native_proposal.dtype!=bool or static_background.dtype!=bool or semantic.shape!=native_proposal.shape or semantic.shape!=static_background.shape:
        raise ValueError('Matching original subject, native proposal and measured background required')
    add=native_proposal&~semantic;accepted=add&~static_background
    result=semantic|accepted
    if keep is not None:
        if keep.shape!=semantic.shape or keep.dtype!=bool:raise ValueError('Matching explicit user protection required')
        result &= ~keep
    return result,{'existing_subject_subtraction':int((semantic&~result).sum()),'native_additions':int(add.sum()),
                   'measured_background_conflicts':int((add&static_background).sum()),'retained_native_additions':int(accepted.sum()),
                   'unconfirmed_completion_proposal_not_clean_RGB_admission':True,'confirmation_required':True}
