"""Solidify an exported face mesh into a watertight, print-ready binary STL.

The exported meshes (`composite.obj`, `person_XXXX.obj`) are open shells in metres, +Y up:
the measured face surface plus an outer mask rim and a small lip seam. This module caps
every inner loop with a centroid fan, skirts the outer rim straight down to a flat base
plate and closes the bottom, giving an oriented closed 2-manifold in the slicer convention
(millimetres, +Z up, face up, base on z = 0).

The measured face triangles are kept bit-for-bit; only the global transform is applied.

    from facecast.printable import export_print
    stats = export_print("out/composite.obj", "out/composite_print.stl", 1.0, 3.0)

numpy only; CPU only.
"""
from __future__ import annotations

import os

import numpy as np

STL_DTYPE = np.dtype([("n", "<f4", 3), ("v0", "<f4", 3), ("v1", "<f4", 3),
                      ("v2", "<f4", 3), ("attr", "<u2")])


class PrintExportError(ValueError):
    """The mesh cannot be turned into a clean, outward-wound closed 2-manifold."""


# --------------------------------------------------------------------------- input / frame
def load_obj(path: str):
    """Read an OBJ's triangles: return (V float64 (n,3), F int64 (m,3)) with 0-based indices."""
    if not os.path.exists(path):
        raise PrintExportError(f"no such obj: {path}")
    verts, faces = [], []
    with open(path) as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                if len(p) < 4:
                    raise PrintExportError("malformed vertex line")
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                idx = [int(tok.split("/")[0]) for tok in line.split()[1:]]
                if len(idx) != 3:
                    raise PrintExportError("obj faces must be triangles (found a polygon)")
                faces.append(idx)
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    if V.ndim != 2 or V.shape[1] != 3 or not len(V) or F.ndim != 2 or not len(F):
        raise PrintExportError("obj has no triangle mesh")
    F = np.where(F < 0, F + len(V), F - 1)               # OBJ allows negative (from-the-end) indices
    if F.min() < 0 or F.max() >= len(V):
        raise PrintExportError("obj face index out of range")
    return V, F


def to_print_frame(V, scale: float = 1.0):
    """Metres, +Y up -> millimetres, +Z up: (x, y, z) -> (x, -z, y), then x1000 x scale.

    A proper rotation (determinant +1): the face is never mirrored.
    """
    P = np.asarray(V, dtype=np.float64)
    out = np.empty_like(P)
    out[:, 0] = P[:, 0]
    out[:, 1] = -P[:, 2]
    out[:, 2] = P[:, 1]
    out *= 1000.0 * float(scale)
    return out


# --------------------------------------------------------------------------- topology
def _directed_edges(F):
    return np.concatenate((F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]))


def boundary_loops(F):
    """Ordered boundary loops, each in the direction the adjacent face traverses it.

    Boundary edges are the edges used by exactly one triangle. Chaining them gives one
    vertex-index array per hole, ordered consistently with the face winding.
    """
    F = np.asarray(F, dtype=np.int64)
    if F.ndim != 2 or F.shape[1] != 3 or not len(F):
        raise PrintExportError("no triangles")
    n = int(F.max()) + 1
    e = _directed_edges(F)
    lo = np.minimum(e[:, 0], e[:, 1])
    hi = np.maximum(e[:, 0], e[:, 1])
    key = lo * n + hi
    uniq, counts = np.unique(key, return_counts=True)
    if (counts > 2).any():
        raise PrintExportError("non-manifold edge")
    once = counts[np.searchsorted(uniq, key)] == 1
    starts = e[once, 0].tolist()
    ends = e[once, 1].tolist()
    if not starts:
        return []
    nxt, seen_end = {}, set()
    for a, b in zip(starts, ends):
        if a in nxt or b in seen_end:
            raise PrintExportError("non-manifold boundary vertex")
        nxt[a] = b
        seen_end.add(b)
    if set(nxt) != seen_end:
        raise PrintExportError("open boundary chain")
    loops, seen = [], set()
    for start in sorted(nxt):
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        v = nxt[start]
        while v != start:
            if v in seen or v not in nxt:
                raise PrintExportError("boundary chain does not close")
            loop.append(v)
            seen.add(v)
            v = nxt[v]
        loops.append(np.asarray(loop, dtype=np.int64))
    return loops


