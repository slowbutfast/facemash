"""Who is who.

How it works
- A deep network (dlib ResNet, trained on ~3 million faces) turns an aligned face into a
  128-number "fingerprint" (embedding). Photos of the same person land close together
  (distance < 0.6), different people land far apart.
- Embeddings are only reliable for GOOD views: face fully in frame, big enough, roughly
  frontal, sharp, and confirmed as a real face. Profiles, half-visible, tiny or blurred faces
  give embeddings that drift toward "nobody in particular", and deciding identity from
  them is what split one person into several. So:

  1. tracking keeps a face's identity frame-to-frame (position based) - no recognition needed
  2. only good views are embedded, aligned with the 68 accurate landmarks
  3. a new face stays PENDING until it has 3 good embeddings; then the average decides
     "known person" or "new person" (dlib's standard 0.6 threshold)
  4. a tracked face only changes identity on overwhelming evidence
  5. safety net: people with similar embeddings who were never on screen together are merged
"""
from __future__ import annotations

import importlib.util
import itertools
import os

import numpy as np


def dlib_models_dir() -> str:
    """Folder of the face_recognition_models weights, found WITHOUT importing the package:
    its __init__ imports pkg_resources, which setuptools >= 81 no longer ships."""
    spec = importlib.util.find_spec("face_recognition_models")
    if spec is None or not spec.submodule_search_locations:
        raise ImportError("pip install face_recognition_models")
    d = os.path.join(list(spec.submodule_search_locations)[0], "models")
    if not os.path.isfile(os.path.join(d, "dlib_face_recognition_resnet_model_v1.dat")):
        raise FileNotFoundError(f"dlib model files missing in {d}; reinstall face_recognition_models")
    return d


class Recognizer:
    def __init__(self):
        import dlib
        self.dlib = dlib
        d = dlib_models_dir()
        self.sp = dlib.shape_predictor(os.path.join(d, "shape_predictor_5_face_landmarks.dat"))
        self.net = dlib.face_recognition_model_v1(os.path.join(d, "dlib_face_recognition_resnet_model_v1.dat"))

    def embed(self, frame_bgr: np.ndarray, box, lmk68: np.ndarray | None = None) -> np.ndarray:
        rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])
        H, W = rgb.shape[:2]
        x1, y1, x2, y2 = [int(round(v)) for v in box[:4]]
        rect = self.dlib.rectangle(max(x1, 0), max(y1, 0), min(x2, W - 1), min(y2, H - 1))
        if lmk68 is not None:          # iBUG-68 order, same as dlib: precise alignment
            pts = self.dlib.points([self.dlib.point(int(round(x)), int(round(y))) for x, y in lmk68[:68]])
            shape = self.dlib.full_object_detection(rect, pts)
        else:
            shape = self.sp(rgb, rect)
        return np.asarray(self.net.compute_face_descriptor(rgb, shape, 0), dtype=np.float32)


def iou(a, b) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def link_score(a, b) -> float:
    """How likely box b (this frame) is box a (last seen): IoU, or near centre for fast motion."""
    s = iou(a, b)
    ca = np.array([(a[0] + a[2]) / 2, (a[1] + a[3]) / 2])
    cb = np.array([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2])
    size = max(a[2] - a[0], a[3] - a[1], 1.0)
    ratio = max(b[2] - b[0], 1.0) / max(a[2] - a[0], 1.0)
    near = np.linalg.norm(ca - cb) / size
    if near < 0.6 and 0.6 < ratio < 1.6:
        s = max(s, 0.5 * (1 - near / 0.6) + 0.01)
    return s


class Track:
    _ids = itertools.count(1)

    def __init__(self, box):
        self.tid = next(Track._ids)
        self.box = box
        self.person_id: int | None = None
        self.hits = 1
        self.missed = 0
        self.frames_since_embed = 10 ** 9
        self.embeds: list[np.ndarray] = []      # good-view embeddings only


