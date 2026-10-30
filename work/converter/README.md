# Zf2Lumix 1.0.1

Offline macOS utility for 14-bit Nikon Zf NEF → S5M2-compatible RW2, including in-camera crops with valid LibRaw crop coordinates. User documentation is in [使用说明.html](使用说明.html). Historical builds used macOS 15.7.5 / Apple Silicon; bundled app does not require a Python installation. System Perl at `/usr/bin/perl` runs the bundled ExifTool metadata reader. No network calls or runtime downloads.

## Run source

Use Python 3.12 with working tkinter on macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 encode_pana8.cpp -o encode_pana8
.venv/bin/python app.py
```

CLI:

```sh
.venv/bin/python converter.py /path/to/NEF-or-folder -o /path/to/output
```

## Desktop controls

The interface uses a restrained red-maple cabinet, a recessed film rail and a dark physical control panel. On macOS with Tk 8.7/9 or later, the wooden content extends behind the transparent native titlebar: the red/yellow/green window buttons sit in subtle individual wooden recesses, with the system title text hidden. Fine warm bevels and narrow socket shadows follow the actual native button geometry and hide in full screen. Native close, minimize, resizing and titlebar dragging remain available. Older Tk versions and other platforms retain their standard window frame. Native sans-serif engraved panel lettering and fixed-cell dot-matrix illuminated displays replace the previous typewriter typography; the centered title remains engraved script. Output paths are selected with the physical key, with the current path shown in the display. Counts and both dial settings use the same display treatment.

Click the Import key beside Clear on the film border to open the system file picker directly and select one or more NEF files, or drop NEF files/folders directly onto the film. Blank film and perforations do not open import controls. Photos reveal sequentially on a continuous dark film base, with rounded perforations and frame numbers/filenames printed beneath the image gates. Photos, edge lettering and perforations share the same scrolling coordinates. Scroll horizontally or vertically with the trackpad/wheel while hovering over the strip, or drag the borderless position rail below it. Tk 8.7/9 high-resolution TouchpadScroll events are handled on both axes as well as traditional wheel events. During conversion the strip eases toward the active frame using actual reported batch progress; it settles between milestones rather than estimating progress from elapsed time. Manual browsing interrupts the current movement, and the next reported milestone resumes following. The small Clear key on the film border clears the complete import queue and resets the conversion button without deleting source files; it is locked during conversion. After a batch ends, importing valid NEF files starts a new batch by replacing the previous photo list and resetting the conversion button. Canceling the picker or supplying no valid NEF preserves the previous batch. Additional imports before conversion append to the current batch.

Click a photo or its edge lettering to select it. Command/Ctrl-click selects multiple photos, Shift-click selects a range, and Command/Ctrl-A selects all. Right-click a photo to choose View Details or Remove from Queue; Backspace/Delete also removes the selection. The border Undo Remove key or Command/Ctrl-Z restores the last removal with its original order and details; source files are untouched. New imports, conversion and Clear discard this single undo step. Double-click opens the full-window paper inspection page with a preview, source path and result or error. Direct details offer Close; details entered from batch records also offer Return to Records and Locate Photo. Refresh preserves this entry context. Use the border Import key to add more photos. Command/Ctrl-O also opens the same file picker directly.

Frame numbers and filenames align to the left and right edges of the full landscape gate, including for portrait previews. Long filenames use the available gate width before truncating. The empty strip displays a warm-paper lab label containing only a random six-digit number, the local date and E-6. The number stays fixed within a batch. After clearing or finishing a batch, the next valid import assigns a fresh number and date. With photos loaded, a folded paper label on the film border opens an in-window batch record (also Command/Ctrl-I). It opens a full-window paper registration page over a captured, blurred warm-gray backdrop (with a plain low-contrast fallback if capture fails). Actual counts and the captured output directory appear above a scrollable three-column thumbnail grid; each photo has detail and locate actions. Thumbnail completion refreshes the open page. Keyboard actions and Escape dismissal remain available; it adds no permanent panel row.

Output Directory, Select and Open share the top panel row; both keys have matching dimensions. The color-calibration dial is below on the left, with the conversion control on its right. Its three original calibration choices remain available. The desktop interface always uses neutral lens handling, without donor-template distortion or shading correction. Click the knob’s left/right side, drag its body, scroll over it or use arrow keys while focused. Three engraved stops bound travel without wrapping; dragging previews the pointer and release snaps to a stop before changing calibration. Printed stops, labels, display windows and surrounding panel areas do not change parameters. Controls lock during conversion.

All changing panel text uses recessed dot-matrix LCD windows. The physical conversion key has a fixed engraved 转换 label and a mechanical self-timer-style lever. A permanent, matching-width slim single-line LCD directly beneath it displays the left-aligned slogan “At the Heart of the Image” followed by a custom LCD pixel-art camera when idle, contextual notices when needed, percentage and processed/total count while running, and the outcome plus success/failure counts after conversion. The screen never appears or disappears as its message changes. Outcomes distinguish completion, partial failure, total failure and a stopped batch. Clear or a valid new-batch import restores the idle slogan. Progress follows actual conversion milestones and completed files; it does not estimate seconds remaining. There is no separate progress bar or stage-description label. Closing during conversion requests a safe finish of the current photo; subsequent frames remain waiting. A preview failure does not prevent attempting conversion.

## Build

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/pyinstaller --noconfirm Zf2Lumix.spec
```

