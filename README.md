# facecast

Live webcam → for every person in view: a **measured** 3D face cast (468 tracked points,
solved across all head angles) with a photo texture, continuously updated, one file each,
plus `shared_faces.obj` (everyone superimposed in one file) and `composite.obj` (the average face).
All face-up. Free and open source. See **PLAN.md** for how it works and the full audit.

## Mac: install once

1. Unzip facecast (e.g. into Downloads).
2. Double-click **install_mac.command**.
   macOS may say it's from an unidentified developer: right-click it → **Open** → Open.
   - If you don't have Python 3.12, it opens python.org for you. Install that, then run it again.
   - If it asks to install "command line developer tools", click Install, then run it again.

Terminal alternative (type these one line at a time; `cd` into the folder first):
```bash
cd ~/Downloads/facecast
bash install_mac.command
```

## Mac: scan

Double-click **start_mac.command** (or `bash start_mac.command` in the facecast folder).
- The first time, macOS asks whether Terminal may use the camera: **Allow**, then start it again.
- A camera window shows each person's ID and how many angles were captured.
- The 3D viewer opens in your browser by itself. If it doesn't, copy the `http://localhost:...`
  address it prints into **your web browser's address bar** (not into Terminal).
- Scanning starts the moment a face is seen. For the best mesh, **hold a neutral expression and
  slowly turn your head left, right, up and down**.
- **Restart scan:** click **RESTART SCAN** in the camera window (click twice to confirm) or press **R**,
  or use the button in the 3D viewer. It forgets everyone and deletes the current scan files.
- A new face shows "identifying..." for a moment: it needs a few clear, front-facing frames before it
  becomes a person. That's what stops one face from being split into several people.
- Press **q** in the camera window to stop. Everything is saved.

## Outputs (`out/`)

| File | What |
|---|---|
| `person_0001.obj/.mtl/.png` | one person's measured face cast + texture (updates live) |
| `person_0001_views/*.jpg` | the angle screenshots used to measure that face |
| `person_0001_hifi/` | photogrammetry / Gaussian-splat dataset (see PLAN.md §8) |
| `shared_faces.obj` | every person superimposed in one file |
| `composite.obj/.png` | the average of everyone |
| `composite_print.stl` | watertight print solid of the composite (written by tools/export_print.py; the viewer's EXPORT FOR PRINT downloads it without touching out/; see **Print**) |
| `manifest.json` | list of people, versions, angles captured, fit error; `composite.members` names the people averaged into this `composite.obj` (ordered by person ID, and `composite.people` is its length) |

Meshes are in metres, face pointing +Y, back resting on y = 0, and all share one topology.

Viewer keys: **1** stack · **2** composite · **3** people · **4** grid · **5** cycle ·
**←/→** (or **[/]**) step through the composite's members and back to the composite, wrapping at
both ends · **A** auto-advance · **G** faint composite ghost behind the selected face ·
**P** plaster/texture · **R** auto-rotate · **+/-** ghost opacity · **F** fullscreen.
Cycle mode shows one face at a time from `composite.members` plus the composite; people who are not
in the composite never appear. Add `?cycle=<seconds>` to the viewer URL (e.g. `?cycle=3`) to start
in cycle mode with auto-advance on, one step every `<seconds>` (default 3).

Options: `bash start_mac.command --source 1` (another camera), `--fresh` (forget saved people).
All settings are in `config.yaml`. Test without a camera: `python selftest.py` (with the venv active).

## Print

**EXPORT FOR PRINT** in the 3D viewer downloads a watertight STL of the composite — or of the
face selected in cycle mode — built from the mesh on disk at that moment. The same from a shell
(with the venv active):

```bash
python tools/export_print.py                            # out/composite_print.stl
python tools/export_print.py --name person_0001         # one person
python tools/export_print.py --scale 0.5 --base-mm 3 -o /tmp/small.stl
```

The exporter caps the lip seam, skirts the mask rim down to a `print_base_mm` base plate
(default 3 mm) and closes the bottom, so the STL is a closed, outward-wound solid in slicer
convention: millimetres, `+Z` up, face up, base on `z = 0`. `print_scale` in `config.yaml`
is the size (`1.0` = life size, about 150 mm wide) and stays independent of the plate
thickness. The result is validated; if the mesh cannot be made watertight, the tool and the
button fail with a message and write nothing.

Tip: print it **face up** and turn on the slicer's **"supports on build plate only"** option —
the underside of the nose and chin are the only overhangs worth supporting. Use infill to keep
the cast light.

## Delete biometric data after a show

Delete the `state/` and `out/` folders.
