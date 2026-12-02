## ADDED Requirements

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
