# CORE PLAN — facecast: live multi-person 3D face casts (3DDFA_V2)

**C**ontext · **O**bjective · **R**equirements · **E**xecution, each step with a self-audit gate.

Status: **built and verified end to end.** Every problem listed in §5 was hit in a real
run, fixed, and re-tested. `python selftest.py` re-runs the whole audit on your machine.

---

## C — Context

| Component | Choice | Why |
|---|---|---|
| Face detection | FaceBoxes (bundled with 3DDFA_V2, ONNX) | ships with the repo; multi-face |
| 3D face fit | **3DDFA_V2**, MobileNet, ONNX | about 2 ms per face on CPU; starting pose and shape |
| Measured points | **MediaPipe face mesh, 468 landmarks** (bundled `models/face_landmark.tflite`, Apache-2.0, run by `ai-edge-litert`) | independent, accurate 2D measurements of the face in every frame |
| Geometry | **multi-view least squares + biharmonic free-form surface** (`geometry.py`) | the shape is *solved* from all head angles, not guessed from one frame |
| Hi-fi | photogrammetry / 3D Gaussian splatting dataset (COLMAP format) per person (`hifi.py`) | route to Heges/Bellus3D/KIRI-level detail with free tools |
| Mesh model | BFM `bfm_noneck_v3`: 38,365 vertices, 76,073 triangles | **fixed topology**, so every face can be averaged vertex by vertex |
| Identity | dlib ResNet (`dlib-bin` + `face_recognition_models`) | pip-only, weights bundled, permissive license (InsightFace weights are non-commercial) |
| Texture | custom full-resolution UV projection | 3DDFA's `uv_tex` is one colour per vertex and has no occlusion test |
| Display | bundled three.js viewer (offline), or TouchDesigner / Blender | live reload of OBJ files |

Key idea (geometry): each of the 468 landmarks is tied to a fixed point on the mesh
(`models/mp_to_bfm.npy`, built by `tools/build_correspondence.py`). The camera is fixed and
the head turns, so every angle keyframe is a new viewpoint of the same head. One least-squares
system finds the shape that best explains **all** angles at once:
`min Σ_views Σ_points w·‖M_v(u + W_shape·α + W_exp·e_v + d) + t_v − x_measured‖²`. Here α
(the identity numbers) is shared by every view, while each view gets its own expression e_v
and camera (M_v, t_v). Then each fixed skin landmark is **triangulated** in 3D from the
different angles (d), and the mesh is bent through those measured points with a biharmonic
(smoothest-possible) surface. Measured result on held-out angles: **34–49% lower landmark
error** than 3DDFA's single-frame shape (`selftest.py` re-measures it on your machine).

Key idea (topology): 3DDFA_V2 describes a face as **pose + 40 identity coefficients + 10 expression
coefficients**. Throwing away pose and expression and keeping identity gives a pose-free
"cast". Because the model is linear, averaging coefficients is the same as averaging
meshes. That makes per-person running averages and the cross-person composite exact and cheap.

## O — Objective (acceptance criteria)

1. Live camera input; every visible face is detected each frame.
2. Each distinct person gets **their own file**: `out/person_0007.obj` + `.mtl` + `.png`.
3. Each person's file **keeps updating** while they are in view, and resumes if they return (even after a restart).
4. **Photographic texture** taken from the camera at full resolution.
5. **Composite**: `out/composite.obj`, the average shape and texture of everyone seen.
6. Crop is the **front half of the head, ending before the ears**.
7. Mesh is **face-up**: the face points +Y and the back of the cast rests on y = 0.
8. All faces **superimposed live** in a 3D view.
9. Runs on a laptop CPU with free, open-source software.

All 9 are covered by `selftest.py` (2–8) or were checked by rendering (1, 4, 8).

## R — Requirements and constraints

- Python 3.11–3.13 (3.11/3.12 has the widest `dlib-bin` wheel support), git, a C compiler.
- 1080p webcam, even frontal lighting, faces at least 110 px tall (250 px or more for fine detail).
- All outputs share **one topology and one transform**, so they overlay with no alignment step.
- Files are written **atomically** (temp file, then rename), so viewers never read half a file.
- Disk writes never stall the video loop (background writer thread that skips a round if busy).

