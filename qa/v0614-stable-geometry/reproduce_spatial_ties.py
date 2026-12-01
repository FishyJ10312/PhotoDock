"""The old nearest-three test can miss a fifth coincident conflicting anchor."""
from pathlib import Path
import argparse, json, sys
Q = Path(__file__).resolve().parent; sys.path[:0] = [str(Q.parent / 'v0613-shared-surfaces')]
import cv2
import numpy as np
from shared_surfaces import _label_points
parser = argparse.ArgumentParser(); parser.add_argument('--fixed', action='store_true')
if parser.parse_args().fixed:
    from stable_support import label_points as _label_points
training = np.array([[40, 40]] * 5 + [[0, 0], [80, 0], [80, 80], [0, 80]], np.float32)
labels = np.array([0, 0, 0, 0, 1, 0, 0, 0, 0], int)
hull = np.array([[0, 0], [80, 0], [80, 80], [0, 80]], np.float32).reshape(-1, 1, 2)
rows = []
for seed in range(20):
    cv2.setRNGSeed(seed)
    label = int(_label_points(np.array([[40, 40]], np.float32), training, labels, [hull, hull])[0])
    rows.append({'seed': seed, 'label': label})
print(json.dumps(rows), flush=True)
assert all(r['label'] == -1 for r in rows), 'A tied conflicting anchor is missed; authorization depends on tree ordering'
