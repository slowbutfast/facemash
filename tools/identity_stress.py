#!/usr/bin/env python3
"""Identity stress test: ONE person must stay ONE person.

Builds a clip that reproduces what a real scan looks like: two people, each scanned on their
own, turning their heads to both sides (profile views), leaving the frame for a second,
reappearing somewhere else, with motion blur. Then runs the pipeline and counts people.
Correct answer: exactly 2.

    python tools/identity_stress.py            # exit code 0 = pass
"""
import json
import os
import shutil
import subprocess
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(HERE, "vendor", "3DDFA_V2")
WORK = os.path.join(HERE, "selftest_run", "identity_stress")
W, H = 1280, 720


def place(img, cx, cy, scale_h):
    canvas = np.full((H, W, 3), 30, np.uint8)
    k = scale_h / img.shape[0]
    img = cv2.resize(img, (max(int(img.shape[1] * k), 1), max(int(img.shape[0] * k), 1)))
    h, w = img.shape[:2]
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    xs, ys, xe, ye = max(x0, 0), max(y0, 0), min(x0 + w, W), min(y0 + h, H)
    canvas[ys:ye, xs:xe] = img[ys - y0:ye - y0, xs - x0:xe - x0]
    return canvas


def blur(img, k=9):
    kern = np.zeros((k, k), np.float32)
    kern[k // 2] = 1.0 / k                                     # horizontal motion blur
    return cv2.filter2D(img, -1, kern)


def build(path):
    sys.path.insert(0, HERE)
    from facecast.engine import Engine
    e = Engine(ROOT)
    inp = os.path.join(ROOT, "examples", "inputs")
    img = cv2.imread(os.path.join(inp, "emma.jpg"))
    crops = []
    for b in sorted(e.detect(img), key=lambda b: b[0]):
        cx, cy, s = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, max(b[2] - b[0], b[3] - b[1]) * 0.85
        crops.append(img[int(max(cy - s, 0)):int(cy + s), int(max(cx - s, 0)):int(cx + s)])
    angles = crops + [cv2.flip(c, 1) for c in crops]           # +33..56 deg and mirrored -33..-56
    rng = np.random.default_rng(3)
    wr = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 25, (W, H))
    black = np.full((H, W, 3), 30, np.uint8)

    # person A: 6 head angles, each at a new screen position, 1 s gaps between, some blur
    for i, a in enumerate(angles * 2):
        cx, cy = rng.uniform(380, 900), rng.uniform(300, 420)
        for f in range(18):
            fr = place(a, cx + 3 * f, cy, 520)
            wr.write(blur(fr) if f % 6 == 5 else fr)
        for _ in range(25 if i % 3 == 2 else 4):               # leaves frame / detection dropouts
            wr.write(black)
    # person A again, under harsh live conditions: half out of frame, tilted, dark+noisy, far away
    for i, a in enumerate(angles):
        for mode in ("partial", "tilt", "dark", "far"):
            for f in range(14):
                if mode == "partial":
                    fr = place(a, 40 + 4 * f, 360, 520)          # half the face outside the frame
                elif mode == "tilt":
                    M = cv2.getRotationMatrix2D((a.shape[1] / 2, a.shape[0] / 2), 25 if i % 2 else -25, 1.0)
                    fr = place(cv2.warpAffine(a, M, (a.shape[1], a.shape[0]), borderMode=cv2.BORDER_REPLICATE), 640, 360, 520)
                elif mode == "dark":
                    fr = place((a * 0.35).astype(np.uint8), 640, 360, 520)
                    fr = np.clip(fr + rng.normal(0, 12, fr.shape), 0, 255).astype(np.uint8)
                else:
                    fr = place(a, 640 + 5 * f, 360, 170)          # far from the camera
                wr.write(fr)
            for _ in range(3):
                wr.write(black)
    # person B: real video, chopped into pieces at jumping positions with gaps
    cap = cv2.VideoCapture(os.path.join(inp, "videos", "214.avi"))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    for seg in range(6):
        cx, cy = rng.uniform(450, 830), rng.uniform(330, 390)
        for f in frames[seg * 25:(seg + 1) * 25]:
            wr.write(place(f, cx, cy, 620))
        for _ in range(30):
            wr.write(black)
    wr.release()


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    clip = os.path.join(WORK, "clip.avi")
    build(clip)
    cfg = os.path.join(WORK, "cfg.yaml")
    with open(cfg, "w") as f:
        f.write(f"tddfa_root: {ROOT}\nout_dir: {WORK}/out\nstate_dir: {WORK}/state\n"
                f"cache_dir: {HERE}/cache\nmin_face_px: 80\nhifi: false\n")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--config", cfg, "--source", clip,
                        "--no-preview", "--fresh"], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-3000:])
        raise SystemExit("pipeline crashed")
    m = json.load(open(os.path.join(WORK, "out", "manifest.json")))
    n = len(m["people"])
    print(f"[identity] people found: {n}  (expected 2)  ->  {[(p['id'], p['frames'], p['views']) for p in m['people']]}")
    if n != 2:
        raise SystemExit("[identity] FAIL")
    print("[identity] PASS")


if __name__ == "__main__":
    main()
