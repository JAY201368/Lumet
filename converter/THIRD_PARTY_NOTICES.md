# Third-party components

## Project license scope

The project's original source code is licensed under the MIT License in the repository-root `LICENSE` (copyright notice: Lumet contributors). Third-party code, fonts and other third-party components retain their own licenses and notices below; the project MIT License does not replace them.

The source selection includes `assets/profiles.json`, the project's sample-fitted color matrices and numeric white-balance references, as project calibration data under MIT. S5M2 target metadata is in `assets/targets/DC-S5M2/spec.json`. The sanitized RW2 compatibility templates described below are in `assets/targets/DC-S5M2/templates/`. Manufacturer software and other third-party works retain their own licenses.

The macOS and Windows application packages include the RAW development resources listed below. Original photographs stay outside the application package. Third-party license obligations apply to their respective components.

## Bundled dependencies

The Windows x64 package uses CPython 3.12.10 (embedded distribution), NumPy, Pillow, OpenCV, rawpy/LibRaw, pywebview with the WebView2 SDK and loader, pythonnet, clr_loader, cffi, pycparser, bottle, proxy_tools and typing_extensions. The runtime and wheel notices are under `_internal/`, including `packages/*.dist-info/`. Microsoft Edge WebView2 Runtime and .NET Framework are system dependencies. The native encoder, launcher and CPU kernels are compiled with Zig/Clang and link LLVM libc++ and MinGW-w64 runtime components. The Windows ExifTool 13.59 distribution includes Strawberry Perl and the Oliver Betz launcher. See `_internal/vendor/exiftool_files/` for its notices.

The macOS bundle includes Python, NumPy, Pillow, OpenCV (headless), rawpy/LibRaw, Tcl/Tk, and the PyInstaller bootloader. Package-provided license notices are in `licenses/`; Python and Tcl/Tk notices also accompany their runtime files where supplied. The RAW encoder is independently written, informed by the public RawFormat 8 decoder and metadata interpretation in LibRaw by Alex Tutubalin and contributors.

- rawpy 0.27.1: https://github.com/letmaik/rawpy (MIT). LibRaw 0.22.1: https://github.com/LibRaw/LibRaw (LGPL 2.1 / CDDL alternatives; see supplied LICENSE.LibRaw). LibRaw is dynamically linked; the bundle may be rebuilt with a compatible replacement library.
- NumPy: https://numpy.org/ (BSD and bundled third-party notices).
- Pillow: https://python-pillow.org/ (MIT-CMU and bundled dependency notices).
- OpenCV: https://opencv.org/ (Apache 2.0 and third-party notices).
- ExifTool 13.00 by Phil Harvey: https://exiftool.org/; distributed under the same terms as Perl (Artistic License or GPL). Its unmodified Perl source is bundled in `vendor/`; each module includes attribution. The macOS system Perl runs version 13.00, with user configuration disabled.
- Python: https://www.python.org/ (PSF license).
- Tcl/Tk: https://www.tcl-lang.org/ (BSD-style license).
- PyInstaller: https://pyinstaller.org/ (GPL with bootloader distribution exception).
- LXGW WenKai Mono Regular 1.530 by LXGW: https://github.com/lxgw/LxgwWenKai (SIL Open Font License 1.1; `licenses/fonts/LXGWWenKai-OFL.txt`). Bundled unchanged, loaded only in the application process.
- VT323 by Peter Hull: https://github.com/google/fonts/tree/main/ofl/vt323 (SIL Open Font License 1.1; `licenses/fonts/VT323-OFL.txt`). Bundled unchanged for the display title.

S5M2 structural templates were derived from the supplied RW2 samples for format compatibility. The release templates contain no donor RAW, preview or thumbnail pixels. They have been reconstructed from referenced metadata spans with donor serial numbers, timestamps, free-text fields, XMP, opaque DataDump and face/location containers removed; unused allocation bytes are zeroed. Generic camera/lens names, format structure, numeric calibration and encoder parameters remain. `template_assets.py` applies this cleaning during private asset preparation. No manufacturer firmware, photo-style table or executable is included in these templates, and no new license over third-party software is asserted.

No Nikon or Panasonic affiliation or endorsement is implied.

## Local RAW development resources

`raw_developer` contains independently implemented Python/Swift/Metal processing. The complete Studio workspace and application package supply these resources:

- `raw_developer/photoStyleLUT/` contains S5M2 photo-style tables from LUMIX Lab 3.1.0.
- `raw_developer/low-iso-prelut.json` and `raw_developer/wb-calibration.json` contain low-ISO and white-balance calibration from the SHA-256-verified TECHOR_FilterKit data region.
- `raw_developer/nr-parameter-curves.json` contains noise-reduction calibration values derived during local analysis.

The manufacturer's framework executable and Metal library are outside the source release. The project's MIT license covers its original implementation, and the manufacturer resources retain their original terms. The original software is not affiliated with or endorsing this implementation.
