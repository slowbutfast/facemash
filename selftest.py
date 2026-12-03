#!/usr/bin/env python3
"""End-to-end self-test. No camera needed.

Builds a test clip from 3DDFA_V2's sample media (5 different people, one of them
returns later, plus a real moving-face video), runs the full pipeline headless,
then audits every output. Exit code 0 = pipeline works on this machine.

    python selftest.py
"""
import json
import os
import shutil
import subprocess
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "vendor", "3DDFA_V2")
WORK = os.path.join(HERE, "selftest_run")


def make_clip(path):
    sys.path.insert(0, HERE)
    from facecast.engine import Engine
    eng = Engine(ROOT)
    W, H = 1280, 720
    inp = os.path.join(ROOT, "examples", "inputs")

    def faces_of(name):
        img = cv2.imread(os.path.join(inp, name))
        out = []
        for b in sorted(eng.detect(img), key=lambda b: b[0]):
            out.append(crop_around(img, b))
        return out

    def crop_around(img, b):
        cx, cy, s = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, max(b[2] - b[0], b[3] - b[1]) * 0.85
        x0, y0 = int(max(cx - s, 0)), int(max(cy - s, 0))
        return img[y0:int(min(cy + s, img.shape[0])), x0:int(min(cx + s, img.shape[1]))]

    def fit_canvas(img, scale):
        h, w = img.shape[:2]
        k = min(W / w, H / h) * scale
        img = cv2.resize(img, (int(w * k), int(h * k)))
        return img

    def segment(img, n, writer, drift=12):
        img = fit_canvas(img, 0.9)
        for i in range(n):
            canvas = np.full((H, W, 3), 40, np.uint8)
            dx = int(drift * np.sin(i / 6.0)); dy = int(drift * 0.5 * np.cos(i / 7.0))
            h, w = img.shape[:2]
            x0, y0 = (W - w) // 2 + dx, (H - h) // 2 + dy
            xs, ys = max(x0, 0), max(y0, 0)
            xe, ye = min(x0 + w, W), min(y0 + h, H)
            canvas[ys:ye, xs:xe] = img[ys - y0:ye - y0, xs - x0:xe - x0]
            writer.write(canvas)

    emma_angles = faces_of("emma.jpg")                                       # same person, 3 head angles
    wr = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 25, (W, H))
    for face in emma_angles:                                                 # person A turns her head
        segment(face, 25, wr)
    segment(cv2.imread(os.path.join(inp, "trump_hillary.jpg")), 40, wr)      # persons B, C together
    segment(cv2.imread(os.path.join(inp, "JianzhuGuo.jpg")), 40, wr)         # person D
    segment(emma_angles[-1], 30, wr)                                         # A returns -> must re-identify
    cap = cv2.VideoCapture(os.path.join(inp, "videos", "214.avi"))           # person E, real motion
    for _ in range(150):
        ok, f = cap.read()
        if not ok:
            break
        wr.write(segment_pad(f, W, H))
    wr.release()


def segment_pad(f, W, H):
    canvas = np.full((H, W, 3), 40, np.uint8)
    k = min(W / f.shape[1], H / f.shape[0])
    f = cv2.resize(f, (int(f.shape[1] * k), int(f.shape[0] * k)))
    y0, x0 = (H - f.shape[0]) // 2, (W - f.shape[1]) // 2
    canvas[y0:y0 + f.shape[0], x0:x0 + f.shape[1]] = f
    return canvas


def likeness_test():
    """Leave-one-view-out: build the shape from the other views, then fit only camera +
    expression to the held-out view and measure the 468-landmark error (normalised by
    inter-ocular distance). Lower = the 3D shape matches the real face better."""
    sys.path.insert(0, HERE)
    from facecast.engine import Engine
    from facecast.geometry import LandmarkDetector, MultiViewFitter, camera_from_fit
    e = Engine(ROOT); det = LandmarkDetector()
    F = MultiViewFitter(e, np.load(os.path.join(HERE, "models", "mp_to_bfm.npy")))
    inp = os.path.join(ROOT, "examples", "inputs")

    def view(img, f):
        lm = e.tddfa.recon_vers([f.param], [f.roi_box], dense_flag=False)[0][:2].T
        xy, _ = det.detect(img, lm); M, t = camera_from_fit(f)
        return dict(xy=xy.astype(np.float64), M=M, t=t, e=f.alpha_exp, alpha=f.alpha_shp, q=1.0)

    def err(alpha, disp, v):
        M, t, ee = F.track(v["xy"], v["M"], v["t"], v["e"], alpha, disp, iters=3)
        w = F.visibility(M); r = np.linalg.norm(F.anchors(alpha, ee, disp) @ M.T + t - v["xy"], axis=1)
        return np.sqrt((w * r ** 2).sum() / w.sum()) / np.linalg.norm(v["xy"][33] - v["xy"][263])

    sets = {}
    img = cv2.imread(os.path.join(inp, "emma.jpg"))
    sets["3 photos, 33-56 deg"] = [view(img, f) for f in e.fit(img, e.detect(img), dense=False)]
    cap = cv2.VideoCapture(os.path.join(inp, "videos", "214.avi")); vs = []; i = 0
    while True:
        ok, fr = cap.read()
        if not ok: break
        if i % 25 == 0:
            ff = e.fit(fr, e.detect(fr, 0.9), dense=False)
            if ff: vs.append(view(fr, ff[0]))
        i += 1
    sets["video, 10 frames"] = vs
    res = {}
    for who, vs in sets.items():
        base, ours = [], []
        for h in range(len(vs)):
            tr = [v for k, v in enumerate(vs) if k != h]
            base.append(err(vs[h]["alpha"].astype(np.float64), None, vs[h]))
            sol = F.solve(tr)
            ours.append(err(sol["alpha"].astype(np.float64), sol["disp"].astype(np.float64), vs[h]))
        res[who] = (float(np.mean(base)), float(np.mean(ours)))
    return res


