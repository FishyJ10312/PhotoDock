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
SHADOW_PART = .5        # share of shadow-like pixels that makes a region a shadow
SHADOW_PATCH = .1       # share of the largest piece that a piece of the subject needs to shape its outline
SHADOW_MARGIN = .4      # body sizes from that outline within which nothing is taken for a cast shadow
GHOST_FRAMES = .2       # a still region seen in this share of frames is where something stood in the plate
GHOST_AREA = .3         # ... if it is at least this share of the subject's size
PERSON_SHARE = .5       # a mover the person model covers this much is listed before every mover it does not


def _disc(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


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


def _velocity(track, order, steps=1):
    """Mean motion per frame over the last few observations; over more than one, a still region's jitter cancels."""
    if len(track['frames']) < 2:
        return None
    a, b = track['frames'][-1 - min(steps, len(track['frames']) - 1)], track['frames'][-1]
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


def _touching(one, other, margin=2):
    x0, y0, x1, y1 = one['box']
    a0, b0, a1, b1 = other['box']
    return x0 - margin < a1 and a0 - margin < x1 and y0 - margin < b1 and b0 - margin < y1


def _stitch(tracks, order):
    """Rejoin a moving track that was lost for a few frames, e.g. while it passed in front of other foreground.

    The piece that carries on may also have come apart from the region on its
    last frames (an arm reaching ahead, a body breaking up in front of something
    as dark as itself); it then has to touch the region in every frame both are seen.
    """
    gone = set()
    for a in tracks:
        while id(a) not in gone:
            velocity = _velocity(a, order, 2)
            end = a['frames'][-1]
            last = a['obs'][end]
            if velocity is None or np.linalg.norm(velocity) < .15 * _size(last):
                break
            best = None
            for b in tracks:
                if b is a or id(b) in gone or len(b['frames']) < 2 or order[b['frames'][-1]] <= order[end]:
                    continue
                shared = [frame for frame in b['frames'] if order[frame] <= order[end]]
                if shared and (order[end] - order[shared[0]] > MAX_GAP or
                               not all(frame in a['obs'] and _touching(a['obs'][frame], b['obs'][frame]) for frame in shared)):
                    continue
                first = next(frame for frame in b['frames'] if order[frame] >= order[end])
                gap = order[first] - order[end]
                if gap > STITCH_GAP:
                    continue
                # The longer it was lost, the less sure its place; but not in proportion, or anything far ahead fits.
                # Its size is taken over its whole life: the first glimpse may be a part just split off or half
                # hidden, but what carries on has to grow back to the subject's size, not stay a scrap.
                typical = dict(b['obs'][first], area=float(np.median([b['obs'][f]['area'] for f in b['frames']])))
                cost = _cost(last, typical, np.add(last['centre'], velocity * gap), math.sqrt(max(gap, 1)), True,
                             loose=True)
                if cost is not None and (best is None or cost < best[0]):
                    best = (cost, b)
            if best is None:
                break
            b = best[1]
            for frame in b['frames']:
                if frame in a['obs']:
                    a['obs'][frame] = dict(a['obs'][frame], labels=_labels(a['obs'][frame]) + _labels(b['obs'][frame]))
                else:
                    a['obs'][frame] = b['obs'][frame]
                    a['frames'].append(frame)
            gone.add(id(b))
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


def _comes_apart(part, group):
    """The part's first region overlaps one of the group's regions just before: it split off the subject or its shadow."""
    first = part['frames'][0]
    x0, y0, x1, y1 = part['obs'][first]['box']
    for member in group:
        before = [frame for frame in member['frames'] if first - MAX_GAP - 1 <= frame < first]
        if before:
            a0, b0, a1, b1 = member['obs'][before[-1]]['box']
            if x0 < a1 and a0 < x1 and y0 < b1 and b0 < y1:
                return True
    return False


def _travels_with(part, subject, group=()):
    common = [frame for frame in part['frames'] if frame in subject['obs']]
    if len(common) < max(3, .6 * len(part['frames'])):
        return False
    theirs = np.array([part['obs'][frame]['centre'] for frame in common])
    ours = np.array([subject['obs'][frame]['centre'] for frame in common])
    offsets = theirs - ours
    own = float(np.linalg.norm(np.diff(ours, axis=0), axis=1).sum())
    relative = float(np.linalg.norm(np.diff(offsets, axis=0), axis=1).sum())
    if part['shadow'] < SHADOW_PART:    # gear: small, and it keeps its place beside the subject
        slack = float(np.linalg.norm(offsets.max(axis=0) - offsets.min(axis=0)))
        return (own >= subject['size'] and relative <= PART_DRIFT * own and part['area'] <= PART_AREA * subject['area']
                and slack <= PART_SLACK * subject['size'])
    if float(np.median(np.linalg.norm(offsets, axis=1))) > SHADOW_REACH * subject['size']:
        return False
    # A shadow stays on the ground while the subject leaves it, and comes apart in pieces. A moving one that split
    # off the subject (or off its shadow) belongs to it; otherwise its heading has to agree with the subject's,
    # which needs the subject to come along, not just be near.
    if part['mover'] and _comes_apart(part, group):
        return True
    net = ours[-1] - ours[0]
    along = float(np.dot(theirs[-1] - theirs[0], net)) / max(float(np.dot(net, net)), 1e-6)
    return own >= subject['size'] and along >= SHADOW_ALONG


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
            group = [main]
            while True:     # a shadow piece may come apart from a piece already found
                parts = [t for t in self.tracks if id(t) not in taken and _travels_with(t, main, group)]
                if not parts:
                    break
                taken.update(id(t) for t in parts)
                group += parts
            self.groups[len(self.groups) + 1] = group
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

    def moments(self, sids):
        """Masks for choosing the moments to paste: the subjects alone, without thin bits.

        Positions and overlaps are judged on these. Whatever lies outside the outline
        of what is plainly not shadow is left out, because a long shadow (and the
        lighter patches within it) would move them off the subject; losing the tip of
        a wheel here does not matter. On a shaky clip thin bits are often the outline
        of something behind. Frames where a subject is merged with something, or is
        far smaller than usual, are left out.
        """
        masks = []
        for frame, mask in enumerate(self.masks(sids, False)):
            if mask is not None:
                away = self._away(frame, mask)
                if away is not None:
                    mask = mask & (away == 0)
                core = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, _disc(2 * edge_radius(mask.shape)))
                mask = core.astype(bool) if core.any() else mask
            masks.append(mask)
        for sid in sids:
            for frame in self.merged(sid):
                masks[frame] = None
        # Far smaller than usual, a moment shows only part of the subject: the rest is hidden or broke away.
        usual = np.median([mask.sum() for mask in masks if mask is not None] or [0])
        return [mask if mask is not None and mask.sum() * AREA_RATIO >= usual else None for mask in masks]

    def _away(self, frame, mask):
        """Distance of every pixel from the outline (convex hull) of the plainly different, not shadow-like part of
        a region, or None when there is no such part. A cast shadow lies on the ground beside the subject."""
        body = self.analysis.plain[frame] & mask & ~self.analysis.shadows[frame]
        body = cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_OPEN, _disc(2 * edge_radius(mask.shape)))
        count, pieces, stats, _ = cv2.connectedComponentsWithStats(body, connectivity=8)
        if count < 2:
            return None
        largest = stats[1:, cv2.CC_STAT_AREA].max()
        points = np.argwhere(np.isin(pieces, [label for label in range(1, count)
                                              if stats[label, cv2.CC_STAT_AREA] >= SHADOW_PATCH * largest]))
        outline = np.zeros(mask.shape, np.uint8)
        cv2.fillConvexPoly(outline, cv2.convexHull(points[:, ::-1].astype(np.int32)), 1)
        return cv2.distanceTransform(1 - outline, cv2.DIST_L2, 5)

    def mask(self, sid, frame, shadows=True):
        """The subject in one frame, or None where its main track is not seen."""
        main = self.groups[sid][0]
        if frame not in main['obs']:
            return None
        tracks = [t for t in self.groups[sid] if shadows or t is main or t['shadow'] < SHADOW_PART]
        labels = [label for t in tracks if frame in t['obs'] for label in _labels(t['obs'][frame])]
        mask = np.isin(self.analysis.labels[frame], labels)
        away = None if shadows else self._away(frame, mask)
        if away is not None:
            # Best effort inside one connected region. A dark tyre, helmet or shirt in its own shade over warm
            # ground has a shadow's colour too, and wheels and limbs reach out of the outline, so only solid
            # shadow-like patches well away from it go, and of the rest the largest piece is kept.
            radius = edge_radius(mask.shape)
            size = math.sqrt(main['obs'][frame]['area'])
            outside = self.analysis.shadows[frame] & mask & (away > SHADOW_MARGIN * size)
            count, pieces, _, _ = cv2.connectedComponentsWithStats(
                cv2.morphologyEx(outside.astype(np.uint8), cv2.MORPH_OPEN, _disc(2 * radius)), connectivity=8)
            far = np.unique(pieces[(away > 2 * SHADOW_MARGIN * size) & (pieces > 0)])
            cast = cv2.dilate(np.isin(pieces, far).astype(np.uint8), _disc(radius)).astype(bool) & outside
            # The thin rim the region had around what was cut goes too.
            near = away <= SHADOW_MARGIN * size
            rest = cv2.morphologyEx((mask & ~cast & ~near).astype(np.uint8), cv2.MORPH_OPEN, _disc(radius)).astype(bool)
            count, pieces, stats, _ = cv2.connectedComponentsWithStats((mask & ~cast & near | rest).astype(np.uint8),
                                                                       connectivity=8)
            if count > 1:
                mask = pieces == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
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