def _signed_area_xy(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _earclip(poly):
    """Ear-clip a simple 2D polygon; triangle winding follows the polygon's own winding.

    Returns indices into `poly` (not into an internal reordered copy).
    """
    P = np.asarray(poly, dtype=np.float64)
    n = len(P)
    if n < 3:
        raise PrintExportError("base polygon has fewer than 3 vertices")
    area = _signed_area_xy(P)
    if abs(area) < 1e-12:
        raise PrintExportError("base polygon is degenerate")
    base = np.arange(n) if area > 0 else np.arange(n)[::-1]   # always clip a CCW copy
    pts = P[base]
    idx = list(range(n))
    tris = []
    while len(idx) > 3:
        m = len(idx)
        pick = -1
        for k in range(m):
            ia, ib, ic = idx[k - 1], idx[k], idx[(k + 1) % m]
            a, b, c = pts[ia], pts[ib], pts[ic]
            if _cross(a, b, c) <= 1e-9:                        # reflex or collinear: not an ear
                continue
            mask = np.ones(m, dtype=bool)
            mask[[k - 1, k, (k + 1) % m]] = False
            rest = pts[np.asarray(idx)][mask]
            if len(rest):
                d1 = (b[0] - a[0]) * (rest[:, 1] - a[1]) - (b[1] - a[1]) * (rest[:, 0] - a[0])
                d2 = (c[0] - b[0]) * (rest[:, 1] - b[1]) - (c[1] - b[1]) * (rest[:, 0] - b[0])
                d3 = (a[0] - c[0]) * (rest[:, 1] - c[1]) - (a[1] - c[1]) * (rest[:, 0] - c[0])
                if ((d1 >= -1e-9) & (d2 >= -1e-9) & (d3 >= -1e-9)).any():
                    continue                                   # another vertex inside: not an ear
            pick = k
            tris.append((ia, ib, ic))
            idx.pop(k)
            break
        if pick < 0:
            raise PrintExportError("base polygon is not simple")
    tris.append(tuple(idx))
    out = base[np.asarray(tris, dtype=np.int64)]
    if area < 0:
        out = out[:, ::-1]                                     # keep the polygon's own winding
    return out


FOLD_SPAN = 3        # crossing rim edges at most this many edges apart count as a local fold
FOLD_MAX_MM = 1.0    # most a base-ring vertex may move in XY to untangle a local fold
FOLD_MAX_ITER = 50


def _rim_crossings(xy):
    """All pairs (i, j), i < j, of non-adjacent rim edges that properly cross in XY."""
    P = np.asarray(xy, dtype=np.float64)[:, :2]
    n = len(P)
    if n < 4:
        return []
    A, B = P, np.roll(P, -1, axis=0)                     # edge k: A[k] -> B[k]
    i, j = np.triu_indices(n, k=2)                       # skip identical and adjacent pairs
    keep = ~((i == 0) & (j == n - 1))                    # edge 0 and edge n-1 share a vertex
    i, j = i[keep], j[keep]

    def orient(p, q, r):
        return (q[:, 0] - p[:, 0]) * (r[:, 1] - p[:, 1]) - (q[:, 1] - p[:, 1]) * (r[:, 0] - p[:, 0])

    o1 = orient(A[i], B[i], A[j]); o2 = orient(A[i], B[i], B[j])
    o3 = orient(A[j], B[j], A[i]); o4 = orient(A[j], B[j], B[i])
    hit = np.flatnonzero((o1 * o2 < 0) & (o3 * o4 < 0))
    return [(int(i[h]), int(j[h])) for h in hit]


def _untangle_base_ring(xy):
    """Base-ring XY with local rim folds relaxed away; raise unless every crossing is a small local fold.

    Projecting a near-vertical, slightly outward-leaning rim segment straight down can swap two
    neighbouring vertices (a sub-millimetre fold). Only the base ring is moved; the rim and the
    face surface are untouched. Returns (Q, max_shift_mm); a fold-free rim comes back as an
    exact copy with shift 0.0, so its STL is byte-identical to a plain vertical skirt.
    """
    P = np.asarray(xy, dtype=np.float64)[:, :2]
    Q = P.copy()
    n = len(Q)
    first = None
    for _ in range(FOLD_MAX_ITER):
        hits = _rim_crossings(Q)
        if not hits:
            break
        first = first or hits[0]
        move = set()
        for a, b in hits:
            fwd = b - a
            if fwd <= FOLD_SPAN:                                   # edges a+1..b-1 lie between
                move.update(range(a + 1, b + 1))
            elif n - fwd <= FOLD_SPAN:                             # fold wraps past vertex 0
                move.update((b + 1 + t) % n for t in range(n - fwd))
            else:
                raise PrintExportError(f"base polygon self-intersects (rim edges {a} and {b} cross; "
                                       "not a local fold)")
        ks = np.fromiter(sorted(move), dtype=np.int64)
        Q[ks] = 0.5 * (Q[(ks - 1) % n] + Q[(ks + 1) % n])         # Jacobi: every update reads the same Q
    else:
        a, b = first
        raise PrintExportError(f"base polygon self-intersects (rim edges {a} and {b} cross; "
                               "fold did not untangle)")
    if first is None:
        return Q, 0.0
    shift = float(np.linalg.norm(Q - P, axis=1).max())
    if shift > FOLD_MAX_MM:
        a, b = first
        raise PrintExportError(f"base polygon self-intersects (rim edges {a} and {b} cross; untangling "
                               f"would move the base {shift:.2f} mm > {FOLD_MAX_MM} mm)")
    return Q, shift


# --------------------------------------------------------------------------- solid
def solidify(V, F, scale: float = 1.0, base_mm: float = 3.0):
    """Turn an open face shell into a closed, outward-wound solid. Returns (V, F, info)."""
    V = np.asarray(V, dtype=np.float64)
    F = np.asarray(F, dtype=np.int64)
    if float(scale) <= 0:
        raise PrintExportError("print_scale must be positive")
    if float(base_mm) < 0:
        raise PrintExportError("print_base_mm must be >= 0")
    P = to_print_frame(V, scale)
    loops = boundary_loops(F)
    if not loops:
        raise PrintExportError("mesh is already closed (no boundary loop to skirt)")
    areas = [abs(_signed_area_xy(P[loop])) for loop in loops]
    outer_i = int(np.argmax(areas))
    if areas[outer_i] <= 0:
        raise PrintExportError("outer boundary has no projected area")
    outer = loops[outer_i]

    verts = [P]
    faces = [F]
    nxt_id = len(P)

    # inner loops: centroid fan wound opposite to the face-side traversal
    for k, loop in enumerate(loops):
        if k == outer_i:
            continue
        centre = P[loop].mean(axis=0).reshape(1, 3)
        verts.append(centre)
        cid = nxt_id
        nxt_id += 1
        m = len(loop)
        faces.append(np.stack([np.roll(loop, -1), loop, np.full(m, cid, np.int64)], axis=1))

    # outer rim: wall down to the base plane (vertical except at untangled local folds), then the base cap
    rim = P[outer]
    base_xy, ring_shift = _untangle_base_ring(rim[:, :2])
    z_rim_min = float(rim[:, 2].min())
    z_base = z_rim_min - float(base_mm)
    ring_start = nxt_id
    ring = rim.copy()
    ring[:, :2] = base_xy
    ring[:, 2] = z_base
    verts.append(ring)
    nxt_id += len(ring)
    m = len(outer)
    j = np.arange(m)
    jn = np.roll(j, -1)
    wall = np.empty((2 * m, 3), np.int64)
    wall[0::2, 0] = outer[jn]                              # T1 = (v[i+1], v[i], b[i])
    wall[0::2, 1] = outer[j]
    wall[0::2, 2] = ring_start + j
    wall[1::2, 0] = outer[jn]                              # T2 = (v[i+1], b[i], b[i+1])
    wall[1::2, 1] = ring_start + j
    wall[1::2, 2] = ring_start + jn
    faces.append(wall)
    tri = _earclip(ring[::-1])                             # reversed ring -> faces -Z
    faces.append(ring_start + (m - 1 - tri))

    Vs = np.concatenate(verts, axis=0)
    Fs = np.concatenate(faces, axis=0)
    Vs[:, 2] -= Vs[:, 2].min()                             # rest the plate on z = 0
    info = dict(loops=[int(len(loop)) for loop in loops], outer_loop=int(outer_i),
                base_loops=int(len(loops) - 1), plate_mm=float(z_rim_min - z_base),
                ring_shift_mm=ring_shift)
    return Vs, Fs, info


# --------------------------------------------------------------------------- validation
def validate(V, F):
    """Assert an oriented closed 2-manifold with positive volume; return its stats."""
    V = np.asarray(V, dtype=np.float64)
    F = np.asarray(F, dtype=np.int64)
    if F.ndim != 2 or F.shape[1] != 3 or not len(F):
        raise PrintExportError("no triangles")
    used = np.unique(F)
    if used.min() < 0 or used.max() >= len(V):
        raise PrintExportError("face index out of range")
    tri = V[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    if (np.einsum("ij,ij->i", n, n) <= 1e-12).any():
        raise PrintExportError("zero-area triangle")

    e = _directed_edges(F)
    nv = int(F.max()) + 1
    lo = np.minimum(e[:, 0], e[:, 1])
    hi = np.maximum(e[:, 0], e[:, 1])
    uniq, counts = np.unique(lo * nv + hi, return_counts=True)
    if (counts == 1).any():
        raise PrintExportError("boundary edge")
    if (counts > 2).any():
        raise PrintExportError("non-manifold edge")
    _, dcounts = np.unique(e[:, 0] * nv + e[:, 1], return_counts=True)
    if (dcounts > 1).any():
        raise PrintExportError("edge used twice in the same direction")

    euler = len(used) - len(uniq) + len(F)
    if euler != 2:
        raise PrintExportError(f"Euler characteristic is {euler}, not 2")
    vol = float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0)
    if vol <= 0:
        raise PrintExportError("signed volume is not positive")
    return dict(faces=int(len(F)), verts=int(len(used)), edges=int(len(uniq)),
                boundary_edges=0, nonmanifold_edges=0, euler=int(euler), volume_mm3=vol)


# --------------------------------------------------------------------------- STL
def write_stl_binary(path: str, V, F):
    """Write a binary STL with numpy, atomically (temp file + os.replace)."""
    Vf = np.asarray(V, dtype=np.float32)
    F = np.asarray(F, dtype=np.int64)
    tri = Vf[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ln[ln == 0] = 1.0
    rec = np.zeros(len(F), dtype=STL_DTYPE)
    rec["n"] = n / ln[:, None]
    rec["v0"], rec["v1"], rec["v2"] = tri[:, 0], tri[:, 1], tri[:, 2]
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(b"facecast print export".ljust(80, b"\0"))
            f.write(np.asarray([len(F)], dtype="<u4").tobytes())
            rec.tofile(f)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def export_print(obj_path: str, out_path: str, scale: float = 1.0, base_mm: float = 3.0):
    """Solidify `obj_path` and write `out_path`; returns stats used by the CLI and selftest."""
    V, F = load_obj(obj_path)
    Vs, Fs, info = solidify(V, F, scale=scale, base_mm=base_mm)
    st = validate(Vs, Fs)                                  # fail before touching out_path
    write_stl_binary(out_path, Vs, Fs)
    lo = Vs.min(axis=0)
    hi = Vs.max(axis=0)
    return dict(tris=st["faces"], verts=int(len(Vs)),
                bbox_mm=(float(hi[0] - lo[0]), float(hi[1] - lo[1]), float(hi[2] - lo[2])),
                volume_mm3=st["volume_mm3"], volume_cm3=st["volume_mm3"] / 1000.0,
                min_z=float(lo[2]), max_z=float(hi[2]),
                boundary_edges=st["boundary_edges"], nonmanifold_edges=st["nonmanifold_edges"],
                euler=st["euler"], plate_mm=info["plate_mm"], loops=info["loops"])
