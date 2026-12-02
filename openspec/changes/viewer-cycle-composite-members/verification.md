# Verification — `viewer-cycle-composite-members`

Change dir: `openspec/changes/viewer-cycle-composite-members`
Branch: `feat/multi-20261201-2336` (orchestrator commits; this agent did not commit)

## 1. Executive Summary & Environment

**Status: implementation complete and verified; 3.3 passed the orchestrator browser check. Only 3.4 (live camera) remains manual.**

- Date: 2026-12-02
- OS / kernel: Linux 5.15.0-1081-oracle
- Python: `.venv/bin/python` → Python 3.11.2 (repo venv; `.venv`/`vendor` are symlinks to the working environment and were not modified)
- Project test harness: `selftest.py` (end-to-end pipeline + audit). There is no pytest suite.
- Viewer logic harness: Node v22.23.2 running the **real** module extracted from `viewer/index.html`, with a stubbed `three`/DOM in a throw-away `.scratch/` dir (no new dependency, no commit; directory removed after the run).
- Orchestrator browser check: Node Playwright 1.63 from an existing system `node_modules` (no repo dependency) driving `/opt/google/chrome/chrome --no-sandbox`, against `viewer/serve.py` on port 8001. Screenshots plus scripted assertions in §5.7.
- Baseline reproduced: 5 people; composite `38,365` verts / `76,073` tris; `[selftest] ALL PASS`.

Files changed: `facecast/pipeline.py`, `viewer/index.html`, `selftest.py`, `README.md`, `openspec/changes/viewer-cycle-composite-members/{tasks.md,verification.md}`.
Nothing else was touched: `git status --short` lists these five modified files, the new `verification.md`, and only the pre-existing untracked `.venv` / `vendor` symlinks.

## 2. Requirement Adherence Audit Matrix

### `specs/mesh-export/spec.md`

| # | Requirement / Scenario | Verifying check | Status |
|---|---|---|---|
| M1 | **Requirement: Composite manifest entry lists its members** — `composite.members` ordered by ascending person ID, `composite.people == len(members)` | `selftest.py` audit: "composite.members lists its members", "…matches composite.people (len)", "…sorted by person ID (ascending)"; writer harness `check_members.py` (snapshot order 5,2,3 → `['person_0002','person_0005']`) | **PASS** |
| M1a | **Scenario: Only qualified people are listed** — 3 people, 2 qualify → exactly those 2, `people == 2`, third in `people` but not `members` | Writer harness `check_members.py`: pids 5 and 2 at `frames=5` are listed and sorted (`['person_0002','person_0005']`), pid 3 at `frames=1` (`composite_min_frames=5`, no multi-view geo) is excluded while still present in `people[]`. The selftest clip qualifies all 5 people, so exclusion is proven by the synthetic writer check, not by the clip. | **PASS** |
| M1b | **Scenario: Members and composite mesh are consistent** — members describe exactly the people averaged into the `composite.obj` of the same save | `_write()` writes `composite.obj` (`ex.write(cfg.out_dir, "composite", …)`) before `write_manifest(...)` in the same call; `comp_names.append(name)` is inside the very branch that does `comp_V.append(s["V"])`; selftest run shows all 5 listed names == the 5 exported people contributing. Order of writes reviewed in the diff (no reordering). | **PASS (audit)** |
| M1c | **Scenario: No composite yet** — no qualifier → `composite: null`, no `members` list | Writer harness `check_null.py`: one person at `frames=1` → `composite is None`, and `"members"` absent from the whole manifest JSON. Code path: `composite` stays `None` because `members` is only built inside `if comp_V:`. | **PASS** |

### `specs/live-viewer-session/spec.md`

