# Lumet 2.1.2

Lumet is an offline RAW conversion, Lumix-grade development, and LUT grading workbench for macOS Apple Silicon and Windows x64. Its extensible pipeline is designed for **Any non-Lumix RAW → Any Lumix RAW → Native-grade Development & LUT Application**. Panasonic LUTs are tuned to Panasonic's native color science and Photo Style curves, so Lumet converts the source to calibrated Lumix RAW before development and LUT application to avoid the color and tone shifts seen when applying the same LUT to a non-Lumix RAW rendering or in-camera JPEG. **Nikon Zf NEF → Panasonic DC-S5M2 RW2** ships as the complete source/target reference implementation. Native DC-S5M2 and DC-S9 RW2 go directly to development.

The Mac app requires macOS 15 or later on Apple Silicon. It includes its Python runtime and uses system Perl at `/usr/bin/perl` to run ExifTool. Processing runs locally without network calls or runtime downloads.

## Run source

Use Python 3.12 on macOS Apple Silicon:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
.venv/bin/python app.py
```

CLI:

```sh
# Standalone cross-camera RAW → Lumix RW2 conversion
PYTHONPATH=. .venv/bin/python -m raw_converter /path/to/NEF-or-folder --target DC-S5M2 -o /path/to/output

# Pure Lumix RW2 development → JPEG (no converter dependency)
PYTHONPATH=. .venv/bin/python -m raw_developer photo.RW2 -o /path/to/output --style natural

# Unified cross-camera conversion + Lumix development workflow
PYTHONPATH=. .venv/bin/python -m workflow photo.NEF --target DC-S5M2 -o /path/to/output --output-mode jpg_only --style natural

# Legacy Nikon Zf → S5M2 CLI facade (delegates to raw_converter)
.venv/bin/python converter.py /path/to/NEF-or-folder -o /path/to/output
```

## Desktop Studio (`app.py` / `studio_app.py`)

`app.py` launches **Lumet Studio** (`studio_app.py` + `web/`), a `pywebview` (macOS WKWebView or Windows WebView2) desktop interface backed by an authenticated loopback HTTP/SSE server and real-time WebGL2 grading renderer. Use `--browser` to open Studio in the default web browser, `--no-open --port <port>` to run headless for testing, `--cli` for CLI conversion, or `--self-test [report.json]` for smoke verification.

- **Simultaneous multi-LUT live preview.** Open the 33³ LUT Library with `⌘ L` to compare multiple looks side by side in a WebGL2 gallery. Every LUT has its own card, rendered as it comes into view. Each card applies one LUT to the active RAW, retaining exposure and white balance and using its default Photo Style when available or the photo's current style otherwise. With no photo loaded, the gallery uses a built-in reference color chart. Search by name or filename, filter favorites, rename LUTs, assign default Photo Styles, or load a LUT into `LUT 1` or `LUT 2` with one click. Imported LUTs are validated and kept under `~/Library/Application Support/Lumet/`.
- **Auditioning and Snapshot A.** Hover over Photo Style buttons to audition on the main Retina WebGL2 canvas. In either LUT menu, hover or use the up and down arrow keys. Apply up to two 33³ `.cube` layers with independent 0–100% strengths, drop a `.cube` directly onto a slot, or click `互换` to swap layers. Freeze a recipe with `定格 A`, hold `A` to compare, use `换回 A` to swap the current recipe and Snapshot A, or select Snapshot A as the split-screen reference. Hold `Space` or `\` for the original and press `S` to toggle split-screen.
- **Darkroom tools.** Use the RGB and luminance histogram (`H`), highlight and shadow zebras (`J`), spot metering loupe (`M` or hold `⌥`), neutral-gray white-balance eyedropper, and 2D white-balance pad. WebGL2 preview and full-resolution Metal or CPU export share the exposure (±3 EV), white balance, Photo Style, and 3D LUT math. The built-in S5M2 and S9 profiles supply 16 Photo Styles. Full-resolution six-stage luminance noise reduction and sharpening run during export.
- **RAW conversion.** Import checks the exact camera model and lists each rejected file with its reason. The Inspector opens with the EXIF-detected source profile. Choose a registered source and target or use `恢复 EXIF` to restore the detected source. New photos use the last selected target when the pair supports it. Native registered Lumix RW2 goes directly to development.
- **Queue and export.** Import files or folders, including by Finder drag-and-drop, and review photos in the single-image or grid view. Edit one photo, apply edits to the selection, or sync to all. Use `⌘ Z` and `⇧⌘ Z` to undo and redo multiple recipe and queue changes in the current session. Each slider drag counts as one edit. Export selected photos in `仅 JPG`, `RW2 + JPG`, or `仅 RW2`, with a single prompt per batch to auto-number or skip conflicting photos. Clear, Stop Export, and Delete LUT require inline two-step confirmation (3.5s or `Esc` to reset). Stopping finishes the active photo, and the batch report lists failures.

## Build

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/pyinstaller --noconfirm Lumet.spec
```

