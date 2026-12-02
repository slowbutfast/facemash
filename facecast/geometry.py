"""Measured face geometry: dense 468-point landmarks + multi-view reconstruction.

Why: 3DDFA_V2 alone regresses 40 shape numbers from ONE frame, so the mesh is a
generic face "near" the person. Here every person's shape is solved from MANY
frames at different head angles, against 468 independently detected landmarks:

  1. LandmarkDetector   MediaPipe face-mesh model (468 points, Apache-2.0, bundled .tflite)
  2. correspondence     landmark i  <->  BFM mesh vertex  (models/mp_to_bfm.npy, built once)
  3. MultiViewFitter    least squares over all keyframes:
       a. identity coefficients alpha (40)       - shared by all views
       b. expression per view (10)              - so smiles don't leak into identity
       c. camera per view (scaled orthographic) - refined to the landmarks
       d. free-form: each landmark is triangulated in 3D from all views; the mesh is
          bent through those points with a smooth RBF field (beyond the 40-dim model)

Image projection model (same as 3DDFA_V2):  x_img = M_v @ X + t_v,  M_v = s * Q (2x3, Q orthonormal rows)
"""
from __future__ import annotations

import os

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# MediaPipe face-mesh indices that are NOT fixed skin points: the face outline slides with
# head rotation (silhouette), inner lips change with mouth opening. They help the 40-dim fit
# but are excluded from free-form triangulation (they would fold the surface).
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
             152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
INNER_LIPS = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 191, 80, 81, 82, 13, 312, 311, 310, 415]
MODELS = os.path.join(os.path.dirname(HERE), "models")


# =========================================================================== landmarks
class LandmarkDetector:
    """468 3D face landmarks (MediaPipe face mesh) on a crop aligned with 3DDFA's 68 points."""

    def __init__(self, model_path: str | None = None, threads: int = 2):
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:                                    # older name of the same runtime
            from tflite_runtime.interpreter import Interpreter
        path = model_path or os.path.join(MODELS, "face_landmark.tflite")
        self.it = Interpreter(model_path=path, num_threads=threads)
        self.it.allocate_tensors()
        self.inp = self.it.get_input_details()[0]["index"]
        out = self.it.get_output_details()
        self.o_lm, self.o_score = out[0]["index"], out[1]["index"]

    def detect(self, frame_bgr: np.ndarray, lmk68: np.ndarray, scale: float = 1.5):
        """lmk68: (68,2) image points from 3DDFA. Returns (xy (468,2), score 0..1)."""
        le, re = lmk68[36:42].mean(0), lmk68[42:48].mean(0)
        ang = float(np.degrees(np.arctan2(re[1] - le[1], re[0] - le[0])))
        c = (lmk68.min(0) + lmk68.max(0)) / 2
        size = scale * float(np.ptp(lmk68, 0).max())
        M = cv2.getRotationMatrix2D((float(c[0]), float(c[1])), ang, 192.0 / size)
        M[:, 2] += 96 - c
        crop = cv2.warpAffine(frame_bgr, M, (192, 192), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        x = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32)[None] / 255.0
        self.it.set_tensor(self.inp, x)
        self.it.invoke()
        lm = self.it.get_tensor(self.o_lm).reshape(468, 3)
        score = float(1 / (1 + np.exp(-self.it.get_tensor(self.o_score).ravel()[0])))
        Mi = cv2.invertAffineTransform(M)
        xy = lm[:, :2] @ Mi[:, :2].T + Mi[:, 2]
        return xy.astype(np.float32), score


# =========================================================================== camera helpers
def camera_from_fit(fit, size: int = 120):
    """3DDFA pose -> (M 2x3, t 2) in image pixels, matching similar_transform()."""
    sx, sy, ex, ey = fit.roi_box
    kx, ky = (ex - sx) / size, (ey - sy) / size
    R, o = fit.R, fit.offset.ravel()
    M = np.stack([kx * R[0], -ky * R[1]])
    t = np.array([kx * (o[0] - 1) + sx, ky * (size - o[1]) + sy], np.float64)
    return M.astype(np.float64), t


