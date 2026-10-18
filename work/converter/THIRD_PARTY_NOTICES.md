# Third-party components

These local macOS / Windows bundles include Python, NumPy, Pillow, OpenCV (headless), rawpy/LibRaw, Tcl/Tk, and the PyInstaller bootloader. Package-provided license notices are in `licenses/`; Python and Tcl/Tk notices also accompany their runtime files where supplied. The RAW encoder is independently written, informed by the public RawFormat 8 decoder and metadata interpretation in LibRaw by Alex Tutubalin and contributors.

- rawpy 0.27.1: https://github.com/letmaik/rawpy (MIT). LibRaw 0.22.1: https://github.com/LibRaw/LibRaw (LGPL 2.1 / CDDL alternatives; see supplied LICENSE.LibRaw). LibRaw is dynamically linked; the bundle may be rebuilt with a compatible replacement library.
- NumPy: https://numpy.org/ (BSD and bundled third-party notices).
- Pillow: https://python-pillow.org/ (MIT-CMU and bundled dependency notices).
- OpenCV: https://opencv.org/ (Apache 2.0 and third-party notices).
- ExifTool 13.00 (macOS) / 13.59 (Windows) by Phil Harvey: https://exiftool.org/; distributed under the same terms as Perl (Artistic License or GPL). Its unmodified Perl source is bundled in `vendor/`; each module includes attribution. The macOS system Perl runs version 13.00, with user configuration disabled. The Windows build bundles the official ExifTool 13.59 x64 launcher and complete `exiftool_files` runtime (including Perl and its notices); it does not use a system Perl. User configuration is disabled on both platforms.
- Python: https://www.python.org/ (PSF license).
- Tcl/Tk: https://www.tcl-lang.org/ (BSD-style license).
- PyInstaller: https://pyinstaller.org/ (GPL with bootloader distribution exception).
- LXGW WenKai Mono Regular 1.530 by LXGW: https://github.com/lxgw/LxgwWenKai (SIL Open Font License 1.1; `licenses/fonts/LXGWWenKai-OFL.txt`). Bundled unchanged, loaded only in the application process.
- VT323 by Peter Hull: https://github.com/google/fonts/tree/main/ofl/vt323 (SIL Open Font License 1.1; `licenses/fonts/VT323-OFL.txt`). Bundled unchanged for the display title.
- tkinterdnd2 0.6.1: https://github.com/Eliav2/tkinterdnd2 (MIT); includes TkDND 2.10.1 by George Petasis (permissive Tcl-style license). The native extension matching the build platform is bundled for offline file drops. Notices: `licenses/tkinterdnd2/`.

S5M2 structural templates and calibration parameters were derived from the user's supplied files for this project. Donor photograph pixels and embedded thumbnail image pixels are not included in the template assets. These camera-derived assets have no newly asserted third-party redistribution license. This package is delivered for the user's local use; public redistribution requires a separate review of asset rights and dependency obligations.

No Nikon or Panasonic affiliation or endorsement is implied.
