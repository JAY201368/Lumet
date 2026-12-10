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
# Standalone cross-camera RAW → Lumix RW2 conversion
PYTHONPATH=. .venv/bin/python -m raw_converter /path/to/NEF-or-folder -o /path/to/output

# Pure Lumix RW2 development → JPEG (no converter dependency)
PYTHONPATH=. .venv/bin/python -m raw_developer photo.RW2 -o /path/to/output --style natural

# Unified cross-camera conversion + Lumix development workflow
PYTHONPATH=. .venv/bin/python -m workflow photo.NEF -o /path/to/output --output-mode jpg_only --style natural

# Legacy Nikon Zf → S5M2 CLI facade (delegates to raw_converter)
.venv/bin/python converter.py /path/to/NEF-or-folder -o /path/to/output
```

## Desktop Studio (`app.py` / `studio_app.py`)

`app.py` launches **Zf2Lumix Studio** (`studio_app.py` + `web/`), a `pywebview` (macOS WKWebView) desktop interface backed by an authenticated loopback HTTP/SSE server and real-time WebGL2 grading renderer. Use `--browser` to open Studio in the default web browser, `--no-open --port <port>` to run headless for testing, `--cli` for CLI conversion, or `--self-test <report.json>` for smoke verification.

- **Darkroom Stage & Views**: Neutral darkroom canvas (`#121212`) with Retina WebGL2 real-time preview of Exposure (±3 EV), S5M2 white-balance Temp/Tint, 16 S5M2 Photo Styles, and 0–2 layers of 33³ `.cube` LUTs with independent strengths. Supports press-hold original comparison (`Space` / `\`), draggable split-screen comparison, zoom/pan, and a uniform `网格检片` grid view (which collapses the bottom filmstrip to a slim status/action bar to avoid duplicate thumbnails). Full-resolution 6-stage NR and sharpening run on Metal GPU during export.
- **Input, Queue & Safety**: Import `.NEF` and `.RW2` files or folders via buttons or native Finder drag-and-drop. Supports multi-selection, single-photo editing vs apply-to-selected / sync-to-all (with recipe undo), queue remove & clear undo (`⌘Z`), and inline two-step danger confirmation (3.5s / `Esc` auto-reset) for Clear, Stop Export, and Delete LUT/Preset.
- **LUT Library, Presets & Export**: Persistent local 33³ `.cube` library under `~/Library/Application Support/Zf2Lumix/` with strict validation, a one-time dialog for rejected files, favorites, inline rename, optional default Photo Styles, and saved look/full presets. Hover over a LUT in either Inspector slot to audition it with its default Photo Style. Move the pointer out of the menu or press Escape to restore the photo's recipe. Select a LUT to save the pairing. Export runs on the selected photos and supports `仅 JPG`, `RW2 + JPG`, and `仅 RW2`, collision-safe auto-numbering or strict error mode, and safe stop-after-current-photo. A completion dialog confirms the result and lists any failed photos.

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

Start with the repository [long-term memory index](../MEMORY.md) and [maintenance instructions](../AGENTS.md). [CURRENT.md](../docs/CURRENT.md) owns module navigation, open validation and evidence limits. Historical tests, package signatures and running-process statements do not establish current runtime status.

## RAW development & decoupled architecture

The codebase separates cross-camera RAW conversion (`raw_converter/`), native Lumix RAW development (`raw_developer/`), and multi-format orchestration (`workflow.py`) around the zero-dependency `lumix_raw_contract.py` (`LumixRawFrame`).

- `raw_converter/` registers source camera adapters, target Lumix specs/writers, and pluggable color-mapping strategies (with Nikon Zf → DC-S5M2 built in). It produces either verified `.RW2` files or in-memory `LumixRawFrame` objects with zero dependency on `raw_developer`.
- `raw_developer/` registers Lumix body profiles (`LumixModelRegistry`, with `DC-S5M2` built in) and develops native `.RW2` files or `LumixRawFrame` objects through Photo Styles and up to two 33³ `.cube` LUTs to JPEG, with zero dependency on `raw_converter` or `encode_pana8`. See the [RAW developer guide](raw_developer/README.md).
- `workflow.py` (`PhotoWorkflow`) composes both layers for Studio and unified CLI runs.

## Studio backend

From the `converter/` directory, run `python -m workflow photo.NEF -o /existing/output --output-mode jpg_only --collision rename --exposure -0.5 --wb-temp 25 --wb-tint 10` (or `python -m raw_developer photo.RW2 -o /existing/output` for native Lumix RW2 only). Exposure uses EV from −3 to +3. Both relative white-balance controls range from −100 to +100. The workflow CLI defaults to `rw2_and_jpg` and reports a JPEG filename collision as an error. Studio defaults to `jpg_only` and allocates numbered names on collision. JPEG-only conversion passes a `LumixRawFrame` directly into `Developer.develop_frame()` without writing an intermediate RW2. RW2-only export accepts an existing RW2 as a completed skip.

A shell can create `studio_server.StudioServer()`, call `start()` for the loopback URL and call `stop()` on close. Send the instance token in `X-Studio-Token` to `/api/bootstrap` for the queue, settings, assets and batch state. EventSource clients use `/api/events?token=…`. Stop requests finish the active photo. The managed LUT copies, presets and settings live under `~/Library/Application Support/Zf2Lumix/`.

Preview textures contain physically oriented, linear as-shot RGB and alpha in little-endian float16. Style packs contain 2,048 gamma floats, two red-fastest 33³ RGBA tables and 2,048 tone floats, all little-endian float32. The preview uses one RGB sample per Bayer quad before resizing. The full-resolution export also performs demosaicing, detail processing and applicable lens corrections.