## E — Execution (each phase ends with an audit gate)

```
camera ─▶ [capture thread: newest frame only]
            │
            ▼
   FaceBoxes detect ─▶ IoU tracker ─▶ dlib re-ID ─▶ person_id      (identity.py)
            │                                   (new person after 3 frames; re-check every 15)
            ▼
   3DDFA_V2 fit, 2 passes (box, then landmarks) ─▶ pose + α_shape + α_exp   (engine.py)
            │
            ├─▶ 468 landmarks on an aligned crop                                  (geometry.py)
            ├─▶ angle keyframe: best frame per (yaw 10°, pitch 15°) bin, saved as a screenshot
            │     └─▶ geometry thread (1 Hz): multi-view solve → measured mesh V
            ├─▶ this frame's camera + expression refined against the measured mesh
            ├─▶ quality gates: size, pitch, blur relative to this person
            ├─▶ shape:   running mean of α_shape, weight cos⁴(yaw) × sharpness   (person.py)
            └─▶ texture: UV texel ─▶ image pixel (precomputed lookup)          (texture.py)
                         depth test · interior of silhouette · facing weight
                         soft skin-colour gate on outer ring · feathered edges
                         running mean per texel (weight-capped, so it keeps updating)
            │
            ▼
   writer thread, every 2 s:                                                 (export.py)
     measured mesh (neutral) ─▶ crop ─▶ face-up ─▶ person_XXXX.obj/.mtl/.png (atomic)
     shared_faces.obj = every person superimposed in ONE file (one object each)
     person_XXXX_views/  angle screenshots · person_XXXX_hifi/  photogrammetry/3DGS dataset
     symmetry fill + push-pull hole fill ─▶ texture
     composite = mean α_shape + soft-weighted mean texture
     manifest.json (versions)  ─▶  viewer / TouchDesigner polls & reloads
```

| Phase | Build | Audit gate (must pass before the next phase) |
|---|---|---|
| E1 | `setup_3ddfa.py`: clone, patch P1–P4, build Sim3DR, convert to ONNX | prints `SELFTEST_OK 2 (3, 38365)` and `DLIB_OK`; re-running changes nothing |
| E2 | `engine.py`: detect + 2-pass fit + canonical reconstruction | 2 faces found in `trump_hillary.jpg`; nose tip is the vertex with max +z |
| E3 | `texture.py`: UV lookup, projection, depth test | hidden side of a 55° profile stays empty instead of smeared (rendered check) |
| E4 | `identity.py`: tracker + gallery | person who leaves and returns gets the **same** id |
| E5 | `person.py` / `export.py`: accumulation, crop, face-up, atomic write | all files same vertex/UV/face counts; nose at +Y; y_min ≈ 0; width 10–20 cm |
| E6 | `pipeline.py`: threads, gating, writer, resume | 300-frame clip with 5 people finishes; resume re-identifies, no duplicates |
| E7 | `viewer/`: three.js live viewer | loads all meshes and picks up new people and versions while running; no page errors |
| E8 | `geometry.py`: 468 landmarks, correspondence, multi-view solve, biharmonic surface | likeness test: held-out-angle error at least 25% below single-frame 3DDFA; plaster renders free of creases/ripples |
| E9 | `hifi.py`: masked crops + COLMAP model | pycolmap parses it; mesh points reproject inside the face masks (overlap > 0.8) |
| E10 | `identity.py`: good-view gating, pending enrolment, sticky tracks, merges | `tools/identity_stress.py`: one person under turns, dropouts, partial, tilt, dark, far → exactly 1 ID, no hidden ghosts |
| E11 | restart (camera button, R key, viewer button) | after restart: 0 people, 0 person files, IDs restart at 1, scanning continues |
| E12 | `selftest.py` | `ALL PASS` |

### Using this plan as a one-pass prompt for an AI coding assistant

