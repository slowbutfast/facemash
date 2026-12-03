# Live Viewer and Session Control Specification

## Purpose

Serve an offline Three.js 3D viewer that live-reloads exported casts and provide reliable session controls to start, configure, and reset scans.

## Requirements

### Requirement: Local HTTP viewer server with automatic port selection
The system SHALL serve `viewer/` and `/out/*` over HTTP via `viewer/serve.py` with `Cache-Control: no-store` headers and automatically fall back to the next available port if the requested port is in use.

#### Scenario: Default port already occupied
- **WHEN** `viewer/serve.py` starts and port `8000` is already bound
- **THEN** the server binds to the next free port and prints the active `http://localhost:<port>` URL

### Requirement: Live manifest polling and display modes
The Three.js viewer (`viewer/index.html`) SHALL poll `/out/manifest.json`, load new or updated `person_XXXX` and `composite` meshes live, and support stack, composite, individual people, grid, plaster/texture toggle, rotation, and opacity controls.

#### Scenario: New person version appears in manifest
- **WHEN** `manifest.json` reports a new person or incremented version number
- **THEN** the viewer fetches the updated OBJ and PNG texture and refreshes the 3D scene without a full page reload

### Requirement: Cycle display mode through composite members
The viewer SHALL provide a `cycle` display mode, entered with key `5`, that shows exactly one mesh at full opacity, chosen from the ring `[...composite.members, "composite"]` as reported by the latest `manifest.json`. The `←`/`→` and `[`/`]` keys SHALL step backward/forward through the ring, wrapping at both ends. All other meshes SHALL be hidden, except that key `G` SHALL toggle a translucent composite ghost behind the selected member.

#### Scenario: Stepping through members
- **WHEN** the composite has members `person_0001`, `person_0003` and the viewer is in cycle mode showing `person_0001`
- **THEN** pressing `→` shows `person_0003`, pressing `→` again shows `composite`, and pressing `→` again wraps to `person_0001`

#### Scenario: Non-members are excluded
- **WHEN** `person_0002` is in `people` but not in `composite.members`
- **THEN** `person_0002` is never shown in cycle mode

#### Scenario: Plaster toggle applies
- **WHEN** the viewer is in cycle mode and the user presses `P`
- **THEN** the selected mesh switches between textured and plaster material without changing the selection

### Requirement: Cycle selection is stable across live updates
The viewer SHALL track the cycle selection by mesh name. When a manifest poll changes membership or versions, the viewer SHALL keep showing the same name if it is still in the ring; if it was removed, the viewer SHALL select the ring entry that now occupies the removed entry's former index (clamped to the ring length).

#### Scenario: Selected member gets a new version
- **WHEN** `person_0003` is selected and the manifest reports a new `person_0003` version
- **THEN** the updated mesh is swapped in place and `person_0003` remains selected

#### Scenario: Selected member is merged away
- **WHEN** `person_0003` is selected at ring index 1 and the next manifest no longer lists it
- **THEN** the viewer selects whatever entry is now at index 1 (or the last entry if the ring is shorter) without error

#### Scenario: Composite disappears
- **WHEN** the viewer is in cycle mode and the manifest reports `composite: null` (e.g. after a restart)
- **THEN** the viewer shows no mesh and the HUD reports that there is no composite yet

### Requirement: Cycle auto-advance and HUD
The viewer SHALL toggle auto-advance in cycle mode with key `A`, stepping forward once per interval; the interval SHALL default to 3 seconds and SHALL be overridable with the `?cycle=<seconds>` URL parameter, which also starts the viewer in cycle mode with auto-advance on. A manual step SHALL reset the auto-advance timer. In cycle mode the HUD SHALL show the selected name, its 1-based position in the ring, and for members their `views` and `landmark_rms_px` from the manifest.

#### Scenario: Unattended display loop
- **WHEN** the viewer is opened at `/?cycle=4`
- **THEN** it starts in cycle mode and advances to the next ring entry every 4 seconds, indefinitely

#### Scenario: HUD content
- **WHEN** `person_0002` is selected in a ring of three members plus the composite
- **THEN** the HUD reads the name `person_0002`, the position `2/4`, and that person's `views` and `landmark_rms_px`

### Requirement: Print export endpoint and viewer button
`viewer/serve.py` SHALL serve `GET /export-print?name=<name>`, where `name` defaults to `composite` and MUST be either `composite` or a `person_XXXX` name present in the current `manifest.json`. The server SHALL build the print solid from the current `out/<name>.obj` using the `print_scale` and `print_base_mm` config values and respond with the binary STL as an attachment named `<name>_print.stl`. The viewer SHALL show an **EXPORT FOR PRINT** button that requests the composite, or the currently selected mesh when in cycle mode.

#### Scenario: Export from the viewer
- **WHEN** the user clicks **EXPORT FOR PRINT** while a composite exists
- **THEN** the browser downloads `composite_print.stl` built from the composite on disk at that moment

#### Scenario: Unknown or unsafe name
- **WHEN** `/export-print` is requested with a name not in the manifest (e.g. `../state/person_0001`)
- **THEN** the server responds `404` and reads no file outside `out_dir`

#### Scenario: Export fails validation
- **WHEN** the solidified mesh fails validation
- **THEN** the server responds `422` with the validation message and the viewer shows it to the user

#### Scenario: Export while the writer is replacing the OBJ
- **WHEN** an export request arrives while the scanner is mid-save
- **THEN** the server reads either the previous or the new complete `composite.obj` (guaranteed by the atomic-write invariant), never a partial file

### Requirement: Full scan restart from camera window or viewer
The system SHALL support restarting a scan via the camera preview window (**RESTART SCAN** button or `R` key with two-step confirmation) or via `POST /restart` on the viewer server, clearing in-memory people, gallery state, `state/`, and `out/` scan files and resetting IDs to `person_0001`.

#### Scenario: User triggers restart from the 3D viewer
- **WHEN** the viewer sends `POST /restart` to `viewer/serve.py`
- **THEN** the server writes `out/.restart`, the scanner clears all active people and output/state files within a second, and scanning continues cleanly from ID 1
