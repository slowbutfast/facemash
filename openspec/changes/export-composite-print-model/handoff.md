# OpenCode Orchestration Handoff: OpenSpec Change 'export-composite-print-model'

You are the orchestration agent for OpenSpec change 'export-composite-print-model' running in OpenCode.
Your primary directive is to execute this change using the **`openspec-apply-sub`** skill, which delegates task implementation to the `spec-coder-sub` subagent.

## 1. Orchestration Directive
- **Change Name**: export-composite-print-model
- **Target Skill**: `openspec-apply-sub` (or `/opsx:apply-sub export-composite-print-model`)
- **Architecture Paradigm**: Vertical Slice Architecture (VSA). The slice is "on-disk OBJ → validated STL → CLI / HTTP / button". All geometry logic lives in the single new module `facecast/printable.py`. `tools/export_print.py` and `viewer/serve.py` are thin adapters over it. Do not spread geometry code into `export.py` or `pipeline.py`.
- **Planning artifacts (read all before starting)**:
  - `openspec/changes/export-composite-print-model/proposal.md`
  - `openspec/changes/export-composite-print-model/design.md`
  - `openspec/changes/export-composite-print-model/specs/print-export/spec.md`
  - `openspec/changes/export-composite-print-model/specs/live-viewer-session/spec.md`
  - `openspec/changes/export-composite-print-model/tasks.md`
- **Sequencing note**: Intended to land AFTER `viewer-cycle-composite-members`. For task 4.3, if `window.__facecast.cycle` exists and the mode is `cycle`, export `cycle.selected()`. Otherwise export `composite`. Feature-detect it; don't hard-require it.

## 2. Target Context Map
| File Path (relative to repo root) | Target Lines | Modification Summary |
|---|---|---|
| `facecast/printable.py` | `[NEW]` | `PrintExportError`, `load_obj`, `boundary_loops`, `to_print_frame`, cap/extrude/ear-clip base, `validate`, `write_stl_binary` (atomic), `export_print(obj_path, out_path, scale, base_mm) -> stats` |
| `tools/test_printable.py` | `[NEW]` | Standalone test script (exit non-zero on failure): synthetic open hemisphere + hole → Euler 2, volume within 1% of analytic; handedness (−X stays −X); validation rejects a deliberately broken mesh; STL round-trip triangle count |
| `tools/export_print.py` | `[NEW]` | CLI: `--config`, `--name` (default `composite`), `--scale`, `--base-mm`, `-o`; resolves `out_dir` via `load_config`; prints tris, bbox mm, volume cm³; non-zero exit on missing OBJ / validation failure |
| `facecast/config.py` | `L64-L71` (`# output` block) | Add `print_scale: float = 1.0`, `print_base_mm: float = 3.0` |
| `config.yaml` | `L59-L66` (`# --- output ---`) | Document `print_scale` and `print_base_mm` with inline comments in existing style |
| `viewer/serve.py` | `L9-L15` | Add `sys`/`json`/`urllib.parse` imports; put repo root on `sys.path` (lazy import of `facecast` happens inside the handler) |
| `viewer/serve.py` | `L18-L49` (`Handler`) | Add `do_GET` override: route `/export-print` (whitelist `name` against `manifest.json` → 404; build STL; 200 `model/stl` attachment; 422 on `PrintExportError`); delegate all other paths to `super().do_GET()`. Add a `config_path` class attr set in `main()` |
| `viewer/serve.py` | `L52-L79` (`main()`) | Add `--config` arg (default repo-root `config.yaml`) |
| `viewer/index.html` | `L12-L16` (`<style>`) | Style `#export` like `#restart`, positioned to its left |
| `viewer/index.html` | `L33` | Add `<button id="export">EXPORT FOR PRINT</button>` |
| `viewer/index.html` | after `L190` | Click handler: fetch `/export-print?name=…`, on 200 trigger blob download, on non-200 `alert()` the response text |
| `selftest.py` | after `L208` | Export composite + every person from `selftest_run/out` via `facecast.printable.export_print`; assert zero boundary edges, Euler 2, volume > 0, `min z == 0`, X extent 100–200 mm |
| `README.md` | `L37-L50` | Document button, CLI, `print_scale` / `print_base_mm`, "supports on build plate only" tip |

