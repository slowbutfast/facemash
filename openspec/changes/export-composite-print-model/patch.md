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
- **Status**: RESOLVED (pending commit)
