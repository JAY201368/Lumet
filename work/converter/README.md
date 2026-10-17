# Zf2Lumix 1.0

Offline macOS utility for full-resolution 14-bit Nikon Zf NEF → S5M2-compatible RW2. User documentation is in `使用说明.html`. Built on macOS 15.7.5 / Apple Silicon; bundled app does not require a Python installation. System Perl at `/usr/bin/perl` runs the bundled ExifTool metadata reader. No network calls or runtime downloads.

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

## Build

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/pyinstaller --noconfirm Zf2Lumix.spec
```

The included compact templates and profiles are ready for use. `prepare_assets.py` is a project-specific, one-time provenance script referencing the original experiment workspace; it is not required to run or rebuild the supplied converter. Templates contain metadata, not donor photo pixels. The included ARM64 encoder binary can be rebuilt from `encode_pana8.cpp`.

## Design and limits

- Two illumination calibrations; select/blend using the source camera's as-shot red/blue WB ratios, not scene brightness. Matrices interpolate in log2 ISO. ISO800 deliberately retains the already-validated 400/1600 interpolation.
- Infer target as-shot WB by mapping the neutral source vector through the RGB matrix, with calibration-anchor residual correction. Raw IFD and Panasonic MakerNote WB are updated together. Exact calibration anchors reproduce old WB levels.
- Preserve source exposure/time/orientation metadata. Panasonic model identity is required for rendering compatibility. Some unpublished Panasonic metadata is necessarily retained. Source lens identity is stored in the audit JSON, and in the default mode the human-readable lens name is updated.
- The default neutral lens policy disables the known donor distortion and shading flags and recomputes distortion-table checksums. It is not a Nikon lens-correction engine. Template mode preserves the earlier experiment's lens-rendering parameters.
- Two full-file LibRaw readbacks compare all 24,080,064 intended mosaic samples. Full/small JPEGs and thumbnail are regenerated using LibRaw. These previews do not emulate the official STD style.
- Sequential conversion bounds peak memory; temporary files live on the output filesystem and are cleaned up. Atomic hard-link publication refuses to overwrite existing files. Input files are never modified, and hashes are checked before publication.
- The user explicitly elected to proceed under the assumption that the color mapping generalizes. This is a product assumption, not newly measured scene-generalization evidence. New WB inference, automatic illumination interpolation, metadata and preview paths have local tests but are not yet newly validated in LUMIX Lab.

See `THIRD_PARTY_NOTICES.md` and `licenses/`. This is a local-use build, without Apple Developer ID notarization.

## Windows x64

Windows port and build instructions: [WINDOWS.md](WINDOWS.md). Run `build-windows.cmd` on Windows with Python 3.12 x64 and Visual Studio 2022 C++ Build Tools. The Windows EXE is not built or verified on this Mac. The existing macOS .app is unchanged.
