# Zf2Lumix 1.0.1

Offline macOS utility for 12-bit and 14-bit Nikon Zf NEF → S5M2-compatible RW2, including in-camera crops with valid LibRaw crop coordinates. User documentation is in [使用说明.html](使用说明.html). Historical builds used macOS 15.7.5 / Apple Silicon; bundled app does not require a Python installation. System Perl at `/usr/bin/perl` runs the bundled ExifTool metadata reader. No network calls or runtime downloads.

## Run source

Use Python 3.12 with working tkinter on macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
.venv/bin/python app.py
```

CLI:

```sh
.venv/bin/python converter.py /path/to/NEF-or-folder -o /path/to/output
```

## Desktop Studio (`app.py` / `studio_app.py`)

By default, `app.py` now launches **Zf2Lumix Studio** (`studio_app.py` + `web/`), a `pywebview` (macOS WKWebView) desktop interface backed by an authenticated loopback HTTP/SSE server and real-time WebGL2 grading renderer. Use `--legacy-tk` to run the previous Tkinter cabinet UI, `--browser` to open Studio in the default web browser, or `--no-open --port <port>` to run headless for testing.

- **Darkroom Stage & Views**: Neutral darkroom canvas (`#121212`) with Retina WebGL2 real-time preview of Exposure (±3 EV), S5M2 white-balance Temp/Tint, 16 S5M2 Photo Styles, and 0–2 layers of 33³ `.cube` LUTs with independent strengths. Supports press-hold original comparison (`Space` / `\`), draggable split-screen comparison, zoom/pan, and a uniform `网格检片` grid view (which collapses the bottom filmstrip to a slim status/action bar to avoid duplicate thumbnails). Full-resolution 6-stage NR and sharpening run on Metal GPU during export.
- **Input, Queue & Safety**: Import `.NEF` and `.RW2` files or folders via buttons or native Finder drag-and-drop. Supports multi-selection, single-photo editing vs apply-to-selected / sync-to-all (with recipe undo), queue remove & clear undo (`⌘Z`), and inline two-step danger confirmation (3.5s / `Esc` auto-reset) for Clear, Stop Export, and Delete LUT/Preset.
- **LUT Library, Presets & Export**: Persistent local 33³ `.cube` library under `~/Library/Application Support/Zf2Lumix/` with strict validation, a one-time dialog for rejected files, favorites, inline rename, optional default Photo Styles, and saved look/full presets. Hover over a LUT in either Inspector slot to audition it with its default Photo Style. Move the pointer out of the menu or press Escape to restore the photo's recipe. Select a LUT to save the pairing. Export runs on the selected photos and supports `仅 JPG`, `RW2 + JPG`, and `仅 RW2`, collision-safe auto-numbering or strict error mode, and safe stop-after-current-photo. A completion dialog confirms the result and lists any failed photos.

## Legacy Tkinter controls (`--legacy-tk`)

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

The included compact templates and profiles are ready for use. `prepare_assets.py` regenerates profiles from local chart measurements and inventory. Template extraction requires an explicit `--templates DIRECTORY`. Templates contain metadata, not donor photo pixels. The included ARM64 encoder binary can be rebuilt from `encode_pana8.cpp`.

## Design and limits

