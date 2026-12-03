# Verification — `export-composite-print-model`

Change dir: `openspec/changes/export-composite-print-model`
Branch: `feat/multi-20261201-2336` (built on committed Change 1 `a869ad8`; this agent did not commit)

## 1. Executive Summary & Environment

**Status: implementation complete and verified; only 5.6 (GUI slicer) remains manual. 5.7's button click/visual passed the orchestrator browser check.**

- Date: 2026-12-02
- OS / kernel: Linux 5.15.0-1081-oracle
- Python: `.venv/bin/python` → Python 3.11.2, numpy 2.4.6 (repo venv; `.venv`/`vendor` symlinks untouched)
- No new runtime dependencies: numpy only. The implementation subagent did not install or use a browser; the orchestrator later used a pre-existing Node Playwright/Chromium for the button check (§5.7), not added to the repo or venv.
- Real data source: `selftest_run/out/` (there is no `out/` in this checkout). `composite.obj` and all five `person_000X.obj` solidify and validate.
- Change 1 non-regression: the full `selftest.py` still passes every `composite.members` audit check and the shared-topology check.

Changed/new files:

```
 M README.md
 M config.yaml
 M facecast/config.py
 M selftest.py
 M viewer/index.html
 M viewer/serve.py
?? facecast/printable.py      (new)
?? tools/export_print.py      (new)
?? tools/test_printable.py    (new)
```

`facecast/pipeline.py` and `facecast/export.py` were **not** modified; the writer thread is untouched. `openspec/specs/` was not touched by the implementation (the orchestrator synced the `print-export` and `live-viewer-session` deltas after verification).

## 2. Requirement Adherence Audit Matrix

### `specs/print-export/spec.md`

