# Multi-View 3D Geometry Specification

## Purpose

Estimate each person's neutral 3D facial geometry by combining fast single-frame 3DDFA_V2 ONNX fits with 468-point MediaPipe landmark measurements solved across multiple head angles.

## Requirements

### Requirement: Two-pass 3DDFA_V2 ONNX fitting
The system SHALL run a two-pass 3DDFA_V2 MobileNet ONNX fit per tracked face (bounding-box pass followed by landmark-refined pass) to obtain head pose, 40 BFM identity coefficients, and 10 expression coefficients.

#### Scenario: Single-frame pose and parameter extraction
- **WHEN** a face detection is passed to the fitting engine
- **THEN** the engine produces pose parameters, 40 identity coefficients (`alpha_shape`), 10 expression coefficients (`alpha_exp`), and 68-point landmarks on CPU

### Requirement: Angle-binned 468-point landmark capture
The system SHALL run the bundled 468-point face-mesh model (`models/face_landmark.tflite`) on aligned face crops and store the sharpest qualifying keyframe per `(yaw, pitch)` angle bin for each person.

#### Scenario: Head turns across angles
- **WHEN** a person turns their head into a new `(yaw, pitch)` bin with landmark confidence at or above `min_landmark_score` and passing sharpness gates
- **THEN** the system records the frame's 468 landmarks and saves the angle screenshot in `out/person_XXXX_views/`

### Requirement: Multi-view least-squares and biharmonic surface solve
The system SHALL solve a shared neutral identity shape across each person's collected angle keyframes on a background geometry thread at `geometry_hz`, triangulate stable skin landmarks in 3D, and deform the BFM mesh smoothly with a biharmonic surface fit.

#### Scenario: Multi-view geometry refinement
- **WHEN** a person has collected multiple angle keyframes
- **THEN** the background geometry solver computes a neutral measured mesh (`V`) that reduces held-out-angle landmark reprojection error compared to single-frame 3DDFA_V2 while excluding unstable contour and inner-lip landmarks from free-form triangulation
