## Why

The composite is the headline output, but right now there's no way to see *who* it's made of. The manifest only records a member count (`composite.people`), and the viewer's `people` mode dumps every tracked person on screen at once — including people who haven't reached `composite_min_frames` and therefore aren't in the composite at all. Stepping through the contributing faces one at a time (and back to the average) is the natural way to read a composite, both for debugging fit quality and as an installation display loop.

## What Changes

- `manifest.json` → `composite` gains a `members` array: the ordered `person_XXXX` names whose vertices and texture were averaged into the current `composite.obj`. Additive; `composite.people` stays and MUST equal `len(members)`.
- Viewer gains a **cycle** display mode (key `5`): shows exactly one face at full opacity, drawn from a ring of `[...composite.members, "composite"]`.
  - `←` / `→` (and `[` / `]`) step backward/forward through the ring, wrapping at both ends.
  - `A` toggles auto-advance; the interval defaults to 3 s and is overridable with `?cycle=<seconds>`.
  - `G` toggles a faint composite ghost behind the selected member for direct comparison.
  - HUD shows the selected name, its position in the ring (`2/3`), and its `views` / `landmark_rms_px` from the manifest.
- Selection survives live updates: it's tracked by name, not index, so new versions, new members, and removed/merged members don't make the view jump to a different person.

## Capabilities

### New Capabilities
<!-- none -->

### Modified Capabilities
- `mesh-export`: manifest's composite entry records its member list.
- `live-viewer-session`: adds the cycle display mode and its controls.

## Impact

- `facecast/pipeline.py` — `_write()` collects member names alongside `comp_V` and passes them through to the composite manifest entry. Writer-thread only.
- `facecast/export.py` — no signature change needed (`write_manifest` already takes the composite dict as-is).
- `viewer/index.html` — new mode, key bindings, HUD line, `layout()` branch, auto-advance timer.
- `selftest.py` — audit that `composite.members` is present, matches `composite.people`, and every name exists in `people`.
- `config.yaml` — no new keys (cycle interval is a viewer URL param, not a scanner setting).
- No new dependencies. Consumers that ignore unknown manifest keys (TouchDesigner, older viewers) are unaffected.