## 3. Technical & Architectural Boundaries
- **In-Scope Decisions**:
  - **Skirt-and-plate, not heightfield.** Keep the original face triangles bit-for-bit. Cap inner boundary loops with a centroid fan. Drop a vertical wall from the outer rim to `z_base = min(rim z) − base_mm`. Ear-clip the base polygon in 2D. Do NOT resample, remesh, or decimate.
  - **Measured input facts** (from current `out/composite.obj`, use them as sanity anchors): 38,365 verts / 76,073 tris; exactly 2 boundary loops (outer rim 579 verts, lip seam 78 verts); 0 non-manifold edges; min y = −7.7 mm (do NOT assume y ≥ 0).
  - **Outer loop selection**: the loop with the largest projected area on the base (XY in print frame).
  - **Transform**: `(x, y, z) → (x, −z, y)` (rotation +90° about X, det +1), then `× 1000 × print_scale`, then translate so `min z = 0`. Never swap axes or negate a single axis, because that mirrors the face.
  - **Winding**: face triangles are already outward CCW (enforced by `MeshExporter`). Wall and cap triangles must traverse each boundary edge opposite to the face-side traversal. Final gate is signed volume > 0.
  - **Validation (all must pass, else raise `PrintExportError` naming the check, write nothing)**: no boundary edges; no edge used > 2 times; every edge used exactly once in each direction; no zero-area triangles; Euler characteristic V − E + F = 2; signed volume > 0; base polygon simple (ear-clip fails → error).
  - **Binary STL**: numpy structured dtype `[('n','<f4',3),('v0','<f4',3),('v1','<f4',3),('v2','<f4',3),('attr','<u2')]`, 80-byte header, `<u4` count. Atomic via temp + `os.replace`.
  - **Thread ownership**: this change does not touch the scanner's threads. `printable.py` is a pure function over files. `serve.py` runs on `ThreadingTCPServer`, one handler thread per request with only local state. It reads OBJs that the writer replaces atomically, so it always sees a complete file. Add no locks or globals.
  - **Security**: `name` is whitelisted against `manifest.json` (`composite.name` ∪ `people[].name`) BEFORE any path is built. Reject anything else with 404.
  - **Lazy import** of numpy/`facecast` inside the export route, so the static file server still starts if the import fails.
- **Hard Exclusions / No-Go**:
  - Do NOT modify `.env`, `.env.*`, or credential files.
  - Do NOT introduce unapproved external dependencies. No `trimesh`, `numpy-stl`, `pymeshlab`, `shapely`, or `mapbox_earcut`. numpy only (scipy is available but not needed).
  - Do NOT perform code modifications outside the Target Context Map without prior task coverage.
  - Do NOT modify `facecast/pipeline.py`, `facecast/export.py`, or the writer thread. The design explicitly rejects writing STL on every save.
  - Do NOT change the existing OBJ export transform, topology, or the "face +Y, rests on y=0" invariant.
  - Do NOT implement hollow-shell mode, 3MF/colour output, overhang filling, or base-plate labels (all explicit non-goals).
  - Do NOT commit `out/`, `state/`, `cache/`, `selftest_run/`, or any `.stl` file.

## 4. Visual & UI Design Specifications
`design.md` defines no new tokens. The one new UI element MUST match the existing `#restart` button exactly:
- **Theme**: monochrome terminal / installation display.
- **Key Tokens**:
  - Background: `#000` | Text: `#fff` | Border: `1px solid #fff`
  - Font: `13px ui-monospace, Menlo, monospace`, `letter-spacing: .05em`, `padding: 8px 16px`
