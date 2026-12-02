## ADDED Requirements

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