def to_scaled_ortho(M):
    U, S, Vt = np.linalg.svd(M, full_matrices=False)
    return float(S.mean()) * (U @ Vt)


# =========================================================================== fitter
class MultiViewFitter:
    def __init__(self, engine, corr_vid: np.ndarray,
                 lam_shape: float = 2e-3, lam_exp: float = 1e-2, mu_free: float = 0.05,
                 max_disp_um: float = 9000.0, cache_dir: str | None = None):
        self.e = engine
        self.vid = corr_vid.astype(np.int64)                         # (468,) BFM vertex per landmark
        L = len(self.vid)
        rows = (3 * self.vid[:, None] + np.arange(3)[None]).ravel()
        self.u = engine.u.ravel()[rows].reshape(L, 3).astype(np.float64)
        self.Ws = engine.w_shp[rows].reshape(L, 3, -1).astype(np.float64)   # (L,3,40)
        self.We = engine.w_exp[rows].reshape(L, 3, -1).astype(np.float64)   # (L,3,10)
        # ridge scale: column norms make lambda unit-free
        self.ns = np.linalg.norm(self.Ws.reshape(-1, self.Ws.shape[2]), axis=0)
        self.ne = np.linalg.norm(self.We.reshape(-1, self.We.shape[2]), axis=0)
        self.lam_shape, self.lam_exp, self.mu_free = lam_shape, lam_exp, mu_free
        self.max_disp = max_disp_um
        # canonical normals at anchors (for per-view visibility)
        mean = engine.canonical(np.zeros(40, np.float32)).astype(np.float64)
        self.mean = mean
        n = _vertex_normals(mean, engine.tri)
        if n[int(np.argmax(mean[:, 2])), 2] < 0:
            n = -n
        self.n_anchor = n[self.vid]
        # Smooth displacement field over the whole mesh: biharmonic fit
        #   minimise ||L D||^2 + lam * sum_i ||D(anchor_i) - d_i||^2 + eps ||D||^2
        # (L = mesh Laplacian). Gives a C1-smooth surface through the measured points, no ripples,
        # fading to the model shape far from anchors. Depends only on the template -> precomputed
        # as a linear map  D = Wv @ d  and cached on disk.
        self._P = mean[self.vid]
        free = np.ones(L, bool)
        free[FACE_OVAL + INNER_LIPS] = False
        self.free = np.nonzero(free)[0]
        self.Wv = _biharmonic_map(mean, engine.tri, self.vid[self.free], cache_dir)   # (N, n_free)
        self.Wa = self.Wv[self.vid].astype(np.float64)                                 # field at all 468 anchors

    # ------------------------------------------------------------------ helpers
    def visibility(self, M):
        """Per-landmark weight from how much its surface faces the camera."""
        Q = M / np.linalg.norm(M[0])
        q3 = np.cross(Q[0], -Q[1])
        facing = self.n_anchor @ q3
        return np.clip((facing - 0.15) / 0.5, 0, 1)

    def anchors(self, alpha, e=None, disp=None):
        X = self.u + self.Ws @ alpha
        if e is not None:
            X = X + self.We @ e
        if disp is not None:
            X = X + disp
        return X

    def dense_disp(self, disp_free):
        """Spread free-anchor displacements (n_free,3) smoothly to all vertices (N,3)."""
        return (self.Wv @ disp_free.astype(np.float32)).astype(np.float64)

    # ------------------------------------------------------------------ solve
    def solve(self, views, alpha0=None, iters=4, free_form=True):
        """views: list of dict(xy (L,2), M (2,3), t (2,), e (10,), w (L,) optional, q weight)
        Returns dict(alpha, disp (L,3), views=[(M,t,e)], rms_px per view)."""
        K = len(views)
        nS, nE = self.Ws.shape[2], self.We.shape[2]
        alpha = np.zeros(nS) if alpha0 is None else np.asarray(alpha0, np.float64).copy()
        cams = [(v["M"].astype(np.float64).copy(), v["t"].astype(np.float64).copy(),
                 np.asarray(v["e"], np.float64).copy()) for v in views]
        disp = np.zeros_like(self.u)
        dfree = np.zeros((len(self.free), 3))
        for it in range(iters):
            # -- per-view weights: visibility under current camera x quality, robust (Huber) on residual
            W = []
            for (M, t, e), v in zip(cams, views):
                w = self.visibility(M) * v.get("q", 1.0)
                r = (self.anchors(alpha, e, disp) @ M.T + t) - v["xy"]
                rn = np.linalg.norm(r, axis=1)
                scale = 0.03 * np.ptp(v["xy"], 0).max()
                w = w * np.where(rn < scale, 1.0, scale / np.maximum(rn, 1e-9))
                W.append(w)
            # -- (a) identity: stack all views, solve one linear system
            AtA = np.diag(self.lam_shape * K * (self.ns ** 2))
            Atb = np.zeros(nS)
            for (M, t, e), v, w in zip(cams, views, W):
                A = np.einsum("ij,ljk->lik", M, self.Ws)                    # (L,2,40)
                b = v["xy"] - (self.anchors(np.zeros(nS), e, disp) @ M.T + t)
                sw = np.sqrt(w)[:, None, None]
                A_ = (A * sw).reshape(-1, nS)
                b_ = (b * sw[:, :, 0]).reshape(-1)
                AtA += A_.T @ A_
                Atb += A_.T @ b_
            alpha = np.linalg.solve(AtA, Atb)
            # -- (b)+(c) per view: expression, then camera
            for k, ((M, t, e), v, w) in enumerate(zip(cams, views, W)):
                A = np.einsum("ij,ljk->lik", M, self.We)
                b = v["xy"] - (self.anchors(alpha, None, disp) @ M.T + t)
                sw = np.sqrt(w)[:, None, None]
                A_ = (A * sw).reshape(-1, nE)
                b_ = (b * sw[:, :, 0]).reshape(-1)
                e = np.linalg.solve(A_.T @ A_ + np.diag(self.lam_exp * (self.ne ** 2) * (w.sum() + 1)), A_.T @ b_)
                X = self.anchors(alpha, e, disp)
                M, t = _fit_camera(X, v["xy"], w)
                cams[k] = (M, t, e)
            # -- (d) free-form: triangulate each landmark's offset from all views
            if free_form and it >= 1:
                dfree = self._triangulate(alpha, cams, views, W)
                disp = self.Wa @ dfree
        rms = []
        for (M, t, e), v in zip(cams, views):
            w = self.visibility(M)
            r = np.linalg.norm(self.anchors(alpha, e, disp) @ M.T + t - v["xy"], axis=1)
            rms.append(float(np.sqrt((w * r ** 2).sum() / max(w.sum(), 1e-6))))
        return dict(alpha=alpha.astype(np.float32), disp=disp.astype(np.float32), dfree=dfree.astype(np.float32),
                    cams=cams, rms_px=rms)

    def _triangulate(self, alpha, cams, views, W):
        """Least-squares 3D offset of each fixed skin landmark, seen from all views."""
        F = self.free
        AtA = np.zeros((len(F), 3, 3))
        Atb = np.zeros((len(F), 3))
        for (M, t, e), v, w in zip(cams, views, W):
            wv = np.clip((self.visibility(M) - 0.35) / 0.65, 0, 1)[F] * (w[F] > 0)   # clearly visible only
            s2 = np.linalg.norm(M[0]) ** 2
            r = (v["xy"] - (self.anchors(alpha, e) @ M.T + t))[F]
            AtA += (wv / s2)[:, None, None] * (M.T @ M)[None]
            Atb += (wv / s2)[:, None] * (r @ M)
        AtA += self.mu_free * np.eye(3)[None] * (AtA.trace(axis1=1, axis2=2)[:, None, None] / 3 + 1e-9)
        d = np.linalg.solve(AtA, Atb[..., None])[..., 0]
        n = np.linalg.norm(d, axis=1, keepdims=True)
        d = d * np.minimum(1.0, self.max_disp / np.maximum(n, 1e-9))
        # robust: a point that disagrees with the smooth surface through its neighbours is an
        # outlier (bad landmark, expression) -> replace it by that surface value (2 passes)
        WaF = self.Wa[F]
        for _ in range(2):
            smooth = WaF @ d
            res = np.linalg.norm(d - smooth, axis=1)
            bad = res > 2.5 * np.median(res) + 500.0          # + 0.5 mm floor
            d[bad] = smooth[bad]
        return d

    # ------------------------------------------------------------------ single view (live frames)
    def track(self, xy, M0, t0, e0, alpha, disp, iters=2):
        """Refine one frame's camera + expression against a person's current shape."""
        M, t, e = M0.astype(np.float64), t0.astype(np.float64), np.asarray(e0, np.float64)
        nE = self.We.shape[2]
        for _ in range(iters):
            w = self.visibility(M)
            A = np.einsum("ij,ljk->lik", M, self.We)
            b = xy - (self.anchors(alpha, None, disp) @ M.T + t)
            sw = np.sqrt(w)[:, None, None]
            A_ = (A * sw).reshape(-1, nE)
            b_ = (b * sw[:, :, 0]).reshape(-1)
            e = np.linalg.solve(A_.T @ A_ + np.diag(self.lam_exp * (self.ne ** 2) * (w.sum() + 1)), A_.T @ b_)
            M, t = _fit_camera(self.anchors(alpha, e, disp), xy, w)
        return M, t, e