- **Component Anatomy & States** (`#export`):
  - Idle: black fill, white text and border, label `EXPORT FOR PRINT`.
  - Hover: inverted (`background: #fff; color: #000`).
  - Busy: `disabled`, `opacity: .5`, `cursor: default`, label `EXPORTING…`. Restore after the response.
  - Error: `alert()` with the server's 404/422 body text, same pattern as the restart handler.
  - Position: `position: fixed; top: 10px`, to the left of `#restart` with a 10px gap.
- **Responsive Layout**: unchanged. Fixed-position buttons over a full-viewport canvas.

## 5. Test Scaffolding & Verification Commands
- **Environment**: `source .venv/bin/activate` (Python venv at `./.venv`). There is no pytest suite. The project's test harness is `selftest.py` plus scripts under `tools/`.
- **Primary Test Runner**: `.venv/bin/python selftest.py` (end-to-end, exits 0 on pass).
- **Unit-level runner**: `.venv/bin/python tools/test_printable.py` (new, exits 0 on pass).
- **TDD Requirement**: Before writing `facecast/printable.py`, create `tools/test_printable.py` (task 5.2, plus the handedness check 5.3) against the planned API (`export_print`, `validate`, `PrintExportError`). Run it and confirm it FAILS (ImportError counts). Then implement task group 1 until it passes.
- **Real-data check**: `.venv/bin/python tools/export_print.py` against the existing `out/composite.obj`, and with `--name person_0001` / `person_0002` / `person_0003`.
- **HTTP check**: `.venv/bin/python viewer/serve.py --port 8000`, then:
  - `curl -s -o /tmp/c.stl -w '%{http_code}\n' 'http://localhost:8000/export-print'` → `200`
  - `curl -s -o /dev/null -w '%{http_code}\n' 'http://localhost:8000/export-print?name=../state/person_0001'` → `404`
  - (Write the curl output into the session scratch dir, not the repo.)

## 6. Implementation Task Checklist
## 1. Core solidifier (`facecast/printable.py`)

- [ ] 1.1 `load_obj(path) -> (V, F)`: bulk-parse `v` and `f` lines (position indices only)
- [ ] 1.2 `boundary_loops(F) -> list[np.ndarray]`: edges with use-count 1, chained into ordered loops oriented consistently with the face winding
- [ ] 1.3 `to_print_frame(V, scale)`: metres +Y-up → mm +Z-up via `(x, y, z) → (x, −z, y)`, then `× 1000 × scale`
- [ ] 1.4 Pick outer loop by largest projected XY area; cap every other loop with a centroid fan wound opposite to the loop's edge direction
- [ ] 1.5 Extrude the outer loop: add base-ring vertices at `z_base = min(rim z) − base_mm`, two triangles per rim edge with correct winding
- [ ] 1.6 2D ear-clipping triangulation of the base ring (fail on non-simple polygon); wind base triangles facing `−Z`
- [ ] 1.7 Translate so `min z = 0`
- [ ] 1.8 `validate(V, F)`: no boundary edges, no non-manifold edges, every edge used once in each direction, no zero-area triangles, Euler characteristic 2, signed volume > 0; raise `PrintExportError(check_name)` on failure
- [ ] 1.9 `write_stl_binary(path, V, F)`: numpy structured array, per-face normals, atomic temp + `os.replace`
- [ ] 1.10 `export_print(obj_path, out_path, scale, base_mm) -> stats` (tris, bbox mm, volume cm³) composing the above

## 2. Config

- [ ] 2.1 Add `print_scale: float = 1.0` and `print_base_mm: float = 3.0` to `facecast/config.py`
- [ ] 2.2 Document both in `config.yaml` under `# --- output ---`

## 3. CLI

- [ ] 3.1 `tools/export_print.py` with `--config`, `--name` (default `composite`), `--scale`, `--base-mm`, `-o`; resolves `out_dir` via `load_config`
- [ ] 3.2 Clear error + non-zero exit when the OBJ is missing or validation fails; print stats on success

## 4. Viewer server + button

