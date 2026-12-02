## Context

`_write()` in `facecast/pipeline.py` already decides composite membership inline: for each snapshot entry it checks `frames >= composite_min_frames or geo.views >= 3` and appends `s["V"]` to `comp_V`. The names are known at that point and simply discarded. The manifest then gets `people=len(comp_V)`.

The viewer (`viewer/index.html`) already loads every person mesh and the composite into `items` (a `Map` keyed by name) and toggles `visible` / `opacity` in `layout()`. So cycling is purely a visibility concern — every mesh it needs is already resident on the GPU.

## Goals / Non-Goals

**Goals:**
- Make composite membership an explicit, authoritative part of the manifest.
- Let a user step through exactly those faces, plus the composite, with no network or reload cost per step.
- Make it usable unattended (auto-advance via URL) for installation use.

**Non-Goals:**
- Excluding/including people from the composite interactively (that would need a viewer→scanner control channel; separate change).
- Animated morphing between faces. All meshes share topology so a vertex lerp is possible, but it's a separate feature.
- Changing the camera-window preview in `pipeline.py`.

## Decisions

**Membership comes from the writer, not inferred in the viewer.** The viewer could reimplement the `composite_min_frames` rule from `people[].frames`, but it doesn't know the config value and would drift the moment the rule changes. The writer is the only place that knows what actually got averaged, so it emits `members`.

**Thread ownership.** The change lives entirely inside `_write()`, which runs only on the background writer thread and operates on a snapshot list built by `maybe_save()` on the main loop. `comp_names` is a local next to `comp_V`; no shared state is added, no locks are needed. Because `composite.obj` is written before `manifest.json` within the same `_write()` call, and both writes are atomic, a reader that sees a given `members` list is guaranteed the composite on disk was built from that same list (or a newer one — the viewer re-polls).

**Ring includes the composite as the final stop.** `[...members, "composite"]` gives a natural "here are the contributors → here's the average" loop. Alternative was a separate key to jump to composite; rejected because the existing `[2]` composite mode already covers that, and a single ring makes auto-advance trivially correct.

**Selection by name, fallback by index.** People get merged (`_merge_duplicates`) or deleted live. Storing an index would silently jump to a different person when an earlier member disappears; storing a name and falling back to the old index when it vanishes keeps the view stable in the common case and predictable in the edge case.

**Ghost composite uses the existing polygonOffset.** `makeMaterial()` already pushes the composite slightly back in depth. In cycle mode with `G` on, the composite renders transparent at low opacity with `depthWrite=false` and the selected member renders opaque on top. This reuses the stack-mode material setup rather than adding a new shader path.

**Keys `←/→` plus `[`/`]`.** Arrow keys are the obvious binding, but `OrbitControls` listens to arrow keys for panning when `listenToKeyEvents` is called. The viewer doesn't call it today, so there's no conflict; the bracket keys are a fallback for keyboards/presenter remotes where arrows are awkward. `A` and `G` are currently unbound. `R` remains auto-rotate.

## Risks / Trade-offs

- [Manifest consumers that validate strictly] → Additive key only; `people` count retained. TouchDesigner/OBJ consumers read files, not schema.
- [Member listed but its mesh not yet loaded in the viewer (first poll after a new member joins)] → `layout()` skips ring entries without a loaded item and shows the HUD name with a "loading…" marker; the next poll fills it in.
- [Auto-advance during a mesh swap could flash an empty frame] → Swaps already happen in place in `loadItem()` (geometry replaced on the existing `Mesh`), so visibility state is preserved and there's no flash.