def _biharmonic_map(mean, tri, vid, cache_dir=None, lam=0.2, eps=1e-6):
    import hashlib
    import scipy.sparse as sp
    from scipy.sparse.linalg import splu
    key = hashlib.md5(vid.astype(np.int64).tobytes() + f"{lam}{eps}{len(mean)}".encode()).hexdigest()[:10]
    path = os.path.join(cache_dir, f"biharmonic_{key}.npy") if cache_dir else None
    if path and os.path.exists(path):
        return np.load(path)
    N, Lm = len(mean), len(vid)
    i = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2], tri[:, 1], tri[:, 2], tri[:, 0]])
    j = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0], tri[:, 0], tri[:, 1], tri[:, 2]])
    A = sp.coo_matrix((np.ones(len(i)), (i, j)), shape=(N, N)).tocsr()
    A.data[:] = 1.0
    deg = np.asarray(A.sum(1)).ravel()
    L = sp.eye(N) - sp.diags(1.0 / np.maximum(deg, 1)) @ A
    S = sp.coo_matrix((np.ones(Lm), (np.arange(Lm), vid)), shape=(Lm, N)).tocsr()
    Msys = (L.T @ L + lam * (S.T @ S) + eps * sp.eye(N)).tocsc()
    lu = splu(Msys)
    rhs = (lam * S.T).toarray()
    Wv = lu.solve(rhs).astype(np.float32)
    if path:
        os.makedirs(cache_dir, exist_ok=True)
        np.save(path, Wv)
    return Wv


def _fit_camera(X, xy, w):
    """Weighted affine camera fit, then projected to scaled orthographic."""
    sw = np.sqrt(w)[:, None]
    A = np.hstack([X, np.ones((len(X), 1))]) * sw
    sol, *_ = np.linalg.lstsq(A, xy * sw, rcond=None)
    M = to_scaled_ortho(sol[:3].T)
    t = (w[:, None] * (xy - X @ M.T)).sum(0) / max(w.sum(), 1e-9)
    return M, t


def _vertex_normals(v, tri):
    a, b, c = v[tri[:, 0]], v[tri[:, 1]], v[tri[:, 2]]
    fn = np.cross(b - a, c - a)
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, tri[:, k], fn)
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def project_dense(V, M, t):
    """All vertices to image space (N,3): x,y pixels; z bigger = closer (for the depth test)."""
    xy = V @ M.T + t
    q3 = np.cross(M[0], -M[1]) / np.linalg.norm(M[0])
    z = V @ q3
    out = np.empty((len(V), 3), np.float32)
    out[:, :2] = xy
    out[:, 2] = z - z.min()
    return out
