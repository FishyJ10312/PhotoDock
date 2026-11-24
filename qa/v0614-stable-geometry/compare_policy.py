"""Fair choice-only comparison on identical points, thresholds and supports."""
from pathlib import Path
import json
import numpy as np
Q = Path(__file__).resolve().parent
reports = []
for key in 'ab':
    root = Q / 'exact-selection' / key
    result = json.loads((root / 'result.json').read_text())
    support = np.load(root / 'support.npy', mmap_mode='r'); domain = np.load(root / 'domain.npy')
    old = np.zeros(domain.shape, bool); current = np.load(root / 'three-view-correspondence.npy')
    records = {i: json.loads((root / f'{i:02d}-fields.json').read_text()) for i in range(1, 24)}
    for group in result['shared_groups']:
        pairs = list(zip(group['sources'], group['planes']))
        if not all(records[i]['fields']['models'][j]['comparison']['candidate']['accepted'] for i, j in pairs):
            continue
        region = domain.copy()
        for i, j in pairs:
            region &= support[i] == j
        old |= region
    assert not (old & ~current).any()
    scopes = json.loads((root / 'whole-scopes.json').read_text()); rows = []
    for index, row in enumerate(scopes):
        mask = np.load(root / f'scope-{index:02d}.npy')
        rows.append({'source': row['source'], 'world_box': row['world_box'], 'pixels': int(mask.sum()),
                     'candidate_only_geometric_pixels': int((mask & old).sum()),
                     'original_first_geometric_pixels': int((mask & current).sum()),
                     'candidate_only_whole': bool(np.all(old[mask])),
                     'original_first_whole': bool(np.all(current[mask]))})
    reports.append({'scene': key, 'same_complete_frozen_discovery_and_holdout': True,
                    'same_exact_support_and_unchanged_gates': True,
                    'counterfactual_is_old_candidate_only_choice_with_new_common_validation_not_literal_QA0613_export': True,
                    'candidate_only_geometric_pixels': int(old.sum()), 'original_first_geometric_pixels': int(current.sum()),
                    'original_domain_pixels': int(domain.sum()),
                    'candidate_only_whole_scopes': sum(r['candidate_only_whole'] for r in rows),
                    'original_first_whole_scopes': sum(r['original_first_whole'] for r in rows), 'scopes': rows})
path = Q / 'fair-policy-comparison.json'; assert not path.exists()
path.write_text(json.dumps(reports, indent=2) + '\n')
print(json.dumps([{k: v for k, v in r.items() if k != 'scopes'} for r in reports], indent=2))