class Gallery:
    """Mean embedding per known person (Euclidean distance; dlib's standard threshold 0.6)."""

    def __init__(self, threshold: float = 0.6):
        self.threshold = threshold
        self.means: dict[int, np.ndarray] = {}
        self.counts: dict[int, int] = {}
        self._next = 1

    def load(self, means: dict[int, np.ndarray], counts: dict[int, int]):
        self.means, self.counts = dict(means), dict(counts)
        self._next = max(self.means, default=0) + 1

    def reset(self):
        self.means, self.counts, self._next = {}, {}, 1

    def distances(self, emb, exclude=()) -> dict[int, float]:
        return {pid: float(np.linalg.norm(m - emb)) for pid, m in self.means.items() if pid not in exclude}

    def match(self, emb: np.ndarray, exclude=()) -> tuple[int | None, float]:
        d = self.distances(emb, exclude)
        if not d:
            return None, 1e9
        pid = min(d, key=d.get)
        return (pid, d[pid]) if d[pid] < self.threshold else (None, d[pid])

    def new_person(self, emb: np.ndarray, count: int = 1) -> int:
        pid = self._next
        self._next += 1
        self.means[pid] = emb.copy()
        self.counts[pid] = count
        return pid

    def update(self, pid: int, emb: np.ndarray, cap: int = 200):
        n = min(self.counts[pid], cap)
        self.means[pid] = (self.means[pid] * n + emb) / (n + 1)
        self.counts[pid] += 1

    def merge(self, keep: int, drop: int):
        a, b = self.counts.get(keep, 1), self.counts.get(drop, 1)
        self.means[keep] = (self.means[keep] * a + self.means[drop] * b) / (a + b)
        self.counts[keep] = a + b
        self.means.pop(drop, None)
        self.counts.pop(drop, None)


