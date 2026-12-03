# Surgical Patch Handoff: OpenSpec Change 'export-composite-print-model' [PATCH-02]

Work in this worktree on branch `feat/multi-20261201-2336` (PR #1). Base commit: `2ddcef7`.
Python: `.venv/bin/python` (run every command from the repo root).
(PATCH-01's handoff is in git history at `24997f3`; this file replaces it.)

## 1. Executive Objective & Diagnostic Feedback
- **Change Name**: export-composite-print-model
- **Patch ID**: PATCH-02
- **Objective**: Make real scans printable again. Build the base ring from an untangled copy of the rim's XY, so that a sub-millimetre local fold in the rim's top-down projection no longer fails the export. Keep rejecting non-local or large self-intersections, and keep every face and rim vertex bit-for-bit.
- **Feedback & Diagnostic Trace**:
  ```
  Viewer (real camera scan): Print export failed: print export failed:
      base polygon self-intersects (rim edges 205 and 207 cross)

  Diagnostic on the real out/ (mm, print frame):
  composite.obj / person_0001.obj: 1 crossing [(205, 207)]
     205    64.010  -23.777    7.031
     206    64.131  -23.302    6.895
     207    64.107  -23.416    7.324
     208    64.187  -22.975    7.150
  person_0002.obj: 0 crossings -> exports: 77886 tris, bbox 154.8 x 180.6 x 129.0 mm, 1959.7 cm3
  person_0003.obj: 1 crossing [(205, 207)]
     205    64.593  -22.669    8.365
     206    64.722  -22.163    8.260
     207    64.706  -22.246    8.721
     208    64.803  -21.732    8.622
  ```
- **Root Cause Analysis**: The skirt drops each rim vertex straight down, so the base polygon is exactly the rim's XY projection. At rim vertices 206 → 207 the rim runs almost vertically (Δz 0.43 mm over 0.116 mm XY) and leans outward by ~0.1 mm, so their projections swap order and edges 205/207 cross. The crossing loop is ~0.00011 mm². The 3D rim edges are 0.36 mm apart, so the surface itself is fine. PATCH-01's `_rim_self_intersects()` treats every crossing as fatal, so 3 of 4 real meshes cannot be exported. The synthetic `selftest` fits never fold there, which is why no automated check caught it.

## 2. Strict Target Context Map
| File Path (relative to repo root) | Target Lines | Modification Summary |
|---|---|---|
| `facecast/printable.py` | L179–196 (`_rim_self_intersects`) | **Replace** with the three constants plus `_rim_crossings(xy)` and `_untangle_base_ring(xy)` below. `_rim_self_intersects` has no other callers (`grep -rn _rim_self_intersects` → only L179 and L235). |
| `facecast/printable.py` | L235–237 in `solidify()` | Replace the three `hit = …` / `raise` lines with `base_xy, ring_shift = _untangle_base_ring(rim[:, :2])`. |
| `facecast/printable.py` | L241–242 in `solidify()` | Between `ring = rim.copy()` and `ring[:, 2] = z_base`, insert `ring[:, :2] = base_xy`. |
| `facecast/printable.py` | L262–263 (`info = dict(...)`) | Add `ring_shift_mm=ring_shift` to the dict. Nothing else in `solidify()` changes. |
| `facecast/printable.py` | L233 comment | `# outer rim: vertical wall …` → `# outer rim: wall down to the base plane (vertical except at untangled local folds), then the base cap`. |
| `tools/test_printable.py` | insert before L186 (`print(f"[test_printable] {sum(checks)}…`) | The PATCH-02 block below (2 new checks → 19 total). No new imports needed: `math`, `np`, `load_obj`, `solidify`, `validate`, `export_print`, `write_obj`, `BASE_MM` are already in scope. Add `to_print_frame` to the existing `from facecast.printable import (...)` list. |
| `openspec/changes/export-composite-print-model/specs/print-export/spec.md` | L4, L10–12 | Spec text below (requirement clause + *Validation failure* wording + new scenario). |
| `openspec/specs/print-export/spec.md` | L10, L16–18 | The **same** edits. This main spec was already synced from the delta, and the two must stay identical. |
| `openspec/changes/export-composite-print-model/design.md` | L32, L54, L55 | Wording below. |
| `openspec/changes/export-composite-print-model/verification.md` | append | `## PATCH-02` record: repro output, post-fix output, regression results, byte-identity hashes. |
| `openspec/changes/export-composite-print-model/patch.md` | PATCH-02 `Status` | `PENDING` → `RESOLVED (<commit sha>)`. |
| `openspec/changes/export-composite-print-model/tasks.md` | `## Patch 02` group | Tick P02.1–P02.5. **Leave P02.6 unticked**: it is a manual re-export on the user's real scan. |

### `facecast/printable.py`: replacement for L179–196 (prototyped; use verbatim)
```python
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
```
Every rejection message starts with `base polygon self-intersects (`. The PATCH-01 test asserts `"self-intersect" in str(e)`, so it keeps passing unchanged.

Prototype results (scratch copy of `printable.py` at `2ddcef7` with exactly these edits):
- Both reported folds transplanted unscaled into a 579-gon: shift **0.303 / 0.304 mm**, only ring vertices **206, 207** move, Euler 2, base polygon simple, face XY bit-identical.
- PATCH-01 crossed rim: still rejected, `… untangling would move the base 13.04 mm > 1.0 mm)`.
- Spike (rim vertex 100 pulled across the outline): rejected, `… rim edges 99 and 435 cross; not a local fold)`.
- Fold-free hemisphere from `test_printable.py`: STL sha256 identical before and after.
- ~90 ms on a folded 579-gon (two crossing passes). A fold-free rim costs one pass (~50 ms), the same as PATCH-01.

### `tools/test_printable.py`: block to insert before L186 (prototyped: 0/2 at `2ddcef7`, 2/2 with the fix)
```python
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
```
"All base triangles face −Z" is checked independently of `_rim_crossings`. It is the property that the pre-PATCH-01 flipped sliver violated.

### Spec edits (apply identically to the delta spec and to `openspec/specs/print-export/spec.md`)
1. In *Requirement: Watertight solid from a shared-topology face mesh*, replace
   `extruding the outer boundary loop vertically down to a flat base plane, and triangulating that base.`
   with
   `extruding the outer boundary loop down to a flat base plane, and triangulating that base. The extrusion SHALL be vertical, except that where the outer loop's projection onto the base plane has a local fold (two crossing loop edges at most 3 edges apart), the affected base-plane vertices MAY be displaced within the base plane by at most 1 mm to make the base polygon simple; the outer loop itself SHALL NOT be moved.`
2. In *Scenario: Validation failure*, replace `(e.g. the rim projected onto the base plane self-intersects)` with `(e.g. the rim projected onto the base plane self-intersects other than as a local fold, or untangling a local fold would displace the base by more than 1 mm)`.
3. Add after *Scenario: Validation failure*:
   ```
   #### Scenario: Local rim fold is untangled
   - **WHEN** the outer rim of a real scan runs near-vertically and leans outward so that its projection onto the base plane swaps two neighbouring vertices (a local fold)
   - **THEN** export succeeds with an oriented closed 2-manifold, the face-surface and rim vertices are unchanged, only the affected base-plane vertices move (by at most 1 mm), and every base triangle faces `-Z`
   ```
Then run `openspec validate export-composite-print-model --strict`.

### `design.md` wording
- **L32**: replace `… is rejected by an explicit rim self-intersection check in \`solidify()\` before any base geometry is triangulated, so it fails loudly with \`PrintExportError\` instead of writing a crossed base; because topology is fixed and the BFM mask outline viewed from above is close to convex, it shouldn't trigger in practice.` with `… is handled in \`solidify()\` before any base geometry is triangulated: local folds (a near-vertical, outward-leaning rim segment whose neighbouring vertices swap order when projected; observed on real scans at rim vertices 205–208, ~0.1 mm) are untangled by relaxing only the base-ring vertices (≤ 1 mm); any other crossing fails loudly with \`PrintExportError\` instead of writing a crossed base.`
- **L54**: replace the risk text after `→` with `local folds are untangled in the base ring (rim and face untouched, ≤ 1 mm shift); non-local crossings or folds needing more than 1 mm fail loudly with 422/non-zero exit and no corrupt file.`
- **After L55**, add: `- [Wall overlap at an untangled fold] → the base ring is simple, but the rim's own projection still crosses, so the two wall panels next to the fold overlap by ~0.1 mm within the top fraction of a millimetre of the wall. Far below nozzle width; slicers merge each layer's outlines. Not checked by \`validate()\`, which is combinatorial.`

## 3. Blast Radius & Invariant Guardrails
- **STRICT BLAST RADIUS**: Modify ONLY the files and lines in the Target Context Map.
- **FORBIDDEN**:
  - Do NOT touch `_earclip()` or its `1e-9` epsilon, `validate()`, `to_print_frame()`, `load_obj()`, the inner-loop caps, the wall/base face index construction, or `write_stl_binary()`.
  - Do NOT move any rim or face-surface vertex. Only `ring[:, :2]` may differ from `rim[:, :2]`.
  - Do NOT add config keys. `FOLD_SPAN` / `FOLD_MAX_MM` / `FOLD_MAX_ITER` are module constants.
  - Do NOT modify existing passing checks in `tools/test_printable.py` (including PATCH-01's crossed-rim check) or `selftest.py`.
  - Do NOT touch the viewer, `serve.py`, the CLI, README, or the other change (`viewer-cycle-composite-members`).
  - Do NOT modify `.env` or credential files. Never stage `out/`, `state/`, `cache/`, `selftest_run/`, or `*.stl`.
  - No new dependencies (numpy only).
- **INVARIANTS TO PRESERVE**:
  - All 17 existing `tools/test_printable.py` checks pass (the total becomes 19).
  - `selftest.py` is ALL PASS: composite + 5 people export, topology stays 38,365 v / 76,073 f.
  - **Byte-identity on fold-free meshes**: every selftest print STL has the same sha256 before and after the fix. The selftest fits have no folds, so `_untangle_base_ring` returns an exact copy.
  - On any rejection, `export_print()` still raises before writing; the existing output file is untouched.

## 4. Visual & UI Impact
- Status: Non-visual patch. No styling or layout modifications permitted. The viewer's existing 422 → alert path is unchanged; real scans with a local fold simply stop hitting it.

## 5. Reproduction & Verification Protocol
1. **Reproduce first**: insert the test block, add `to_print_frame` to the import list, and run `.venv/bin/python tools/test_printable.py`. Expect **17/19** with exactly two FAILs:
   - `local rim fold is untangled … base polygon self-intersects (rim edges 205 and 207 cross)`. This is the same message the user saw on the real scan.
   - `non-local rim crossing raises … base polygon self-intersects (rim edges 99 and 435 cross)` (still rejected, but without the `not a local fold` wording).
2. **Record the baseline hashes** before touching `printable.py`. After `.venv/bin/python selftest.py`, run `sha256sum selftest_run/print/*.stl > /tmp/p02_before.sha`.
3. **Apply the minimal fix** in `facecast/printable.py`.
4. **Verify the fix**: `.venv/bin/python tools/test_printable.py` → **19/19**, `ALL PASS`, exit 0. The fold check should report `shift 0.303 mm, moved [206, 207], base -Z 577/577`.
5. **Full regression suite**:
   - `.venv/bin/python selftest.py` → `ALL PASS`, exit 0.
   - `sha256sum -c /tmp/p02_before.sha` → every selftest print STL `OK` (byte-identical).
   - Apply the spec edits, then `openspec validate export-composite-print-model --strict` → valid.

## 6. Surgical Patch Checklist
- [ ] P02.1 Insert the test block plus the `to_print_frame` import, run `.venv/bin/python tools/test_printable.py`, and confirm 17/19 with the two expected FAILs.
- [ ] P02.2 Run `.venv/bin/python selftest.py` and save `sha256sum selftest_run/print/*.stl` as the baseline. Then replace L179–196 and edit `solidify()` L233, L235–237, L241–242, L262–263 in `facecast/printable.py`.
- [ ] P02.3 Re-run `.venv/bin/python tools/test_printable.py` (19/19 PASS), `.venv/bin/python selftest.py` (ALL PASS), and `sha256sum -c` against the baseline (all OK).
- [ ] P02.4 Apply the spec edits to both spec files and the `design.md` wording, then run `openspec validate export-composite-print-model --strict`.
- [ ] P02.5 Append the `## PATCH-02` record to `verification.md`, set PATCH-02 to `RESOLVED (<sha>)` in `patch.md`, and tick P02.1–P02.5 in `tasks.md` (leave P02.6 for the user).
- [ ] P02.6-commit: commit on `feat/multi-20261201-2336` as `fix(export-composite-print-model): PATCH-02 untangle local rim folds in the print base`. The author email must be `107519369+slowbutfast@users.noreply.github.com` (check `git config user.email` in this worktree). Stage only the mapped files plus `patch.md` / `handoff-patch.md` / `tasks.md`, then `git push` to update PR #1. Record the SHA in `patch.md` in the same commit if possible. If not, use a follow-up docs commit as in PATCH-01.
