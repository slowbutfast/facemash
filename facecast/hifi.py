"""Hi-fi capture: per-person photogrammetry / Gaussian-splatting dataset.

The camera is fixed and the head turns, which is the same as a camera orbiting a fixed head.
Face tracking already knows the head pose in every keyframe, so this writes:

  out/person_0001_hifi/
    images/yaw+10_pitch+00.jpg     full-resolution crops, background replaced by grey
    masks/yaw+10_pitch+00.png      white = face (for tools that accept masks)
    sparse/0/cameras.txt           COLMAP text model built from the tracked poses
    sparse/0/images.txt            (no feature matching / SfM needed)
    sparse/0/points3D.txt          initial points = the measured mesh, coloured from the texture
    README.txt                     how to train (OpenSplat / gsplat / nerfstudio / KIRI)

Poses come from a weak-perspective face model, written as long-lens pinhole cameras
(focal / distance = tracked scale). Good for initialisation; for best results let the
trainer refine poses, or run COLMAP SfM on images/ + masks/.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

ASSUMED_DISTANCE_M = 0.8      # webcam-to-face distance used for the pinhole approximation

README = """Hi-fi dataset for {name}  ({n} angles)

Hold a neutral expression while turning the head slowly; expression changes blur the result.

OpenSplat (free, Apple Silicon / CPU / CUDA):  https://github.com/pierotofy/OpenSplat
    opensplat {path} -n 3000 -o {name}_splat.ply
    then view the .ply in https://superspl.at/editor (drag & drop)

gsplat / nerfstudio (NVIDIA GPU):
    ns-train splatfacto colmap --data {path} --colmap-path sparse/0

COLMAP SfM instead of tracked poses (more accurate cameras, slower):
    colmap automatic_reconstructor --image_path {path}/images --workspace_path {path}/colmap \\
        --mask_path {path}/masks

KIRI Engine (app/web, photo scan or 3DGS): upload the files in images/.
"""


def crop_view(frame, ver_img, box, margin=0.6):
    """Full-res crop around the face + silhouette mask of the fitted mesh."""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box[:4]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    s = max(x2 - x1, y2 - y1) * (1 + margin)
    X0, Y0 = int(max(cx - s / 2, 0)), int(max(cy - s / 2, 0))
    X1, Y1 = int(min(cx + s / 2, W)), int(min(cy + s / 2, H))
    crop = frame[Y0:Y1, X0:X1].copy()
    mask = np.zeros(crop.shape[:2], np.uint8)
    pts = (ver_img[:, :2] - [X0, Y0]).astype(np.int32)
    hull = cv2.convexHull(pts)
    cv2.fillConvexPoly(mask, hull, 255)
    return crop, mask, (X0, Y0)


def rot_to_quat(R):
    """3x3 rotation -> (qw, qx, qy, qz), COLMAP convention."""
    t = np.trace(R)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        q = [0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    else:
        i = int(np.argmax(np.diag(R)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = np.sqrt(1.0 + R[i, i] - R[j, j] - R[k, k]) * 2
        q = [0.0] * 4
        q[0] = (R[k, j] - R[j, k]) / s
        q[1 + i] = 0.25 * s
        q[1 + j] = (R[j, i] + R[i, j]) / s
        q[1 + k] = (R[k, i] + R[i, k]) / s
    q = np.array(q)
    return q / np.linalg.norm(q)


def weak_to_pinhole(M, t, center_m, cx, cy, distance=ASSUMED_DISTANCE_M):
    """Weak-perspective camera x = M X_um + t  ->  pinhole (f, R, T) in metres.

    M = s*[q0; q1] with q1 already pointing down the image (y flipped), so
    R = [q0; q1; q0 x q1] is a proper camera rotation (x right, y down, z forward)."""
    s_um = np.linalg.norm(M[0])
    q0, q1 = M[0] / s_um, M[1] / np.linalg.norm(M[1])
    q1 = q1 - q0 * (q0 @ q1)
    q1 /= np.linalg.norm(q1)
    R = np.stack([q0, q1, np.cross(q0, q1)])
    s_m = s_um * 1e6                                  # px per metre
    f = s_m * distance
    zc = R[2] @ center_m
    T = np.array([(t[0] - cx) / s_m, (t[1] - cy) / s_m, distance - zc])
    # projection check point: x = f*(R X + T)_x / (R X + T)_z  ~=  s_m*(q0.X) + t0  near the centre
    return f, R, T


def export_dataset(out_dir, name, views, verts_um, colors_rgb, n_points=6000):
    """views: list of dict(key, crop (BGR), mask, M, t) with M,t in CROP pixel coords."""
    root = os.path.join(out_dir, f"{name}_hifi")
    for sub in ("images", "masks", "sparse/0"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    X = verts_um.astype(np.float64) * 1e-6
    center = X.mean(0)
    cams, imgs = [], []
    for i, v in enumerate(views, start=1):
        fn = "yaw{:+03d}_pitch{:+03d}".format(*v["key"])
        bg = np.full_like(v["crop"], 128)
        m3 = (cv2.GaussianBlur(v["mask"], (0, 0), 2)[..., None] / 255.0)
        img = (v["crop"] * m3 + bg * (1 - m3)).astype(np.uint8)
        cv2.imwrite(os.path.join(root, "images", fn + ".jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        cv2.imwrite(os.path.join(root, "masks", fn + ".png"), v["mask"])
        h, w = img.shape[:2]
        cx, cy = w / 2.0, h / 2.0
        f, R, T = weak_to_pinhole(v["M"], v["t"], center, cx, cy)
        cams.append(f"{i} PINHOLE {w} {h} {f:.4f} {f:.4f} {cx:.4f} {cy:.4f}")
        q = rot_to_quat(R)
        imgs.append(f"{i} {q[0]:.9f} {q[1]:.9f} {q[2]:.9f} {q[3]:.9f} {T[0]:.9f} {T[1]:.9f} {T[2]:.9f} {i} {fn}.jpg\n")
    with open(os.path.join(root, "sparse/0/cameras.txt"), "w") as fh:
        fh.write("# CAMERA_ID MODEL WIDTH HEIGHT PARAMS[]\n" + "\n".join(cams) + "\n")
    with open(os.path.join(root, "sparse/0/images.txt"), "w") as fh:
        fh.write("# IMAGE_ID QW QX QY QZ TX TY TZ CAMERA_ID NAME\n# POINTS2D[] (empty)\n")
        fh.write("".join(line + "\n" for line in imgs))
    idx = np.random.default_rng(0).choice(len(X), size=min(n_points, len(X)), replace=False)
    with open(os.path.join(root, "sparse/0/points3D.txt"), "w") as fh:
        fh.write("# POINT3D_ID X Y Z R G B ERROR TRACK[]\n")
        for k, j in enumerate(idx, start=1):
            r, g, b = (int(c) for c in colors_rgb[j])
            fh.write(f"{k} {X[j, 0]:.6f} {X[j, 1]:.6f} {X[j, 2]:.6f} {r} {g} {b} 0\n")
    with open(os.path.join(root, "README.txt"), "w") as fh:
        fh.write(README.format(name=name, n=len(views), path=root))
    return root
