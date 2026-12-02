"""Live loop: camera -> detect -> identify -> 468 landmarks -> multi-view geometry -> texture -> export."""
from __future__ import annotations

import glob
import math
import os
import queue
import threading
import time

import cv2
import numpy as np

from .config import Config
from .engine import Engine
from .export import MeshExporter, write_manifest
from .geometry import LandmarkDetector, MultiViewFitter, camera_from_fit, project_dense, MODELS
from .hifi import crop_view, export_dataset
from .identity import Gallery, IdentityTracker, Recognizer
from .person import Person, angle_bin
from .texture import UVProjector


# --------------------------------------------------------------------------- input
class Source:
    """Camera: background thread keeps only the newest frame (no lag build-up).
    Video file: frames are read in order, none dropped (deterministic for tests)."""

    def __init__(self, cfg: Config):
        src = cfg.source
        self.is_cam = str(src).isdigit()
        self.loop = cfg.loop_video
        self.cap = cv2.VideoCapture(int(src) if self.is_cam else src)
        if not self.cap.isOpened():
            hint = (" (macOS: System Settings > Privacy & Security > Camera > allow Terminal;"
                    " or try --source 1)") if self.is_cam else ""
            raise RuntimeError(f"cannot open source {src!r}{hint}")
        if self.is_cam:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
            self.frame, self.stopped = None, False
            self.lock = threading.Lock()
            self._grabber = threading.Thread(target=self._grab, daemon=True)
            self._grabber.start()

    def _grab(self):
        while not self.stopped:
            ok, f = self.cap.read()
            if ok:
                with self.lock:
                    self.frame = f
            else:
                time.sleep(0.05)

    def read(self):
        if not self.is_cam:
            ok, f = self.cap.read()
            if not ok and self.loop:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, f = self.cap.read()
            return f if ok else None
        for _ in range(300):
            with self.lock:
                f, self.frame = self.frame, None
            if f is not None:
                return f
            time.sleep(0.01)
        return None

    def close(self):
        if self.is_cam:
            # The grab thread may be blocked inside cap.read(); releasing under it frees the
            # AVFoundation CaptureDelegate mid-call and segfaults. Stop it before release.
            self.stopped = True
            self._grabber.join(timeout=5.0)
            if self._grabber.is_alive():
                print("[facecast] warning: camera grab thread did not stop; skipping release")
                return
        self.cap.release()


