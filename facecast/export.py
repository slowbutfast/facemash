"""Mesh crop, face-up transform and atomic OBJ/MTL/PNG export."""
from __future__ import annotations

import json
import os
import time

import cv2
import numpy as np


class MeshExporter:
    """All exported meshes share ONE topology and ONE transform, so they overlay exactly
    and can be averaged vertex-by-vertex in any tool (TouchDesigner, Blender, three.js)."""

    def __init__(self, tri, uv, canon_mean, crop_mode="mask", crop_depth=0.25,
                 scale=1e-6, face_up=True):
        N = canon_mean.shape[0]
        keep = np.ones(N, bool)
        if crop_mode == "plane":
            # flat-backed cast: drop everything behind a coronal plane placed `crop_depth`
            # of the way from the back of the mask to the nose tip
            z = canon_mean[:, 2]
            keep = z >= z.min() + crop_depth * np.ptp(z)
        elif crop_mode != "mask":
            raise ValueError("crop_mode must be 'mask' (BFM face mask, already ends before the ears) or 'plane'")
        tkeep = keep[tri].all(1)
        used = np.zeros(N, bool)
        used[tri[tkeep].ravel()] = True
        self.vidx = np.nonzero(used)[0]
        remap = -np.ones(N, np.int64)
        remap[self.vidx] = np.arange(len(self.vidx))
        self.tri = np.ascontiguousarray(remap[tri[tkeep]]).astype(np.int32)
        self.uv = uv[self.vidx]

        # fixed transform from canonical BFM space (micrometres, y up, z to viewer)
        c = canon_mean[self.vidx]
        self.center = np.array([c[:, 0].mean(), c[:, 1].mean(), c[:, 2].min()], np.float32)
        self.scale = float(scale)
        # face-up: rotate -90deg about X so the face's forward axis (+z) points up (+y)
        self.Rup = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], np.float32) if face_up else np.eye(3, dtype=np.float32)

        # make triangle winding counter-clockwise seen from outside (= normals point away
        # from a point inside the skull), so viewers with back-face culling show the face
        v = self.transform(canon_mean)
        skull = self.transform_point(np.array([c[:, 0].mean(), c[:, 1].mean(),
                                               c[:, 2].min() - 0.6 * np.ptp(c[:, 2])], np.float32))
        a, b, cc = v[self.tri[:, 0]], v[self.tri[:, 1]], v[self.tri[:, 2]]
        fn = np.cross(b - a, cc - a)
        outward = ((a + b + cc) / 3.0) - skull
        self.flipped = bool(np.mean(np.sum(fn * outward, 1) > 0) < 0.5)
        if self.flipped:
            self.tri = np.ascontiguousarray(self.tri[:, ::-1])

        self._vt_block = _fmt("vt %.6f %.6f\n", self.uv)
        self._f_cache: dict[int, str] = {}

    def _faces(self, offset: int = 0) -> str:
        if offset not in self._f_cache:
            t = self.tri + 1 + offset
            self._f_cache[offset] = _fmt("f %d/%d/%d %d/%d/%d %d/%d/%d\n",
                                         np.repeat(t, 3, axis=1).astype(np.int64))
        return self._f_cache[offset]

    def transform_point(self, p: np.ndarray) -> np.ndarray:
        return ((p - self.center) * self.scale) @ self.Rup.T

    def transform(self, canon_full: np.ndarray) -> np.ndarray:
        v = (canon_full[self.vidx] - self.center) * self.scale
        return np.ascontiguousarray(v @ self.Rup.T, dtype=np.float32)

    def normals(self, v):
        a, b, c = v[self.tri[:, 0]], v[self.tri[:, 1]], v[self.tri[:, 2]]
        fn = np.cross(b - a, c - a)
        n = np.zeros_like(v)
        for k in range(3):
            np.add.at(n, self.tri[:, k], fn)
        return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)

    def write(self, out_dir: str, name: str, verts: np.ndarray, tex_bgr: np.ndarray):
        """Atomic write of name.obj / name.mtl / name.png (texture first, OBJ last)."""
        os.makedirs(out_dir, exist_ok=True)
        png, mtl, obj = (os.path.join(out_dir, f"{name}.{e}") for e in ("png", "mtl", "obj"))
        _atomic_png(png, tex_bgr)
        _atomic_text(mtl, f"newmtl {name}\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nillum 1\nmap_Kd {name}.png\n")
        n = self.normals(verts)
        body = (f"# facecast {name} {time.strftime('%Y-%m-%d %H:%M:%S')}\nmtllib {name}.mtl\no {name}\n"
                + _fmt("v %.6f %.6f %.6f\n", verts) + self._vt_block + _fmt("vn %.5f %.5f %.5f\n", n)
                + f"usemtl {name}\ns 1\n" + self._faces(0))
        _atomic_text(obj, body)


    def write_shared(self, out_dir: str, name: str, members: list[tuple[str, np.ndarray]]):
        """ONE file, every person as its own object, all superimposed in the same place.
        members: [(person_name, verts)] - textures are the person_XXXX.png files already written."""
        mtl = "".join(f"newmtl {m}\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nd 1\nillum 1\nmap_Kd {m}.png\n\n" for m, _ in members)
        _atomic_text(os.path.join(out_dir, f"{name}.mtl"), mtl)
        nv = len(self.uv)
        parts = [f"# facecast {name}: {len(members)} faces superimposed\nmtllib {name}.mtl\n"]
        for k, (m, verts) in enumerate(members):
            n = self.normals(verts)
            parts += [f"o {m}\n", _fmt("v %.6f %.6f %.6f\n", verts), self._vt_block,
                      _fmt("vn %.5f %.5f %.5f\n", n), f"usemtl {m}\ns 1\n", self._faces(k * nv)]
        _atomic_text(os.path.join(out_dir, f"{name}.obj"), "".join(parts))


def _fmt(row: str, arr: np.ndarray) -> str:
    """Format a whole array in one C-level % operation (much faster than per-line f-strings)."""
    return (row * len(arr)) % tuple(np.asarray(arr).ravel().tolist())


def _atomic_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _atomic_png(path, img):
    tmp = path + ".tmp.png"
    if not cv2.imwrite(tmp, img):
        raise IOError(f"could not write {tmp}")
    os.replace(tmp, path)


def write_manifest(out_dir: str, people: list[dict], composite: dict | None, shared: dict | None = None):
    data = {"updated": time.time(), "people": people, "composite": composite, "shared": shared}
    _atomic_text(os.path.join(out_dir, "manifest.json"), json.dumps(data, indent=1))