| # | Requirement / Scenario | Verifying check (headless viewer harness on the real `index.html` module) | Status |
|---|---|---|---|
| V1 | **Requirement: Cycle display mode through composite members** — key `5`, one mesh at full opacity, ring `[...members,'composite']`, `←/→` + `[/]` step with wraparound, others hidden | `main`: `ring()` = `['person_0001','person_0003','composite']`; `step(1)` ×3 wraps to `person_0001`; `step(-1)` wraps to `composite`; arrow and bracket keys produce the same sequence | **PASS** |
| V1a | **Scenario: Stepping through members** — `p1 → → p3 → → composite → → p1` | `main`: asserted exactly (both directions) | **PASS** |
| V1b | **Scenario: Non-members are excluded** — `person_0002` in `people`, not in `members`, never shown | `main`: `items.get('person_0002').mesh.visible === false` in cycle mode; orchestrator browser run with a reduced members list never selected or showed the non-member (see §5.7) | **PASS** |
| V1c | **Scenario: Plaster toggle applies** — `P` switches material without changing selection | `main`: after `press('p')` selection is unchanged and material is `MeshStandardMaterial`; second `p` restores `MeshBasicMaterial` | **PASS** |
| V2 | **Requirement: Cycle selection is stable across live updates** — tracked by name; removed → clamped former index | `main`: selection stays across a version bump, and after members shrink (index 0 removed) selection becomes the new entry at index 0 | **PASS** |
| V2a | **Scenario: Selected member gets a new version** — swapped in place, stays selected | `main`: `person_0003` v1 → v2 with a manifest poll; `selected()` stays `person_0003`, mesh still visible, `items.version === 2` | **PASS** |
| V2b | **Scenario: Selected member is merged away** — index 1 removed → whatever is now at index 1 | `main`: at ring index 0 (`person_0001`), new ring `['person_0002','person_0003','composite']` → `selected() === 'person_0002'` (clamped former index 0). Second case: `composite` at former index 2, ring shrinks to `['person_0001','composite']` → `composite` retained (clamp to last). | **PASS** |
| V2c | **Scenario: Composite disappears** — `composite: null` → no mesh, HUD "no composite yet" | `main`: after the manifest goes `composite: null`, `ring() === []`, `selected() === null`, HUD matches `/no composite yet/`, every loaded mesh `visible === false` | **PASS** |
| V3 | **Requirement: Cycle auto-advance and HUD** — `A` toggle, `?cycle=<seconds>` starts in cycle mode with auto on, default 3 s, manual step resets timer, HUD name/position/views/rms | `param2`, `param-empty`, `auto-fast`, `reset` cases (see §6) | **PASS** |
| V3a | **Scenario: Unattended display loop** — `/?cycle=4` advances every 4 s indefinitely | `?cycle=0.25` advanced within 2 s (`auto-fast`); `?cycle=2` and `?cycle=` (default 3 s) start in cycle mode with auto on. Interval parsing is exercised at 0.25/0.6/2/3 s; the 4 s case is the same code path. Timer rescheduling is unbounded (`poll` re-arms, `step` re-arms `resetCycleTimer`). | **PASS** |
| V3b | **Scenario: HUD content** — name, `i/n`, `views`, `landmark_rms_px` | `main`: HUD matched `facecast · cycle <b>person_0003</b> (<b>2/3</b>) · views <b>3</b> · rms <b>4.4px</b>` plus ` · ghost` when toggled | **PASS** |

Viewer API contract consumed by the next change: `window.__facecast.cycle = { ring(), selected(), step(d) }`, alongside the untouched existing `items`, `setMode`, `ready`.

## 3. Resolved Assumptions & Empirical Proof

