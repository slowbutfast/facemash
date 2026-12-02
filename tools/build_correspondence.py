#!/usr/bin/env python3
"""Build models/mp_to_bfm.npy: for each of the 468 MediaPipe landmarks, the BFM vertex it sits on.

Method: on near-frontal frames, rasterise the fitted 3DDFA mesh's triangle IDs in image
space (with depth test), look up the triangle + barycentric under every landmark, map that
to the BFM *template* surface, average over all frames/people, snap to nearest vertex.
Run once (output is shipped). Usage: python tools/build_correspondence.py [extra videos/images...]
"""
import os, sys
import cv2, numpy as np
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from facecast.engine import Engine
from facecast.geometry import LandmarkDetector, MODELS
from facecast.texture import _sim3dr

ROOT = os.path.join(HERE, "vendor", "3DDFA_V2")

def frames(extra):
    inp = os.path.join(ROOT, "examples", "inputs")
    srcs = [os.path.join(inp, f) for f in ("emma.jpg", "trump_hillary.jpg", "JianzhuGuo.jpg")]
    srcs += [os.path.join(inp, "videos", "214.avi")] + list(extra)
    for s in srcs:
        if s.lower().endswith((".jpg", ".png", ".jpeg")):
            yield cv2.imread(s)
        else:
            cap = cv2.VideoCapture(s); i = 0
            while True:
                ok, f = cap.read()
                if not ok: break
                if i % 3 == 0: yield f
                i += 1

def main():
    e = Engine(ROOT); det = LandmarkDetector(); sim = _sim3dr(e.root)
    mean = e.canonical(np.zeros(40, np.float32)).astype(np.float64)
    tri = e.tri; T = len(tri)
    acc = np.zeros((468, 3)); cnt = np.zeros(468); used = 0
    for img in frames(sys.argv[1:]):
        fits = e.fit(img, e.detect(img, 0.9, 100), dense=True)
        for f in fits:
            if abs(f.yaw) > 20 or abs(f.pitch) > 20: continue
            lm68 = e.tddfa.recon_vers([f.param], [f.roi_box], dense_flag=False)[0][:2].T
            xy, score = det.detect(img, lm68)
            if score < 0.9: continue
            v = f.ver_img.copy()
            x0, y0 = np.floor(v[:, :2].min(0)).astype(int) - 2
            v[:, 0] -= x0; v[:, 1] -= y0
            w, h = np.ceil(v[:, :2].max(0)).astype(int) + 3
            verts = np.ascontiguousarray(v[tri.reshape(-1)], dtype=np.float32)
            tris = np.arange(3 * T, dtype=np.int32).reshape(T, 3)
            ids = np.arange(1, T + 1, dtype=np.int64)
            enc = np.stack([(ids >> 16) & 255, (ids >> 8) & 255, ids & 255], 1).astype(np.float32)
            cols = np.ascontiguousarray(np.repeat((enc + 0.5) / 255.0, 3, axis=0), dtype=np.float32)
            im = np.zeros((h, w, 3), np.uint8); buf = np.full((h, w), -1e8, np.float32)
            sim.rasterize(im, verts, tris, cols, buf, T, h, w, 3, alpha=1.0, reverse=False)
            tid = (im[..., 0].astype(np.int64) << 16) | (im[..., 1].astype(np.int64) << 8) | im[..., 2]
            p = xy - [x0, y0]
            pi = np.clip(np.round(p).astype(int), 0, [w - 1, h - 1])
            t = tid[pi[:, 1], pi[:, 0]] - 1
            ok = t >= 0
            V = tri[t[ok]]
            a, b, c = v[V[:, 0], :2], v[V[:, 1], :2], v[V[:, 2], :2]
            q = p[ok]
            v0, v1, v2 = b - a, c - a, q - a
            d00 = (v0*v0).sum(1); d01 = (v0*v1).sum(1); d11 = (v1*v1).sum(1); d20 = (v2*v0).sum(1); d21 = (v2*v1).sum(1)
            den = d00*d11 - d01*d01; den[np.abs(den) < 1e-9] = 1e-9
            wb = (d11*d20 - d01*d21)/den; wc = (d00*d21 - d01*d20)/den; wa = 1 - wb - wc
            B = np.clip(np.stack([wa, wb, wc], 1), 0, 1); B /= B.sum(1, keepdims=True)
            P = (mean[V] * B[..., None]).sum(1)
            acc[ok] += P; cnt[ok] += 1; used += 1
    print(f"frames used: {used}; landmarks never hit: {(cnt == 0).sum()}")
    P = acc / np.maximum(cnt, 1)[:, None]
    from scipy.spatial import cKDTree
    vid = cKDTree(mean).query(P)[1]
    miss = cnt == 0
    if miss.any():
        raise SystemExit("some landmarks never observed; add more frontal footage")
    np.save(os.path.join(MODELS, "mp_to_bfm.npy"), vid.astype(np.int32))
    print("saved models/mp_to_bfm.npy; unique vertices:", len(set(vid.tolist())))

if __name__ == "__main__":
    main()
