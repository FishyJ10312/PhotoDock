"""Shared background evidence, explicitly separate from clean colour rights."""
import itertools
import numpy as np


def _spatial(points):
    if len(points) < 6:
        return False
    eig = np.linalg.eigvalsh(np.cov(np.asarray(points, np.float64).T))
    return bool(eig[0] >= 1 and eig[0] / max(eig[1], 1e-12) >= .04)


def shared_background_groups(reference_index, reference_points, records, support, domain, original_colour_inventory):
    """Do not equate pairwise matches, geometry hulls or missing data with RGB.

    For a verification reference different from output0, source0 is a mandatory
    geometry bridge, never a hidden colour donor. The verification reference
    contributes its own real colour only if its old original geometry qualified.
    All new edges retain discovery identities and complete spatial holdouts.
    """
    allowed = set(original_colour_inventory) - {0}
    nodes = []
    for source, record in sorted(records.items()):
        if source == reference_index:
            continue
        for plane, model in enumerate(record['fields'].get('models', [])):
            if model['accepted'] and model['selection'] == 'original':
                nodes.append((source, plane, set(model['discovery_reference_ids'])))
    groups = []
    for chosen in itertools.combinations(nodes, 3):
        sources = [node[0] for node in chosen]
        if len(set(sources)) != 3:
            continue
        if reference_index == 0:
            if not set(sources) <= allowed:
                continue
            donors = sources.copy()
        else:
            if reference_index not in allowed or 0 not in sources:
                continue
            others = [s for s in sources if s != 0]
            if not set(others) <= allowed:
                continue
            donors = [reference_index, *others]
        common = sorted(set.intersection(*(node[2] for node in chosen)))
        if not _spatial(reference_points[common]):
            continue
        mask = domain.copy()
        for source, plane, _ in chosen:
            mask &= support[source] == plane
        if not mask.any():
            continue
        groups.append({'verification_reference': reference_index, 'output_main': 0,
                       'geometry_sources': sources, 'planes': [node[1] for node in chosen],
                       'colour_sources': donors, 'common_reference_anchor_ids': common,
                       'geometry_domain_pixels': int(mask.sum()),
                       'no_shadow_colour_not_certified_by_geometry': True})
    return groups
