"""Thin wrapper around 3DDFA_V2 (ONNX mode).

Responsibilities
- face detection (FaceBoxes, ONNX)
- 3DMM fitting (two passes: box crop, then landmark crop for stability)
- dense reconstruction in image space (for texture projection)
- canonical (pose-free) reconstruction (for per-person meshes)
"""
from __future__ import annotations

import os
import pickle
import sys
from dataclasses import dataclass

import numpy as np


def add_3ddfa_to_path(root: str) -> str:
    root = os.path.abspath(os.path.expanduser(root))
    if not os.path.isfile(os.path.join(root, "TDDFA_ONNX.py")):
        raise FileNotFoundError(
            f"3DDFA_V2 not found at '{root}'. Run `python setup_3ddfa.py` first "
            f"or set `tddfa_root` in config.yaml.")
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


@dataclass
class FaceFit:
    box: np.ndarray            # [x1, y1, x2, y2, score] from detector
    param: np.ndarray          # 62-d 3DMM params (de-normalised)
    roi_box: list              # crop box used for the final pass
    alpha_shp: np.ndarray      # (40,) identity coefficients
    alpha_exp: np.ndarray      # (10,) expression coefficients
    R: np.ndarray              # (3,3) scaled rotation
    offset: np.ndarray         # (3,1)
    yaw: float
    pitch: float
    roll: float
    ver_img: np.ndarray | None = None   # (N,3) dense vertices in image pixels (z: bigger = closer)


class Engine:
    def __init__(self, tddfa_root: str):
        root = add_3ddfa_to_path(tddfa_root)
        # 3DDFA expects relative paths from its own root for weights
        from TDDFA_ONNX import TDDFA_ONNX
        from FaceBoxes.FaceBoxes_ONNX import FaceBoxes_ONNX
        from utils.tddfa_util import _parse_param, similar_transform
        from utils.pose import calc_pose

        self._parse_param = _parse_param
        self._similar_transform = similar_transform
        self._calc_pose = calc_pose

        cfg = dict(
            arch="mobilenet", widen_factor=1.0, size=120, num_params=62,
            checkpoint_fp=os.path.join(root, "weights/mb1_120x120.pth"),
            onnx_fp=os.path.join(root, "weights/mb1_120x120.onnx"),
            bfm_fp=os.path.join(root, "configs/bfm_noneck_v3.pkl"),
        )
        self.tddfa = TDDFA_ONNX(**cfg)
        self.detector = FaceBoxes_ONNX()

        with open(os.path.join(root, "configs/bfm_noneck_v3.pkl"), "rb") as f:
            bfm = pickle.load(f)
        self.u = bfm["u"].astype(np.float32).reshape(-1, 1)            # (3N,1)
        self.w_shp = bfm["w_shp"].astype(np.float32)[:, :40]            # (3N,40)
        self.w_exp = bfm["w_exp"].astype(np.float32)[:, :10]            # (3N,10)
        self.n_vert = self.u.shape[0] // 3
        kp = bfm["keypoints"].astype(np.int64)
        self.lmk68 = (kp[::3] // 3).astype(np.int64)                    # vertex index per 68-landmark
        with open(os.path.join(root, "configs/tri.pkl"), "rb") as f:
            self.tri = np.ascontiguousarray(pickle.load(f).T).astype(np.int32)  # (T,3)
        self.root = root

    # ------------------------------------------------------------------ detection
    def detect(self, frame_bgr: np.ndarray, min_score: float = 0.8, min_size: int = 0) -> list[np.ndarray]:
        boxes = self.detector(frame_bgr)
        out = []
        for b in boxes:
            b = np.asarray(b, dtype=np.float32)
            if b[4] < min_score:
                continue
            if min(b[2] - b[0], b[3] - b[1]) < min_size:
                continue
            out.append(b)
        return out

    # ------------------------------------------------------------------ fitting
    def fit(self, frame_bgr: np.ndarray, boxes: list[np.ndarray], dense: bool = True) -> list[FaceFit]:
        if not boxes:
            return []
        params, rois = self.tddfa(frame_bgr, boxes, crop_policy="box")
        # second pass on landmark-derived crop: more stable / accurate (as in 3DDFA's video demo)
        lmks = self.tddfa.recon_vers(params, rois, dense_flag=False)
        params, rois = self.tddfa(frame_bgr, lmks, crop_policy="landmark")
        fits = []
        for box, p, roi in zip(boxes, params, rois):
            R, offset, a_shp, a_exp = self._parse_param(p)
            _, pose = self._calc_pose(p)
            fit = FaceFit(box=box, param=p, roi_box=roi,
                          alpha_shp=a_shp.ravel().astype(np.float32),
                          alpha_exp=a_exp.ravel().astype(np.float32),
                          R=R.astype(np.float32), offset=offset.astype(np.float32),
                          yaw=float(pose[0]), pitch=float(pose[1]), roll=float(pose[2]))
            if dense:
                fit.ver_img = self.image_vertices(fit)
            fits.append(fit)
        return fits

    # ------------------------------------------------------------------ reconstruction
    def canonical(self, alpha_shp: np.ndarray, alpha_exp: np.ndarray | None = None,
                  exp_amount: float = 0.0) -> np.ndarray:
        """Pose-free mesh, BFM units (micrometres), x right, y up, z toward viewer. (N,3)"""
        v = self.u + self.w_shp @ alpha_shp.reshape(-1, 1)
        if alpha_exp is not None and exp_amount != 0.0:
            v = v + exp_amount * (self.w_exp @ alpha_exp.reshape(-1, 1))
        return v.reshape(-1, 3)

    def image_vertices(self, fit: FaceFit) -> np.ndarray:
        """Dense vertices projected into the frame (pixels). (N,3), z: bigger = closer."""
        v = self.u + self.w_shp @ fit.alpha_shp.reshape(-1, 1) + self.w_exp @ fit.alpha_exp.reshape(-1, 1)
        pts = fit.R @ v.reshape(3, -1, order="F") + fit.offset
        pts = self._similar_transform(pts, fit.roi_box, self.tddfa.size)
        return np.ascontiguousarray(pts.T, dtype=np.float32)

    def rotation_only(self, fit: FaceFit) -> np.ndarray:
        """Orthonormal rotation part of the fitted pose (model -> camera, y up)."""
        U, _, Vt = np.linalg.svd(fit.R)
        Rn = U @ Vt
        if np.linalg.det(Rn) < 0:
            U[:, -1] *= -1
            Rn = U @ Vt
        return Rn.astype(np.float32)
