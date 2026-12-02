#!/usr/bin/env python3
"""Export a watertight, print-ready STL from an exported face mesh.

The scan output (`composite.obj`, `person_XXXX.obj`) is an open shell; this caps and skirts
it into a closed solid in slicer convention (millimetres, +Z up, face up, base on z = 0),
validates it, and writes a binary STL.

    python tools/export_print.py                          # out/composite_print.stl
    python tools/export_print.py --name person_0001
    python tools/export_print.py --scale 0.5 --base-mm 3 -o /tmp/p.stl
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from facecast.config import load_config  # noqa: E402
from facecast.printable import PrintExportError, export_print  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Export a face mesh as a watertight binary STL.")
    ap.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    ap.add_argument("--name", default="composite",
                    help="mesh name from out_dir: composite (default) or person_XXXX")
    ap.add_argument("--scale", type=float, default=None, help="override print_scale")
    ap.add_argument("--base-mm", type=float, default=None, dest="base_mm",
                    help="override print_base_mm")
    ap.add_argument("-o", "--out", default=None,
                    help="output STL (default <out_dir>/<name>_print.stl)")
    a = ap.parse_args(argv)

    try:
        cfg = load_config(a.config)
    except (OSError, ValueError) as e:
        print(f"[export_print] bad config {a.config}: {e}")
        return 1
    obj = os.path.join(cfg.out_dir, f"{a.name}.obj")
    out = a.out or os.path.join(cfg.out_dir, f"{a.name}_print.stl")
    if not os.path.exists(obj):
        print(f"[export_print] no {obj}: no {a.name} has been exported yet (run a scan first)")
        return 1
    scale = cfg.print_scale if a.scale is None else a.scale
    base = cfg.print_base_mm if a.base_mm is None else a.base_mm
    try:
        st = export_print(obj, out, scale, base)
    except PrintExportError as e:
        print(f"[export_print] validation failed: {e}")
        return 1
    print(f"[export_print] wrote {out}")
    print(f"[export_print] {st['tris']} triangles, bbox "
          f"{st['bbox_mm'][0]:.1f} x {st['bbox_mm'][1]:.1f} x {st['bbox_mm'][2]:.1f} mm, "
          f"volume {st['volume_cm3']:.1f} cm3, base on z = {st['min_z']:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