> Execute PLAN.md in the facecast folder. Do the phases in order; after each phase run its
> audit gate and fix failures before moving on. Do not change §5 fixes unless a gate
> fails. Done = `python setup_3ddfa.py` prints "all good" and `python selftest.py` prints
> "ALL PASS".

---

## 5 — Problem audit (everything that would stop a one-pass run)

### 5a. Found and fixed in code (verified)

| # | Problem | Symptom | Fix |
|---|---|---|---|
| P1 | FaceBoxes Cython NMS won't compile on numpy ≥ 2 | `CompileError: nms/cpu_nms.pyx` | fall back to the repo's pure-Python NMS |
| P2 | torch ≥ 2.6 `torch.load` defaults to `weights_only=True` | old checkpoints refuse to load | `weights_only=False` (trusted, bundled weights) |
| P3 | torch ≥ 2.9 ONNX export uses the dynamo exporter | `No module named 'onnxscript'` | `dynamo=False` |
| P4 | `np.long` missing on numpy 1.24–1.26 | AttributeError in `bfm.py` | `np.int64` |
| P5 | torch still needed at runtime (FaceBoxes decodes boxes with torch) | ImportError | in requirements (the CPU wheel from PyPI works) |
| P6 | 3DDFA's utils import matplotlib | ImportError | in requirements |
| P7 | 3DDFA_V2 can't tell people apart | one file for everyone | dlib re-ID + IoU tracker + gallery |
| P8 | OpenCV's SFace/YuNet weights are in Git LFS (failed to download) | 378-byte "model" files | not used; dlib bundles its weights |
| P9 | `uv_tex` = one colour per vertex, no occlusion | blurry texture, wrong pixels on hidden side | per-texel lookup at camera resolution + z-buffer test |
| P10 | Sim3DR rasteriser outputs only uint8 colour | can't interpolate coordinates with it | triangle-ID raster once, barycentrics in numpy, cached |
| P11 | posed/expressive meshes can't be averaged | composite looks like a smear | canonical mesh from identity coefficients, neutral expression |
| P12 | someone only seen at about 50° yaw never got a file | person missing from manifest | shape accepted up to 60° with cos⁴(yaw) weight |
| P13 | fixed blur threshold rejected low-res cameras | very few frames used | blur gate relative to each person's own sharpness |
| P14 | half a face unseen | blurred, smeared half | feathered left/right symmetry fill |
| P15 | composite had hard seams | visible line on the chin | soft, blurred coverage weights; everyone contributes everywhere |
| P16 | background halo where the fit is wider than the face | dark band on jaw edge | sample only inside an eroded silhouette + soft skin-colour gate on the outer ring |
| P17 | 3DDFA triangles wind inward | face invisible with back-face culling | winding checked against the skull centre and flipped |
| P18 | viewer/TD may read a half-written OBJ | flicker, parse errors | atomic temp-file + rename writes, texture → mtl → obj order |
| P19 | camera buffer causes growing lag | preview seconds behind | capture thread keeps only the newest frame |
| P20 | disk writes block the video loop | stutter every save | writer thread; skips a round if busy; final save on exit |
| P21 | one-frame false detections | junk "people" | a track must be seen 3 frames before becoming a person |
| P22 | two faces in one frame matched to one person | two faces merged | per-frame exclusivity in matching |
| P23 | browsers block `file://` fetches | viewer blank | `viewer/serve.py` |
| P24 | 3DDFA config paths are relative to the working directory | FileNotFound when run elsewhere | absolute paths everywhere |
| P25 | "cut before the ears" | — | BFM's face mask already ends before the ears/neck (default `crop_mode: mask`); `plane` gives a flat-backed cast |
| P26 | 3DDFA's 40 numbers from one frame are a generic likeness | shape barely differs between people | 468 measured landmarks + multi-view least squares + triangulated free-form surface |
| P27 | new MediaPipe needs its model from Google storage (blocked here; also first-run network dependency) | no model | bundle the Apache-2.0 face-mesh `.tflite` from the MediaPipe wheel; run with `ai-edge-litert` (wheels for Mac/Win/Linux) |
| P28 | exact RBF interpolation on 5 mm-spaced anchors is ill-conditioned | meshes inflate to 22 cm, edges below the floor | biharmonic surface fit (soft anchors, precomputed + cached) |
| P29 | small-radius blending | ripples between landmarks | replaced by the biharmonic fit (C1-smooth) |
| P30 | face-outline landmarks slide with head rotation; inner lips move with speech | sharp creases down the cheek | excluded from free-form triangulation (still used for the 40-dim fit) |
| P31 | writer thread formatting OBJ text line by line held Python's GIL | fps fell to 3.5 | cached topology blocks + vectorised formatting (0.06 s per OBJ); UV blurs at 1/4 resolution → 11.5 fps on 2 cores |
| P32 | terminal confusion (URL typed into zsh; `python` vs `python3`; wrong folder; macOS python 3.9 too old) | "command not found" | `install_mac.command` (finds Python 3.11–3.13, venv, everything) and `start_mac.command` (scanner + viewer + opens browser) |
| P33 | viewer port already taken | server fails to start | serve.py tries the next free port and prints the URL |
| P34 | `face_recognition_models` imports `pkg_resources`, removed in setuptools ≥ 81 | install stops at "dlib not usable" | model files located without importing the package |
| P35 | **one face became several people**: identity was decided from ONE embedding of whatever view came first (profile, half out of frame, tiny, dark, blurry), threshold 0.55 | 1 person → 4 IDs in the stress test | only GOOD views decide identity (in frame, ≥100 px, ≤35° yaw, sharp, bright, landmark-confirmed); 3 good views needed to create a person; standard 0.6 threshold |
| P36 | embeddings aligned with dlib's rough 5-point guess on a FaceBoxes box | noisy fingerprints, worse with tilt | aligned with the 68 accurate 3DDFA landmarks |
| P37 | tracks lost on fast motion / short dropouts → re-identified from a bad view | new ID after every head turn | position-based linking + 30-frame memory; turned views (≤60°) may re-join a KNOWN person at a stricter 0.5 match; IDs only switch on overwhelming evidence |
| P38 | duplicates that still slip through | two files for one person | auto-merge people with similar fingerprints (< 0.5) who were never on screen together; ghosts need 8 good frames before any file is written |
| P39 | someone who never faces the camera could never be enrolled | profile-only visitor not scanned | steady continuous track + consistent turned views + clearly unknown (> 0.65) → new person |
| P40 | no way to start over | had to delete folders by hand | RESTART SCAN: button + R key in the camera window (two-step confirm), button in the viewer (POST /restart → scanner); clears people, gallery, pending solves and files |

