## ADDED Requirements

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
