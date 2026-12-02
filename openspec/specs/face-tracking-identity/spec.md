# Face Tracking and Identity Specification

## Purpose

Detect every visible face in each video frame, maintain stable per-person identities across head turns, short dropouts, and sessions, and prevent single faces from splitting into duplicate IDs.

## Requirements

### Requirement: Multi-face detection and tracking
The system SHALL detect visible faces in every frame using FaceBoxes and link detections across consecutive frames with an IoU and position-based tracker supporting short dropouts.

#### Scenario: Multiple faces in a single frame
- **WHEN** two or more people appear simultaneously in the camera frame
- **THEN** each detected face is assigned a distinct track and cannot be matched to the same person ID in the same frame

#### Scenario: Temporary occlusion or fast motion dropout
- **WHEN** a tracked face disappears briefly within the tracker memory window and reappears nearby
- **THEN** the tracker preserves the existing person association without creating a duplicate ID

### Requirement: Good-view gated identity enrollment
The system SHALL compute dlib 128-D face embeddings aligned to 3DDFA 68-point landmarks and SHALL only use good views (sufficient pixel size, within yaw and pitch limits, sharp, bright, and landmark-confirmed) to enroll new people.

#### Scenario: New person enters the frame
- **WHEN** an unrecognized face accumulates the configured number of good views (`enroll_embeds`)
- **THEN** the system assigns a new sequential `person_XXXX` ID and adds its embeddings to the gallery

#### Scenario: Poor or profile view of an unrecognized face
- **WHEN** a face is too small, blurry, dim, partially out of frame, or turned beyond `max_yaw_id`
- **THEN** the system tracks the face without immediately enrolling a new person from that single poor view

### Requirement: Re-identification, auto-merge, and session resume
The system SHALL match returning faces against the persistent identity gallery in `state/`, auto-merge duplicate identities that fall below `merge_threshold` and never co-occurred on screen, and reload saved people on startup unless `--fresh` is passed.

#### Scenario: Person leaves and returns
- **WHEN** a previously enrolled person leaves the camera view and later returns (in the same run or after a restart with `resume: true`)
- **THEN** the system re-identifies them under their original `person_XXXX` ID and continues updating their scan

#### Scenario: Fresh session requested
- **WHEN** the user starts `run.py` with `--fresh`
- **THEN** the system ignores previously saved people in `state/` for the session
