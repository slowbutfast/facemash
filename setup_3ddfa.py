#!/usr/bin/env python3
"""One-shot installer for 3DDFA_V2 with every known breakage patched.

    python setup_3ddfa.py            # clone into vendor/3DDFA_V2, patch, build, convert, self-test

Safe to re-run: every step is idempotent.

Fixes applied (audited against Python 3.10-3.13, numpy 1.26/2.x, torch 2.6+):
  P1  FaceBoxes Cython NMS fails to compile on numpy>=2 -> fall back to the repo's own pure-Python NMS
  P2  torch>=2.6 torch.load(weights_only=True) rejects the old checkpoints -> weights_only=False
  P3  torch>=2.9 ONNX export defaults to the dynamo exporter (needs onnxscript, different graph)
      -> dynamo=False (legacy TorchScript exporter)
  P4  np.long does not exist on numpy 1.24-1.26 -> np.int64
  P5  Windows has no `sh`/gcc: build steps are run from Python; render.so (unused here) is optional
"""
import os
import platform
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "vendor", "3DDFA_V2")
REPO = "https://github.com/cleardusk/3DDFA_V2.git"


def say(msg):
    print(f"[setup] {msg}", flush=True)


def run(cmd, cwd, check=True):
    say(f"$ {' '.join(cmd)}   (in {os.path.relpath(cwd, HERE)})")
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0 and check:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"[setup] command failed: {' '.join(cmd)}")
    return r


def patch(path, fn):
    p = os.path.join(ROOT, path)
    s = open(p, encoding="utf-8").read()
    t = fn(s)
    if t != s:
        open(p, "w", encoding="utf-8").write(t)
        say(f"patched {path}")


def main():
    if sys.version_info < (3, 9):
        raise SystemExit("Python 3.9+ required")

    # 0. clone ------------------------------------------------------------------
    if not os.path.isfile(os.path.join(ROOT, "TDDFA_ONNX.py")):
        if shutil.which("git") is None:
            raise SystemExit("git not found. Install git, or download the repo zip from "
                             f"{REPO[:-4]} and unzip it to {ROOT}")
        os.makedirs(os.path.dirname(ROOT), exist_ok=True)
        run(["git", "clone", "--depth", "1", REPO, ROOT], HERE)

    # 1. patches ------------------------------------------------------------------
    patch("FaceBoxes/utils/nms_wrapper.py", lambda s: s.replace(
        "from .nms.cpu_nms import cpu_nms, cpu_soft_nms",
        "try:\n    from .nms.cpu_nms import cpu_nms\nexcept ImportError:  # facecast P1\n"
        "    from .nms.py_cpu_nms import py_cpu_nms as cpu_nms"))

    def p2(s):
        return re.sub(r"torch\.load\(([^\n]*?)\)(\[|\n)",
                      lambda m: m.group(0) if "weights_only" in m.group(0)
                      else f"torch.load({m.group(1)}, weights_only=False){m.group(2)}", s)
    patch("FaceBoxes/utils/functions.py", p2)
    patch("utils/tddfa_util.py", p2)

    for f in ("FaceBoxes/onnx.py", "bfm/bfm_onnx.py", "utils/onnx.py"):
        patch(f, lambda s: s if "dynamo=False" in s else
              s.replace("do_constant_folding=True", "do_constant_folding=True, dynamo=False"))

    patch("bfm/bfm.py", lambda s: s.replace(".astype(np.long)", ".astype(np.int64)"))

    # 2. build Sim3DR (required: rasteriser used for UV lookup + depth test) ----------
    try:
        import Cython  # noqa: F401
    except ImportError:
        raise SystemExit("pip install cython   (then re-run)")
    sim = os.path.join(ROOT, "Sim3DR")
    if not any(f.startswith("Sim3DR_Cython") and f.endswith((".so", ".pyd")) for f in os.listdir(sim)):
        r = run([sys.executable, "setup.py", "build_ext", "--inplace"], sim, check=False)
        if r.returncode != 0:
            print(r.stderr[-3000:])
            hint = {"Windows": "Install 'Microsoft C++ Build Tools' (Desktop development with C++), "
                               "or run this project inside WSL2 Ubuntu.",
                    "Darwin": "Run `xcode-select --install`."}.get(platform.system(), "Install gcc / build-essential.")
            raise SystemExit(f"[setup] Sim3DR build failed. {hint}")
    # optional Cython NMS (faster); failure is fine thanks to P1
    run([sys.executable, "build.py", "build_ext", "--inplace"], os.path.join(ROOT, "FaceBoxes", "utils"), check=False)

    # 3. convert weights to ONNX + self-test ---------------------------------------
    test = f"""
import sys, os, numpy as np, cv2
os.chdir({ROOT!r}); sys.path.insert(0, {ROOT!r})
from TDDFA_ONNX import TDDFA_ONNX
from FaceBoxes.FaceBoxes_ONNX import FaceBoxes_ONNX
t = TDDFA_ONNX(arch='mobilenet', widen_factor=1.0, size=120, num_params=62,
               checkpoint_fp='weights/mb1_120x120.pth', bfm_fp='configs/bfm_noneck_v3.pkl')
fb = FaceBoxes_ONNX()
img = cv2.imread('examples/inputs/trump_hillary.jpg')
boxes = fb(img)
p, r = t(img, boxes)
v = t.recon_vers(p, r, dense_flag=True)
assert len(boxes) == 2 and v[0].shape[0] == 3, (len(boxes), v[0].shape)
print('SELFTEST_OK', len(boxes), v[0].shape)
"""
    r = run([sys.executable, "-c", test], ROOT, check=False)
    if "SELFTEST_OK" not in r.stdout:
        print(r.stdout[-2000:], r.stderr[-4000:])
        raise SystemExit("[setup] 3DDFA_V2 self-test failed (see above)")
    say("3DDFA_V2 ready: " + r.stdout.strip().splitlines()[-1])

    # 4. recognizer check ------------------------------------------------------------
    r = run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); import dlib; "
             "from facecast.identity import Recognizer; Recognizer(); print('DLIB_OK')"], HERE, check=False)
    if "DLIB_OK" not in r.stdout:
        print(r.stderr[-2000:])
        raise SystemExit("[setup] dlib not usable: pip install dlib-bin face_recognition_models "
                         "(or `pip install dlib` with CMake installed)")
    # 5. 468-point landmark model ------------------------------------------------------
    model = os.path.join(HERE, "models", "face_landmark.tflite")
    r = run([sys.executable, "-c", "from ai_edge_litert.interpreter import Interpreter as I; "
             f"i=I(model_path={model!r}); i.allocate_tensors(); print('LMK_OK')"], HERE, check=False)
    if "LMK_OK" not in r.stdout:
        print(r.stderr[-2000:])
        raise SystemExit("[setup] landmark model not usable: pip install ai-edge-litert")
    say("all good. Next: python run.py   (Mac: double-click start_mac.command)")


if __name__ == "__main__":
    main()
