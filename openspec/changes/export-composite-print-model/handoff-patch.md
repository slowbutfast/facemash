# Surgical Patch Handoff: OpenSpec Change 'export-composite-print-model' [PATCH-01]

Work in this worktree on branch `feat/multi-20261201-2336` (PR #1). Base commit: `907d978`.
Python: `.venv/bin/python` (run every command from the repo root).

## 1. Executive Objective & Diagnostic Feedback
- **Change Name**: export-composite-print-model
- **Patch ID**: PATCH-01
- **Objective**: Make `solidify()` reject a self-intersecting outer rim with `PrintExportError` before any base geometry is built, as the print-export spec already requires, and add the regression case. Also make three small doc/hygiene fixes.
- **Feedback & Diagnostic Trace**:
  ```
  Reproduced at 907d978 with rim (0,0),(10,0),(10,10),(4,-3),(0,10), whose edges cross:
  earclip OK on self-intersecting polygon: [[4, 0, 1], [4, 1, 2], [2, 3, 4]]
  validate passed: {'faces': 18, 'verts': 11, 'edges': 27, 'boundary_edges': 0,
                    'nonmanifold_edges': 0, 'euler': 2, 'volume_mm3': 198.33}

  Review: "solidify() sends the projected outer rim to _earclip() without first checking
  intersections between non-adjacent edges ... That conflicts with the print-export validation
  scenario, which names a self-intersecting rim as a failure case that must leave the output
  untouched. Add a rim segment-intersection check before triangulation and a regression case
  that confirms the existing output file remains unchanged on failure."
  ```
- **Root Cause Analysis**: `_earclip()` only checks whether a candidate ear contains another remaining *vertex*; it never checks for edge crossings, so it can triangulate a self-intersecting polygon. `validate()` checks connectivity (edge use counts, directed-edge uniqueness, Euler characteristic) and the sign of the volume. A cap built on a crossed polygon is still a closed, oriented 2-manifold with positive net volume, so it passes. The spec's *Validation failure* scenario and `design.md` L32/L54 assume this case is caught, but no code checks it.

## 2. Strict Target Context Map
| File Path (relative to repo root) | Target Lines | Modification Summary |
|---|---|---|
| `facecast/printable.py` | insert after `_earclip` (ends ~L176), before `# ---- solid` header | New helper `_rim_self_intersects(xy) -> None \| (i, j)`: vectorized proper-crossing test over all non-adjacent rim edge pairs (sketch below). |
| `facecast/printable.py` | `solidify()` L213–215 (after `rim = P[outer]`, before `z_rim_min`) | Call the helper on `rim[:, :2]`; on a hit, `raise PrintExportError(f"base polygon self-intersects (rim edges {i} and {j} cross)")`. Nothing else in `solidify()` changes. |
| `tools/test_printable.py` | insert before L168 (`print(f"[test_printable] {sum(checks)}...`) | New crossed-rim regression block (sketch below): `export_print` raises with `"self-intersect"` in the message and the sentinel output file is byte-identical afterwards. |
| `README.md` | L46 | Row text → `watertight print solid of the composite (written by tools/export_print.py; the viewer's EXPORT FOR PRINT downloads it without touching out/; see **Print**)` |
| `viewer/index.html` | L283–284 | Replace the two lines with `const selected = mode === 'cycle' ? (syncCycle(), cycleName) : null;`. Leave the `window.__facecast.cycle` hook as is; it stays the scripted test contract. |
| `openspec/changes/export-composite-print-model/design.md` | L32, L54 | Reword "caught by validation" → "rejected by an explicit rim self-intersection check in `solidify()` before triangulation". Append one Risks bullet: skirt-wall vs face-surface intersection (a face vertex outside the rim's XY footprint or below `z_base`) is not checked; out of scope because the BFM rim is the widest outline. |
| `openspec/changes/export-composite-print-model/verification.md` | append section | `## PATCH-01` record: repro failure output, post-fix output, regression results. |
| `openspec/changes/export-composite-print-model/patch.md` | PATCH-01 `Status` | `PENDING` → `RESOLVED (<commit sha>)`. |
| `openspec/changes/export-composite-print-model/tasks.md` | `## Patch 01` group | Tick P01.1–P01.5. |

### Helper sketch (already checked: catches the repro at edges (0, 2), passes a 579-gon ellipse, ~50 ms)
```python
def _rim_self_intersects(xy):
    """First pair of non-adjacent rim edges that properly cross in XY, else None."""
    P = np.asarray(xy, dtype=np.float64)[:, :2]
    n = len(P)
    if n < 4:
        return None
    A, B = P, np.roll(P, -1, axis=0)                     # edge k: A[k] -> B[k]
    i, j = np.triu_indices(n, k=2)                       # skip identical and adjacent pairs
    keep = ~((i == 0) & (j == n - 1))                    # edge 0 and edge n-1 share a vertex
    i, j = i[keep], j[keep]

    def orient(p, q, r):
        return (q[:, 0] - p[:, 0]) * (r[:, 1] - p[:, 1]) - (q[:, 1] - p[:, 1]) * (r[:, 0] - p[:, 0])

    o1 = orient(A[i], B[i], A[j]); o2 = orient(A[i], B[i], B[j])
    o3 = orient(A[j], B[j], A[i]); o4 = orient(A[j], B[j], B[i])
    hit = np.flatnonzero((o1 * o2 < 0) & (o3 * o4 < 0))
    return None if not len(hit) else (int(i[hit[0]]), int(j[hit[0]]))
```
The test catches only proper crossings (strict `< 0`). Touching or collinear degenerate cases stay with `_earclip()`'s existing degenerate/not-simple errors. Do not widen it to `<= 0`, because collinear but disjoint edges would then be false positives.

### Regression block sketch (`tools/test_printable.py`)
```python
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
```

## 3. Blast Radius & Invariant Guardrails
- **STRICT BLAST RADIUS**: Modify ONLY the files and lines in the Target Context Map.
- **FORBIDDEN**:
  - Do NOT touch `_earclip()`, its `1e-9` epsilon, `validate()`, `to_print_frame()`, the wall/cap construction, or `write_stl_binary()`. The scale-relative epsilon is **deferred** (see patch.md), because changing it could alter triangulations that were already verified byte-for-byte.
  - Do NOT change any spec under `openspec/specs/` or `openspec/changes/*/specs/`. The spec already requires this behaviour; this patch brings the code in line with it.
  - Do NOT refactor surrounding working code or the cycle-mode logic in `viewer/index.html`.
  - Do NOT modify existing passing checks in `tools/test_printable.py` or `selftest.py`.
  - Do NOT modify `.env` or credential files. Never stage `out/`, `state/`, `cache/`, `selftest_run/`, or `*.stl`.
  - No new dependencies (numpy only).
- **INVARIANTS TO PRESERVE**:
  - All 16 existing `tools/test_printable.py` checks pass (the total becomes 17).
  - `selftest.py` is ALL PASS: composite + 5 people still export, the 579-gon rim does not trip the new check, and shared topology stays 38,365 v / 76,073 f.
  - STL bytes for real meshes are unchanged. The new check only rejects and never alters geometry.
  - `export_print()` still validates before writing; on any failure the existing output file is untouched.

## 4. Visual & UI Impact
- `viewer/index.html`: a logic-only change to how the export handler reads the cycle selection. It exports the same name as before (the cycle selection in cycle mode, else `composite`). **No styling, layout, or button changes.**
- Everything else: non-visual.

## 5. Reproduction & Verification Protocol
1. **Reproduce first**: add the regression block, then run `.venv/bin/python tools/test_printable.py`. Expect exactly one FAIL, `self-intersecting rim raises PrintExportError and writes nothing ... no error`, with `16/17 checks passed` and exit code 1.
2. **Apply the minimal fix**: add the helper and the `solidify()` call.
3. **Verify the fix**: re-run `.venv/bin/python tools/test_printable.py` and expect `17/17 checks passed`, `ALL PASS`, exit code 0.
4. **Full regression suite**:
   - `.venv/bin/python selftest.py` → `ALL PASS`, exit 0 (includes the per-mesh print export checks).
   - `.venv/bin/python tools/export_print.py --config <selftest config or default> --name composite -o /tmp/p01_composite.stl` against the selftest output. It succeeds, and its bytes must match an STL produced at `907d978` (`git stash`/`git worktree` comparison or a `sha256sum` recorded before the fix).
   - `openspec validate export-composite-print-model --strict` → valid.

## 6. Surgical Patch Checklist
- [ ] P01.1 Add the regression block, run `.venv/bin/python tools/test_printable.py`, and confirm the single expected FAIL (16/17).
- [ ] P01.2 Add `_rim_self_intersects()` and the `solidify()` call in `facecast/printable.py`.
- [ ] P01.3 Re-run `.venv/bin/python tools/test_printable.py` and confirm 17/17 PASS. Run `.venv/bin/python selftest.py` (ALL PASS), confirm composite STL bytes are unchanged vs `907d978`, and run `openspec validate export-composite-print-model --strict`.
- [ ] P01.4 Apply the README L46, `viewer/index.html` L283–284, and `design.md` L32/L54 (+ one Risks bullet) edits.
- [ ] P01.5 Append the `## PATCH-01` record to `verification.md`, set PATCH-01 to `RESOLVED (<sha>)` in `patch.md`, and tick P01.1–P01.5 in `tasks.md`.
- [ ] P01.6 Commit on `feat/multi-20261201-2336` as `fix(export-composite-print-model): PATCH-01 reject self-intersecting print rims`, with the author email set to `107519369+slowbutfast@users.noreply.github.com` (`git config user.email` in this worktree first; the private address is rejected with GH007). Stage only the mapped files plus `patch.md` / `handoff-patch.md`. Then `git push` to update PR #1.