| Assumption | Resolution / proof |
|---|---|
| Ring is built from the manifest, never inferred in the viewer | `ring()` reads `manifest.composite.members` only. No reference to `people[].frames` or config in `index.html`. |
| `ring()` on `composite: null` | Task 2.2 wording ("`members ?? []` plus `'composite'`") would yield `['composite']`; the spec's *Composite disappears* scenario requires an empty ring, so `ring()` returns `[]` when `manifest.composite` is null. Empirically `ring() === []`, `selected() === null`, HUD `no composite yet`. |
| Membership is writer-owned, local, lock-free | `comp_names = []` sits next to `comp_V`; appended in the same `if` branch; `_write()` runs only on the writer thread. No shared state, no locks, no new imports. |
| Sort is explicit | `members = sorted(comp_names, key=lambda n: int(n.split("_")[-1]))`; snapshot order 5,2,3 produced `['person_0002','person_0005']`. |
| Additive manifest only | Pre/post diff of `selftest_run/out/manifest.json`: added `['members']`, removed `[]`; top-level keys and `people[].id` unchanged. |
| OBJ export untouched / counts preserved | `selftest_run/out/composite.obj`: **38,365 `v` / 76,073 `f`**, identical to the baseline (the earlier failing-first run produced `(38365, 38365, 76073)` for the shared topology check). Boundary-loop count was not re-measured here; it is not used by this change (it is a Change-2 input). |
| Real member list observed | `['person_0001','person_0002','person_0003','person_0004','person_0005']`, `composite.people == 5`. |
| `composite.obj` is written before `manifest.json` | Unchanged order inside `_write()`: `ex.write(... "composite" ...)` then `write_manifest(...)`. |
| Ghost reuses `makeMaterial()`'s polygonOffset material | `layout()` only toggles `visible`/`opacity`/`transparent`/`depthWrite`; no new shader or material type. The composite material already carries `polygonOffset*` when generated by `makeMaterial(tex, true)`. |
| Cycling never fetches/reloads | `step()` only mutates `cycleName`/`cycleIndex`, then `layout()`+`hud()`. Loading is still driven exclusively by `poll()` version diffs. |
| No `controls.listenToKeyEvents()` | Not present in the file (`grep`); arrows are bound on raw `e.key` in the global `keydown` listener. |
| Mode keys 1–4 and P/R/+/-/F preserved | `main` presses `1` (stack shows everyone), `5` (back to cycle), `p` twice; the handler body for `r`, `+`, `-`, `f` is unchanged. |

## 4. Nomenclature & Code Symbol Audit

| Glossary / spec term | Code symbol | Location |
|---|---|---|
| composite members | `members` (manifest key) | `facecast/pipeline.py` composite dict |
| composite member count | `composite.people` == `len(members)` | same dict entry |
| writer-local member names | `comp_names` | `facecast/pipeline.py::_write()` |
| cycle ring | `ring()` → `[...composite.members, 'composite']` | `viewer/index.html` |
| selected entry | `cycleName` / `cycleIndex` | `viewer/index.html` |
| ghost toggle | `cycleGhost` | `viewer/index.html` |
| auto-advance | `cycleAuto`, `cycleTimer`, `cycleInterval` from `?cycle=` | `viewer/index.html` |
| step | `step(delta)` | `viewer/index.html` |
| selection reconcile | `syncCycle()` (name first, clamped former index) | `viewer/index.html` |
| scripted contract | `window.__facecast.cycle = { ring, selected, step }` | `viewer/index.html` L304-306 |

No identifier from the specs is missing or renamed.

## 5. Verbatim Execution Logs

### 5.1 Failing-first (task 3.1, before any implementation)

Command: `.venv/bin/python selftest.py` → **exit 1**

```
[selftest] audit:
  [PASS] 5 distinct people (A re-identified, not duplicated) got 5: [1, 2, 3, 4, 5]
  [PASS] composite written 
  [FAIL] composite.members lists its members None
  [FAIL] composite.members matches composite.people (len) members=None people=5
  [FAIL] every composite member is an exported person unknown=[] people=['person_0001', 'person_0002', 'person_0003', 'person_0004', 'person_0005']
  [FAIL] composite.members sorted by person ID (ascending) []
...
[selftest] FAIL
```

Only the four new checks failed; every pre-existing check passed (baseline intact).

### 5.2 Writer narrow checks (tasks 1.1–1.3)

`check_members.py` (snapshot order 5, 2, 3; `composite_min_frames=5`):

```
people    = ['person_0005', 'person_0002', 'person_0003']
composite = {'name': 'composite', 'obj': 'composite.obj', 'texture': 'composite.png', 'people': 2, 'members': ['person_0002', 'person_0005'], 'version': 1796187788991}
OK: members sorted by ID, unqualified person excluded, people == len(members)
```

`check_null.py` (one person, not qualified):

```
people    = ['person_0001']
composite = None
OK: composite is null and carries no members key
```

### 5.3 Viewer headless contract checks (real `viewer/index.html` module)

```
PASS main: ring/step/wrap/ghost/plaster/hud/reconcile/composite-null
PASS param2: started in cycle mode, auto interval parsed            (?cycle=2  → HUD " · auto 2s")
PASS param-empty: started in cycle mode, auto interval parsed       (?cycle=    → HUD " · auto 3s")
PASS auto-fast: advanced to person_0003                             (?cycle=0.25)
PASS reset: manual step restarted the auto timer                    (?cycle=0.6, step at 0.4 s, no tick by 0.85 s, tick by ~1.0 s)
ALL HARNESS CASES EXIT 0
```

