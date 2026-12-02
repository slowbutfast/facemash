"""Per-person accumulated state: angle keyframes, measured geometry, texture."""
from __future__ import annotations

import os
import time

import numpy as np

YAW_STEP, PITCH_STEP = 10, 15
YAW_MAX, PITCH_MAX = 70, 30


def angle_bin(yaw: float, pitch: float):
    yb = int(np.clip(round(yaw / YAW_STEP) * YAW_STEP, -YAW_MAX, YAW_MAX))
    pb = int(np.clip(round(pitch / PITCH_STEP) * PITCH_STEP, -PITCH_MAX, PITCH_MAX))
    return yb, pb


class Person:
    def __init__(self, pid: int, n_texels: int, n_shape: int = 40, n_exp: int = 10):
        self.pid = pid
        # fallback shape (3DDFA single-frame running mean) until the multi-view solve is ready
        self.alpha_shp = np.zeros(n_shape, np.float32)
        self.shape_w = 0.0
        self.alpha_exp = np.zeros(n_exp, np.float32)
        # measured geometry
        self.keyframes: dict[tuple, dict] = {}     # (yaw_bin, pitch_bin) -> view
        self.kf_dirty = False
        self.last_solve = 0.0
        self.geo: dict | None = None               # alpha, disp, V (neutral canonical, N x 3), rms, views
        self.shots: list[tuple[str, np.ndarray]] = []  # angle screenshots waiting to be written
        self.hifi: dict[tuple, dict] = {}          # full-res masked frames for photogrammetry/3DGS
        # texture
        self.tex = np.zeros((n_texels, 3), np.float32)
        self.tex_w = np.zeros(n_texels, np.float32)
        self.frames = 0
        self.tex_frames = 0
        self.last_seen = 0.0
        self.last_tex_t = 0.0
        self.version = 0
        self.dirty = False
        self.sharp_ref = 0.0

    # ------------------------------------------------------------------ quality
    def sharpness_gate(self, sharp: float, rel: float) -> float:
        """0 = reject (motion blur relative to this person/camera), else quality weight in (0,1]."""
        self.sharp_ref = sharp if self.sharp_ref == 0 else 0.95 * self.sharp_ref + 0.05 * sharp
        if sharp < rel * self.sharp_ref:
            return 0.0
        return float(min(1.0, sharp / max(self.sharp_ref, 1e-6)))

    # ------------------------------------------------------------------ shape
    def add_shape(self, alpha_shp, alpha_exp, w: float, cap: float):
        if w <= 0:
            return
        k = w / (self.shape_w + w)
        self.alpha_shp += k * (alpha_shp - self.alpha_shp)
        self.alpha_exp += 0.3 * (alpha_exp - self.alpha_exp)
        self.shape_w = min(self.shape_w + w, cap)
        self.frames += 1
        self.last_seen = time.time()
        self.dirty = True

    def offer_keyframe(self, view: dict) -> bool:
        """Keep the best frame per head-angle bin. Returns True if it was stored."""
        key = angle_bin(view["yaw"], view["pitch"])
        old = self.keyframes.get(key)
        if old is not None and view["q"] <= 1.1 * old["q"]:
            return False
        self.keyframes[key] = view
        self.kf_dirty = True
        return True

    def neutral_vertices(self, engine, exp_amount: float = 0.0) -> np.ndarray:
        if self.geo is not None:
            V = self.geo["V"]
        else:
            V = engine.canonical(self.alpha_shp)
        if exp_amount:
            V = V + exp_amount * (engine.w_exp @ self.alpha_exp.reshape(-1, 1)).reshape(-1, 3)
        return V

    # ------------------------------------------------------------------ texture
    def add_texture(self, colors, weights, frame_w: float, cap: float):
        if colors is None:
            return
        w = weights * frame_w
        m = w > 1e-4
        if not m.any():
            return
        tw = self.tex_w[m] + w[m]
        k = w[m] / tw
        self.tex[m] += k[:, None] * (colors[m] - self.tex[m])
        self.tex_w[m] = np.minimum(tw, cap)
        self.tex_frames += 1
        self.last_tex_t = time.time()
        self.dirty = True

    # ------------------------------------------------------------------ merging duplicates
    def merge_from(self, o: "Person"):
        """Absorb another record of the same person (keeps the best of both)."""
        tot = self.shape_w + o.shape_w
        if tot > 0:
            self.alpha_shp = (self.alpha_shp * self.shape_w + o.alpha_shp * o.shape_w) / tot
        self.shape_w = max(self.shape_w, o.shape_w)
        for k, v in o.keyframes.items():
            if k not in self.keyframes or v["q"] > self.keyframes[k]["q"]:
                self.keyframes[k] = v
        tw = self.tex_w + o.tex_w
        m = tw > 0
        self.tex[m] = (self.tex[m] * self.tex_w[m, None] + o.tex[m] * o.tex_w[m, None]) / tw[m, None]
        self.tex_w = np.maximum(self.tex_w, o.tex_w)
        self.frames += o.frames
        self.tex_frames += o.tex_frames
        self.last_seen = max(self.last_seen, o.last_seen)
        self.shots += o.shots
        self.geo = None if o.keyframes else self.geo
        self.kf_dirty = bool(self.keyframes)
        self.dirty = True

    # ------------------------------------------------------------------ persistence
    def save_state(self, path: str, embed_mean=None, embed_count=0):
        kf = list(self.keyframes.values())
        tmp = path + ".tmp.npz"
        np.savez(tmp, pid=self.pid, alpha_shp=self.alpha_shp, shape_w=self.shape_w,
                 alpha_exp=self.alpha_exp, tex=self.tex.astype(np.float16), tex_w=self.tex_w.astype(np.float16),
                 frames=self.frames, tex_frames=self.tex_frames, version=self.version,
                 embed_mean=embed_mean if embed_mean is not None else np.zeros(128, np.float32),
                 embed_count=embed_count,
                 kf_xy=np.array([v["xy"] for v in kf], np.float32).reshape(-1, 468, 2),
                 kf_M=np.array([v["M"] for v in kf], np.float64).reshape(-1, 2, 3),
                 kf_t=np.array([v["t"] for v in kf], np.float64).reshape(-1, 2),
                 kf_e=np.array([v["e"] for v in kf], np.float32).reshape(-1, 10),
                 kf_q=np.array([v["q"] for v in kf], np.float32),
                 kf_yp=np.array([[v["yaw"], v["pitch"]] for v in kf], np.float32).reshape(-1, 2))
        os.replace(tmp, path)

    @classmethod
    def load_state(cls, path: str, n_texels: int):
        d = np.load(path)
        p = cls(int(d["pid"]), n_texels)
        if d["tex"].shape[0] != n_texels:
            raise ValueError(f"{path}: saved with a different uv_size; delete state/ or match uv_size")
        p.alpha_shp, p.shape_w = d["alpha_shp"].astype(np.float32), float(d["shape_w"])
        p.alpha_exp = d["alpha_exp"].astype(np.float32)
        p.tex, p.tex_w = d["tex"].astype(np.float32), d["tex_w"].astype(np.float32)
        p.frames, p.tex_frames, p.version = int(d["frames"]), int(d["tex_frames"]), int(d["version"])
        if "kf_xy" in d.files:
            for xy, M, t, e, q, yp in zip(d["kf_xy"], d["kf_M"], d["kf_t"], d["kf_e"], d["kf_q"], d["kf_yp"]):
                p.offer_keyframe(dict(xy=xy.astype(np.float64), M=M, t=t, e=e, q=float(q),
                                      yaw=float(yp[0]), pitch=float(yp[1])))
        return p, d["embed_mean"].astype(np.float32), int(d["embed_count"])