def parse_obj(path):
    v, vt, f = [], [], 0
    for line in open(path):
        if line.startswith("v "):
            v.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("vt "):
            vt.append(line)
        elif line.startswith("f "):
            f += 1
    return np.array(v), len(vt), f


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    clip = os.path.join(WORK, "test_clip.avi")
    print("[selftest] building test clip ...")
    make_clip(clip)
    cfg = os.path.join(WORK, "cfg.yaml")
    with open(cfg, "w") as f:
        f.write(f"tddfa_root: {ROOT}\nout_dir: {WORK}/out\nstate_dir: {WORK}/state\n"
                f"cache_dir: {HERE}/cache\nsave_interval: 1.0\ncomposite_min_frames: 5\n"
                f"texture_hz: 100\nmin_face_px: 80\n")
    print("[selftest] running pipeline headless ...")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--config", cfg, "--source", clip,
                        "--no-preview", "--fresh"], capture_output=True, text=True)
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-4000:])
        raise SystemExit("[selftest] FAIL: pipeline crashed")

    out = os.path.join(WORK, "out")
    m = json.load(open(os.path.join(out, "manifest.json")))
    ids = [p["id"] for p in m["people"]]
    checks = []

    def check(name, ok, detail=""):
        checks.append(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")

    print("[selftest] audit:")
    check("5 distinct people (A re-identified, not duplicated)", len(ids) == 5, f"got {len(ids)}: {ids}")
    check("composite written", m["composite"] is not None and os.path.exists(os.path.join(out, "composite.obj")))
    comp = m["composite"] or {}
    members = comp.get("members")
    names = [p["name"] for p in m["people"]]
    check("composite.members lists its members", isinstance(members, list) and len(members) > 0, str(members))
    check("composite.members matches composite.people (len)",
          isinstance(members, list) and len(members) == comp.get("people"),
          f"members={len(members) if isinstance(members, list) else None} people={comp.get('people')}")
    check("every composite member is an exported person",
          isinstance(members, list) and all(n in names for n in members),
          f"unknown={[n for n in (members or []) if n not in names]} people={names}")
    mids = [int(n.split("_")[1]) for n in members] if isinstance(members, list) else []
    check("composite.members sorted by person ID (ascending)",
          len(mids) > 0 and mids == sorted(mids), str(mids))
    shapes = set()
    for p in m["people"] + ([m["composite"]] if m["composite"] else []):
        obj = os.path.join(out, p["obj"])
        tex = os.path.join(out, p["texture"])
        v, nvt, nf = parse_obj(obj)
        shapes.add((len(v), nvt, nf))
        img = cv2.imread(tex)
        check(f"{p['obj']}: obj+png readable", img is not None and len(v) > 1000 and nvt == len(v))
        # face-up: nose tip (max height) should sit near the horizontal centre, back of mask at y~0
        nose = v[np.argmax(v[:, 1])]
        check(f"{p['obj']}: face points up (+Y), rests on y=0",
              abs(nose[0]) < 0.02 and abs(v[:, 1].min()) < 0.01 and 0.06 < v[:, 1].max() < 0.2,
              f"nose={np.round(nose, 3)} ymin={v[:, 1].min():.3f}")
        check(f"{p['obj']}: plausible size (face width 10-20 cm)", 0.10 < np.ptp(v[:, 0]) < 0.20,
              f"{np.ptp(v[:, 0]):.3f} m")
    check("all meshes share one topology (overlay/averaging safe)", len(shapes) == 1, str(shapes))
    leftovers = [f for r_, _, fs in os.walk(out) for f in fs if ".tmp" in f]
    check("no half-written temp files left", not leftovers, str(leftovers))
    states = [f for f in os.listdir(os.path.join(WORK, "state")) if f.endswith(".npz")]
    check("resumable state saved per person", len(states) == len(ids), f"{len(states)} files")

    # --- measured geometry + angle capture
    multi = [p for p in m["people"] if p["geometry"] == "multi-view"]
    check("every person has measured multi-view geometry", len(multi) == len(ids),
          str([(p["id"], p["geometry"], p["views"]) for p in m["people"]]))
    most = max(m["people"], key=lambda p: p["views"])
    check("multi-angle person captured several angle keyframes", most["views"] >= 3, f"{most['name']}: {most['angles']}")
    shots = [f for p in m["people"] for f in os.listdir(os.path.join(out, p["name"] + "_views"))]
    check("angle screenshots saved", len(shots) >= len(ids), f"{len(shots)} jpgs")
    nobj = sum(1 for line in open(os.path.join(out, "shared_faces.obj")) if line.startswith("o "))
    check("shared_faces.obj: every person superimposed in ONE file", nobj == len(ids), f"{nobj} objects")

    # --- hi-fi dataset: COLMAP model parses and cameras reproject the mesh onto the face
    hifi = [p for p in m["people"] if p["hifi"]]
    check("hi-fi photogrammetry/3DGS dataset written", len(hifi) >= 1, str([p["hifi"] for p in hifi]))
    for p in hifi[:2]:
        root = os.path.join(out, p["hifi"])
        try:
            import pycolmap
            rec = pycolmap.Reconstruction(os.path.join(root, "sparse", "0"))
            pts = np.array([pt.xyz for pt in rec.points3D.values()])
            inside = []
            for im in rec.images.values():
                cam = rec.cameras[im.camera_id]
                mask = cv2.imread(os.path.join(root, "masks", im.name.replace(".jpg", ".png")), 0)
                X = (im.cam_from_world().matrix() @ np.hstack([pts, np.ones((len(pts), 1))]).T).T
                uv = np.array([cam.img_from_cam(x) for x in X])
                ok = (uv[:, 0] >= 0) & (uv[:, 1] >= 0) & (uv[:, 0] < cam.width) & (uv[:, 1] < cam.height)
                ui = uv[ok].astype(int)
                inside.append(ok.mean() * (mask[ui[:, 1], ui[:, 0]] > 0).mean())
            check(f"{p['hifi']}: COLMAP model valid, mesh reprojects onto face masks",
                  len(rec.images) >= 3 and min(inside) > 0.8, f"{len(rec.images)} cams, min overlap {min(inside):.2f}")
        except ImportError:
            print("  [skip] pycolmap not installed; COLMAP validation skipped")

    # --- print export: every mesh solidifies to a watertight, face-up STL (mm, +Z up, z = 0)
    sys.path.insert(0, HERE)
    from facecast.printable import export_print
    stl_dir = os.path.join(WORK, "print")
    os.makedirs(stl_dir, exist_ok=True)
    for p in [m["composite"]] + m["people"]:
        if not p:
            continue
        stl = os.path.join(stl_dir, p["name"] + "_print.stl")
        st = export_print(os.path.join(out, p["obj"]), stl, 1.0, 3.0)
        check(f"{p['name']}_print.stl: watertight, Euler 2, volume > 0, min z = 0, 100-200 mm wide",
              os.path.exists(stl) and st["boundary_edges"] == 0 and st["euler"] == 2
              and st["volume_cm3"] > 0 and abs(st["min_z"]) < 1e-9
              and 100.0 <= st["bbox_mm"][0] <= 200.0,
              f"{st['tris']} tris, bbox {st['bbox_mm'][0]:.1f} x {st['bbox_mm'][1]:.1f} x "
              f"{st['bbox_mm'][2]:.1f} mm, {st['volume_cm3']:.0f} cm3")

    # --- likeness: does the measured geometry predict UNSEEN head angles better?
    lk = likeness_test()
    for who, (base, ours) in lk.items():
        check(f"likeness on unseen angles ({who}): multi-view beats single-frame 3DDFA by >25%",
              ours < 0.75 * base, f"landmark error {base:.4f} -> {ours:.4f} ({100 * (1 - ours / base):.0f}% lower)")
    # --- identity stress: ONE person turning, leaving, half out of frame, tilted, dark, far
    r = subprocess.run([sys.executable, os.path.join(HERE, "tools", "identity_stress.py")],
                       capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if "people found" in l]
    check("identity stress: one person stays one person (turns, dropouts, partial, tilt, dark, far)",
          r.returncode == 0, line[0].replace("[identity] ", "").split("->")[0].strip() if line else r.stdout[-300:])
    ghosts = os.listdir(os.path.join(WORK, "identity_stress", "state")) if os.path.isdir(
        os.path.join(WORK, "identity_stress", "state")) else []
    check("identity stress: no hidden ghost records", len(ghosts) == 2, f"{len(ghosts)} internal records")

    if all(checks):
        print("[selftest] ALL PASS")
    else:
        raise SystemExit("[selftest] FAIL")


if __name__ == "__main__":
    main()
