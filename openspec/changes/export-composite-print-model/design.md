## Context

Measured against the current `out/composite.obj` (38,365 verts, 76,073 tris):

- Two boundary loops: outer rim (579 verts, spans x ±76 mm, y −7.7…84 mm, z ±90 mm) and the lip seam (78 verts, ~37 mm wide, ~5 mm deep, nearly planar at y ≈ 90–100 mm).
- Zero non-manifold edges; every boundary vertex has degree 2. So the topology is clean — it's just open.
- Only 3.6% of surface area faces downward (normal·Y < 0), and 0.37% steeply (< −0.3). Face-up is a genuinely good print orientation: the face itself needs almost no support. The small overhangs are under the nose tip and chin.
- Minimum y is −7.7 mm, not 0. The "back rests on y = 0" transform is anchored to the *canonical mean* BFM, so an individual or composite can dip slightly below. The print path must re-floor rather than trust y = 0.

Every exported mesh shares one topology, so the boundary loops (vertex indices + order) are identical across `composite` and all `person_XXXX` meshes. Only positions vary.

## Goals / Non-Goals

**Goals:**
- Watertight, outward-wound, positive-volume solid that slices without repair in PrusaSlicer/Bambu Studio/Cura.
- Preserve the measured face surface exactly — no resampling.
- Face up, Z up, mm, base on z = 0, no mirroring.
- Zero impact on the live scanner's threads.

**Non-Goals:**
- Hollow/shell (constant-thickness mask) printing. Useful for resin, but needs a robust inward offset; follow-up.
- Colour output (3MF/VRML with texture). Follow-up; STL is the universal floor.
- Filling under-chin overhangs to eliminate supports.
- Mesh decimation. 76k tris ≈ 3.8 MB binary STL — fine for every slicer.

## Decisions

**Skirt-and-plate, not heightfield rasterization.** Two viable approaches:
1. *Heightfield*: render max-Y per XZ cell, mesh the grid. Watertight by construction and support-free, but it resamples the measured surface (smearing detail at any reasonable cell size) and at 0.25 mm on a 150×180 mm footprint produces ~1M tris / 50 MB.
2. *Skirt-and-plate*: keep the original triangles, cap the lip loop, drop a vertical wall from each rim vertex to the base plane, triangulate the base polygon.

We take (2). It keeps the measured geometry bit-for-bit, adds only ~2k triangles, and the data above says overhangs are negligible. Its one failure mode — the rim projecting to a self-intersecting polygon — is handled in `solidify()` before any base geometry is triangulated: local folds (a near-vertical, outward-leaning rim segment whose neighbouring vertices swap order when projected; observed on real scans at rim vertices 205–208, ~0.1 mm) are untangled by relaxing only the base-ring vertices (≤ 1 mm); any other crossing fails loudly with `PrintExportError` instead of writing a crossed base. selftest exercises it on real fits.

**Loops discovered once from topology.** Boundary edges = edges used by exactly one triangle; chain them into ordered loops; outer loop = the one with the largest projected area onto the base plane. Since topology is shared, this could be cached, but at 76k tris it's a few ms in numpy, so we compute it per call and avoid a cache-invalidation story.

**Lip cap: fan to centroid.** The seam is small and near-planar, so a centroid fan is manifold, trivially consistently wound (orient each fan triangle to match the adjacent boundary edge direction reversed), and avoids writing a general 3D polygon triangulator. Validation catches the pathological case.

**Base: ear-clipping in 2D.** The rim projected to the base plane is a simple polygon of ~579 points; O(n²) ear-clipping in numpy is milliseconds. A centroid fan would usually work too (outline is nearly star-shaped) but ear-clipping is correct for any simple polygon, and it's ~40 lines.

**Winding.** Face triangles are already outward CCW (`MeshExporter` enforces it). Wall quads and the base are wound so each boundary edge is traversed opposite to its face-side traversal; that's what makes every edge's two uses opposite. Final check: signed volume > 0.

**Transform.** Export frame is metres, +Y up (face forward). Slicer frame is mm, +Z up. Rotation +90° about X: `(x, y, z) → (x, −z, y)`, det = +1, so no mirror. Then `× 1000 × print_scale`, then translate so `min z = 0` (bottom of plate). The plate bottom sits `print_base_mm` below the lowest rim vertex, which handles the −7.7 mm dip.

**Where it runs: off the OBJ, not in the writer thread.** We could generate `composite_print.stl` on every save in `_write()`, but that's 4 MB of disk churn every `save_interval` for a file nobody reads 99% of the time, and it puts more work on the writer thread. Instead `facecast/printable.py` is a pure function `obj → solid`, called from `serve.py` (on demand) and `tools/export_print.py` (offline). Thread ownership: `serve.py` uses `ThreadingTCPServer`, so each request runs on its own handler thread with only local state; it reads files the writer replaces atomically, so it sees a complete OBJ. No locks, no change to `pipeline.py`/`export.py`. It also works after the scanner has stopped.

**Name whitelist from manifest.** `/export-print?name=` is checked against `manifest.json`'s `composite.name` and `people[].name` before any path is built, which closes path traversal without relying on `translate_path`'s prefix check.

**Binary STL with numpy.** 80-byte header + uint32 count + a structured array `(normal f4×3, v0, v1, v2, attr u2)` written with `tofile`. No `trimesh`/`numpy-stl` dependency.

## Risks / Trade-offs

- [Under-chin / nose-tip overhangs need support] → 0.37% steep area; slicer "supports on build plate only" handles it. Documented in README.
- [Life-size solid is a lot of plastic (~150×180×100 mm)] → `print_scale` and slicer infill; plate base gives a flat, stable first layer.
- [Rim projection self-intersects for an extreme fit] → local folds are untangled in the base ring (rim and face untouched, ≤ 1 mm shift); non-local crossings or folds needing more than 1 mm fail loudly with 422/non-zero exit and no corrupt file.
- [Skirt wall vs face surface] → a face vertex outside the rim's XY footprint, or below `z_base`, would poke through the skirt and was not checked. Out of scope because the BFM rim is the widest outline of the cast, so measured face vertices stay inside the rim footprint and above the plate.
- [Wall overlap at an untangled fold] → the base ring is simple, but the rim's own projection still crosses, so the two wall panels next to the fold overlap by ~0.1 mm within the top fraction of a millimetre of the wall. Far below nozzle width; slicers merge each layer's outlines. Not checked by `validate()`, which is combinatorial.
- [OBJ parse cost in the request path] → ~38k `v` lines, parsed with `np.loadtxt`-style bulk parsing; well under a second.
- [`serve.py` now imports numpy/facecast] → only runs in the venv already; import lazily inside the handler so the static server still starts if something's off.

## Open Questions

- Should the base plate carry an engraved/embossed label (person name, date)? Easy to add later as a separate solid in 3MF; skip for STL.
- Do we want a "shell" mode for resin printers in this change or the next one? Proposal says next.