- The source and output Bayer grids align pixel for pixel. The converter centers the full frame at 6000×4000 and a 4032×4032 square at 4000×4000. A 3968×2640 DX crop retains all its pixels. The 6008×4008 coded shell uses up to four real optical pixels on full-size axes and extends the edge Bayer pairs on cropped axes. Sensor borders, inset tags and MakerNote dimensions describe the active rectangle.
- Each daylight and tungsten ISO anchor from 100 through 12800 uses its own measured ColorChecker fit, including ISO 800. Profiles record the measured green gain separately and normalize the matrix green diagonal to one. Bright gray patches define the illuminant endpoints. Between measurements the converter interpolates in log ISO and projects as-shot WB onto the log-WB illuminant axis.
- Mapping the reciprocal as-shot WB vector through the same matrix gives the target neutral. The resulting RAW and MakerNote coefficients also determine a continuous Panasonic color-temperature position. Source exposure, time, orientation and EXIF ISO are retained. Extended-low ISOs use ISO 100 for Panasonic RAW processing.
- The encoder subtracts each Bayer site's black level, expands 12-bit signal by four and keeps the native sample at each site. Float32 Malvar-He-Cutler stencils reconstruct the other two colors for the matrix transform. A two-stage roll-off in the top 6% of the source range carries clipped whites to the S5M2 ceiling.
- Neutral lens handling disables donor chromatic aberration, distortion and shading. The writer updates the checksums of both correction tables. Template mode keeps donor lens parameters.
- The published RW2 is assembled once. Its browsing JPEGs use the active converted mosaic, target WB and a D65 camera-to-sRGB transform. JPEG-only development uses small placeholder previews in its temporary RW2. LibRaw compares all 24,080,064 decoded samples, WB and crop before publication. The JSON audit includes the effective source crop, optical bounds, target inset, color temperature and the active-site clipping fractions.
- Sequential conversion bounds peak memory; temporary files live on the output filesystem and are cleaned up. Atomic hard-link publication refuses to overwrite existing files. Input files are never modified, and hashes are checked before publication.
- The user explicitly elected to proceed under the assumption that the color mapping generalizes. This is a product assumption, not newly measured scene-generalization evidence. New WB inference, automatic illumination interpolation, metadata and preview paths have local tests but are not yet newly validated in LUMIX Lab.

See `THIRD_PARTY_NOTICES.md` and `licenses/`. This is a local-use build, without Apple Developer ID notarization.

## Windows x64

Windows port and build instructions: [WINDOWS.md](WINDOWS.md). Run `build-windows.cmd` on Windows with Python 3.12 x64 and Visual Studio 2022 C++ Build Tools. Repository delivery records do not establish a built and verified Windows EXE; Windows execution remains an open validation item. Windows and macOS share the crop-aware conversion engine.

The conversion key remains depressed while running; its mechanical indicator and LCD follow real progress. There is no stop/pause button. Low-contrast wood grain, metal finish, convex resin keys, shaded perforations, dark photo masks and small selection corners refine the existing cabinet. Per-photo status text stays on the film border, outside the image.

## Project memory and maintenance

Start with the repository [long-term memory index](../MEMORY.md) and [maintenance instructions](../AGENTS.md). [CURRENT.md](../docs/CURRENT.md) owns module navigation, open validation and evidence limits. The [lesson index](../MEMORY.md#按主题读取经验) routes concrete UI investigations; chronological delivery notes are [archived](../docs/archive/README.md) and read only for a specific historical question. Historical tests, package signatures and running-process statements do not establish current runtime status.

## RAW development backend

The RAW developer API, CLI, and Studio support NEF/RW2 → 16 S5M2 photo styles → up to two 33³ cube LUTs with independent strengths → JPEG. The independent macOS Metal pipeline reads the S5M2 tables and low-ISO calibration bundled in the local RAW developer directory. See the [RAW developer guide](raw_developer/README.md) for verification, neutral lens handling, and phone-rendering comparisons.

## Studio backend

From the `converter/` directory, run `python -m raw_developer photo.NEF -o /existing/output --output-mode jpg_only --collision rename --exposure -0.5 --wb-temp 25 --wb-tint 10`. Exposure uses EV from −3 to +3. Both relative white-balance controls range from −100 to +100. The CLI defaults to `rw2_and_jpg` and reports a JPEG filename collision as an error. Studio defaults to `jpg_only` and allocates numbered names on collision. JPEG-only NEF export cleans up its intermediate RW2 and sidecar. RW2-only export accepts an existing RW2 as a completed skip.

A shell can create `studio_server.StudioServer()`, call `start()` for the loopback URL and call `stop()` on close. Send the instance token in `X-Studio-Token` to `/api/bootstrap` for the queue, settings, assets and batch state. EventSource clients use `/api/events?token=…`. Stop requests finish the active photo. The managed LUT copies, presets and settings live under `~/Library/Application Support/Zf2Lumix/`.

Preview textures contain physically oriented, linear as-shot RGB and alpha in little-endian float16. Style packs contain 2,048 gamma floats, two red-fastest 33³ RGBA tables and 2,048 tone floats, all little-endian float32. The preview uses one RGB sample per Bayer quad before resizing. The full-resolution export also performs demosaicing, detail processing and applicable lens corrections.
