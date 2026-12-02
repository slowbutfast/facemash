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

### Requirement: Full scan restart from camera window or viewer
The system SHALL support restarting a scan via the camera preview window (**RESTART SCAN** button or `R` key with two-step confirmation) or via `POST /restart` on the viewer server, clearing in-memory people, gallery state, `state/`, and `out/` scan files and resetting IDs to `person_0001`.

#### Scenario: User triggers restart from the 3D viewer
- **WHEN** the viewer sends `POST /restart` to `viewer/serve.py`
- **THEN** the server writes `out/.restart`, the scanner clears all active people and output/state files within a second, and scanning continues cleanly from ID 1
