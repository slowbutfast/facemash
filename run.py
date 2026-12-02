#!/usr/bin/env python3
"""facecast - live multi-person 3D face casts from a webcam (3DDFA_V2).

    python run.py                          # webcam 0, settings from config.yaml
    python run.py --source 1               # another camera
    python run.py --source clip.mp4 --no-preview
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from facecast.config import load_config  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    ap.add_argument("--source", help="camera index or video path")
    ap.add_argument("--out", dest="out_dir")
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="ignore saved people in state/")
    ap.add_argument("--max-frames", type=int)
    a = ap.parse_args()

    over = {"source": a.source, "out_dir": a.out_dir}
    if a.no_preview:
        over["preview"] = False
    if a.fresh:
        over["resume"] = False
    cfg = load_config(a.config if os.path.exists(a.config) else None, over)
    # relative paths are relative to this folder, not the shell's cwd
    for k in ("tddfa_root", "out_dir", "state_dir", "cache_dir"):
        p = getattr(cfg, k)
        if not os.path.isabs(p):
            setattr(cfg, k, os.path.join(HERE, p))
    if not str(cfg.source).isdigit() and not os.path.isabs(cfg.source):
        cfg.source = os.path.abspath(cfg.source)

    from facecast.pipeline import Pipeline
    Pipeline(cfg).run(max_frames=a.max_frames)


if __name__ == "__main__":
    main()
