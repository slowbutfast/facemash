"""UV texture projection at full camera resolution.

3DDFA_V2's built-in `uv_tex` paints one colour per mesh vertex, so texture detail
is capped by mesh density. Here every UV texel is mapped to an image position
(precomputed triangle + barycentric lookup), so detail is limited only by the camera.

Occlusion is handled with a depth test against a z-buffer of the fitted face, and
each texel is weighted by how directly its surface faces the camera.
"""
from __future__ import annotations

import os

import cv2
import numpy as np
import scipy.io as sio

_REMAP_W = 2048  # cv2.remap needs maps narrower than SHRT_MAX; we tile the texel list


def _sim3dr(root):
    import sys
    sim = os.path.join(root, "Sim3DR")
    if sim not in sys.path:
        sys.path.insert(0, sim)
    import Sim3DR_Cython  # built by 3DDFA's build.sh
    return Sim3DR_Cython


class UVProjector:
    def __init__(self, tddfa_root: str, tri: np.ndarray, canon_mean: np.ndarray,
                 size: int = 1024, cache_dir: str | None = None):
        self.size = size
        self.tri = tri
        self.root = tddfa_root
        self.sim = _sim3dr(tddfa_root)

        uv = sio.loadmat(os.path.join(tddfa_root, "configs/BFM_UV.mat"))["UV"].astype(np.float32)
        idx = np.load(os.path.join(tddfa_root, "configs/indices.npy"))
        self.uv = np.ascontiguousarray(uv[idx])                     # (N,2) in [0,1], v up (OBJ convention)

        cache = None
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            cache = os.path.join(cache_dir, f"uv_lookup_{size}.npz")
        if cache and os.path.exists(cache):
            d = np.load(cache)
            self.texel_yx, self.V, self.B = d["texel_yx"], d["V"], d["B"]
        else:
            self.texel_yx, self.V, self.B = self._build_lookup()
            if cache:
                np.savez_compressed(cache, texel_yx=self.texel_yx, V=self.V, B=self.B)
        self.M = len(self.texel_yx)

        # canonical per-vertex normals (outward = +z at the nose)
        n = self._normals(canon_mean)
        nose = int(np.argmax(canon_mean[:, 2]))
        if n[nose, 2] < 0:
            n = -n
        self.n_canon = n

        self.mirror = self._build_mirror(canon_mean)
        # radial position of every texel on the face (0 centre .. ~1 mask edge), for skin gating
        c = canon_mean
        tp = c[self.V[:, 0]] * self.B[:, :1] + c[self.V[:, 1]] * self.B[:, 1:2] + c[self.V[:, 2]] * self.B[:, 2:3]
        ctr = np.array([c[:, 0].mean(), c[:, 1].mean()])
        half = np.ptp(c[:, :2], 0) / 2
        self.radius = np.sqrt((((tp[:, :2] - ctr) / half) ** 2).sum(1)).astype(np.float32)
        self.core = self.radius < 0.4

        pad = (-self.M) % _REMAP_W
        self._pad = pad
        self._rows = (self.M + pad) // _REMAP_W

    # ------------------------------------------------------------------ setup helpers
    def _normals(self, v):
        v = np.ascontiguousarray(v, dtype=np.float32)
        n = np.zeros_like(v)
        self.sim.get_normal(n, v, self.tri, v.shape[0], self.tri.shape[0])
        n /= (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)
        return n

    def _build_mirror(self, canon_mean):
        """texel index of the left/right mirrored texel (face is ~symmetric about x=0)."""
        from scipy.spatial import cKDTree
        v = canon_mean.astype(np.float64)
        v_m = v * np.array([-1.0, 1.0, 1.0])
        mvert = cKDTree(v).query(v_m)[1]
        uv_m = (self.uv[mvert[self.V[:, 0]]] * self.B[:, :1] + self.uv[mvert[self.V[:, 1]]] * self.B[:, 1:2]
                + self.uv[mvert[self.V[:, 2]]] * self.B[:, 2:3])
        S = self.size
        xs = np.clip(np.round(uv_m[:, 0] * (S - 1)).astype(np.int64), 0, S - 1)
        ys = np.clip(np.round((S - 1) - uv_m[:, 1] * (S - 1)).astype(np.int64), 0, S - 1)
        index = -np.ones((S, S), np.int64)
        index[self.texel_yx[:, 0], self.texel_yx[:, 1]] = np.arange(len(self.texel_yx))
        m = index[ys, xs]
        miss = m < 0                       # landed on a UV gap: snap to nearest valid texel
        if miss.any():
            tree = cKDTree(self.texel_yx.astype(np.float64))
            m[miss] = tree.query(np.stack([ys[miss], xs[miss]], 1).astype(np.float64))[1]
        return m.astype(np.int64)

    def _to_img(self, values):
        img = np.zeros((self.size, self.size), np.float32)
        img[self.texel_yx[:, 0], self.texel_yx[:, 1]] = values
        return img

    def blur_texels(self, values, sigma_frac=1 / 64):
        """Normalised Gaussian blur in UV space, done at 1/4 resolution (16x cheaper, same look)."""
        S, k = self.size, 4
        small = (S // k, S // k)
        s = max(S * sigma_frac / k, 0.8)
        img = cv2.resize(self._to_img(values), small, interpolation=cv2.INTER_AREA)
        if not hasattr(self, "_norm_small") or self._norm_small[0] != s:
            ones = cv2.resize(self._to_img(np.ones(self.M, np.float32)), small, interpolation=cv2.INTER_AREA)
            self._norm_small = (s, cv2.GaussianBlur(ones, (0, 0), s))
        img = cv2.GaussianBlur(img, (0, 0), s) / np.maximum(self._norm_small[1], 1e-6)
        img = cv2.resize(img, (S, S), interpolation=cv2.INTER_LINEAR)
        return img[self.texel_yx[:, 0], self.texel_yx[:, 1]]

    def feather(self, w, sigma_frac=1 / 128):
        """Soft edges on coverage, without spreading into texels that weren't seen."""
        return np.minimum(w, self.blur_texels(w, sigma_frac)).astype(np.float32)

    def symmetrize(self, colors, weights):
        """Fill poorly-seen texels from their mirror image (e.g. person only seen from one side)."""
        w = np.clip(weights, 0, 1)
        a = self.feather(w, 1 / 32)            # own texture fades out smoothly towards its unseen edge
        wm = w[self.mirror] * (1.0 - a)
        tot = a + wm
        col = (colors * a[:, None] + colors[self.mirror] * wm[:, None]) / np.maximum(tot[:, None], 1e-6)
        return col.astype(np.float32), np.clip(tot, 0, 1).astype(np.float32)

    def bake_texels(self, colors, weights) -> np.ndarray:
        """Like bake() but returns filled colours back in texel order (M,3) float32."""
        img = self.bake(colors, weights).astype(np.float32)
        return img[self.texel_yx[:, 0], self.texel_yx[:, 1]]

    def _build_lookup(self):
        """Rasterise triangle IDs into UV space, then solve barycentrics per texel."""
        S = self.size
        T = self.tri.shape[0]
        px = np.empty((len(self.uv), 3), np.float32)
        px[:, 0] = self.uv[:, 0] * (S - 1)
        px[:, 1] = (S - 1) - self.uv[:, 1] * (S - 1)
        px[:, 2] = 0.0
        # unshared vertices so each triangle has a flat colour = its id + 1 (0 = empty)
        verts = np.ascontiguousarray(px[self.tri.reshape(-1)])
        tris = np.arange(3 * T, dtype=np.int32).reshape(T, 3)
        ids = np.arange(1, T + 1, dtype=np.int64)
        enc = np.stack([(ids >> 16) & 255, (ids >> 8) & 255, ids & 255], 1).astype(np.float32)
        cols = np.ascontiguousarray(np.repeat((enc + 0.5) / 255.0, 3, axis=0), dtype=np.float32)
        img = np.zeros((S, S, 3), np.uint8)
        buf = np.full((S, S), -1e8, np.float32)
        self.sim.rasterize(img, verts, tris, cols, buf, T, S, S, 3, alpha=1.0, reverse=False)
        tid = (img[..., 0].astype(np.int64) << 16) | (img[..., 1].astype(np.int64) << 8) | img[..., 2]
        ys, xs = np.nonzero(tid)
        t = tid[ys, xs] - 1
        V = self.tri[t]                                                # (M,3) vertex ids
        a, b, c = px[V[:, 0], :2], px[V[:, 1], :2], px[V[:, 2], :2]
        p = np.stack([xs, ys], 1).astype(np.float32)
        v0, v1, v2 = b - a, c - a, p - a
        d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
        d20 = (v2 * v0).sum(1); d21 = (v2 * v1).sum(1)
        den = d00 * d11 - d01 * d01
        den[np.abs(den) < 1e-12] = 1e-12
        wb = (d11 * d20 - d01 * d21) / den
        wc = (d00 * d21 - d01 * d20) / den
        wa = 1.0 - wb - wc
        B = np.clip(np.stack([wa, wb, wc], 1), 0, 1)
        B /= B.sum(1, keepdims=True)
        return np.stack([ys, xs], 1).astype(np.int32), V.astype(np.int32), B.astype(np.float32)

    # ------------------------------------------------------------------ per frame
    def _depth_map(self, ver_img, frame_hw):
        """z-buffer of the face, rendered only inside its bounding box."""
        H, W = frame_hw
        x0 = int(max(np.floor(ver_img[:, 0].min()) - 2, 0))
        y0 = int(max(np.floor(ver_img[:, 1].min()) - 2, 0))
        x1 = int(min(np.ceil(ver_img[:, 0].max()) + 2, W - 1))
        y1 = int(min(np.ceil(ver_img[:, 1].max()) + 2, H - 1))
        h, w = y1 - y0 + 1, x1 - x0 + 1
        if h <= 2 or w <= 2:
            return None, (x0, y0)
        v = ver_img.copy()
        v[:, 0] -= x0
        v[:, 1] -= y0
        v = np.ascontiguousarray(v, dtype=np.float32)
        img = np.zeros((h, w, 1), np.uint8)
        buf = np.full((h, w), -1e8, np.float32)
        cols = np.zeros((v.shape[0], 1), np.float32)
        self.sim.rasterize(img, v, self.tri, cols, buf, self.tri.shape[0], h, w, 1, alpha=1.0, reverse=False)
        return buf, (x0, y0)

    def project(self, frame_bgr: np.ndarray, ver_img: np.ndarray, Rn: np.ndarray,
                min_facing: float = 0.25):
        """Return (colors (M,3) float32 0-255, weights (M,) float32) for one face in one frame."""
        H, W = frame_bgr.shape[:2]
        V, B = self.V, self.B
        # facing weight per vertex: z-component of the rotated canonical normal
        facing = (self.n_canon @ Rn.T)[:, 2]
        facing = np.clip((facing - min_facing) / (1 - min_facing), 0, 1).astype(np.float32)

        P = (ver_img[V[:, 0]] * B[:, :1] + ver_img[V[:, 1]] * B[:, 1:2] + ver_img[V[:, 2]] * B[:, 2:3])
        w = facing[V[:, 0]] * B[:, 0] + facing[V[:, 1]] * B[:, 1] + facing[V[:, 2]] * B[:, 2]

        inside = (P[:, 0] >= 0) & (P[:, 0] <= W - 1) & (P[:, 1] >= 0) & (P[:, 1] <= H - 1)
        depth, (x0, y0) = self._depth_map(ver_img, (H, W))
        if depth is None:
            return None, None
        zr = float(np.ptp(ver_img[:, 2])) + 1e-6
        xi = np.clip(np.round(P[:, 0]).astype(np.int32) - x0, 0, depth.shape[1] - 1)
        yi = np.clip(np.round(P[:, 1]).astype(np.int32) - y0, 0, depth.shape[0] - 1)
        visible = P[:, 2] >= depth[yi, xi] - 0.02 * zr
        # stay a few pixels inside the face silhouette: the fit never matches the image outline
        # exactly, and texels sampled right at the edge pick up background (dark halos)
        face = (depth > -1e7).astype(np.uint8)
        k = max(3, int(0.04 * min(face.shape)) | 1)
        interior = cv2.erode(face, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        w = w * (inside & visible & (interior[yi, xi] > 0))

        mx = np.pad(P[:, 0], (0, self._pad)).reshape(self._rows, _REMAP_W).astype(np.float32)
        my = np.pad(P[:, 1], (0, self._pad)).reshape(self._rows, _REMAP_W).astype(np.float32)
        col = cv2.remap(frame_bgr, mx, my, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        col_u8 = col.reshape(-1, 3)[: self.M]
        w = self.feather(self._skin_gate(col_u8, w))
        return col_u8.astype(np.float32), w.astype(np.float32)

    def _skin_gate(self, col_u8, w, sigma=22.0):
        """Outer ring of the mask often lands on background/hair when the fit is slightly off:
        reject ring samples that look nothing like this frame's central skin colour."""
        core = self.core & (w > 0.3)
        if core.sum() < 100:
            return w
        lab = cv2.cvtColor(col_u8.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
        ref = np.median(lab[core], axis=0)
        d = lab - ref
        # colour (a,b) matters far more than brightness: shadowed skin is still skin
        dist = np.sqrt((0.25 * d[:, 0]) ** 2 + d[:, 1] ** 2 + d[:, 2] ** 2)
        soft = np.exp(-(dist / sigma) ** 2)
        ring = np.clip((self.radius - 0.65) / 0.15, 0, 1)        # 0 inside, ramps to 1 in the outer ring
        return (w * (1 - ring + ring * soft)).astype(np.float32)

    # ------------------------------------------------------------------ baking
    def bake(self, colors: np.ndarray, weights: np.ndarray, fill: bool = True) -> np.ndarray:
        """Scatter texel colours into a square uint8 BGR image; fill gaps by push-pull."""
        S = self.size
        img = np.zeros((S, S, 3), np.float32)
        wm = np.zeros((S, S), np.float32)
        ys, xs = self.texel_yx[:, 0], self.texel_yx[:, 1]
        cov = np.clip(weights, 0, 1)
        img[ys, xs] = colors * cov[:, None]
        wm[ys, xs] = cov
        if fill:
            img, wm = push_pull(img, wm)
        else:
            img = img / np.maximum(wm[..., None], 1e-6)
        return np.clip(img, 0, 255).astype(np.uint8)


def push_pull(premult: np.ndarray, w: np.ndarray):
    """Fill holes in a premultiplied image by pyramid push-pull. Returns (rgb, ones)."""
    levels = [(premult, w)]
    c, a = premult, w
    while min(a.shape) > 4:
        c = cv2.pyrDown(c)
        a = cv2.pyrDown(a)
        levels.append((c, a))
    c, a = levels[-1]
    rgb = c / np.maximum(a[..., None], 1e-6)
    for c_f, a_f in reversed(levels[:-1]):
        up = cv2.resize(rgb, (a_f.shape[1], a_f.shape[0]), interpolation=cv2.INTER_LINEAR)
        af = np.clip(a_f, 0, 1)[..., None]
        rgb = c_f / np.maximum(a_f[..., None], 1e-6) * af + up * (1 - af)
        rgb[(a_f <= 1e-6)] = up[(a_f <= 1e-6)]
    return rgb, np.ones_like(w)
