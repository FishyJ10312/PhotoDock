"""Tell the movers of a time composite apart, so the photographer can choose which to keep.

sequence_composite.SequenceAnalysis measures every frame's connected foreground
regions. Here regions are linked across frames into tracks. A track that
travels is a subject; one that stays put is flicker or the ghost of something
that stood still. A shadow or a piece of gear that travels with a subject is
attached to it. Geometry, size and mean colour only: no recognition model, so
a subject has no name here and two people moving together count as one.
"""
import math

import cv2
import numpy as np

from sequence_composite import SequenceRefused, edge_radius

MAX_GAP = 2             # frames a track may go unseen and still continue
STITCH_GAP = 8          # frames a moving track may be lost (merged with something else) and resume
REACH = 2.5             # body sizes a region may jump between frames while its speed is unknown
REACH_PREDICTED = 1.5   # body sizes it may be off its predicted position
AREA_RATIO = 3.
COLOUR_LIMIT = 90.      # sRGB codes between mean colours
MOVER_TRAVEL = 1.5      # body sizes a track must span to be a subject
MOVER_DIRECT = .35      # span / path length; random flicker wanders without getting anywhere
PART_AREA = .35         # a part that is not a shadow is at most this share of its subject
PART_SLACK = 1.         # ... and its place relative to the subject changes by at most this many body sizes
SHADOW_REACH = 4.       # body sizes a shadow may be away from its subject (a jump lifts the subject off it)
SHADOW_ALONG = .25      # share of the subject's displacement its shadow makes in the same direction
PART_DRIFT = .6         # relative motion of a part, as a share of the subject's own motion
SHADOW_PART = .6        # share of shadow-like pixels that makes a region a shadow
GHOST_FRAMES = .2       # a still region seen in this share of frames is where something stood in the plate
GHOST_AREA = .3         # ... if it is at least this share of the subject's size
PERSON_SHARE = .5       # a mover the person model covers this much is listed before every mover it does not


def _size(region):
    return math.sqrt(region['area'])


def _labels(region):
    return region.get('labels', [region['label']])


def _cost(prior, region, predicted, gap, speed_known, loose=False):
    """How badly a region continues a track, or None when it cannot. loose: for picking a lost track up again,
    when the region may have changed a lot (half hidden, or merged with something for a while)."""
    scale = math.sqrt(max(prior['area'], region['area']))
    ratio = max(prior['area'], region['area']) / min(prior['area'], region['area'])
    distance = math.dist(region['centre'], predicted)
    colour = max(abs(a - b) for a, b in zip(prior['colour'], region['colour']))
    slack = 2 if loose else 1
    reach = REACH if loose or not speed_known else REACH_PREDICTED
    if ratio > AREA_RATIO * slack or colour > COLOUR_LIMIT * slack or distance > reach * scale * gap:
        return None
    return distance / scale + math.log(ratio) + colour / 60


def _velocity(track, order):
    if len(track['frames']) < 2:
        return None
    a, b = track['frames'][-2:]
    return (np.subtract(track['obs'][b]['centre'], track['obs'][a]['centre'])) / (order[b] - order[a])


def link(regions):
    """Greedy cheapest-first linking of each frame's regions to the tracks so far."""
    used = [frame for frame, found in enumerate(regions) if found is not None]
    order = {frame: rank for rank, frame in enumerate(used)}
    tracks = []
    for frame in used:
        pairs = []
        for t, track in enumerate(tracks):
            last = track['frames'][-1]
            gap = order[frame] - order[last]
            if gap > MAX_GAP + 1:
                continue
            velocity = _velocity(track, order)
            predicted = np.add(track['obs'][last]['centre'], 0 if velocity is None else velocity * gap)
            for r, region in enumerate(regions[frame]):
                cost = _cost(track['obs'][last], region, predicted, gap, velocity is not None)
                if cost is not None:
                    pairs.append((cost, t, r))
        linked_tracks, linked_regions = set(), set()
        for _, t, r in sorted(pairs):
            if t not in linked_tracks and r not in linked_regions:
                linked_tracks.add(t)
                linked_regions.add(r)
                tracks[t]['obs'][frame] = regions[frame][r]
                tracks[t]['frames'].append(frame)
        for r, region in enumerate(regions[frame]):
            if r not in linked_regions:
                tracks.append({'obs': {frame: region}, 'frames': [frame]})
    return _stitch(tracks, order), order


