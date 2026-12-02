# Mesh and Dataset Export Specification

## Purpose

Export live-updating, identically structured 3D face casts, group composites, manifests, and optional COLMAP photogrammetry datasets without stalling video capture.

## Requirements

### Requirement: Shared topology and face-up metric transform
The system SHALL crop all exported meshes with a single deterministic topology (`crop_mode: mask` or `plane`), scale vertices to metres (`scale: 1.0e-6`), orient them face-up (`+Y` forward, back resting on `y = 0` when `face_up: true`), and enforce outward counter-clockwise triangle winding.

#### Scenario: Exporting multiple people and the composite
- **WHEN** individual casts (`person_XXXX.obj`) and `composite.obj` are exported
- **THEN** every mesh has identical vertex, UV, and face counts, outward-facing normals, and overlays without additional alignment

### Requirement: Atomic background export of casts, shared mesh, composite, and manifest
The system SHALL write outputs on a background writer thread at `save_interval` using atomic temp-file replacements in PNG → MTL → OBJ order, updating `person_XXXX.obj/.mtl/.png`, `shared_faces.obj`, `composite.obj/.png`, and `manifest.json`.

#### Scenario: Live viewer or TouchDesigner polls during a save
- **WHEN** the writer thread updates a person's files and bumps their version in `manifest.json`
- **THEN** external readers never observe partially written files and the main capture loop does not stall on disk I/O

#### Scenario: Minimum frame threshold before export
- **WHEN** a newly enrolled person has fewer than `min_frames_export` good frames
- **THEN** their `person_XXXX` output files are withheld until the threshold is met, and they join `composite.obj` once `composite_min_frames` is reached

### Requirement: Composite manifest entry lists its members
The system SHALL record, in `manifest.json` under `composite.members`, the ordered list of `person_XXXX` names whose geometry and texture were averaged into the `composite.obj` written in the same save. The list SHALL be ordered by ascending person ID, and `composite.people` SHALL equal the length of `composite.members`.

#### Scenario: Only qualified people are listed
- **WHEN** three people are exported and only two have reached `composite_min_frames` (or at least 3 multi-view geometry views)
- **THEN** `composite.members` contains exactly those two names, `composite.people` is `2`, and the third person appears in `people` but not in `composite.members`

#### Scenario: Members and composite mesh are consistent
- **WHEN** the writer thread writes `composite.obj` and then `manifest.json` in one save
- **THEN** `composite.members` describes exactly the set of people averaged into that `composite.obj`, never a set from a previous or later save

#### Scenario: No composite yet
- **WHEN** no person qualifies for the composite
- **THEN** `manifest.json` has `composite: null` and no `members` list is emitted

### Requirement: Hi-fi photogrammetry and Gaussian splat dataset export
The system SHALL export masked full-resolution angle photos, binary masks, and a COLMAP camera model in `out/person_XXXX_hifi/` when `hifi: true` and at least `hifi_min_views` keyframes are available.

#### Scenario: Sufficient angle keyframes collected
- **WHEN** a person accumulates at least `hifi_min_views` angle keyframes
- **THEN** `out/person_XXXX_hifi/` contains masked images and COLMAP camera/image/point files consistent with the tracked head poses
