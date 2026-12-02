from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import yaml


@dataclass
class Config:
    # paths
    tddfa_root: str = "vendor/3DDFA_V2"
    out_dir: str = "out"                 # OBJ/MTL/PNG per person + composite + manifest.json
    state_dir: str = "state"             # resumable accumulators + identity gallery
    cache_dir: str = "cache"

    # input
    source: str = "0"                    # camera index ("0") or a video file path
    width: int = 1920
    height: int = 1080
    loop_video: bool = False

    # detection / quality gates
    min_det_score: float = 0.85
    min_face_px: int = 110               # smaller faces are tracked but not accumulated
    max_yaw_shape: float = 60.0          # deg; weight falls off as cos(yaw)^4, so frontal views dominate
    max_yaw_texture: float = 70.0        # deg; texture accepts more (depth test removes hidden parts)
    max_pitch: float = 35.0
    min_sharpness: float = 8.0           # absolute floor (Laplacian variance of the face crop)
    rel_sharpness: float = 0.6           # reject frames blurrier than 60% of this person's typical sharpness

    # identity (only GOOD views are used to recognise people; see identity.py)
    match_threshold: float = 0.6         # dlib standard; lower = stricter (more separate people)
    merge_threshold: float = 0.5         # auto-merge two "people" this similar who were never seen together
    enroll_embeds: int = 3               # good views needed before a new face becomes a person
    reembed_every: int = 10
    min_id_px: int = 100                 # good view: face at least this big
    max_yaw_id: float = 35.0             # good view: roughly frontal
    max_pitch_id: float = 25.0
    min_id_landmark_score: float = 0.9   # good view: confirmed as a real face
    min_id_det_score: float = 0.9
    min_id_brightness: float = 35.0      # good view: not too dark (0-255)
    min_id_sharpness: float = 15.0       # good view: not motion-blurred
    min_track_px: int = 40               # smaller detections are ignored completely
    max_faces: int = 8
    min_frames_export: int = 8           # good frames before a person's files appear (no ghosts)

    # measured geometry (468 landmarks, multi-view)
    min_landmark_score: float = 0.8      # landmark model confidence needed to use a frame
    geometry_hz: float = 1.0             # max multi-view re-solves per person per second

    # hi-fi dataset (photogrammetry / Gaussian splatting)
    hifi: bool = True
    hifi_min_views: int = 3

    # accumulation
    uv_size: int = 1024                  # texture resolution (2048 for close-up cameras)
    texture_hz: float = 4.0              # max texture updates per person per second
    shape_weight_cap: float = 150.0      # higher = steadier shape, slower to react
    texture_weight_cap: float = 25.0     # per-texel; higher = smoother, less "live"
    expression: float = 0.0              # 0 = neutral cast, 1 = person's recent expression
    symmetry_fill: bool = True           # fill unseen side of a face from its mirror image

    # output
    crop_mode: str = "mask"              # "mask": BFM face mask (ends before ears) | "plane": flat back
    crop_depth: float = 0.25
    scale: float = 1e-6                  # BFM micrometres -> metres
    face_up: bool = True
    save_interval: float = 2.0           # seconds between file writes
    composite_min_frames: int = 15       # people need this many good frames to join the composite
    print_scale: float = 1.0             # print export size: 1.0 = life size
    print_base_mm: float = 3.0           # print export: base plate thickness under the cast
    resume: bool = True

    # ui
    preview: bool = True


def load_config(path: str | None, overrides: dict | None = None) -> Config:
    cfg = Config()
    data = {}
    if path:
        with open(path) as f:
            data = yaml.safe_load(f) or {}
    data.update({k: v for k, v in (overrides or {}).items() if v is not None})
    names = {f.name for f in dataclasses.fields(Config)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    for k, v in data.items():
        setattr(cfg, k, v)
    return cfg