| # | Requirement / Scenario | Verifying check | Status |
|---|---|---|---|
| P1 | **Requirement: Watertight solid from a shared-topology face mesh** — cap inner loops, skirt the outer loop to a base plane, triangulate the base; every edge used exactly twice in opposite directions, outward normals, positive volume, no zero-area triangle, face vertices preserved apart from the global transform | `tools/test_printable.py`: Euler 2, zero boundary/non-manifold edges, volume within 1%; `selftest.py`: all six real meshes; `facecast/printable.py::validate` is the gate. Face triangles are carried through as `F` unchanged (only recomputed positions via the global transform). | **PASS** |
| P1a | **Scenario: Composite is solidified** — `composite.obj` → zero boundary edges, zero non-manifold edges, Euler 2, positive volume | `selftest.py`: `composite_print.stl: watertight, Euler 2, volume > 0, min z = 0, 100-200 mm wide 77886 tris, bbox 154.1 x 180.1 x 122.1 mm, 1807 cm3`; `tools/test_printable.py` on the synthetic shell reports `E=7485 F=4990 V=2497` → χ = 2. | **PASS** |
| P1b | **Scenario: Validation failure** — raise an error naming the failed check, write/replace nothing | `tools/test_printable.py`: open mesh → `PrintExportError("boundary edge")`; non-manifold OBJ → `PrintExportError("non-manifold edge")` **and** the pre-seeded output file is byte-identical afterwards. CLI on the broken OBJ: `[export_print] validation failed: non-manifold edge`, exit 1. Server: HTTP `422` with `print export failed: non-manifold edge`. | **PASS** |
| P2 | **Requirement: Face-up, millimetre, Z-up print orientation** — mm, `+Z` up, face up, base on `z = 0`, proper rotation (det +1), `print_scale`, plate `print_base_mm` below the rim | `to_print_frame()` implements `(x, −z, y) × 1000 × scale` (det +1); `selftest.py` asserts `min z == 0`; `tools/test_printable.py` asserts min z 0 and the plate is exactly 3 mm. | **PASS** |
| P2a | **Scenario: Life-size export** — ≈150 mm wide, min Z 0, highest Z is the nose tip | Real composite: bbox `154.15 × 180.09 × 122.09 mm`, `min_z = 0.0`, `max_z = 122.09 mm` (the export frame's maximum Y = nose tip, re-floored onto the plate); `selftest.py` X-extent assertion `100–200 mm`. | **PASS** |
| P2b | **Scenario: Scaled export** — `print_scale 0.5` halves face dimensions, plate still 3 mm | `tools/test_printable.py`: width `100.00 → 50.00 mm`, `plate_mm == 3.0` at both scales. | **PASS** |
| P2c | **Scenario: Handedness preserved** — `−X` stays `−X` | `tools/test_printable.py`: `obj min x -50.00 mm -> stl min x -50.00 mm`, `+X` also positive. The transform matrix has determinant +1. | **PASS** |
| P3 | **Requirement: Atomic binary STL output and CLI** — numpy-only binary STL via temp + `os.replace`; CLI with `--scale`, `--base-mm`, `-o`; non-zero exit + message on failure | `write_stl_binary()` writes 80-byte header + `<u4` count + the `STL_DTYPE` structured array to `path + ".tmp"` then `os.replace`. `tools/test_printable.py` round-trips count, size (`84 + 50·count`) and every triangle's float32 positions. | **PASS** |
| P3a | **Scenario: CLI export after a scan** — writes `out/composite_print.stl` atomically, prints tris, bbox mm, volume cm³ | See §5.4 logs: `[export_print] 77886 triangles, bbox 154.1 x 180.1 x 122.1 mm, volume 1806.8 cm3, base on z = 0`, exit 0; file 3,894,384 bytes = `84 + 50 × 77,886`. | **PASS** |
| P3b | **Scenario: No composite on disk** — non-zero exit, message that nothing has been exported yet | `--name person_9999` → `[export_print] no …/person_9999.obj: no person_9999 has been exported yet (run a scan first)`, exit 1. | **PASS** |

### `specs/live-viewer-session/spec.md`

| # | Requirement / Scenario | Verifying check | Status |
|---|---|---|---|
| V4 | **Requirement: Print export endpoint and viewer button** — `GET /export-print?name=` (default `composite`), name whitelisted against the current manifest, STL attachment `<name>_print.stl`, viewer button exports composite or the cycle selection | `viewer/serve.py::do_GET` + `Handler._manifest_names`; `viewer/index.html` `#export` handler feature-detects `window.__facecast.cycle` and uses `selected()` in cycle mode. | **PASS** |
| V4a | **Scenario: Export from the viewer** — click → downloads `composite_print.stl` built from the mesh on disk | Orchestrator Chromium run: clicking **EXPORT FOR PRINT** downloaded `composite_print.stl` (3,894,384 B, byte-identical SHA-256 to the CLI STL); in cycle mode with `person_0002` selected it downloaded `person_0002_print.stl`, also byte-identical to the CLI output. HTTP side: `200`, `Content-Type: model/stl`, `Content-Disposition: attachment; filename="composite_print.stl"`. | **PASS** |
| V4b | **Scenario: Unknown or unsafe name** — `404`, no file read outside `out_dir` | `?name=../state/person_0001` → `404` with body `unknown mesh name: '../state/person_0001'`; the name is rejected before any path is built. Unknown `person_9999` → `404`. | **PASS** |
| V4c | **Scenario: Export fails validation** — `422` with the validation message | Broken `out/` fixture (`composite` in manifest, 3 triangles sharing one edge) → `422`, body `print export failed: non-manifold edge`. | **PASS** |
| V4d | **Scenario: Export while the writer is replacing the OBJ** — reads a complete previous or new file, never a partial one | Six sequential `/export-print` requests ran while a writer-style loop atomically replaced `composite.obj` 20 times (`copy → os.replace`): 6/6 `200`, each exactly 3,894,384 bytes. The route opens one path once and `facecast/printable` validates before responding. | **PASS** |

## 3. Resolved Assumptions & Empirical Proof

| Assumption | Resolution / proof |
|---|---|
| Real composite has 2 boundary loops (outer + lip seam) | Measured on `selftest_run/out/composite.obj`: **78** and **579** vertices; 657 boundary directed edges; **0 non-manifold edges** (edge use counts: 657×1, 113,781×2). |
| Outer loop = largest projected area | Projected XY areas (print frame): outer **+22,138.7 mm²** (CCW), lip **−53.4 mm²** (CW). `argmax(|area|)` picks the 579-vertex rim, matching the design. |
| Corner case "min y ≈ 0" | Measured min **Y = −6.0e−5 m = −0.065 mm** on this composite (not the design's older −7.7 mm). The exporter re-floors from `min(rim z) − base_mm`, so it does not trust y = 0. |
| Print-frame bbox before/after | Before plate: `154.15 × 180.09 × 119.09 mm` (X × Y × Z). After adding the 3 mm plate and flooring: `154.15 × 180.09 × 122.09 mm`, min z 0, max z 122.09 mm (nose tip). |
| Triangle/vertex accounting | New solid: **77,886** tris = 76,073 face + 78 lip cap + 1,158 wall (2 × 579) + 577 base (579 − 2). **38,945** verts = 38,365 + 1 centroid + 579 base-ring. χ = 38,945 − 116,829 + 77,886 = 2. |
| Volume | Real composite solid: **1,806.8 cm³** (`volume_mm3` from the divergence theorem, sign-checked). Synthetic hemisphere: 283.60 cm³ vs 283.96 cm³ analytic (0.13% → within 1%). |
| Base polygon is simple for the real rim | Ear-clipping the 579-gon succeeded on all six meshes; total export ≈ 0.35 s each (parse + solidify + validate + 3.9 MB write). No "base polygon is not simple" was raised. |
| "Preserve the measured face triangles bit-for-bit" | `solidify()` starts `faces = [F]` and only appends cap/wall/base triangles; the transform is the single global map. `selftest`'s existing topology check still reports `(38365, 38365, 76073)` for the OBJ. |
| No new runtime dependency | `facecast/printable.py` imports only `os` + `numpy`; `tools/export_print.py` uses `argparse`/`os`/`sys`; `serve.py` uses stdlib + lazy facecast imports. |
| Thread ownership unchanged | `pipeline.py`/`export.py` untouched; `serve.py` keeps `ThreadingTCPServer`, each request uses only locals, and `Handler.out_dir`/`config_path` are set once in `main()`. No locks/globals added. |
| `do_POST /restart` still works | `POST /restart` → `204` after the change. |
| Viewer button follows the cycle selection where available | `index.html` reads `window.__facecast.cycle.selected()` only when `mode === 'cycle'` and the API exists, else `composite`; the Change 1 restart region is untouched apart from the adjacent export handler. |

## 4. Nomenclature & Code Symbol Audit

| Spec / task term | Code symbol | Location |
|---|---|---|
| solidifier module | `facecast/printable.py` | new |
| error type | `PrintExportError` (subclass of `ValueError`) | `printable.py` |
| OBJ reader | `load_obj(path)` | `printable.py` |
| boundary extraction | `boundary_loops(F)` | `printable.py` |
| frame conversion | `to_print_frame(V, scale)` | `printable.py` |
| solid builder | `solidify(V, F, scale, base_mm)` → `(V, F, info)` | `printable.py` |
| validation gate | `validate(V, F)` → stats, raises `PrintExportError(<check>)` | `printable.py` |
| binary STL writer | `write_stl_binary(path, V, F)`, `STL_DTYPE` | `printable.py` |
| public export | `export_print(obj_path, out_path, scale, base_mm)` → stats | `printable.py` |
| config keys | `print_scale`, `print_base_mm` | `facecast/config.py`, `config.yaml` |
| CLI | `tools/export_print.py` (`--config/--name/--scale/--base-mm/-o`) | new |
| endpoint | `GET /export-print?name=<name>` | `viewer/serve.py` |
| attachment name | `<name>_print.stl` | `viewer/serve.py` |
| viewer button | `#export` / "EXPORT FOR PRINT" | `viewer/index.html` |

## 5. Verbatim Execution Logs

### 5.1 Failing-first (task 5.2/5.3 written before the module)

```
$ .venv/bin/python tools/test_printable.py          # exit 1
Traceback (most recent call last):
  File ".../tools/test_printable.py", line 25, in <module>
    from facecast.printable import (  # noqa: E402
ModuleNotFoundError: No module named 'facecast.printable'
```

### 5.2 `tools/test_printable.py` after implementation

```
$ .venv/bin/python tools/test_printable.py          # exit 0
[test_printable] solidifying synthetic open hemisphere ...
  [PASS] two boundary loops found before capping [96, 96]
  [PASS] closed 2-manifold: no boundary edges 
  [PASS] closed 2-manifold: no non-manifold edges 
  [PASS] Euler characteristic is 2 V=2497 E=7485 F=4990
  [PASS] volume within 1% of the analytic solid 283.60 cm3 vs 283.96 cm3 (0.13%)
  [PASS] base sits on z = 0 min z 0
  [PASS] plate is print_base_mm thick 3.0 mm
[test_printable] exporting binary STL ...
  [PASS] binary STL size matches its triangle count 249584 bytes, 4990 tris
  [PASS] binary STL triangle count matches the solid 
  [PASS] binary STL round-trips every triangle position 
  [PASS] handedness: -X stays -X (no mirroring) obj min x -50.00 mm -> stl min x -50.00 mm
  [PASS] handedness: +X stays +X 
  [PASS] print_scale 0.5 halves the face width 100.00 -> 50.00 mm
  [PASS] print_scale 0.5 keeps the plate thickness 
  [PASS] validate rejects an open mesh (boundary edges) boundary edge
  [PASS] broken mesh raises PrintExportError and writes nothing non-manifold edge
[test_printable] 16/16 checks passed
[test_printable] ALL PASS
```

### 5.3 Real-data probe (scratch, deleted)

```
V (38365, 3) F (76073, 3)
edge use counts: {1: 657, 2: 113781}
boundary directed edges: 657 ; unique starts 657 ; unique ends 657
loops: [78, 579]
print bbox mm: [154.15 180.09 119.09] min z -0.065
loop 78  area mm2 -53.4  z range 85.86 99.2
loop 579 area mm2 22138.7 z range -0.06 86.19
```

### 5.4 CLI on the real meshes (task 5.1)

```
$ .venv/bin/python tools/export_print.py --config selftest_run/cfg.yaml --name composite -o ...
[export_print] wrote ...
[export_print] 77886 triangles, bbox 154.1 x 180.1 x 122.1 mm, volume 1806.8 cm3, base on z = 0

composite     77886 tris  154.1 x 180.1 x 122.1 mm  1806.8 cm3   (exit 0)
person_0001   77886 tris  153.3 x 174.7 x 124.1 mm  1763.9 cm3   (exit 0)
person_0002   77886 tris  155.6 x 180.4 x 121.4 mm  1865.8 cm3   (exit 0)
person_0003   77886 tris  154.7 x 179.4 x 123.2 mm  1834.3 cm3   (exit 0)
person_0004   77886 tris  156.1 x 182.9 x 122.7 mm  1811.0 cm3   (exit 0)
person_0005   77886 tris  151.1 x 183.5 x 120.2 mm  1782.1 cm3   (exit 0)
```

Independent re-parse of the six STLs (not using `facecast.printable.validate`): welded float32 vertices give **38,945** unique vertices each (38,365 face + 579 base-ring + 1 lip centroid) and **77,886** triangles; every mesh has **0 boundary edges, 0 non-manifold edges, 0 same-direction duplicates, 0 zero-area triangles, Euler 2, positive volume, `min z = 0.000000`**, and X extent 151.1–156.1 mm. The composite's original **76,073 face triangles are all present bit-for-bit** in the STL after the global transform (including the +3.065 mm floor shift), and `min x` is unchanged (−76.895 mm OBJ → −76.895 mm STL), so nothing is mirrored.

Missing OBJ and validation failure:

```
$ ... --name person_9999
[export_print] no .../person_9999.obj: no person_9999 has been exported yet (run a scan first)
exit 1

$ ... --config <cfg pointing at a broken out/>
[export_print] validation failed: non-manifold edge
exit 1
```

Config keys load from both `config.yaml` and defaults: `print_scale 1.0`, `print_base_mm 3.0`.

### 5.5 HTTP checks (task 5.7, curl part)

```
--- static index                       status=200   (#export present)
--- /export-print                      status=200 bytes=3894384
    Content-Type: model/stl
    Content-Disposition: attachment; filename="composite_print.stl"
--- /export-print?name=person_0001     status=200 bytes=3894384
--- /export-print?name=../state/person_0001   status=404
    unknown mesh name: '../state/person_0001'
--- /export-print?name=person_9999     status=404
    unknown mesh name: 'person_9999'
--- POST /restart                      status=204
--- broken out/ (3 tris on one edge)   status=422
    print export failed: non-manifold edge
```

Concurrent replacement (V4d):

```
req1..req6 status=200 bytes=3894384   (each, while composite.obj was replaced 20× atomically)
```

The HTTP response is byte-identical to the CLI STL: both `composite_print.stl` and the CLI `composite.stl` hash to `d23285c3…6749a04` (3,894,384 bytes).

### 5.7 Orchestrator browser check (task 5.7, button part)

Real Chromium via Node Playwright 1.63 (`--no-sandbox`) against `serve.py` on port 8020, viewport 1280×720. Exit 0:

```
[PASS] export button sits left of RESTART with ~10px gap, same top :: gap=9.59px, top=10 both
[PASS] export button label :: EXPORT FOR PRINT
[PASS] export style matches restart :: black bg, white fg, 1px solid white, same font/padding
[PASS] hover inverts :: white bg, black fg
[PASS] composite download filename :: composite_print.stl
[PASS] composite download matches CLI STL :: 3894384 B
[PASS] button label restored after export
[PASS] cycle-mode export uses selected person :: person_0002 -> person_0002_print.stl
[PASS] person STL matches CLI output :: 3894384 B
[PASS] busy state shows EXPORTING…, disabled, faded :: opacity=0.5
[PASS] button restored after busy export
[PASS] server error is shown to the user :: "Print export failed: print export failed: landmine" (forced 422)
```

Screenshot `export-btn.png` inspected: **EXPORT FOR PRINT** sits immediately left of **RESTART SCAN**, same height, matching border/typography; the rest of the viewer is unchanged.

### 5.8 Final selftest (tasks 5.4/5.5)

```
$ .venv/bin/python selftest.py          # exit 0
  [PASS] composite.members lists its members ['person_0001' … 'person_0005']
  [PASS] all meshes share one topology (overlay/averaging safe) {(38365, 38365, 76073)}
  [PASS] composite_print.stl: watertight, Euler 2, volume > 0, min z = 0, 100-200 mm wide 77886 tris, bbox 154.1 x 180.1 x 122.1 mm, 1807 cm3
  [PASS] person_0001_print.stl: … 153.3 x 174.7 x 124.1 mm, 1764 cm3
  [PASS] person_0002_print.stl: … 155.6 x 180.4 x 121.4 mm, 1866 cm3
  [PASS] person_0003_print.stl: … 154.7 x 179.4 x 123.2 mm, 1834 cm3
  [PASS] person_0004_print.stl: … 156.1 x 182.9 x 122.7 mm, 1811 cm3
  [PASS] person_0005_print.stl: … 151.1 x 183.5 x 120.2 mm, 1782 cm3
[selftest] ALL PASS
```

No `.tmp` files are left under `selftest_run/` after the run.

## 6. Pending Manual Review

| Task | Why it is pending | What must be done |
|---|---|---|
| **5.6** Load the STL in a slicer | A GUI slicer (PrusaSlicer/Bambu Studio) is not available here | Import `selftest_run/print/composite_print.stl`: expect no repair warnings, one solid, face up on the plate. |

Task 5.7's button click/visual is no longer pending: see §5.7 (real Chromium, 10 px gap, downloads for composite and the cycle selection, busy/error states).

## 7. Quick Re-Verification

```bash
# module-level geometry + STL contract (≈0.2 s)
.venv/bin/python tools/test_printable.py; echo "exit=$?"      # → ALL PASS, exit 0

# real mesh (≈0.4 s)
.venv/bin/python tools/export_print.py --config selftest_run/cfg.yaml -o /tmp/c.stl
# → 77886 triangles, bbox 154.1 x 180.1 x 122.1 mm, volume 1806.8 cm3, base on z = 0

# endpoint
.venv/bin/python viewer/serve.py --out selftest_run/out --config selftest_run/cfg.yaml --port 8123 &
curl -s -o /tmp/c.stl -w '%{http_code}\n' 'http://localhost:8123/export-print'                     # 200
curl -s -o /dev/null -w '%{http_code}\n' 'http://localhost:8123/export-print?name=../state/person_0001'  # 404
```

## PATCH-01 — Reject self-intersecting rims before base triangulation

**Status: RESOLVED (24997f3).** Base: `907d978`. Scope: P01.1–P01.5 (P01.6 is the orchestrator's commit).

### Defect

`solidify()` handed the projected outer rim to `_earclip()` without checking whether non-adjacent
rim edges cross. `_earclip()` only tests whether a candidate ear contains another remaining
*vertex*, and `validate()` only checks connectivity (edge use counts, directed-edge uniqueness,
Euler characteristic) plus the sign of the volume. A base cap built on a crossed polygon is still a
closed, oriented 2-manifold with positive net volume, so a crossed rim produced a "valid" STL whose
base plate passed through itself — contradicting the *Validation failure* scenario in
`specs/print-export/spec.md`.

### Reproduction (before the fix)

Regression added to `tools/test_printable.py`: a 5-vertex rim
`(0,0),(10,0),(10,10),(4,-3),(0,10)` whose edges 0 and 2 cross, exported with a pre-seeded
sentinel output file.

```
$ .venv/bin/python tools/test_printable.py          # exit 1
  [PASS] broken mesh raises PrintExportError and writes nothing non-manifold edge
  [FAIL] self-intersecting rim raises PrintExportError and writes nothing no error
[test_printable] 16/17 checks passed
[test_printable] FAIL
```

### Fix

- `facecast/printable.py`: new `_rim_self_intersects(xy)` — a vectorized proper-crossing test over
  all non-adjacent rim edge pairs in XY (`np.triu_indices(n, k=2)`, strict `o1*o2 < 0 & o3*o4 < 0`,
  wrap-adjacency pair `(0, n-1)` excluded). Called in `solidify()` on `rim[:, :2]` immediately after
  `rim = P[outer]` and before `z_rim_min` / any base geometry, raising
  `PrintExportError(f"base polygon self-intersects (rim edges {i} and {j} cross)")`.
- Nothing else in the geometry path changed: `_earclip()`, its `1e-9` epsilon, `validate()`,
  `to_print_frame()`, the wall/cap construction and `write_stl_binary()` are byte-for-byte untouched
  (`git diff` touches only the added helper and the two-line call site).

### Post-fix

```
$ .venv/bin/python tools/test_printable.py          # exit 0
  [PASS] self-intersecting rim raises PrintExportError and writes nothing base polygon self-intersects (rim edges 0 and 2 cross)
[test_printable] 17/17 checks passed
[test_printable] ALL PASS
```

The sentinel assertion confirms `export_print()` raised before writing: the pre-seeded output file
is byte-identical afterwards. Real 579-gon rims do not trip the new check (no proper crossings).

### Geometry is unchanged (byte-identical STL)

Scratch dir: `/home/node/.local/share/opencode/facecast-batch/`

```bash
.venv/bin/python tools/export_print.py --config selftest_run/cfg.yaml --name composite \
    -o /home/node/.local/share/opencode/facecast-batch/p01_composite_before.stl   # before the fix
.venv/bin/python tools/export_print.py --config selftest_run/cfg.yaml --name composite \
    -o /home/node/.local/share/opencode/facecast-batch/p01_composite_after.stl    # after the fix
sha256sum …/p01_composite_before.stl …/p01_composite_after.stl
```

```
d23285c307823c99133082ec126201fcd2211ee6696a9d0f7f051d2ee6749a04  p01_composite_before.stl
d23285c307823c99133082ec126201fcd2211ee6696a9d0f7f051d2ee6749a04  p01_composite_after.stl
```

Both: 77,886 triangles, bbox 154.1 × 180.1 × 122.1 mm, 1806.8 cm³, base on z = 0. The check only
rejects; it never alters geometry.

### Full regression

```
$ .venv/bin/python selftest.py                       # exit 0
  [PASS] all meshes share one topology (overlay/averaging safe) {(38365, 38365, 76073)}
  [PASS] composite_print.stl: watertight, Euler 2, volume > 0, min z = 0, 100-200 mm wide 77886 tris, bbox 154.1 x 180.1 x 122.1 mm, 1807 cm3
  [PASS] person_0001_print.stl … person_0005_print.stl  (all PASS)
[selftest] ALL PASS
```

Shared topology is still 38,365 vertices / 76,073 faces; all six print exports still validate.

```
$ openspec validate export-composite-print-model --strict
Change 'export-composite-print-model' is valid          # exit 0
```

### Doc / handler hygiene (P01.4)

- `README.md`: the `composite_print.stl` row now says it is written by `tools/export_print.py` and
  that the viewer's **EXPORT FOR PRINT** downloads it without touching `out/`.
- `viewer/index.html`: the export handler reads the module state directly —
  `const selected = mode === 'cycle' ? (syncCycle(), cycleName) : null;` — instead of calling the
  `window.__facecast.cycle` test hook. The hook itself is unchanged (it remains the scripted test
  contract), and there are no styling or layout changes.
- `design.md`: the skirt-and-plate decision and the rim-projection risk now name the explicit rim
  self-intersection check in `solidify()` (before triangulation) instead of "validation", and a new
  Risks bullet records that skirt-wall vs face-surface intersection is not checked (out of scope:
  the BFM rim is the widest outline).

### Residual risk

- Only **proper** crossings are rejected (strict `< 0`). Exactly touching or collinear-overlapping
  rim edges remain with `_earclip()`'s existing degenerate / "not simple" errors; widening to `<= 0`
  would false-positive on collinear but disjoint edges.
- The O(n²) check is ~167k pair tests for the 579-gon (a few ms in numpy); it runs once per export.
- Skirt-wall vs face-surface intersection is unchecked by design (documented in `design.md`); the
  BFM rim is the widest outline, so measured face vertices stay inside the footprint.
- The absolute `_earclip()` epsilon remains deferred (see `patch.md`); changing it could alter
  already-verified byte-identical STL output.

## PATCH-02 — Untangle local rim folds in the base ring

**Status: RESOLVED (pending commit).** Base: `2ddcef7`. Scope: P02.1–P02.5 (P02.6, the manual Mac
re-export, and the commit are the orchestrator's/user's).

### Defect (regression from PATCH-01, Critical)

PATCH-01 rejected **every** proper crossing in the rim's top-down projection. Real scans have a
sub-millimetre *local* fold: at rim vertices 206 → 207 the rim runs almost vertically (Δz 0.43 mm
over 0.116 mm XY) and leans outward, so the projection swaps two neighbouring vertices and edges
205/207 cross. The 3D rim edges are 0.36 mm apart, so the surface is fine; only its shadow on the
base plane folds. On the real capture, `composite.obj`, `person_0001.obj` and `person_0003.obj`
were all rejected at that one spot; `person_0002.obj` (no fold) exported fine.

### Reproduction (before the fix)

Two new checks in `tools/test_printable.py`: a 579-gon ellipse with the real rim vertices 205–208
transplanted (fold), and a spike (rim vertex 100 pulled across the outline).

```
$ .venv/bin/python tools/test_printable.py          # exit 1
  [PASS] self-intersecting rim raises PrintExportError and writes nothing base polygon self-intersects (rim edges 0 and 2 cross)
  [FAIL] local rim fold is untangled in the base ring and exports base polygon self-intersects (rim edges 205 and 207 cross)
  [FAIL] non-local rim crossing raises PrintExportError and writes nothing base polygon self-intersects (rim edges 99 and 435 cross)
[test_printable] 17/19 checks passed
[test_printable] FAIL
```

Note the fold failure is byte-for-byte the message the user saw in the viewer on the real scan.

### Fix

- `facecast/printable.py`: `_rim_self_intersects()` (first hit only) replaced by
  - `FOLD_SPAN = 3`, `FOLD_MAX_MM = 1.0`, `FOLD_MAX_ITER = 50`;
  - `_rim_crossings(xy)` — **all** proper crossings `(i, j)`, `i < j`, over non-adjacent rim edges;
  - `_untangle_base_ring(xy)` — repeatedly relax the vertices between a local fold to their
    neighbours' midpoint (Jacobi, wrap-aware), returning `(Q, max_shift_mm)`. Non-local crossing
    (`> FOLD_SPAN` apart), non-untangling (`> FOLD_MAX_ITER` passes), or a shift above
    `FOLD_MAX_MM` raises `PrintExportError("base polygon self-intersects (...)")`. A fold-free rim
    returns an exact copy and `0.0`.
- `solidify()`: builds `base_xy, ring_shift = _untangle_base_ring(rim[:, :2])`; only the base ring's
  XY is replaced (`ring[:, :2] = base_xy`); `ring_shift_mm` is returned in `info`. Rim, face-surface
  vertices, wall/base face indexing, `_earclip()` (and its epsilon), `validate()`, `to_print_frame()`,
  `load_obj()` and `write_stl_binary()` are untouched. The comment now says the wall is vertical
  except at untangled local folds.

### Post-fix

```
$ .venv/bin/python tools/test_printable.py          # exit 0
  [PASS] self-intersecting rim raises PrintExportError and writes nothing base polygon self-intersects (rim edges 0 and 2 cross; untangling would move the base 13.04 mm > 1.0 mm)
  [PASS] local rim fold is untangled in the base ring and exports shift 0.303 mm, moved [206, 207], base -Z 577/577
  [PASS] non-local rim crossing raises PrintExportError and writes nothing base polygon self-intersects (rim edges 99 and 435 cross; not a local fold)
[test_printable] 19/19 checks passed
[test_printable] ALL PASS
```

The fold check additionally asserts, on the exported solid: Euler 2; `0 < ring_shift_mm <= 1`;
**only** base-ring vertices 206 and 207 moved; the face + rim XY is `np.array_equal` to
`to_print_frame(Vf)[:, :2]` (bit-for-bit); and all 577 base triangles face `-Z`. PATCH-01's
crossed-rim test still passes unchanged because every message starts with
`base polygon self-intersects (`.

### Full regression — selftest and byte-identity

Scratch (no `/tmp`): `/home/node/.local/share/opencode/facecast-batch/` —
`p02_repro.log`, `p02_postfix.log`, `p02_selftest_before.log`, `p02_selftest_after.log`,
`p02_before.sha`.

```
$ .venv/bin/python selftest.py                      # before the fix, exit 0
  [PASS] all meshes share one topology (overlay/averaging safe) {(38365, 38365, 76073)}
[selftest] ALL PASS

$ sha256sum selftest_run/print/*.stl > …/p02_before.sha     # baseline, recorded before the fix

$ .venv/bin/python selftest.py                      # after the fix, exit 0
  [PASS] all meshes share one topology (overlay/averaging safe) {(38365, 38365, 76073)}
  [PASS] composite_print.stl … person_0005_print.stl  (all six PASS)
[selftest] ALL PASS

$ sha256sum -c …/p02_before.sha                     # exit 0
selftest_run/print/composite_print.stl: OK
selftest_run/print/person_0001_print.stl: OK
selftest_run/print/person_0002_print.stl: OK
selftest_run/print/person_0003_print.stl: OK
selftest_run/print/person_0004_print.stl: OK
selftest_run/print/person_0005_print.stl: OK
```

The synthetic selftest fits have no folds, so `_untangle_base_ring()` returns an exact copy and
every STL is byte-identical (the six hashes above are unchanged):

```
d23285c307823c99133082ec126201fcd2211ee6696a9d0f7f051d2ee6749a04  composite_print.stl
8287ff8e64e53a6116957fa2d21ef19df82ad8ac17e7b699e020892bfff56eae  person_0001_print.stl
2a18deeb85c6cfa5e3404070b510b545c73d858fa0a014f679eef39b80b5cc35  person_0002_print.stl
84958c3859f1621979e61b1aa27e67af27911fc7e23acb6e4d882b6c5f880f0b  person_0003_print.stl
84274e9a997da6e4e3df40794cc106c0f32e305054909ce6c967e333aaf1d185  person_0004_print.stl
7af9fcdccfb782743ca62a85c45ef3e865ca47e6a598f53fa89e27a4bcba7aa2  person_0005_print.stl
```

Shared topology is still 38,365 vertices / 76,073 faces.

### Spec and design (P02.4)

- `openspec/changes/export-composite-print-model/specs/print-export/spec.md` **and**
  `openspec/specs/print-export/spec.md` — identical edits (verified by diffing the requirement
  section):
  - the extrusion clause now allows displacement of affected base-plane vertices within the plane
    by at most 1 mm for a local fold (crossing loop edges at most 3 edges apart), and states the
    outer loop itself SHALL NOT be moved;
  - the *Validation failure* example now reads "self-intersects other than as a local fold, or
    untangling a local fold would displace the base by more than 1 mm";
  - new *Scenario: Local rim fold is untangled*.
- `design.md`: the skirt-and-plate decision and the rim-projection risk now describe untangling
  local folds in the base ring; a new Risks bullet records that wall panels next to a fold still
  overlap by ~0.1 mm in the top fraction of a millimetre (below nozzle width; slicers merge layer
  outlines; `validate()` is combinatorial and does not check it).

```
$ openspec validate export-composite-print-model --strict
Change 'export-composite-print-model' is valid          # exit 0
```

### Residual risk

- **Touching / collinear rim edges** are still not rejected by the crossing test (strict `< 0`);
  they fall to `_earclip()`'s existing degenerate / "not simple" errors, as before.
- **Non-local crossings** are rejected (`not a local fold`), and local folds needing **more than
  1 mm** are rejected — both leave the output untouched (`export_print()` validates before writing).
- **Wall overlap at a fold**: the base ring is simple but the rim's own projection still crosses, so
  the two wall panels next to the fold overlap by ~0.1 mm within the top fraction of a millimetre of
  the wall. Far below nozzle width; slicers merge each layer's outlines. Documented in `design.md`.
- **Cost**: ~90 ms on a folded 579-gon (two crossing passes); a fold-free rim costs one pass
  (~50 ms), unchanged from PATCH-01.
- **Not verified here**: the manual re-export of `composite`, `person_0001`, `person_0003` from the
  real Mac capture (P02.6) — it needs the real `out/` and a slicer/browser session.
