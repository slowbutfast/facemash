# OpenCode Orchestration Handoff: OpenSpec Change 'viewer-cycle-composite-members'

You are the orchestration agent for OpenSpec change 'viewer-cycle-composite-members' running in OpenCode.
Your primary directive is to execute this change using the **`openspec-apply-sub`** skill, which delegates task implementation to the `spec-coder-sub` subagent.

## 1. Orchestration Directive
- **Change Name**: viewer-cycle-composite-members
- **Target Skill**: `openspec-apply-sub` (or `/opsx:apply-sub viewer-cycle-composite-members`)
- **Architecture Paradigm**: Vertical Slice Architecture (VSA). This change is one slice: "composite membership → viewer cycle". Keep the writer-side change inside `_write()` and the viewer-side change inside `viewer/index.html`. Do not introduce shared helpers, new modules, or a manifest schema layer.
- **Planning artifacts (read all before starting)**:
  - `openspec/changes/viewer-cycle-composite-members/proposal.md`
  - `openspec/changes/viewer-cycle-composite-members/design.md`
  - `openspec/changes/viewer-cycle-composite-members/specs/mesh-export/spec.md`
  - `openspec/changes/viewer-cycle-composite-members/specs/live-viewer-session/spec.md`
  - `openspec/changes/viewer-cycle-composite-members/tasks.md`
- **Sequencing note**: This change lands BEFORE `export-composite-print-model`. That change's export button reads the cycle selection via `window.__facecast.cycle`, so the shape `{ring, selected, step}` is a contract — keep it exactly.

## 2. Target Context Map
| File Path (relative to repo root) | Target Lines | Modification Summary |
|---|---|---|
| `facecast/pipeline.py` | `L438` | Add `comp_names = []` alongside `comp_V` in the locals tuple |
| `facecast/pipeline.py` | `L475-L476` | Append `name` to `comp_names` in the same branch that appends `s["V"]` to `comp_V` |
| `facecast/pipeline.py` | `L486-L491` | Sort members by person ID; add `members=comp_names` to the composite dict; keep `people=len(comp_names)` |
| `viewer/index.html` | `L28-L31` | Add `[5] cycle`, `[←/→] step`, `[A] auto`, `[G] ghost` to `#keys` legend |
| `viewer/index.html` | `L68` | Add cycle state: `cycleName`, `cycleIndex`, `cycleGhost`, `cycleAuto`, `cycleTimer`, `cycleInterval` (from `?cycle=`) |
| `viewer/index.html` | `L114-L140` (`layout()`) | Add `mode === 'cycle'` branch: only selected item visible, opaque, `depthWrite=true`; composite ghost at low opacity when `cycleGhost` |
| `viewer/index.html` | `L142-L165` (`poll()`) | After loading, reconcile cycle selection (name first, clamped former index fallback); always call `layout()` in cycle mode when membership changes |
| `viewer/index.html` | `L167-L174` (`hud()`) | Cycle-mode HUD: name, `i/n`, `views`, `landmark_rms_px`; "no composite yet" when ring empty; "loading…" when selected mesh not yet resident |
| `viewer/index.html` | `L177-L190` (restart handler) | Reset cycle state and clear auto-advance timer |
| `viewer/index.html` | `L192-L207` (keydown) | Bind `5`, `ArrowLeft`/`ArrowRight`, `[`/`]`, `a`, `g`. Use `e.key` (not lowercased) for arrow keys; existing `R` auto-rotate stays |
| `viewer/index.html` | `L213` | Extend `window.__facecast` with `cycle: { ring(), selected(), step(d) }` |
| `selftest.py` | `L173-L175` | Add checks: `members` present, `len(members) == composite.people`, every member in `people[].name`, sorted by ID |
| `README.md` | `L37-L50` | Document `composite.members`, cycle keys, `?cycle=<seconds>` |

## 3. Technical & Architectural Boundaries
- **In-Scope Decisions**:
  - Membership is authoritative from the writer. The viewer MUST NOT infer membership from `people[].frames` or any config value.
  - Thread ownership: `_write()` runs only on the background writer thread over a snapshot built by `maybe_save()`. `comp_names` is a local. Add no shared state and no locks.
  - `composite.obj` is written before `manifest.json` in the same `_write()` call. Preserve that order so `members` always describes the composite on disk.
  - Ring = `[...composite.members, 'composite']`. The composite is the final stop.
  - Selection is tracked by name, with a clamped former-index fallback when the name disappears.
  - Cycling only toggles `visible`/opacity. It must never trigger a fetch or a mesh reload.
  - Ghost mode reuses `makeMaterial()`'s existing `polygonOffset` on the composite. Do not add a new shader or material type.
