# Print Export Specification

## Purpose

Turn an exported shared-topology face mesh into a validated, watertight, outward-wound, face-up solid in millimetres and write it as a binary STL, without changing the measured surface or the live scanner's threads.

## Requirements

### Requirement: Watertight solid from a shared-topology face mesh
The system SHALL convert an exported face mesh (`composite.obj` or any `person_XXXX.obj`) into a closed solid by: capping every inner boundary loop, extruding the outer boundary loop down to a flat base plane, and triangulating that base. The extrusion SHALL be vertical, except that where the outer loop's projection onto the base plane has a local fold (two crossing loop edges at most 3 edges apart), the affected base-plane vertices MAY be displaced within the base plane by at most 1 mm to make the base polygon simple; the outer loop itself SHALL NOT be moved. The resulting mesh SHALL be an oriented closed 2-manifold: every edge SHALL be shared by exactly two triangles that traverse it in opposite directions, all triangle normals SHALL point outward, the signed enclosed volume SHALL be positive, and no triangle SHALL have zero area. The original face-surface vertices SHALL be preserved unchanged apart from the global transform.

#### Scenario: Composite is solidified
- **WHEN** `composite.obj` (open shell with an outer rim loop and a lip-seam loop) is exported for print
- **THEN** the output has zero boundary edges, zero non-manifold edges, Euler characteristic 2, and positive volume

#### Scenario: Validation failure
- **WHEN** the solidified mesh fails any manifold, orientation, volume, or degeneracy check (e.g. the rim projected onto the base plane self-intersects other than as a local fold, or untangling a local fold would displace the base by more than 1 mm)
- **THEN** export raises an error naming the failed check and no output file is written or replaced

#### Scenario: Local rim fold is untangled
- **WHEN** the outer rim of a real scan runs near-vertically and leans outward so that its projection onto the base plane swaps two neighbouring vertices (a local fold)
- **THEN** export succeeds with an oriented closed 2-manifold, the face-surface and rim vertices are unchanged, only the affected base-plane vertices move (by at most 1 mm), and every base triangle faces `-Z`

### Requirement: Face-up, millimetre, Z-up print orientation
The exported solid SHALL use the slicer convention: units in millimetres, `+Z` up, the face pointing `+Z` exactly as it lies face-up in the viewer preview, and the bottom of the base plate on `z = 0`. The conversion from the export frame (metres, `+Y` up) SHALL be a proper rotation (determinant `+1`) so the face is never mirrored. Size SHALL be life-size multiplied by `print_scale`, and the base plate SHALL extend `print_base_mm` below the lowest point of the outer rim.

#### Scenario: Life-size export
- **WHEN** a composite roughly 0.15 m wide is exported with `print_scale: 1.0`
- **THEN** the STL's X/Y extent is roughly 150 mm wide, its minimum Z is `0`, and the highest Z is the nose tip

#### Scenario: Scaled export
- **WHEN** the same mesh is exported with `print_scale: 0.5` and `print_base_mm: 3`
- **THEN** every face-surface dimension is half of the life-size export and the base plate is still 3 mm thick

#### Scenario: Handedness preserved
- **WHEN** a face whose left cheek is at `-X` in `composite.obj` is exported
- **THEN** the left cheek is also on the same side when the STL is viewed from above (`+Z`) with the chin toward the viewer, matching the preview

### Requirement: Atomic binary STL output and CLI
The system SHALL write the solid as binary STL using numpy only (no new runtime dependency, CPU-only), via temp file + `os.replace`. `tools/export_print.py` SHALL export a named mesh from the configured `out_dir` (default name `composite`, default output `out/<name>_print.stl`), accept `--scale`, `--base-mm`, and `-o` overrides of the config values, and exit non-zero with the validation error message on failure.

#### Scenario: CLI export after a scan
- **WHEN** the user runs `python tools/export_print.py` after a scan with a composite on disk
- **THEN** `out/composite_print.stl` is written atomically and the tool prints its triangle count, bounding box in mm, and volume in cm³

#### Scenario: No composite on disk
- **WHEN** `out/composite.obj` does not exist
- **THEN** the tool exits non-zero with a message that no composite has been exported yet