### 5.4 Viewer served over HTTP (not a browser check)

```
--- index.html     status=200   ([5] cycle present, cycleName occurs 15×)
--- manifest.json  status=200   (served from selftest_run/out)
```

### 5.5 Final selftest (task 3.2)

Command: `.venv/bin/python selftest.py` → **exit 0**

```
  [PASS] composite written 
  [PASS] composite.members lists its members ['person_0001', 'person_0002', 'person_0003', 'person_0004', 'person_0005']
  [PASS] composite.members matches composite.people (len) members=5 people=5
  [PASS] every composite member is an exported person unknown=[] people=[...]
  [PASS] composite.members sorted by person ID (ascending) [1, 2, 3, 4, 5]
  [PASS] all meshes share one topology (overlay/averaging safe) {(38365, 38365, 76073)}
  ...
[selftest] ALL PASS
```

### 5.6 Manifest data-preservation diff (pre-change run vs final run)

```
people names identical: True
old composite keys: ['name', 'obj', 'people', 'texture', 'version']
new composite keys: ['members', 'name', 'obj', 'people', 'texture', 'version']
added keys: ['members']
removed keys: []
people ids unchanged: True
composite.obj: 38365 v / 76073 f
```

### 5.7 Orchestrator browser check (task 3.3)

Real Chromium via Node Playwright 1.63, `viewer/serve.py --out selftest_run/out` on port 8001 (8000 was occupied by another service), viewport 1280x720. Exit 0:

```
[PASS] ring = members + composite :: ["person_0001","person_0002","person_0003","person_0004","person_0005","composite"]
[PASS] ?cycle=2 starts in cycle mode with auto :: facecast · cycle person_0001 (1/6) · views 3 · rms 4.629px · auto 2s
[PASS] all six meshes resident :: ready=6
[PASS] A toggles auto off
[PASS] API step(1) forward / API step(-1) backward
[PASS] ArrowRight / ArrowLeft / ] / [ step correctly
[PASS] wrap backward from first -> composite
[PASS] wrap forward from composite -> first
[PASS] only selected mesh visible (no ghost)
[PASS] G shows composite ghost behind member :: vis=["composite","person_0001"]
[PASS] P -> plaster material, selection unchanged; P again -> textured
[PASS] HUD has name, position i/n, views, rms
[PASS] ?cycle=2 auto-advances within 2.6s :: person_0001 -> person_0002
[PASS] key 1 leaves cycle; key 5 returns to cycle, keeps selection
[PASS] no console/page errors
ALL BROWSER CHECKS PASS
```

A second run against a copied `out` with `composite.members` reduced to four names confirmed the non-member is never selected or visible in cycle mode (but is still visible in stack mode). The same run confirmed `composite: null` gives `ring() === []`, `selected() === null`, HUD `no composite yet`, and no visible mesh; restoring the manifest recovers the five-entry ring and selects the first member.

Screenshots inspected: `cycle-ghost.png` (selected member face-up, HUD `facecast · cycle person_0001 (1/6) · views 3 · rms 4.629px · ghost`, legend with `[5] cycle [←/→] step [A] auto [G] ghost`) and `stack.png` (stack mode unchanged).

## 6. Pending Manual Review

| Task | Why it is pending | What the human must do |
|---|---|---|
| **3.4** Live ring membership | Needs a live camera and a real merge event. | With the scanner running, confirm a newly qualifying person joins the ring and a merged person drops out without the selection jumping. |

Task 3.3 is no longer pending: the orchestrator browser check in §5.7 passed against real Chromium, and `cycle-ghost.png` / `stack.png` were inspected. HUD and legend layout match the existing monochrome tokens.

## 7. Quick Re-Verification

```bash
# full pipeline + the new manifest audit (≈3 min, must print "[selftest] ALL PASS" and exit 0)
.venv/bin/python selftest.py; echo "exit=$?"

# the exact additive-key proof
.venv/bin/python -c "import json;m=json.load(open('selftest_run/out/manifest.json'));c=m['composite'];print(c['members'], c['people'], len(c['members']))"
# → ['person_0001', 'person_0002', 'person_0003', 'person_0004', 'person_0005'] 5 5
```