The included compact templates and profiles are ready for use. `prepare_assets.py` is a project-specific, one-time provenance script referencing the original experiment workspace; it is not required to run or rebuild the supplied converter. Templates contain metadata, not donor photo pixels. The included ARM64 encoder binary can be rebuilt from `encode_pana8.cpp`.

## Design and limits

- Read the source crop in RAW coordinates and validate it against the visible array. Apply the original 125/126 spatial scale to both axes, rounding to even target dimensions (at most one pixel per axis). Full-frame remains 6000×4000; the supplied 4032×4032 square crop becomes 4000×4000 without stretching. Keep the audited 6008×4008 sensor/codec shell, extend edge pixels outside the centered inset, and write matching Panasonic Sensor*Border and CropTop/Left/Bottom/Right fields plus MakerNote image dimensions. Adobe uses the sensor borders for its default crop, while LibRaw exposes the Crop* fields. JPEG previews and their EXIF dimensions follow the crop. Processors that ignore all RAW crop metadata may show the extended sensor area.
- Two illumination calibrations; select/blend using the source camera's as-shot red/blue WB ratios, not scene brightness. Matrices interpolate in log2 ISO. ISO800 deliberately retains the already-validated 400/1600 interpolation.
- Infer target as-shot WB by mapping the neutral source vector through the RGB matrix, with calibration-anchor residual correction. Raw IFD and Panasonic MakerNote WB are updated together. Exact calibration anchors reproduce old WB levels.
- Preserve source exposure/time/orientation metadata. Panasonic model identity is required for rendering compatibility. Some unpublished Panasonic metadata is necessarily retained. Source lens identity is stored in the audit JSON, and in the default mode the human-readable lens name is updated.
- The default neutral lens policy disables the known donor distortion and shading flags and recomputes distortion-table checksums. It is not a Nikon lens-correction engine. Template mode preserves the earlier experiment's lens-rendering parameters.
- Two full-file LibRaw readbacks compare all 24,080,064 intended mosaic samples. Full/small JPEGs and thumbnail are regenerated using LibRaw. These previews do not emulate the official STD style.
- Both readbacks also verify the output inset crop. Audit JSON includes source and output crop coordinates and the effective image size. `JAY_3989.NEF` is the real square-crop regression sample; tests cover full frame, square, wide and smaller crop geometry, bounds, Bayer alignment, metadata and preview dimensions. See `crop-validation.json` for the recorded 2026-10-17 integration results; these have not been rerun by the documentation cleanup. LUMIX Lab could not launch on the test Mac (authentication error), so the new crop path has not been rendered in Lab.
- Sequential conversion bounds peak memory; temporary files live on the output filesystem and are cleaned up. Atomic hard-link publication refuses to overwrite existing files. Input files are never modified, and hashes are checked before publication.
- The user explicitly elected to proceed under the assumption that the color mapping generalizes. This is a product assumption, not newly measured scene-generalization evidence. New WB inference, automatic illumination interpolation, metadata and preview paths have local tests but are not yet newly validated in LUMIX Lab.

See `THIRD_PARTY_NOTICES.md` and `licenses/`. This is a local-use build, without Apple Developer ID notarization.

## Windows x64

Windows port and build instructions: [WINDOWS.md](WINDOWS.md). Run `build-windows.cmd` on Windows with Python 3.12 x64 and Visual Studio 2022 C++ Build Tools. Repository delivery records do not establish a built and verified Windows EXE; Windows execution remains an open validation item. Windows and macOS share the crop-aware conversion engine.

The conversion key remains depressed while running; its mechanical indicator and LCD follow real progress. There is no stop/pause button. Low-contrast wood grain, metal finish, convex resin keys, shaded perforations, dark photo masks and small selection corners refine the existing cabinet. Per-photo status text stays on the film border, outside the image.

## Project memory and maintenance

Start with the repository [long-term memory index](../../MEMORY.md) and [maintenance instructions](../../AGENTS.md). [CURRENT.md](../../docs/CURRENT.md) owns module navigation, open validation and evidence limits. The [lesson index](../../MEMORY.md#按主题读取经验) routes concrete UI investigations; chronological delivery notes are [archived](../../docs/archive/README.md) and read only for a specific historical question. Historical tests, package signatures and running-process statements do not establish current runtime status.
