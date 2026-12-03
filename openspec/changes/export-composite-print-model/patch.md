# Patch Log: export-composite-print-model

### [PATCH-01] Reject self-intersecting rims before base triangulation
- **Date**: 2026-12-03 13:14:31 UTC
- **Feedback Source**: Code Review (PR #1, two independent reviews that agree)
- **Feedback Summary**:
  **Overview & context.** The print-export spec (`specs/print-export/spec.md`, *Validation failure*) names "the rim projected onto the base plane self-intersects" as a case that must raise and leave the output untouched. `design.md` (§Decisions L32, §Risks L54) says validation catches it. Nothing actually does: `_earclip()` can return early on a self-intersecting polygon, and `validate()` checks only mesh connectivity and the sign of the volume. A crossed rim therefore produces a "valid" STL whose base plate passes through itself.

  **Itemized breakdown.**
  1. *Spec / invariant mismatch (Important)*: no self-intersection check on the outer rim before `_earclip()` in `solidify()`.
  2. *Missing regression case (Important)*: `tools/test_printable.py` has no crossed-rim case, so the spec scenario is unverified.
  3. *Doc inaccuracy (Minor)*: `README.md` L46 says `composite_print.stl` appears in `out/` "after an export". Only the CLI writes it there; the viewer button streams a temp file and leaves `out/` clean.
  4. *Production code depends on a test hook (Minor)*: the export button handler in `viewer/index.html` (L283–284) reads the selection via `window.__facecast.cycle.selected()` instead of the module-scoped `syncCycle()` / `cycleName`.
  5. *Design-doc claim (Minor)*: `design.md` L32 / L54 attribute the rejection to "validation". Reword them to name the explicit rim check, and state that skirt-wall vs face-surface intersection is out of scope.

  **Deferred (not in this patch):** the absolute `_cross(...) <= 1e-9` ear epsilon (`printable.py` L155). A scale-relative tolerance is more robust at very small `print_scale`, but changing it can alter the triangulation of meshes that were already verified byte-for-byte (browser download == CLI STL). Track it separately if small-scale exports ever fail.

  **Category & severity:** 1–2 Spec/Invariant Mismatch, Important. 3–5 Documentation / code hygiene, Minor.
- **Reported Issue / Raw Trace**:
  ```
  Reproduced against branch HEAD 907d978 with a 5-vertex rim (0,0),(10,0),(10,10),(4,-3),(0,10), whose edges cross:
  earclip OK on self-intersecting polygon: [[4, 0, 1], [4, 1, 2], [2, 3, 4]]
  validate passed: {'faces': 18, 'verts': 11, 'edges': 27, 'boundary_edges': 0,
                    'nonmanifold_edges': 0, 'euler': 2, 'volume_mm3': 198.33}
  ```
  Review text: "solidify() sends the projected outer rim to _earclip() without first checking intersections between non-adjacent edges ... Add a rim segment-intersection check before triangulation and a regression case that confirms the existing output file remains unchanged on failure."
- **Root Cause**: Ear clipping only tests whether a candidate ear contains another remaining *vertex*. It never tests whether edges cross, so on a self-intersecting polygon it can keep finding "ears" and return a full triangulation. `validate()` is purely combinatorial (edge counts, directed-edge uniqueness, Euler characteristic) plus a signed-volume sign. A base cap built on a crossed polygon is still a closed, oriented 2-manifold with positive net volume, so it passes every check. The design assumed "validation" covered geometric self-intersection when it only covers connectivity.
- **Target Files**: `facecast/printable.py`, `tools/test_printable.py`, `README.md`, `viewer/index.html`, `openspec/changes/export-composite-print-model/design.md`, `openspec/changes/export-composite-print-model/verification.md`
- **Resolution Strategy**: Add a vectorized O(n²) proper-crossing test over all non-adjacent rim edge pairs in the XY plane (~167k pairs for the 579-gon, a few ms in numpy). Call it in `solidify()` on the rim before any base geometry is built, and raise `PrintExportError("base polygon self-intersects ...")`. Because `export_print()` already validates before writing, the output stays untouched. Add the crossed-rim case to `tools/test_printable.py` with the sentinel-file assertion. Fix the README row, switch the viewer handler to module state, and reword the two design.md lines. No change to ear clipping, its epsilon, or any verified geometry path.
- **Status**: RESOLVED (24997f3)

### [PATCH-02] Untangle local rim folds in the base ring instead of rejecting real scans
- **Date**: 2026-12-03 17:46:52 UTC
- **Feedback Source**: Manual Playtest (real camera scan on the Mac, viewer EXPORT FOR PRINT + diagnostic script)
- **Feedback Summary**:
  **Overview & context.** PATCH-01's rim check rejects any proper crossing in the rim's top-down projection, with no tolerance. On the first real scan it rejected 3 of 4 meshes (`composite`, `person_0001`, `person_0003`), all at the same rim edges 205/207. The fold is ~0.1 mm: rim vertices 206 → 207 run almost vertically (Δz 0.43 mm over 0.116 mm XY) and lean outward, so their projections swap order. In 3D the two rim edges are 0.36 mm apart: the face surface itself does not self-intersect, only its shadow on the base plane does. The crossing loop is ~0.00011 mm², far below print resolution. The pre-PATCH-01 code ear-clipped these rims "successfully" and left a ~110 µm² flipped sliver in the base, so it was printable in practice. PATCH-01 turned that into a hard failure, so the export button now fails on most real scans.

  **Itemized breakdown.**
  1. *Regression from PATCH-01 (Critical for the feature)*: real scans with a sub-millimetre local fold cannot be exported at all.
  2. *Spec gap (Important)*: the print-export requirement says the outer loop is extruded "vertically" and the base is its projection. That geometry cannot exist without a self-intersection when the rim's projection folds, so the spec needs a bounded allowance for base-ring displacement.
  3. *Test gap (Important)*: synthetic `selftest` fits never fold at rim 205–208, and `tools/test_printable.py` only has a gross crossing, so no automated check reflects real data.
  4. *Dead code (Minor)*: `_rim_self_intersects()` (first hit only) is superseded by a helper that returns all crossings.

  **Category & severity:** 1 Regression, Critical. 2–3 Spec / Invariant Mismatch, Important. 4 Hygiene, Minor.
- **Reported Issue / Raw Trace**:
  ```
  Viewer: Print export failed: print export failed: base polygon self-intersects (rim edges 205 and 207 cross)

  Diagnostic (real scan, mm, print frame):
  composite.obj / person_0001.obj: 1 crossing [(205, 207)]
     205    64.010  -23.777    7.031
     206    64.131  -23.302    6.895
     207    64.107  -23.416    7.324
     208    64.187  -22.975    7.150
  person_0002.obj: 0 crossings  (exports fine: 77886 tris, bbox 154.8 x 180.6 x 129.0 mm, 1959.7 cm3)
  person_0003.obj: 1 crossing [(205, 207)]
     205    64.593  -22.669    8.365
     206    64.722  -22.163    8.260
     207    64.706  -22.246    8.721
     208    64.803  -21.732    8.622
  Pre-PATCH-01 ear clip: succeeded on all three (flipped ~0.00011 mm^2 sliver in the base).
  ```
- **Root Cause**: The skirt-and-plate design drops each rim vertex straight down, so the base polygon is exactly the rim's XY projection. Wherever the rim runs near-vertically and leans outward (here near rim vertex 206, x ≈ 64 mm, the side of the face), the projection folds back on itself even though the 3D surface is fine. PATCH-01 correctly detected that the projected polygon is not simple, but it treated every crossing as fatal. That includes local folds that are artefacts of projecting a near-vertical rim segment, and they are orders of magnitude below print resolution.
- **Target Files**: `facecast/printable.py`, `tools/test_printable.py`, `openspec/changes/export-composite-print-model/specs/print-export/spec.md`, `openspec/specs/print-export/spec.md`, `openspec/changes/export-composite-print-model/design.md`, `openspec/changes/export-composite-print-model/verification.md`
- **Resolution Strategy**: Keep the rim and every face vertex bit-for-bit. Build the base ring from an untangled copy of the rim's XY instead of the raw projection. Repeatedly find all crossings. If every crossing is local (the two edges are at most `FOLD_SPAN = 3` edges apart, wrap-aware), relax the vertices between them to their neighbours' midpoint (Jacobi), until the ring is simple. Reject with `PrintExportError("base polygon self-intersects (...)")` if a crossing is non-local, if it does not untangle within `FOLD_MAX_ITER = 50`, or if any base-ring vertex would move more than `FOLD_MAX_MM = 1.0` mm. A fold-free rim returns an exact copy, so STLs for unfolded meshes stay byte-identical. Prototyped against both reported folds: shift 0.303 / 0.304 mm (3.3× headroom), only ring vertices 206 and 207 move, Euler 2, base clean. The PATCH-01 crossed rim is still rejected (13.04 mm > 1.0 mm), a non-local spike is rejected ("not a local fold"), and a fold-free hemisphere STL is byte-identical. Cost is ~90 ms on a folded 579-gon. Wall panels at the fold lean by ≤ 1 mm. They still overlap by ~0.1 mm in the top fraction of a millimetre (the rim's own shadow crosses there), which slicers merge per layer; documented in design.md. The spec gains a bounded-displacement clause and a "local fold is untangled" scenario, in the change delta and in the already-synced main spec.
- **Status**: RESOLVED (pending commit)