The included compact templates and profiles are ready for use. `prepare_assets.py` regenerates profiles from local chart measurements and inventory. Template extraction requires an explicit `--templates DIRECTORY`. Templates contain metadata, not donor photo pixels. The included ARM64 encoder binary can be rebuilt from `encode_pana8.cpp`.

## Design and limits

The following conversion details and measurements apply to the **built-in Nikon Zf → Panasonic DC-S5M2 reference implementation** within the decoupled `raw_converter` / `raw_developer` / `workflow` architecture. It maps 12/14-bit Nikon Zf NEF to 14-bit S5M2-compatible RW2, including in-camera crops with valid LibRaw crop coordinates.

- The source and output Bayer grids align pixel for pixel. The converter centers the full frame at 6000×4000 and a 4032×4032 square at 4000×4000. A 3968×2640 DX crop retains all its pixels. The 6008×4008 coded shell uses up to four real optical pixels on full-size axes and extends the edge Bayer pairs on cropped axes. Sensor borders, inset tags and MakerNote dimensions describe the active rectangle.
- In profiles 2.0.0, each daylight and tungsten ISO anchor from 100 through 12800 uses its own measured ColorChecker fit, including ISO 800. Profiles record the measured green gain separately and normalize the matrix green diagonal to one. Bright gray patches define the illuminant endpoints. Between measurements the converter interpolates in log ISO and projects as-shot WB onto the log-WB illuminant axis.
- Mapping the reciprocal as-shot WB vector through the same matrix gives the target neutral. The resulting RAW and MakerNote coefficients also determine a continuous Panasonic color-temperature position. Source exposure, time, orientation and EXIF ISO are retained. Extended-low ISOs use ISO 100 for Panasonic RAW processing.
- The encoder subtracts each Bayer site's black level, expands 12-bit signal by four and keeps the native sample at each site. Float32 Malvar-He-Cutler stencils reconstruct the other two colors for the matrix transform. A two-stage roll-off in the top 6% of the source range carries clipped whites to the S5M2 ceiling.
- Neutral lens handling disables donor chromatic aberration, distortion and shading. The writer updates the checksums of both correction tables. Template mode keeps donor lens parameters.
- The published RW2 is assembled once. Its browsing JPEGs use the active converted mosaic, target WB and a D65 camera-to-sRGB transform. JPEG-only development bypasses RW2 assembly with an in-memory frame. For a full-frame RW2, LibRaw compares all 24,080,064 decoded samples, WB and crop before publication. The JSON audit includes the effective source crop, optical bounds, target inset, color temperature and the active-site clipping fractions.
- Sequential conversion bounds peak memory; temporary files live on the output filesystem and are cleaned up. Atomic hard-link publication refuses to overwrite existing files. Input files are never modified, and hashes are checked before publication.
- Color mapping beyond the calibration charts is a working assumption. Local tests cover the newer WB inference, automatic illumination interpolation, metadata, and preview paths. Fresh LUMIX Lab validation of those paths remains open.

The GitHub release app is ad hoc signed. Apple notarization is unavailable for this build. Resource licenses are documented in [Third-party notices](THIRD_PARTY_NOTICES.md) and [licenses](licenses/).

