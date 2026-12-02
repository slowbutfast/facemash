## Why

`composite.obj` looks solid in the viewer but it's a zero-thickness open shell: two boundary loops (the ~579-vertex outer mask rim and a ~78-vertex lip seam), no back, and it's in metres with +Y up. Feed that to a slicer and you get either nothing or garbage — slicers want a closed, consistently wound (watertight) solid, in millimetres, Z-up. We want a one-click (or one-command) path from the live composite to a file that slices cleanly, face up, exactly as it sits in the preview.

## What Changes

- New module `facecast/printable.py`: converts any shared-topology face mesh into a watertight solid:
  - caps the lip seam,
  - drops a vertical wall from the outer rim down to a flat base plate `print_base_mm` thick,
  - closes the bottom,
  - rotates the preview's face-up orientation (+Y up) to the slicer convention (+Z up) with a proper rotation (no mirroring),
  - converts metres → millimetres times `print_scale`, and rests the base on `z = 0`.
- Validation gate: the output must be an oriented closed 2-manifold (every edge shared by exactly two faces in opposite directions), have positive enclosed volume, and contain no degenerate triangles; otherwise export fails with a clear error and writes nothing.
- Binary STL writer (numpy only), written atomically.
- CLI `tools/export_print.py`: `python tools/export_print.py [--name composite] [--scale 1.0] [--base-mm 3] [-o out/composite_print.stl]`.
- Viewer: **EXPORT FOR PRINT** button; `viewer/serve.py` gains `GET /export-print?name=<name>` which builds the STL from the current `out/<name>.obj` and returns it as a download. `name` defaults to `composite`; any `person_XXXX` listed in the manifest is also accepted (so it pairs with the cycle-mode change: export what you're looking at).
- New `config.yaml` keys: `print_scale` (default `1.0`, life size), `print_base_mm` (default `3.0`).

## Capabilities

### New Capabilities
- `print-export`: solidifying a shared-topology face mesh into a validated, watertight, face-up, millimetre-scaled STL.

### Modified Capabilities
- `live-viewer-session`: adds the export endpoint on `viewer/serve.py` and the viewer button.

## Impact

- New: `facecast/printable.py`, `tools/export_print.py`.
- Modified: `viewer/serve.py` (new GET route; imports `facecast.printable` and `facecast.config`), `viewer/index.html` (button), `facecast/config.py` (two keys), `config.yaml` (two keys documented), `selftest.py` (watertightness audit), `README.md`.
- Untouched: `facecast/pipeline.py`, `facecast/export.py`, writer thread. Export runs off the already-written OBJ, so the live scanner's threads and the shared-topology/atomic-write invariants are unaffected.
- No new dependencies: numpy only. `serve.py` already runs inside the venv via `start_mac.command`.
- Texture is not carried into STL (geometry-only). Colour formats are a follow-up.