### 5b. Not fixable in code — you must handle these

| # | Problem | What to do |
|---|---|---|
| U1 | **Windows:** Sim3DR needs a C++ compiler; WSL2 can't easily see webcams | install *Microsoft C++ Build Tools* ("Desktop development with C++") and run natively. macOS: `xcode-select --install`. Linux: `build-essential` |
| U2 | `dlib-bin` may lack a wheel for your Python/OS | use Python 3.11 or 3.12, or `pip install cmake dlib` (compiles, ~10 min) |
| U3 | macOS camera permission | System Settings → Privacy & Security → Camera → allow your Terminal / IDE |
| U4 | **Lighting** is baked into the texture | soft, even, frontal light; plain light background. Side-lit footage gives half-dark faces (seen in testing) |
| U5 | Resolution | 1080p camera, faces 0.5–2 m away; detail scales with face size in pixels |
| U6 | Things in front of the face get baked in (mic, hands, glasses) | glasses become part of that person's cast; transient occluders fade as the average updates |
| U7 | **Geometry realism ceiling**: 40 shape coefficients give a plausible likeness, not a scan | realism comes from the texture. Upgrades in §6 |
| U8 | **Licenses**: 3DDFA_V2 code MIT; the Basel Face Model it uses has non-commercial terms; dlib Boost/CC0; three.js MIT | fine for a student/gallery piece; check BFM terms before any commercial use |
| U9 | **Biometric data**: `state/` stores face embeddings | consent signage, delete `state/` and `out/` after the show, check RISD policy and local law (e.g. Illinois BIPA) |
| U11 | **Expression changes** during a scan (smiling, talking) leave small creases in the free-form surface and blur splats | hold a neutral expression and turn the head slowly: left, right, up, down (about 10 s) |
| U12 | Webcam = **no depth sensor**. Heges/Bellus3D use the iPhone TrueDepth structured-light sensor; KIRI uses many photos + minutes of offline processing | live mesh = measured landmarks (≈ mm-level on landmark positions, smooth between them); pore-level detail needs the hi-fi pass (§8) or a depth sensor |
| U10 | CPU load grows with the number of people | measured **~17 fps** on a 2-core cloud CPU at default settings; the writer re-bakes active people every round, so with many people lower `uv_size` or raise `save_interval` |