# --------------------------------------------------------------------------- helpers
def sharpness(frame, box) -> float:
    x1, y1, x2, y2 = [int(v) for v in box[:4]]
    crop = frame[max(y1, 0):max(y2, 0), max(x1, 0):max(x2, 0)]
    if crop.size == 0:
        return 0.0
    g = cv2.cvtColor(cv2.resize(crop, (160, 160)), cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def _delete_person_files(out_dir, state_dir, pid):
    import shutil
    name = f"person_{pid:04d}"
    for ext in ("obj", "mtl", "png"):
        try:
            os.remove(os.path.join(out_dir, f"{name}.{ext}"))
        except OSError:
            pass
    for d in (f"{name}_views", f"{name}_hifi"):
        shutil.rmtree(os.path.join(out_dir, d), ignore_errors=True)
    try:
        os.remove(os.path.join(state_dir, f"{name}.npz"))
    except OSError:
        pass


def _clear_outputs(out_dir, state_dir):
    import shutil
    for f in glob.glob(os.path.join(out_dir, "person_*")) + glob.glob(os.path.join(state_dir, "person_*")):
        if os.path.isdir(f):
            shutil.rmtree(f, ignore_errors=True)
        else:
            try:
                os.remove(f)
            except OSError:
                pass
    for n in ("composite", "shared_faces"):
        for ext in ("obj", "mtl", "png"):
            try:
                os.remove(os.path.join(out_dir, f"{n}.{ext}"))
            except OSError:
                pass


def color_for(pid):
    rng = np.random.default_rng(pid * 7919)
    return tuple(int(c) for c in rng.integers(80, 255, 3))


def rotation_from_cam(M):
    q0 = M[0] / np.linalg.norm(M[0])
    r1 = -M[1] / np.linalg.norm(M[1])
    r1 = r1 - q0 * (q0 @ r1)
    r1 /= np.linalg.norm(r1)
    return np.stack([q0, r1, np.cross(q0, r1)]).astype(np.float32)


# --------------------------------------------------------------------------- pipeline
class Pipeline:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        for d in (cfg.out_dir, cfg.state_dir, cfg.cache_dir):
            os.makedirs(d, exist_ok=True)
        print("[facecast] loading 3DDFA_V2 ...")
        self.engine = Engine(cfg.tddfa_root)
        mean = self.engine.canonical(np.zeros(40, np.float32))
        self.uvp = UVProjector(self.engine.root, self.engine.tri, mean, size=cfg.uv_size, cache_dir=cfg.cache_dir)
        self.exporter = MeshExporter(self.engine.tri, self.uvp.uv, mean, crop_mode=cfg.crop_mode,
                                     crop_depth=cfg.crop_depth, scale=cfg.scale, face_up=cfg.face_up)
        print("[facecast] loading 468-point landmark model + multi-view fitter ...")
        self.lmk = LandmarkDetector()
        self.fitter = MultiViewFitter(self.engine, np.load(os.path.join(MODELS, "mp_to_bfm.npy")),
                                      cache_dir=cfg.cache_dir)
        print("[facecast] loading face recognition (dlib) ...")
        self.gallery = Gallery(cfg.match_threshold)
        self.tracker = IdentityTracker(Recognizer(), self.gallery, enroll_embeds=cfg.enroll_embeds,
                                       reembed_every=cfg.reembed_every, merge_threshold=cfg.merge_threshold)
        self.people: dict[int, Person] = {}
        if cfg.resume:
            self._load_state()

        self.write_q: queue.Queue = queue.Queue(maxsize=1)
        threading.Thread(target=self._writer_loop, daemon=True).start()
        self.geo_jobs: dict[int, tuple] = {}
        self.geo_lock = threading.Condition()
        self.geo_busy = False
        threading.Thread(target=self._geometry_loop, daemon=True).start()
        for p in self.people.values():
            if p.keyframes:
                p.kf_dirty = True
        self.generation = 0
        self._last_merge = self._last_restart_check = 0.0
        self._pending_deletes: list[int] = []
        self.restart_requested = False
        self.last_save = 0.0
        self.last_persist = time.time()
        self.stats = {"frames": 0, "fits": 0, "tex_updates": 0, "solves": 0}

    # ------------------------------------------------------------------ state
    def _load_state(self):
        means, counts = {}, {}
        for p in sorted(glob.glob(os.path.join(self.cfg.state_dir, "person_*.npz"))):
            try:
                person, emb, n = Person.load_state(p, self.uvp.M)
            except Exception as e:
                print(f"[facecast] skipping state {p}: {e}")
                continue
            self.people[person.pid] = person
            if n > 0:
                means[person.pid], counts[person.pid] = emb, n
        self.gallery.load(means, counts)
        if self.people:
            print(f"[facecast] resumed {len(self.people)} people from {self.cfg.state_dir}/")

    def persist(self):
        for pid, p in list(self.people.items()):
            p.save_state(os.path.join(self.cfg.state_dir, f"person_{pid:04d}.npz"),
                         self.gallery.means.get(pid), self.gallery.counts.get(pid, 0))

    # ------------------------------------------------------------------ geometry thread
    def _geometry_loop(self):
        while True:
            with self.geo_lock:
                while not self.geo_jobs:
                    self.geo_lock.wait()
                pid, (keys, views, alpha0, gen) = self.geo_jobs.popitem()
                self.geo_busy = True
            try:
                sol = self.fitter.solve(views, alpha0=alpha0, free_form=len(views) >= 2)
                V = self.engine.canonical(sol["alpha"]) + self.fitter.dense_disp(sol["dfree"])
                p = self.people.get(pid)
                if p is not None and gen == self.generation:
                    p.geo = dict(alpha=sol["alpha"], disp=sol["disp"].astype(np.float64), V=V.astype(np.float32),
                                 cams=sol["cams"], keys=keys, rms=sol["rms_px"], views=len(views),
                                 version=(p.geo["version"] + 1 if p.geo else 1))
                    p.dirty = True
                    self.stats["solves"] += 1
            except Exception as e:
                print(f"[facecast] geometry solve failed for person {pid}: {e!r}")
            finally:
                with self.geo_lock:
                    self.geo_busy = False
                    self.geo_lock.notify_all()

    def _submit_geometry(self, p: Person):
        keys = list(p.keyframes.keys())
        views = [p.keyframes[k] for k in keys]
        alpha0 = p.geo["alpha"] if p.geo else p.alpha_shp
        with self.geo_lock:
            self.geo_jobs[p.pid] = (keys, views, alpha0, self.generation)
            self.geo_lock.notify_all()
        p.kf_dirty = False
        p.last_solve = time.time()

    def wait_geometry(self, timeout=120):
        end = time.time() + timeout
        with self.geo_lock:
            while (self.geo_jobs or self.geo_busy) and time.time() < end:
                self.geo_lock.wait(0.2)

    # ------------------------------------------------------------------ per frame
    def process(self, frame):
        cfg = self.cfg
        now = time.time()
        if now - self._last_restart_check > 0.5:                 # restart requested from the viewer?
            self._last_restart_check = now
            flag = os.path.join(cfg.out_dir, ".restart")
            if os.path.exists(flag):
                try:
                    os.remove(flag)
                except OSError:
                    pass
                self.restart()
        boxes = self.engine.detect(frame, min_score=cfg.min_det_score)
        boxes = [b for b in boxes if min(b[2] - b[0], b[3] - b[1]) >= cfg.min_track_px][:cfg.max_faces]
        fits = self.engine.fit(frame, boxes, dense=False)
        self.stats["fits"] += len(fits)
        # landmarks + "is this a reliable view to recognise someone from?"
        Hh, Ww = frame.shape[:2]
        lm68s, xys, lscores, good = [], [], [], []
        for b, fit in zip(boxes, fits):
            lm68 = self.engine.tddfa.recon_vers([fit.param], [fit.roi_box], dense_flag=False)[0][:2].T
            xy, ls = self.lmk.detect(frame, lm68)
            lm68s.append(lm68); xys.append(xy); lscores.append(ls)
            m = 0.02 * max(Ww, Hh)
            inside = (b[0] > m and b[1] > m and b[2] < Ww - m and b[3] < Hh - m and
                      lm68[:, 0].min() > 0 and lm68[:, 1].min() > 0 and
                      lm68[:, 0].max() < Ww and lm68[:, 1].max() < Hh)
            x1, y1, x2, y2 = [int(v) for v in b[:4]]
            crop = frame[max(y1, 0):max(y2, 0), max(x1, 0):max(x2, 0)]
            bright = float(crop.mean()) if crop.size else 0.0
            size = min(b[2] - b[0], b[3] - b[1])
            clear = (ls >= cfg.min_id_landmark_score and b[4] >= cfg.min_id_det_score
                     and bright >= cfg.min_id_brightness and sharpness(frame, b) >= cfg.min_id_sharpness)
            if inside and clear and size >= cfg.min_id_px and abs(fit.yaw) <= cfg.max_yaw_id \
                    and abs(fit.pitch) <= cfg.max_pitch_id:
                good.append(2)                                    # reliable: may create a new person
            elif inside and clear and size >= 0.8 * cfg.min_id_px and abs(fit.yaw) <= 60 \
                    and abs(fit.pitch) <= 35:
                good.append(1)                                    # usable: may only re-join someone known
            else:
                good.append(0)
        tracked = self.tracker.update(frame, boxes, good, lm68s)
        if now - self._last_merge > 3.0:
            self._last_merge = now
            self._merge_duplicates()
        for bi, ((box, pid, _trk), fit) in enumerate(zip(tracked, fits)):
            if pid is None or min(box[2] - box[0], box[3] - box[1]) < cfg.min_face_px:
                continue                                          # pending identity / too small: track only
            person = self.people.get(pid)
            if person is None:
                person = self.people[pid] = Person(pid, self.uvp.M)
            person.last_seen = now
            if abs(fit.pitch) > cfg.max_pitch:
                continue
            sharp = sharpness(frame, box)
            if sharp < cfg.min_sharpness:
                continue
            q_sharp = person.sharpness_gate(sharp, cfg.rel_sharpness)
            if q_sharp <= 0:
                continue
            if abs(fit.yaw) <= cfg.max_yaw_shape:
                frontal = math.cos(math.radians(fit.yaw)) ** 4 * math.cos(math.radians(fit.pitch)) ** 2
                person.add_shape(fit.alpha_shp, fit.alpha_exp, frontal * q_sharp, cfg.shape_weight_cap)

            # 468 measured points + this frame's camera
            xy, lscore = xys[bi], lscores[bi]
            M, t = camera_from_fit(fit)
            e = fit.alpha_exp.astype(np.float64)
            geo = person.geo
            if lscore >= cfg.min_landmark_score and geo is not None:
                M, t, e = self.fitter.track(xy.astype(np.float64), M, t, e, geo["alpha"].astype(np.float64), geo["disp"])

            # dense mesh in this frame (measured geometry if available)
            if geo is not None:
                V = geo["V"] + (self.engine.w_exp @ e.reshape(-1, 1).astype(np.float32)).reshape(-1, 3)
                ver_img = project_dense(V, M, t)
            else:
                ver_img = self.engine.image_vertices(fit)

            # angle keyframe ("screenshot of each angle")
            if lscore >= cfg.min_landmark_score:
                size_q = min(1.0, (box[2] - box[0]) / 250.0)
                view = dict(xy=xy.astype(np.float64), M=camera_from_fit(fit)[0], t=camera_from_fit(fit)[1],
                            e=fit.alpha_exp.copy(), q=float(q_sharp * lscore * size_q),
                            yaw=fit.yaw, pitch=fit.pitch)
                if person.offer_keyframe(view):
                    crop, mask, off = crop_view(frame, ver_img, box)
                    view.update(crop=crop, mask=mask, offset=off)
                    key = angle_bin(fit.yaw, fit.pitch)
                    person.shots.append(("yaw{:+03d}_pitch{:+03d}.jpg".format(*key), crop))
                if person.kf_dirty and now - person.last_solve >= 1.0 / cfg.geometry_hz:
                    self._submit_geometry(person)

            # texture
            if abs(fit.yaw) <= cfg.max_yaw_texture and now - person.last_tex_t >= 1.0 / cfg.texture_hz:
                Rn = rotation_from_cam(M) if geo is not None else self.engine.rotation_only(fit)
                col, w = self.uvp.project(frame, ver_img, Rn)
                person.add_texture(col, w, q_sharp, cfg.texture_weight_cap)
                self.stats["tex_updates"] += 1
        self.stats["frames"] += 1
        return tracked

    # ------------------------------------------------------------------ duplicates / restart
    def _merge_duplicates(self):
        for keep, drop, d in self.tracker.merge_candidates():
            if keep not in self.gallery.means or drop not in self.gallery.means:
                continue
            self.tracker.apply_merge(keep, drop)
            a, b = self.people.get(keep), self.people.pop(drop, None)
            if b is not None:
                if a is None:
                    b.pid = keep
                    self.people[keep] = b
                else:
                    a.merge_from(b)
                    if a.keyframes:
                        a.kf_dirty = True
            self._pending_deletes.append(drop)
            print(f"[facecast] same person detected twice: merged person {drop} into {keep} (distance {d:.2f})")

    def restart(self):
        """Forget everyone and delete this session's scan files (button / R key / viewer)."""
        print("[facecast] RESTART: clearing all people and scan files ...")
        self.generation += 1
        with self.geo_lock:
            self.geo_jobs.clear()
        self.write_q.join()                                   # let a running write finish first
        self.people.clear()
        self.tracker.reset()
        self._written, self._filled, self._hifi_done = {}, {}, {}
        self._pending_deletes = []
        _clear_outputs(self.cfg.out_dir, self.cfg.state_dir)
        write_manifest(self.cfg.out_dir, [], None, shared=None)
        self.last_save = 0.0

    # ------------------------------------------------------------------ saving
    def maybe_save(self, force=False):
        now = time.time()
        new_person = any(p.tex_frames and p.version == 0 for p in self.people.values())
        if not force and not new_person and now - self.last_save < self.cfg.save_interval:
            return
        snap = []
        for pid, p in self.people.items():
            if p.tex_frames == 0 or (p.frames == 0 and p.geo is None) or p.frames < self.cfg.min_frames_export:
                continue                                      # not enough evidence yet: no ghost files
            if p.dirty:
                p.version += 1
                p.dirty = False
            shots, p.shots = p.shots, []
            snap.append(dict(pid=pid, V=p.neutral_vertices(self.engine, self.cfg.expression).copy(),
                             tex=p.tex.copy(), tex_w=p.tex_w.copy(), frames=p.frames,
                             tex_frames=p.tex_frames, version=p.version, last_seen=p.last_seen,
                             geo=p.geo, keyframes=dict(p.keyframes), shots=shots))
        deletes, self._pending_deletes = self._pending_deletes, []
        if not snap and not deletes:
            return
        try:
            if force:
                self.write_q.put((snap, deletes), timeout=120)
            else:
                self.write_q.put_nowait((snap, deletes))
            self.last_save = now
        except queue.Full:
            self._pending_deletes[:0] = deletes
            for s in snap:                                  # keep unsaved screenshots for next round
                if s["pid"] in self.people:
                    self.people[s["pid"]].shots[:0] = s["shots"]
        if force or now - self.last_persist > 30:
            self.persist()
            self.last_persist = now

    def _writer_loop(self):
        while True:
            snap, deletes = self.write_q.get()
            try:
                for pid in deletes:
                    _delete_person_files(self.cfg.out_dir, self.cfg.state_dir, pid)
                    for c in (getattr(self, "_written", {}), getattr(self, "_filled", {}), getattr(self, "_hifi_done", {})):
                        c.pop(pid, None)
                self._write(snap)
            except Exception as e:
                import traceback
                traceback.print_exc()
                print(f"[facecast] write failed: {e!r}")
            finally:
                self.write_q.task_done()

    def _write(self, snap):
        cfg, ex = self.cfg, self.exporter
        if not snap:
            write_manifest(cfg.out_dir, [], None, shared=None)
            return
        written = getattr(self, "_written", {})
        cache = getattr(self, "_filled", {})
        hifi_done = getattr(self, "_hifi_done", {})
        people_meta, shared, comp_V, comp_tex, comp_w = [], [], [], None, None
        comp_names = []
        for s in snap:
            pid, name = s["pid"], f"person_{s['pid']:04d}"
            # angle screenshots
            if s["shots"]:
                vdir = os.path.join(cfg.out_dir, f"{name}_views")
                os.makedirs(vdir, exist_ok=True)
                for fn, img in s["shots"]:
                    tmp = os.path.join(vdir, fn + ".tmp.jpg")
                    cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    os.replace(tmp, os.path.join(vdir, fn))
            verts = ex.transform(s["V"])
            if pid not in cache or cache[pid][0] != s["version"] or written.get(pid) != s["version"]:
                cov = np.clip(s["tex_w"] / 2.0, 0, 1)
                col = s["tex"]
                if cfg.symmetry_fill:
                    col, cov = self.uvp.symmetrize(col, cov)
                filled = self.uvp.bake_texels(col, cov)
                cache[pid] = (s["version"], filled, self.uvp.blur_texels(cov, 1 / 32))
                tex_img = self.uvp.bake(filled, np.ones(self.uvp.M, np.float32))
                ex.write(cfg.out_dir, name, verts, tex_img)
                written[pid] = s["version"]
                # hi-fi photogrammetry / 3DGS dataset, refreshed when geometry changes
                geo = s["geo"]
                if cfg.hifi and geo is not None and geo["views"] >= cfg.hifi_min_views and \
                        hifi_done.get(pid) != geo["version"]:
                    self._write_hifi(name, s, geo, tex_img)
                    hifi_done[pid] = geo["version"]
            geo = s["geo"]
            people_meta.append(dict(
                id=pid, name=name, obj=f"{name}.obj", texture=f"{name}.png", frames=s["frames"],
                texture_frames=s["tex_frames"], version=s["version"], last_seen=s["last_seen"],
                geometry="multi-view" if geo else "single-frame", views=geo["views"] if geo else 0,
                landmark_rms_px=round(float(np.mean(geo["rms"])), 3) if geo else None,
                angles=sorted(["{:+d}/{:+d}".format(*k) for k in s["keyframes"]]),
                hifi=f"{name}_hifi" if hifi_done.get(pid) else None))
            shared.append((name, verts))
            if s["frames"] >= cfg.composite_min_frames or (geo and geo["views"] >= 3):
                comp_V.append(s["V"])
                comp_names.append(name)
                _, filled, cov = cache[pid]
                c = 0.1 + cov
                if comp_tex is None:
                    comp_tex, comp_w = np.zeros_like(filled), np.zeros_like(c)
                comp_tex += filled * c[:, None]
                comp_w += c
        self._written, self._filled, self._hifi_done = written, cache, hifi_done
        ex.write_shared(cfg.out_dir, "shared_faces", shared)
        composite = None
        if comp_V:
            v = ex.transform(np.mean(comp_V, axis=0))
            col = comp_tex / np.maximum(comp_w[:, None], 1e-6)
            ex.write(cfg.out_dir, "composite", v, self.uvp.bake(col, np.ones(self.uvp.M, np.float32)))
            members = sorted(comp_names, key=lambda n: int(n.split("_")[-1]))
            composite = dict(name="composite", obj="composite.obj", texture="composite.png",
                             people=len(members), members=members,
                             version=int(time.time() * 1000))
        write_manifest(cfg.out_dir, people_meta, composite,
                       shared=dict(obj="shared_faces.obj", people=len(shared)))

    def _write_hifi(self, name, s, geo, tex_img):
        S = tex_img.shape[0]
        uv = self.uvp.uv
        px = np.clip((uv[:, 0] * (S - 1)).round().astype(int), 0, S - 1)
        py = np.clip(((1 - uv[:, 1]) * (S - 1)).round().astype(int), 0, S - 1)
        colors = tex_img[py, px][:, ::-1]                       # BGR -> RGB per vertex
        views = []
        for key, (M, t, e) in zip(geo["keys"], geo["cams"]):
            kf = s["keyframes"].get(key)
            if kf is None or "crop" not in kf:
                continue
            ox, oy = kf["offset"]
            views.append(dict(key=key, crop=kf["crop"], mask=kf["mask"], M=M, t=t - np.array([ox, oy])))
        if len(views) >= self.cfg.hifi_min_views:
            export_dataset(self.cfg.out_dir, name, views, s["V"], colors)

    # ------------------------------------------------------------------ main loop
    def run(self, max_frames: int | None = None):
        cfg = self.cfg
        src = Source(cfg)
        print(f"[facecast] scanning from source {cfg.source!r}  ->  {os.path.abspath(cfg.out_dir)}")
        print("[facecast] turn your head slowly left/right/up/down; q / ESC (or Ctrl+C) to stop")
        t0, fps = time.time(), 0.0
        try:
            while True:
                frame = src.read()
                if frame is None:
                    if src.is_cam:
                        print("[facecast] camera returned no frame; retrying ...")
                        continue
                    break
                ts = time.time()
                tracked = self.process(frame)
                fps = 0.9 * fps + 0.1 / max(time.time() - ts, 1e-6)
                self.maybe_save()
                if cfg.preview and not self._show(frame, tracked, fps):
                    break
                if max_frames and self.stats["frames"] >= max_frames:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            src.close()
            print("[facecast] finishing geometry + final save ...")
            for p in self.people.values():
                if p.kf_dirty:
                    self._submit_geometry(p)
            self.wait_geometry()
            for p in self.people.values():
                p.dirty = True
            self.maybe_save(force=True)
            self.write_q.join()
            self.persist()
            if cfg.preview:
                cv2.destroyAllWindows()
            dt = time.time() - t0
            print(f"[facecast] {self.stats['frames']} frames in {dt:.1f}s, people: {len(self.people)}, "
                  f"geometry solves: {self.stats['solves']}, texture updates: {self.stats['tex_updates']}")

    # ------------------------------------------------------------------ preview window
    BAR = 64                                                     # black header height (px)

    def render_preview(self, frame, tracked, fps, max_h=720):
        """Camera image under a black header with white text and a RESTART SCAN button."""
        scale = min(1.0, max_h / frame.shape[0])
        vis = cv2.resize(frame, None, fx=scale, fy=scale) if scale < 1 else frame.copy()
        font = cv2.FONT_HERSHEY_SIMPLEX
        for box, pid, _ in tracked:
            x1, y1, x2, y2 = [int(v * scale) for v in box[:4]]
            p = self.people.get(pid)
            cv2.rectangle(vis, (x1, y1), (x2, y2), (255, 255, 255) if pid else (110, 110, 110), 2)
            label = (f"P{pid}  {len(p.keyframes)} angles" if p else f"P{pid}") if pid else "identifying..."
            (tw, th), _ = cv2.getTextSize(label, font, 0.6, 1)
            ly = max(y1 - 8, th + 6)
            cv2.rectangle(vis, (x1, ly - th - 6), (x1 + tw + 10, ly + 4), (0, 0, 0), -1)
            cv2.putText(vis, label, (x1 + 5, ly), font, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        W = vis.shape[1]
        bar = np.zeros((self.BAR, W, 3), np.uint8)
        n = len([p for p in self.people.values() if p.frames >= self.cfg.min_frames_export])
        cv2.putText(bar, f"facecast   {fps:4.1f} fps   people: {n}", (16, 40), font, 0.75,
                    (255, 255, 255), 1, cv2.LINE_AA)
        confirm = time.time() < getattr(self, "_confirm_until", 0)
        text = "CLICK AGAIN TO CONFIRM" if confirm else "RESTART SCAN  (R)"
        (tw, th), _ = cv2.getTextSize(text, font, 0.6, 1)
        bx2, by1, by2 = W - 16, 12, self.BAR - 12
        bx1 = bx2 - tw - 32
        cv2.rectangle(bar, (bx1, by1), (bx2, by2), (255, 255, 255), -1 if confirm else 1)
        cv2.putText(bar, text, (bx1 + 16, (by1 + by2 + th) // 2), font, 0.6,
                    (0, 0, 0) if confirm else (255, 255, 255), 1, cv2.LINE_AA)
        self._button = (bx1, by1, bx2, by2)
        return np.vstack([bar, vis])

    def _request_restart(self):
        """Two-step: first press arms the button for 3 s, second press restarts."""
        if time.time() < getattr(self, "_confirm_until", 0):
            self._confirm_until = 0
            self.restart_requested = True
        else:
            self._confirm_until = time.time() + 3.0

    def _on_mouse(self, event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and hasattr(self, "_button"):
            x1, y1, x2, y2 = self._button
            if x1 <= x <= x2 and y1 <= y <= y2:
                self._request_restart()

    def _show(self, frame, tracked, fps) -> bool:
        if not getattr(self, "_window", False):
            cv2.namedWindow("facecast", cv2.WINDOW_AUTOSIZE)
            cv2.setMouseCallback("facecast", self._on_mouse)
            self._window = True
        cv2.imshow("facecast", self.render_preview(frame, tracked, fps))
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("r"), ord("R")):
            self._request_restart()
        if self.restart_requested:
            self.restart_requested = False
            self.restart()
        return k not in (ord("q"), 27)
