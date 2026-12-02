## 1. Manifest membership (writer thread)

- [ ] 1.1 In `facecast/pipeline.py::_write()`, collect `comp_names` (the `person_XXXX` name) alongside every `comp_V.append(...)`
- [ ] 1.2 Sort members by person ID (snapshot order already follows `self.people`, but make it explicit) and add `members=comp_names` to the composite dict; keep `people=len(comp_names)`
- [ ] 1.3 Confirm `write_manifest` still writes `composite: null` with no `members` when nobody qualifies

## 2. Viewer cycle mode

- [ ] 2.1 Add `cycle` to the mode set, bound to key `5`; add `[5] cycle  [←/→] step  [A] auto  [G] ghost` to the `#keys` legend
- [ ] 2.2 Add state: `cycleName`, `cycleIndex`, `cycleGhost`, `cycleAuto`, `cycleTimer`; build `ring()` from `manifest.composite?.members ?? []` plus `'composite'`
- [ ] 2.3 Implement `step(delta)` with wraparound; bind `ArrowLeft`/`ArrowRight`/`[`/`]`; reset the auto-advance timer on manual step
- [ ] 2.4 Extend `layout()` with a `cycle` branch: only the selected item visible at full opacity, `depthWrite=true`; with ghost on, composite visible at low opacity behind it
- [ ] 2.5 After each manifest poll, reconcile selection: keep `cycleName` if still in the ring, else select by clamped former index; handle empty ring (`composite: null`)
- [ ] 2.6 Implement `A` toggle and `?cycle=<seconds>` URL param (starts in cycle mode, auto on, default interval 3 s)
- [ ] 2.7 Extend `hud()` for cycle mode: name, `i/n`, and `views` / `landmark_rms_px` for members; "no composite yet" when the ring is empty
- [ ] 2.8 Expose `window.__facecast.cycle` (`{ring, selected, step}`) for scripted checks
- [ ] 2.9 Clear cycle state in the RESTART SCAN handler

## 3. Verification

- [ ] 3.1 Extend `selftest.py` audit: `composite.members` exists, `len(members) == composite.people`, every member is in `people`, and members are sorted by ID
- [ ] 3.2 Run `python selftest.py` and confirm it passes
- [ ] 3.3 Manual viewer check against the selftest output (`viewer/serve.py --out selftest_run/out`): step through the ring both directions, wraparound, plaster toggle, ghost toggle, `?cycle=2` auto-advance
- [ ] 3.4 Live check: with the scanner running, confirm a newly qualifying person joins the ring and a merged person drops out without the selection jumping
- [ ] 3.5 Update README.md viewer key list and manifest description (`composite.members`)