---

## 6 — Tuning and upgrade path

- **One person split into two IDs** → raise `match_threshold` to 0.65, or lower `min_id_brightness` in a dim room.
  **Two people merged** → lower `match_threshold` to 0.55 and `merge_threshold` to 0.45.
- How recognition works: a deep network turns an aligned face into 128 numbers; the same person's
  faces land close together (< 0.6 apart), different people far apart (typically 0.8–1.0). Turned,
  partial, tiny or blurred views give unreliable numbers, so they never decide who someone is.
- **Live, fast-changing faces** → lower `texture_weight_cap` / `shape_weight_cap`. **Calm, stable faces** → raise them.
- **Expressions on the casts** → `expression: 1.0` (per-person files only; the composite stays neutral).
- **Sharper textures** → 4K camera + `uv_size: 2048` (about 4× memory per person).
- **Better geometry later**: swap the fitting step for a FLAME-based fitter (SMIRK/DECA/MICA). Keep everything else; only `engine.py` and the UV tables change.

## 8 — Hi-fi pass (Heges / Bellus3D / KIRI-level detail)

| Tool | How it gets detail | Live? | Cost / open? |
|---|---|---|---|
| Heges, Bellus3D (discontinued 2022) | iPhone TrueDepth depth sensor | near-live, single person | paid apps, closed |
| KIRI Engine | photogrammetry / 3DGS on many photos, cloud processing | no (minutes) | freemium, closed |
| **facecast live** | 468 measured landmarks, multi-view solve, photo texture | **yes, many people** | free, open |
| **facecast hi-fi** | angle keyframes → masked photos + known cameras → 3DGS / photogrammetry | no (minutes) | free, open (OpenSplat, gsplat, COLMAP) |

`out/person_XXXX_hifi/` holds masked full-resolution angle photos, masks, and a COLMAP model
whose cameras come from the head tracking (no feature matching needed). Train a Gaussian splat:
`opensplat out/person_0001_hifi -n 3000` (OpenSplat runs on Apple Silicon), then view it in
SuperSplat. Or upload `images/` to KIRI Engine. More angles = better: the scan collects up to
15 yaw × 5 pitch bins per person. *Untested here: 3DGS training needs OpenSplat or a GPU, which
this build environment did not have. The dataset itself is validated by `selftest.py`.*

## 9 — Display options

**Bundled viewer:** `python viewer/serve.py` → http://localhost:8000.
Keys: 1 stack · 2 composite · 3 people · 4 grid · P plaster/texture · R rotate · +/− ghost opacity · F fullscreen.

**TouchDesigner:** a *File In SOP* per `out/person_XXXX.obj` (and `composite.obj`) with *Refresh*
pulsed when `manifest.json` changes (a *File In DAT* on `manifest.json` + a *DAT Execute* that
pulses `refreshpulse`). Textures: *Movie File In TOP* on each `.png` with reload enabled → *Constant/Phong MAT*.
Superimpose: put all geometry under one *Geometry COMP* with the material's alpha below 1. A *Replicator COMP*
fed by the manifest's `people` table builds one File In SOP per person automatically. Meshes
are already face-up in metres.

**Blender:** File → Import → Wavefront (.obj); re-import to refresh.
