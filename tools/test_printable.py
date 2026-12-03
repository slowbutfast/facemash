#!/usr/bin/env python3
"""Checks for facecast.printable: watertight solidification, handedness, binary STL.

Builds a synthetic open hemispherical shell with a hole at the pole, exports it as a print
solid and verifies the whole contract against the analytic volume:

- Euler 2, zero boundary edges, positive volume within 1% of the analytic hemisphere + plate.
- Handedness: a vertex at -X in the OBJ stays at -X in the STL (no mirroring).
- A deliberately broken mesh raises PrintExportError and leaves no output behind.
- The binary STL round-trips: triangle count and float32 vertices.

    python tools/test_printable.py            # exit code 0 = pass
"""
import math
import os
import struct
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from facecast.printable import (  # noqa: E402
    STL_DTYPE, PrintExportError, boundary_loops, export_print, load_obj, solidify, to_print_frame,
    validate,
)

R_MM = 50.0                      # dome radius
HOLE_DEG = 20.0                  # opening at the pole
RINGS, SEG = 24, 96              # tessellation
BASE_MM = 3.0

checks = []


def check(name, ok, detail=""):
    checks.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")


def hemisphere():
    """Open hemispherical shell in the print frame (mm, +Z up), outward wound."""
    th = np.linspace(math.radians(HOLE_DEG), math.pi / 2, RINGS + 1)
    ph = np.linspace(0, 2 * math.pi, SEG, endpoint=False)
    T, PH = np.meshgrid(th, ph, indexing="ij")
    V = np.stack([R_MM * np.sin(T) * np.cos(PH),
                  R_MM * np.sin(T) * np.sin(PH),
                  R_MM * np.cos(T)], axis=-1).reshape(-1, 3)
    F = []
    for i in range(RINGS):
        for j in range(SEG):
            a, b = i * SEG + j, i * SEG + (j + 1) % SEG
            c, d = (i + 1) * SEG + j, (i + 1) * SEG + (j + 1) % SEG
            F.append((a, c, d))
            F.append((a, d, b))
    F = np.array(F)
    tri = V[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    if (np.einsum("ij,ij->i", n, tri.mean(axis=1)) < 0).any():
        F = F[:, ::-1]
    return V, F


def write_obj(path, V_mm, F):
    """Write an OBJ in the export frame (metres, +Y up) from a print-frame mesh."""
    E = np.empty_like(V_mm, dtype=np.float64)
    E[:, 0] = V_mm[:, 0]
    E[:, 1] = V_mm[:, 2]
    E[:, 2] = -V_mm[:, 1]
    E /= 1000.0
    with open(path, "w") as f:
        for v in E:
            f.write("v %.9f %.9f %.9f\n" % tuple(v))
        for tri in F:
            f.write("f %d %d %d\n" % tuple(tri + 1))
    return E


def analytic_volume_mm3():
    """Sphere volume between the equator and the hole plane, plus the base-plate cylinder."""
    h = R_MM * math.cos(math.radians(HOLE_DEG))
    below = math.pi * (R_MM * R_MM * h - h ** 3 / 3.0)
    return below + math.pi * R_MM * R_MM * BASE_MM


def main():
    work = tempfile.mkdtemp(prefix="test_printable_")
    obj = os.path.join(work, "dome.obj")
    Vp, F = hemisphere()
    E = write_obj(obj, Vp, F)

    print("[test_printable] solidifying synthetic open hemisphere ...")
    V, Fobj = load_obj(obj)
    loops = boundary_loops(Fobj)
    check("two boundary loops found before capping", sorted(len(l) for l in loops) == [SEG, SEG],
          f"{sorted(len(l) for l in loops)}")
    closed, faces, info = solidify(V, Fobj, scale=1.0, base_mm=BASE_MM)
    st = validate(closed, faces)

    check("closed 2-manifold: no boundary edges", st["boundary_edges"] == 0)
    check("closed 2-manifold: no non-manifold edges", st["nonmanifold_edges"] == 0)
    check("Euler characteristic is 2", st["euler"] == 2, f"V={st['verts']} E={st['edges']} F={st['faces']}")
    want = analytic_volume_mm3()
    err = abs(st["volume_mm3"] - want) / want
    check("volume within 1% of the analytic solid", err < 0.01,
          f"{st['volume_mm3'] / 1000:.2f} cm3 vs {want / 1000:.2f} cm3 ({100 * err:.2f}%)")
    check("base sits on z = 0", abs(closed[:, 2].min()) < 1e-9, f"min z {closed[:, 2].min():.3g}")
    check("plate is print_base_mm thick", abs(info["plate_mm"] - BASE_MM) < 1e-9,
          f"{info['plate_mm']} mm")

    print("[test_printable] exporting binary STL ...")
    stl = os.path.join(work, "dome.stl")
    stats = export_print(obj, stl, 1.0, BASE_MM)
    data = open(stl, "rb").read()
    count = struct.unpack("<I", data[80:84])[0]
    rec = np.frombuffer(data[84:], dtype=STL_DTYPE)
    check("binary STL size matches its triangle count", len(data) == 84 + 50 * count,
          f"{len(data)} bytes, {count} tris")
    check("binary STL triangle count matches the solid", count == stats["tris"] == len(faces))
    tri32 = closed[faces].astype(np.float32)
    ok = (np.array_equal(rec["v0"], tri32[:, 0]) and np.array_equal(rec["v1"], tri32[:, 1])
          and np.array_equal(rec["v2"], tri32[:, 2]))
    check("binary STL round-trips every triangle position", ok)

    # handedness: the OBJ's -X extreme must stay on -X after the print transform
    verts = np.concatenate([rec["v0"], rec["v1"], rec["v2"]]).astype(np.float64)
    obj_min_x = E[:, 0].min() * 1000.0
    check("handedness: -X stays -X (no mirroring)",
          verts[:, 0].min() < 0 and abs(verts[:, 0].min() - obj_min_x) < 1e-3,
          f"obj min x {obj_min_x:.2f} mm -> stl min x {verts[:, 0].min():.2f} mm")
    check("handedness: +X stays +X", verts[:, 0].max() > 0)

    # scaled export: the face part halves, the plate stays print_base_mm
    stl_half = os.path.join(work, "dome_half.stl")
    stats_half = export_print(obj, stl_half, 0.5, BASE_MM)
    check("print_scale 0.5 halves the face width",
          abs(stats_half["bbox_mm"][0] - stats["bbox_mm"][0] / 2.0) < 1e-6,
          f"{stats['bbox_mm'][0]:.2f} -> {stats_half['bbox_mm'][0]:.2f} mm")
    check("print_scale 0.5 keeps the plate thickness", abs(stats_half["plate_mm"] - BASE_MM) < 1e-9)

    # validation failure: an open mesh is rejected
    try:
        validate(closed, faces[1:])
        open_ok = False
        msg = "no error"
    except PrintExportError as e:
        open_ok = "boundary" in str(e).lower()
        msg = str(e)
    check("validate rejects an open mesh (boundary edges)", open_ok, msg)

    # validation failure: a broken OBJ must raise and leave the output untouched
    bad = os.path.join(work, "bad.obj")
    write_obj(bad, np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10], [10, 10, 10]], float),
              np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]]))
    bad_out = os.path.join(work, "bad.stl")
    with open(bad_out, "wb") as f:
        f.write(b"sentinel")
    try:
        export_print(bad, bad_out, 1.0, BASE_MM)
        broken_ok = False
        msg = "no error"
    except PrintExportError as e:
        broken_ok = open(bad_out, "rb").read() == b"sentinel"
        msg = str(e)
    check("broken mesh raises PrintExportError and writes nothing", broken_ok, msg)

    # validation failure: a self-intersecting rim must be rejected and leave the output untouched
    rim_xy = np.array([[0, 0], [10, 0], [10, 10], [4, -3], [0, 10]], float)   # edges 0 and 2 cross
    crossed_V = np.vstack([np.c_[rim_xy, np.zeros(len(rim_xy))], [[4.0, 4.0, 8.0]]])
    k = len(rim_xy)
    crossed_F = np.array([[i, (i + 1) % k, k] for i in range(k)])
    crossed = os.path.join(work, "crossed.obj")
    write_obj(crossed, crossed_V, crossed_F)
    crossed_out = os.path.join(work, "crossed.stl")
    with open(crossed_out, "wb") as f:
        f.write(b"sentinel")
    try:
        export_print(crossed, crossed_out, 1.0, BASE_MM)
        crossed_ok, msg = False, "no error"
    except PrintExportError as e:
        crossed_ok = "self-intersect" in str(e) and open(crossed_out, "rb").read() == b"sentinel"
        msg = str(e)
    check("self-intersecting rim raises PrintExportError and writes nothing", crossed_ok, msg)

    # PATCH-02: a real-scan local rim fold (person_0001 rim verts 205-208, mm, print frame) must
    # export: only base-ring verts 206/207 move (<= 1 mm), face + rim XY unchanged, base all faces -Z
    NR = 579
    tt = np.linspace(0, 2 * math.pi, NR, endpoint=False)
    ellipse = np.c_[75 * np.cos(tt), 90 * np.sin(tt), np.full(NR, 7.0)]
    fold = np.array([[64.010, -23.777, 7.031], [64.131, -23.302, 6.895],
                     [64.107, -23.416, 7.324], [64.187, -22.975, 7.150]])
    rim = ellipse.copy()
    A, B = rim[205, :2], rim[208, :2]
    a, b = fold[0, :2], fold[3, :2]
    ang = math.atan2(B[1] - A[1], B[0] - A[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    rot = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]])
    rim[205:209, :2] = (A + B) / 2 + (fold[:, :2] - (a + b) / 2) @ rot.T
    rim[205:209, 2] = fold[:, 2]
    fan_F = np.array([[i, (i + 1) % NR, NR] for i in range(NR)])
    folded = os.path.join(work, "folded.obj")
    write_obj(folded, np.vstack([rim, [[0.0, 0.0, 60.0]]]), fan_F)
    try:
        Vf, Ff = load_obj(folded)
        fV, fF, finfo = solidify(Vf, Ff, scale=1.0, base_mm=BASE_MM)
        fst = validate(fV, fF)
        ring_xy = fV[NR + 1:2 * NR + 1, :2]
        moved = np.flatnonzero(np.abs(ring_xy - fV[:NR, :2]).max(axis=1) > 0).tolist()
        base = fV[fF[-(NR - 2):]]
        base_nz = np.cross(base[:, 1] - base[:, 0], base[:, 2] - base[:, 0])[:, 2]
        fold_ok = (fst["euler"] == 2 and 0 < finfo["ring_shift_mm"] <= 1.0 and moved == [206, 207]
                   and np.array_equal(fV[:NR + 1, :2], to_print_frame(Vf)[:, :2])
                   and bool((base_nz < 0).all()))
        msg = f"shift {finfo['ring_shift_mm']:.3f} mm, moved {moved}, base -Z {int((base_nz < 0).sum())}/{NR - 2}"
    except PrintExportError as e:
        fold_ok, msg = False, str(e)
    check("local rim fold is untangled in the base ring and exports", fold_ok, msg)

    spike = ellipse.copy()
    spike[100, :2] = [0.0, -95.0]                       # one rim vertex pulled across the outline
    spiked = os.path.join(work, "spike.obj")
    write_obj(spiked, np.vstack([spike, [[0.0, 0.0, 60.0]]]), fan_F)
    spike_out = os.path.join(work, "spike.stl")
    with open(spike_out, "wb") as f:
        f.write(b"sentinel")
    try:
        export_print(spiked, spike_out, 1.0, BASE_MM)
        spike_ok, msg = False, "no error"
    except PrintExportError as e:
        spike_ok = "not a local fold" in str(e) and open(spike_out, "rb").read() == b"sentinel"
        msg = str(e)
    check("non-local rim crossing raises PrintExportError and writes nothing", spike_ok, msg)

    print(f"[test_printable] {sum(checks)}/{len(checks)} checks passed")
    if all(checks):
        print("[test_printable] ALL PASS")
        return 0
    print("[test_printable] FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
