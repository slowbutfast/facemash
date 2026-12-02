# UV Texture Projection Specification

## Purpose

Capture photographic, full-resolution skin textures from live camera frames onto the shared BFM UV layout without smearing hidden surfaces or baking in background halos.

## Requirements

### Requirement: Occlusion-aware full-resolution UV projection
The system SHALL map UV texels to camera image pixels using a precomputed cached barycentric UV lookup table and apply a z-buffer depth test and surface-facing weight so occluded face regions are never sampled.

#### Scenario: Profile view texture update
- **WHEN** a person is viewed at a steep yaw angle (up to `max_yaw_texture`)
- **THEN** only visible, camera-facing texels passing the depth test are updated while the occluded far side remains uncontaminated

### Requirement: Silhouette and skin-color boundary gating
The system SHALL restrict texture sampling to the interior of an eroded face silhouette and apply a soft skin-color gate along the outer ring to prevent background halos along the jawline and cheeks.

#### Scenario: Face against a contrasting background
- **WHEN** the fitted mesh edge slightly overlaps the background
- **THEN** outer-ring background pixels are down-weighted or rejected before accumulation

### Requirement: Running average accumulation and symmetry fill
The system SHALL accumulate per-texel color as a weight-capped running mean (`texture_weight_cap`) and apply feathered left-right symmetry fill (when `symmetry_fill: true`) plus push-pull hole filling before export.

#### Scenario: Only one side of the face has been seen
- **WHEN** a person's texture is exported before both sides of the face have been captured
- **THEN** unseen texels are smoothly filled from their mirrored counterpart and push-pull interpolation without hard seams