- **Hard Exclusions / No-Go**:
  - Do NOT modify `.env`, `.env.*`, or credential files.
  - Do NOT introduce unapproved external dependencies (no new npm/pip packages; the Three.js under `viewer/vendor/` is the only JS library).
  - Do NOT perform code modifications outside the Target Context Map without prior task coverage.
  - Do NOT change `facecast/export.py` (`write_manifest` already passes the composite dict through unchanged).
  - Do NOT rename or remove `composite.people`, since external consumers (TouchDesigner) read it.
  - Do NOT touch `state/` or `out/` contents in commits. They are gitignored biometric data.
  - Do NOT call `controls.listenToKeyEvents()`, because it would make OrbitControls grab the arrow keys.

## 4. Visual & UI Design Specifications
`design.md` defines no new tokens. Match the existing viewer styling exactly (from `viewer/index.html` `<style>`):
- **Theme**: monochrome terminal / installation display.
- **Key Tokens**:
  - Background: `#000` | Foreground/text: `#fff` | Border: `1px solid #fff`
  - Font: `13px/1.4 ui-monospace, Menlo, monospace`
  - Error text: `#f99`
- **Component Anatomy & States**:
  - HUD (`#hud`): fixed top-left, `pointer-events: none`, values in `<b>`. Cycle line format: `facecast · cycle <b>person_0002</b> (<b>2/4</b>) · views <b>28</b> · rms <b>5.16px</b>`, with ` · auto 3s` appended when auto-advance is on and ` · ghost` when ghost is on.
  - Key legend (`#keys`): fixed bottom-left, inline `<span>` items with `margin-right: 14px`.
  - No new buttons in this change.
- **Responsive Layout**: unchanged. The viewer is full-viewport canvas; legend and HUD are fixed-position text.

## 5. Test Scaffolding & Verification Commands
- **Environment**: `source .venv/bin/activate` (Python venv at `./.venv`). There is no pytest suite. The project's test harness is `selftest.py`.
- **Primary Test Runner**: `.venv/bin/python selftest.py` (end-to-end headless pipeline run, exits 0 on pass; writes to `selftest_run/`).
- **TDD Requirement**: Before touching `pipeline.py`, add the `composite.members` checks to `selftest.py` (task 3.1) and run `.venv/bin/python selftest.py`. Confirm those new checks FAIL. Then implement task group 1 and confirm they pass.
- **Viewer verification**: `.venv/bin/python viewer/serve.py --out selftest_run/out --port 8000`, then drive `http://localhost:8000/` and `http://localhost:8000/?cycle=2`. Use `window.__facecast.cycle.ring()` / `.selected()` / `.step(1)` from the console for scripted assertions of every `live-viewer-session` scenario.
- **Quick manifest check against existing output**: `.venv/bin/python -c "import json;m=json.load(open('out/manifest.json'));print(m['composite'])"` after a live run.

## 6. Implementation Task Checklist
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

> Execution order: do 3.1 first (failing test), then 1.x, then 3.2, then 2.x, then 3.3–3.5. Task 3.4 needs a physical camera. If none is available, mark it unchecked and record that in `verification.md` rather than ticking it.

## 7. Post-Implementation & Verification Obligations
When `spec-coder-sub` finishes:
1. Verify all checkboxes in `tasks.md` are marked `- [x]`. Only tick boxes that genuinely ran and passed.
2. Check data preservation: the manifest change is additive. Confirm `composite.people`, `composite.version`, and every `people[]` key are unchanged in shape by diffing a pre-change and post-change `selftest_run/out/manifest.json` (key sets only).
3. Ensure `openspec/changes/viewer-cycle-composite-members/verification.md` is populated with:
   - Executive Summary & Environment
   - Requirement Adherence Audit Matrix (mapping every spec scenario in `specs/mesh-export/spec.md` and `specs/live-viewer-session/spec.md` to its verifying selftest check or scripted `window.__facecast.cycle` assertion)
   - Resolved Assumptions & Empirical Proof
   - Nomenclature & Code Symbol Audit (`members`, `cycle`, `cycleName`, `window.__facecast.cycle`)
   - Verbatim Execution Logs (full `selftest.py` output)
4. Automatically run verification via `openspec-verify-change`.
5. If clean with no critical issues, sync specs: `openspec specs apply --change "viewer-cycle-composite-members"`.
6. **Open a Pull Request**: Once implementation is complete and `verification.md` is written and verified with zero critical issues:
   - Ensure your work is on a dedicated feature branch (create/switch to `feat/viewer-cycle-composite-members` if currently on `main`).
   - Stage and commit all implementation code and every artifact within the change directory (`git add openspec/changes/viewer-cycle-composite-members openspec/specs facecast/pipeline.py viewer/index.html selftest.py README.md`), then push the branch (`git push -u origin HEAD`). Never stage `out/`, `state/`, `selftest_run/`, or `cache/`.
   - Open a Pull Request using `gh pr create --fill` (or with a concise title and a body summarizing `proposal.md` and `verification.md`) and report the PR URL.