def _stitch(tracks, order):
    """Rejoin a moving track that was lost for a few frames, e.g. while it passed in front of other foreground."""
    gone = set()
    for a in tracks:
        while id(a) not in gone:
            velocity = _velocity(a, order)
            last = a['obs'][a['frames'][-1]]
            if velocity is None or np.linalg.norm(velocity) < .15 * _size(last):
                break
            best = None
            for b in tracks:
                gap = order[b['frames'][0]] - order[a['frames'][-1]]
                # gap 0: on its last frame the region came apart, and the other piece is what carries on
                if b is a or id(b) in gone or not 0 <= gap <= STITCH_GAP or len(b['frames']) < 2:
                    continue
                cost = _cost(last, b['obs'][b['frames'][0]], np.add(last['centre'], velocity * gap), max(gap, 1), True,
                             loose=True)
                if cost is not None and (best is None or cost < best[0]):
                    best = (cost, b)
            if best is None:
                break
            shared = a['frames'][-1] if best[1]['frames'][0] == a['frames'][-1] else None
            both = shared is not None and dict(last, labels=_labels(last) + _labels(best[1]['obs'][shared]))
            a['obs'].update(best[1]['obs'])
            if shared is not None:
                a['obs'][shared] = both
            a['frames'] += [frame for frame in best[1]['frames'] if frame != shared]
            gone.add(id(best[1]))
    return [track for track in tracks if id(track) not in gone]


def _describe(track):
    regions = [track['obs'][frame] for frame in track['frames']]
    centres = np.array([region['centre'] for region in regions])
    path = float(np.linalg.norm(np.diff(centres, axis=0), axis=1).sum())
    span = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    size = float(np.median([_size(region) for region in regions]))
    whole = float(np.mean([not region['edge'] for region in regions]))
    track.update(centres=centres, path=path, span=span, size=size,
                 area=float(np.median([region['area'] for region in regions])),
                 shadow=float(np.median([region['shadow'] for region in regions])),
                 mover=len(regions) >= 3 and span >= MOVER_TRAVEL * size and span >= MOVER_DIRECT * path,
                 score=span * size * (.5 + whole))
    return track


def _travels_with(part, subject):
    common = [frame for frame in part['frames'] if frame in subject['obs']]
    if len(common) < max(3, .6 * len(part['frames'])):
        return False
    theirs = np.array([part['obs'][frame]['centre'] for frame in common])
    ours = np.array([subject['obs'][frame]['centre'] for frame in common])
    offsets = theirs - ours
    own = float(np.linalg.norm(np.diff(ours, axis=0), axis=1).sum())
    relative = float(np.linalg.norm(np.diff(offsets, axis=0), axis=1).sum())
    if own < subject['size']:    # it has to come along, not just be near
        return False
    if part['shadow'] < SHADOW_PART:    # gear: small, and it keeps its place beside the subject
        slack = float(np.linalg.norm(offsets.max(axis=0) - offsets.min(axis=0)))
        return (relative <= PART_DRIFT * own and part['area'] <= PART_AREA * subject['area']
                and slack <= PART_SLACK * subject['size'])
    # A shadow stays on the ground while the subject leaves it, so only its heading has to agree.
    net = ours[-1] - ours[0]
    along = float(np.dot(theirs[-1] - theirs[0], net)) / max(float(np.dot(net, net)), 1e-6)
    return along >= SHADOW_ALONG and float(np.median(np.linalg.norm(offsets, axis=1))) <= SHADOW_REACH * subject['size']