## Windows x64

See [Windows setup and verification](WINDOWS.md). Run `build-windows.cmd` on Windows or `python3.12 windows/build.py` on macOS or Linux. The portable package includes Studio, the RAW converter and the multi-threaded CPU renderer compiled from the shared kernels.

## RAW development & decoupled architecture

The codebase separates cross-camera RAW conversion (`raw_converter/`), native Lumix RAW development (`raw_developer/`), and multi-format orchestration (`workflow.py`) around the zero-dependency `lumix_raw_contract.py` (`LumixRawFrame`).

- `raw_converter/` registers each `SourceCameraAdapter` and each `TargetLumixWriter` with its sanitized shell `Rw2TemplateProvider`. `ConverterRegistry.resolve_pair()` selects a pluggable `ColorMapperStrategy` in tier order. It uses an explicit measured dual-illuminant pair (Tier 1, `direct_pair`), reuses a pair for the same source and target sensor family (Tier 1.5, `sensor_family_pair`), or composes matrices in CIE XYZ Profile Connection Space (Tier 2, `pcs_matrix`). The PCS route covers `m × n` combinations from `m + n` independent camera calibrations using `calibrate_pcs`, with `pcs_measured`, `pcs_hybrid`, and `pcs_libraw_fallback` identifying matrix provenance.
- `raw_developer/` uses `LumixModelRegistry` to route `LumixCameraProfile` implementations, with `DC-S5M2` and `DC-S9` built in. It develops native `.RW2` files or `LumixRawFrame` objects through Photo Styles and up to two 33³ `.cube` LUTs to JPEG, with zero dependency on `raw_converter` or `encode_pana8`. See the [RAW developer guide](raw_developer/README.md).
- `workflow.py` (`PhotoWorkflow`) composes both layers for Studio and the unified CLI. In `jpg_only` mode it passes a converted `LumixRawFrame` directly to the developer.

A target writer owns the WB quantization unit, shell tag layout, and mosaic encoder. The S5M2 encoder keeps the fused matrix and Pana8 path. A camera profile supplies native RW2 tags, sensor normalization, log encoding, lens tables, exposure response, and style mixing. Studio checks compatible Bayer patterns, signal ranges, and WB units before offering JPEG output. Combined output also requires a native RW2 reader for the target.

For source adapters, target writers and profiles, calibration, and regression checks, see the [camera onboarding and PCS calibration SOP](../docs/CAMERA_ONBOARDING_SOP.md).

## Studio backend

From the `converter/` directory, run `python -m workflow photo.NEF -o /existing/output --output-mode jpg_only --collision rename --exposure -0.5 --wb-temp 25 --wb-tint 10` (or `python -m raw_developer photo.RW2 -o /existing/output` for native Lumix RW2 only). Exposure uses EV from −3 to +3. Both relative white-balance controls range from −100 to +100. The workflow CLI defaults to `rw2_and_jpg` and reports a JPEG filename collision as an error. Studio defaults to `jpg_only` and asks how to handle conflicts at export time. JPEG-only conversion passes a `LumixRawFrame` directly into `Developer.develop_frame()` without writing an intermediate RW2. RW2-only export accepts an existing RW2 as a completed skip.

A shell can create `studio_server.StudioServer()`, call `start()` for the loopback URL and call `stop()` on close. Send the instance token in `X-Studio-Token` to `/api/bootstrap` for the queue, settings, assets and batch state. EventSource clients use `/api/events?token=…`. Stop requests finish the active photo. The managed LUT copies, settings, and presets accessed through the backend storage API live under `~/Library/Application Support/Lumet/`.

Preview textures contain physically oriented, linear as-shot RGB and alpha in little-endian float16. Style packs contain 2,048 gamma floats, two red-fastest 33³ RGBA tables and 2,048 tone floats, all little-endian float32. The preview uses one RGB sample per Bayer quad before resizing. The full-resolution export also performs demosaicing, detail processing and applicable lens corrections.