class IdentityTracker:
    def __init__(self, recognizer: Recognizer, gallery: Gallery, link_thr=0.25, max_missed=30,
                 enroll_embeds=3, reembed_every=10, switch_margin=0.15, merge_threshold=0.5,
                 rejoin_threshold=0.5, sustain_frames=20):
        self.rec, self.gallery = recognizer, gallery
        self.link_thr, self.max_missed = link_thr, max_missed
        self.enroll_embeds, self.reembed_every = enroll_embeds, reembed_every
        self.switch_margin, self.merge_threshold = switch_margin, merge_threshold
        self.rejoin_threshold, self.sustain_frames = rejoin_threshold, sustain_frames
        self.tracks: list[Track] = []
        self.together: set[frozenset] = set()       # pairs of people seen in the same frame
        self.log: list[str] = []

    def reset(self):
        self.tracks, self.together = [], set()
        self.gallery.reset()

    def update(self, frame_bgr, boxes, good=None, lmks=None):
        """boxes: detections; good[i]: view quality 2 = reliable (may create a new person),
        1 = usable (may only re-join a KNOWN person, with a stricter match), 0 = not used;
        lmks[i]: 68 landmarks for alignment. Returns [(box, person_id or None, track)]."""
        good = [int(g) for g in good] if good is not None else [2] * len(boxes)
        lmks = lmks if lmks is not None else [None] * len(boxes)
        # 1. link detections to tracks (greedy on link score)
        pairs = sorted(((link_score(t.box, b), ti, bi) for ti, t in enumerate(self.tracks)
                        for bi, b in enumerate(boxes)), reverse=True)
        used_t, used_b, assign = set(), set(), {}
        for s, ti, bi in pairs:
            if s < self.link_thr or ti in used_t or bi in used_b:
                continue
            used_t.add(ti); used_b.add(bi); assign[bi] = self.tracks[ti]
        for ti, t in enumerate(self.tracks):
            if ti not in used_t:
                t.missed += 1
        for bi, b in enumerate(boxes):
            if bi in assign:
                t = assign[bi]
                t.box, t.hits, t.missed = b, t.hits + 1, 0
                t.frames_since_embed += 1
            else:
                t = Track(b)
                self.tracks.append(t)
                assign[bi] = t
        self.tracks = [t for t in self.tracks if t.missed <= self.max_missed]

        # 2. recognition, good views only
        active = [assign[bi] for bi in range(len(boxes))]
        for bi, t in enumerate(active):
            g = good[bi]
            pending = t.person_id is None
            if g == 0 or (g == 1 and not pending):
                continue
            if not pending and t.frames_since_embed < self.reembed_every:
                continue
            emb = self.rec.embed(frame_bgr, t.box, lmks[bi])
            t.frames_since_embed = 0
            others = {o.person_id for o in active if o is not t and o.person_id is not None}
            if pending and g == 1:
                # usable-but-not-great view: may only RE-JOIN a known person, strict match, 2 views agree
                t.ok_embeds = (getattr(t, "ok_embeds", []) + [emb])[-6:]
                if len(t.ok_embeds) >= 2:
                    q = np.mean(t.ok_embeds, axis=0)
                    pid, d = self.gallery.match(q, exclude=others)
                    if pid is not None and d < self.rejoin_threshold:
                        t.person_id = pid
                        self.log.append(f"track -> known person {pid} ({d:.2f}, from turned/medium views)")
                    elif t.hits >= self.sustain_frames and len(t.ok_embeds) >= 4 and d > 0.65:
                        # someone who never faces the camera: allowed only for a steady, continuous
                        # track whose views all agree, and who is clearly nobody we know
                        E = np.array(t.ok_embeds)
                        spread = np.mean([np.linalg.norm(a - b) for i, a in enumerate(E) for b in E[i + 1:]])
                        if spread < 0.4:
                            pid = self.gallery.new_person(q, count=len(E))
                            t.person_id = pid
                            self.log.append(f"new person {pid} from steady turned views (nearest known {d:.2f})")
                continue
            t.embeds = (t.embeds + [emb])[-8:]
            if pending:
                if len(t.embeds) < self.enroll_embeds:
                    continue
                q = np.mean(t.embeds, axis=0)
                pid, d = self.gallery.match(q, exclude=others)
                if pid is None:
                    pid = self.gallery.new_person(q, count=len(t.embeds))
                    self.log.append(f"new person {pid} (nearest known {d:.2f})")
                else:
                    for e in t.embeds:
                        self.gallery.update(pid, e)
                    self.log.append(f"track -> known person {pid} ({d:.2f})")
                t.person_id = pid
            else:
                # sticky: switch only if another person is clearly closer than our own
                q = np.mean(t.embeds[-5:], axis=0)
                d = self.gallery.distances(q, exclude=others)
                own = d.get(t.person_id, 9.9)
                best = min(d, key=d.get) if d else t.person_id
                if best != t.person_id and d[best] < 0.45 and d[best] + self.switch_margin < own:
                    self.log.append(f"track switched {t.person_id} -> {best} ({own:.2f} vs {d[best]:.2f})")
                    t.person_id = best
                if own < self.gallery.threshold or t.person_id == best:
                    self.gallery.update(t.person_id, emb)
        ids = [t.person_id for t in active if t.person_id is not None]
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                self.together.add(frozenset((ids[i], ids[j])))
        return [(boxes[bi], assign[bi].person_id, assign[bi]) for bi in range(len(boxes))]

    def merge_candidates(self) -> list[tuple[int, int, float]]:
        """Pairs (keep, drop, dist) that are almost surely the same person."""
        m, out = self.gallery.means, []
        ids = sorted(m)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if frozenset((a, b)) in self.together:
                    continue
                d = float(np.linalg.norm(m[a] - m[b]))
                if d < self.merge_threshold:
                    keep, drop = (a, b) if self.gallery.counts[a] >= self.gallery.counts[b] else (b, a)
                    out.append((keep, drop, d))
        return sorted(out, key=lambda x: x[2])

    def apply_merge(self, keep: int, drop: int):
        self.gallery.merge(keep, drop)
        for t in self.tracks:
            if t.person_id == drop:
                t.person_id = keep
        self.together = {frozenset(keep if x == drop else x for x in p) for p in self.together
                         if len({keep if x == drop else x for x in p}) == 2}
        self.log.append(f"merged person {drop} into {keep}")