class Subjects:
    """The subjects of one analysed sequence, most prominent first (id 1 is preselected).

    people: optional per-frame boolean masks (None where unknown) from a person
    model at analysis size. They only move people up the list; nothing here
    depends on a model being installed. Without them the order is by how far
    and how large: a bus crossing the whole frame then comes before the athlete.
    """
    def __init__(self, analysis, people=None):
        self.analysis = analysis
        self.used = [frame for frame, found in enumerate(analysis.regions) if found is not None]
        tracks, _ = link(analysis.regions)
        self.tracks = [_describe(track) for track in tracks]
        for track in self.tracks:
            track['person'] = self._person_share(track, people) if people is not None else None
        movers = sorted((t for t in self.tracks if t['mover']),
                        key=lambda t: (t['shadow'] >= SHADOW_PART, (t['person'] or 0) < PERSON_SHARE, -t['score']))
        # A shadow is never ahead of what casts it, however long the evening makes it.
        self.groups = {}       # subject id -> [main track, parts...]
        taken = set()
        for main in movers:
            if id(main) in taken:
                continue
            taken.add(id(main))
            parts = [t for t in self.tracks if id(t) not in taken and _travels_with(t, main)]
            taken.update(id(t) for t in parts)
            self.groups[len(self.groups) + 1] = [main] + parts
        self.stills = [t for t in self.tracks if id(t) not in taken]

    def _person_share(self, track, people):
        shares = [float(people[frame][self.analysis.labels[frame] == region['label']].mean())
                  for frame, region in track['obs'].items() if people[frame] is not None]
        return float(np.median(shares)) if shares else None

    def listing(self):
        return [{'id': sid, 'name': '', 'default': sid == 1, 'frames': sorted(group[0]['frames']),
                 'person_share': None if group[0]['person'] is None else round(group[0]['person'], 3),
                 'merged_frames': self.merged(sid),
                 'ghosts': [{'frames': len(t['frames']), 'area': round(t['area']),
                             'centre': [round(float(v)) for v in np.median(t['centres'], axis=0)]}
                            for t in self._ghosts(group[0])],
                 'travel_px': round(group[0]['span'], 1), 'size_px': round(group[0]['size'], 1),
                 'shadow_share': round(group[0]['shadow'], 3),
                 'parts': len(group) - 1, 'shadow_parts': sum(t['shadow'] >= SHADOW_PART for t in group[1:])}
                for sid, group in self.groups.items()]

    def merged(self, sid):
        """Frames in which something else is inside the subject's region, so it cannot be cut out alone there."""
        main, frames = self.groups[sid][0], set()
        for track in self.tracks:
            if any(track is member for member in self.groups[sid]):
                continue
            seen = track['frames']
            for before, after in zip(seen, seen[1:]):
                for frame in range(before + 1, after):
                    if frame not in main['obs']:
                        continue
                    weight = (frame - before) / (after - before)
                    x, y = np.add(np.multiply(track['obs'][before]['centre'], 1 - weight),
                                  np.multiply(track['obs'][after]['centre'], weight))
                    x0, y0, x1, y1 = main['obs'][frame]['box']
                    reach = .5 * _size(track['obs'][before])     # it may be half hidden behind the subject
                    if x0 - reach <= x < x1 + reach and y0 - reach <= y < y1 + reach:
                        frames.add(frame)
        for still in self._ghosts(main):    # where the subject touches what it left in the plate, the region is both
            gx0, gy0, gx1, gy1 = np.median([region['box'] for region in still['obs'].values()], axis=0)
            for frame, region in main['obs'].items():
                x0, y0, x1, y1 = region['box']
                if x0 < gx1 and gx0 < x1 and y0 < gy1 and gy0 < y1:
                    frames.add(frame)
        return sorted(frames)

    def _ghosts(self, main):
        return [t for t in self.stills if len(t['frames']) >= max(2, GHOST_FRAMES * len(self.used))
                and t['area'] >= GHOST_AREA * main['area'] and self._near_path(t, main)]

    def moments(self, sids, shadows=True):
        """masks() for choosing the moments to paste: frames where a subject is merged with something are left out."""
        masks = self.masks(sids, shadows)
        for sid in sids:
            for frame in self.merged(sid):
                masks[frame] = None
        return masks

    def mask(self, sid, frame, shadows=True):
        """The subject in one frame, or None where its main track is not seen."""
        main = self.groups[sid][0]
        if frame not in main['obs']:
            return None
        tracks = [t for t in self.groups[sid] if shadows or t is main or t['shadow'] < SHADOW_PART]
        labels = [label for t in tracks if frame in t['obs'] for label in _labels(t['obs'][frame])]
        mask = np.isin(self.analysis.labels[frame], labels)
        if not shadows:
            # Best effort inside one connected region: drop shadow-like pixels, keep what stays in one piece.
            radius = edge_radius(mask.shape)
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
            lit = cv2.morphologyEx((mask & ~self.analysis.shadows[frame]).astype(np.uint8), cv2.MORPH_OPEN, kernel)
            if lit.any():
                mask = cv2.dilate(lit, kernel).astype(bool) & mask & ~self.analysis.shadows[frame] | lit.astype(bool)
        return mask

    def masks(self, sids, shadows=True):
        """Per frame, the union of the given subjects, or None where the first of them is not seen."""
        result = []
        for frame in range(len(self.analysis.regions)):
            first = self.mask(sids[0], frame, shadows) if self.analysis.regions[frame] is not None else None
            if first is not None:
                for sid in sids[1:]:
                    other = self.mask(sid, frame, shadows)
                    if other is not None:
                        first = first | other
            result.append(first)
        return result

    def from_stroke(self, frame, stroke):
        """A new subject from whatever foreground a rough smear on one frame touches. Returns its id."""
        if not 0 <= frame < len(self.analysis.regions) or self.analysis.regions[frame] is None:
            raise ValueError('涂抹所在的照片没有参与合成')
        labels = self.analysis.labels[frame]
        touched = {int(label) for label in np.unique(labels[stroke & (labels > 0)])}
        tracks = [t for t in self.tracks if frame in t['obs'] and touched & set(_labels(t['obs'][frame]))]
        if not tracks:
            raise SequenceRefused('stroke_empty', '涂抹的位置没有识别到与背景不同的物体。'
                                  '请在主体清楚可见的一张照片上重新涂抹。')
        tracks.sort(key=lambda t: -len(t['frames']))
        for sid, group in self.groups.items():
            if all(any(t is member for member in group) for t in tracks):
                return sid      # the smear names a subject that is already listed
        seen = {}
        for track in reversed(tracks):      # where two of them are seen, the longest-lived one leads
            seen.update(track['obs'])
        main = _describe(dict(tracks[0], obs=seen, frames=sorted(seen)))
        sid = max(self.groups, default=0) + 1
        self.groups[sid] = [main] + tracks[1:]
        return sid

    def warnings(self, sid=None):
        """plate_holes when the background plate probably still shows something that stood in it.

        With a subject: a sizeable region stays behind on its path. Without one:
        any sizeable region that stays put. An empty-scene plate has no such holes.
        """
        if self.analysis.empty_used:
            return []
        if sid is None:
            least = .002 * self.analysis.labels[self.used[0]].size
            found = any(len(t['frames']) >= max(2, GHOST_FRAMES * len(self.used)) and t['area'] >= least
                        for t in self.stills)
        else:
            main = self.groups[sid][0]
            found = bool(self._ghosts(main))
        return ['plate_holes'] if found else []

    @staticmethod
    def _near_path(still, main):
        low, high = main['centres'].min(axis=0) - main['size'], main['centres'].max(axis=0) + main['size']
        centre = np.median(still['centres'], axis=0)
        return bool(np.all(centre >= low) and np.all(centre <= high))

    def require(self):
        """Raise when there is nothing to keep; the message says what to do about it."""
        if not self.groups:
            raise SequenceRefused('no_subject', '没有找到在画面里移动的主体：只看到原地晃动或停留的物体。'
                                  '请选择主体横穿画面的连拍；原地动作可以补拍一张空场后再试，也可以在照片上涂抹出主体。')