- [ ] 4.1 `serve.py`: `GET /export-print?name=`; whitelist `name` against `manifest.json` (`composite` + `people[].name`), 404 otherwise
- [ ] 4.2 Lazily import `facecast.printable` / `facecast.config`; build STL in memory (or temp file) and respond `200` with `Content-Type: model/stl` and `Content-Disposition: attachment; filename="<name>_print.stl"`; `422` with message on `PrintExportError`
- [ ] 4.3 `index.html`: **EXPORT FOR PRINT** button next to RESTART SCAN; requests `composite`, or the cycle-mode selection if that change has landed; show server error text on failure

## 5. Verification

- [ ] 5.1 Run `python tools/export_print.py` on the current `out/composite.obj` and each `person_XXXX.obj`; confirm validation passes and bbox ≈ 150 mm wide with `min z = 0`
- [ ] 5.2 Unit-style check in a `tools/` script: a synthetic open hemisphere with a hole solidifies to Euler 2 and volume within 1% of the analytic value
- [ ] 5.3 Handedness check: mark a vertex at `−X` in the OBJ and confirm it lands at `−X` in the STL (no mirroring)
- [ ] 5.4 Extend `selftest.py`: export composite + every person to STL from the selftest output and assert the watertightness invariants
- [ ] 5.5 Run `python selftest.py` and confirm it passes
- [ ] 5.6 Load the STL in a slicer (PrusaSlicer or Bambu Studio): no repair warnings, sits face-up on the plate
- [ ] 5.7 Viewer: click the button, confirm download; request `/export-print?name=../state/x` and confirm 404
- [ ] 5.8 README: document the button, CLI, `print_scale` / `print_base_mm`, and the "supports on build plate only" tip

> Execution order: 5.2 + 5.3 first (failing tests), then 1.x → 2.x → 3.x, then 5.1, then 4.x, then 5.4 → 5.5 → 5.7 → 5.8. Task 5.6 requires a GUI slicer. If one isn't installed, leave it unchecked and note it in `verification.md` for a human to confirm. Do not tick it.

## 7. Post-Implementation & Verification Obligations
When `spec-coder-sub` finishes:
1. Verify all checkboxes in `tasks.md` are marked `- [x]`. Only tick boxes that genuinely ran and passed.
2. Check data preservation: this change must not alter any existing output. Confirm `out/composite.obj` and `person_XXXX.obj` byte sizes and `v`/`f` counts are unchanged before vs after running the selftest, and that `git diff` shows no changes to `facecast/pipeline.py` or `facecast/export.py`.
3. Ensure `openspec/changes/export-composite-print-model/verification.md` is populated with:
   - Executive Summary & Environment
   - Requirement Adherence Audit Matrix (mapping every scenario in `specs/print-export/spec.md` and `specs/live-viewer-session/spec.md` to its verifying check in `tools/test_printable.py`, `selftest.py`, or the curl commands)
   - Resolved Assumptions & Empirical Proof (real composite: tri count, bbox mm, volume cm³, boundary-loop counts before/after)
   - Nomenclature & Code Symbol Audit (`print_scale`, `print_base_mm`, `PrintExportError`, `export_print`, `/export-print`, `<name>_print.stl`)
   - Verbatim Execution Logs (`tools/test_printable.py`, `tools/export_print.py`, `selftest.py`, curl status codes)
4. Automatically run verification via `openspec-verify-change`.
5. If clean with no critical issues, sync specs: `openspec specs apply --change "export-composite-print-model"`.
6. **Open a Pull Request**: Once implementation is complete and `verification.md` is written and verified with zero critical issues:
   - Ensure your work is on a dedicated feature branch (create/switch to `feat/export-composite-print-model` if currently on `main`).
   - Stage and commit all implementation code and every artifact within the change directory (`git add openspec/changes/export-composite-print-model openspec/specs facecast/printable.py facecast/config.py config.yaml tools/export_print.py tools/test_printable.py viewer/serve.py viewer/index.html selftest.py README.md`), then push the branch (`git push -u origin HEAD`). Never stage `out/`, `state/`, `cache/`, `selftest_run/`, or `*.stl`.
   - Open a Pull Request using `gh pr create --fill` (or with a concise title and a body summarizing `proposal.md` and `verification.md`) and report the PR URL.
