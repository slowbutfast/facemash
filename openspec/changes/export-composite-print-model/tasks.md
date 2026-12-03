## 1. Core solidifier (`facecast/printable.py`)

- [x] 1.1 `load_obj(path) -> (V, F)`: bulk-parse `v` and `f` lines (position indices only)
- [x] 1.2 `boundary_loops(F) -> list[np.ndarray]`: edges with use-count 1, chained into ordered loops oriented consistently with the face winding
- [x] 1.3 `to_print_frame(V, scale)`: metres +Y-up → mm +Z-up via `(x, y, z) → (x, −z, y)`, then `× 1000 × scale`
- [x] 1.4 Pick outer loop by largest projected XY area; cap every other loop with a centroid fan wound opposite to the loop's edge direction
- [x] 1.5 Extrude the outer loop: add base-ring vertices at `z_base = min(rim z) − base_mm`, two triangles per rim edge with correct winding
- [x] 1.6 2D ear-clipping triangulation of the base ring (fail on non-simple polygon); wind base triangles facing `−Z`
- [x] 1.7 Translate so `min z = 0`
- [x] 1.8 `validate(V, F)`: no boundary edges, no non-manifold edges, every edge used once in each direction, no zero-area triangles, Euler characteristic 2, signed volume > 0; raise `PrintExportError(check_name)` on failure
- [x] 1.9 `write_stl_binary(path, V, F)`: numpy structured array, per-face normals, atomic temp + `os.replace`
- [x] 1.10 `export_print(obj_path, out_path, scale, base_mm) -> stats` (tris, bbox mm, volume cm³) composing the above

## 2. Config

- [x] 2.1 Add `print_scale: float = 1.0` and `print_base_mm: float = 3.0` to `facecast/config.py`
- [x] 2.2 Document both in `config.yaml` under `# --- output ---`

## 3. CLI

- [x] 3.1 `tools/export_print.py` with `--config`, `--name` (default `composite`), `--scale`, `--base-mm`, `-o`; resolves `out_dir` via `load_config`
- [x] 3.2 Clear error + non-zero exit when the OBJ is missing or validation fails; print stats on success

## 4. Viewer server + button

- [x] 4.1 `serve.py`: `GET /export-print?name=`; whitelist `name` against `manifest.json` (`composite` + `people[].name`), 404 otherwise
- [x] 4.2 Lazily import `facecast.printable` / `facecast.config`; build STL in memory (or temp file) and respond `200` with `Content-Type: model/stl` and `Content-Disposition: attachment; filename="<name>_print.stl"`; `422` with message on `PrintExportError`
- [x] 4.3 `index.html`: **EXPORT FOR PRINT** button next to RESTART SCAN; requests `composite`, or the cycle-mode selection if that change has landed; show server error text on failure

## 5. Verification

- [x] 5.1 Run `python tools/export_print.py` on the current `out/composite.obj` and each `person_XXXX.obj`; confirm validation passes and bbox ≈ 150 mm wide with `min z = 0`
- [x] 5.2 Unit-style check in a `tools/` script: a synthetic open hemisphere with a hole solidifies to Euler 2 and volume within 1% of the analytic value
- [x] 5.3 Handedness check: mark a vertex at `−X` in the OBJ and confirm it lands at `−X` in the STL (no mirroring)
- [x] 5.4 Extend `selftest.py`: export composite + every person to STL from the selftest output and assert the watertightness invariants
- [x] 5.5 Run `python selftest.py` and confirm it passes
- [ ] 5.6 Load the STL in a slicer (PrusaSlicer or Bambu Studio): no repair warnings, sits face-up on the plate
- [x] 5.7 Viewer: click the button, confirm download; request `/export-print?name=../state/x` and confirm 404
  - Orchestrator browser pass: button sits 9.6 px left of RESTART with matching style; composite download and cycle-selected `person_0002_print.stl` are byte-identical to the CLI STLs; busy (`EXPORTING…`, disabled, 0.5) and error-alert states confirmed. Curl: `200` for composite + person with STL attachment headers, `404` for `../state/person_0001` and unknown names, `422` on a broken mesh. See `verification.md` §5.7.
- [x] 5.8 README: document the button, CLI, `print_scale` / `print_base_mm`, and the "supports on build plate only" tip

## Patch 01: Reject self-intersecting rims before base triangulation

- [x] P01.1 Add the crossed-rim regression case to `tools/test_printable.py` and confirm it FAILS against current code
- [x] P01.2 Add `_rim_self_intersects()` to `facecast/printable.py` and call it in `solidify()` before any base geometry is built
- [x] P01.3 Re-run `tools/test_printable.py` (all checks PASS) and the full regression suite (`selftest.py` ALL PASS, `openspec validate --strict`)
- [x] P01.4 Minor fixes: README `composite_print.stl` row, viewer export handler uses module state, design.md L32/L54 wording
- [x] P01.5 Update verification.md and mark PATCH-01 resolved in patch.md

## Patch 02: Untangle local rim folds in the base ring

- [x] P02.1 Add the real-fold regression case (and the non-local spike case) to `tools/test_printable.py`; confirm the fold case FAILS against current code
- [x] P02.2 Replace `_rim_self_intersects()` with `_rim_crossings()` + `_untangle_base_ring()` in `facecast/printable.py`; build the base ring from the untangled XY in `solidify()`
- [x] P02.3 Re-run `tools/test_printable.py` (19/19) and the full regression suite (`selftest.py` ALL PASS, selftest STLs byte-identical, `openspec validate --strict`)
- [x] P02.4 Spec + design: bounded base-ring displacement clause and "local rim fold is untangled" scenario (delta + main spec), design.md wording
- [x] P02.5 Update verification.md and mark PATCH-02 resolved in patch.md
- [ ] P02.6 (manual, on the Mac) Re-export `composite`, `person_0001`, `person_0003` from the real scan; all succeed
