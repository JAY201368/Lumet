# Zf2Lumix 1.0 — completed local converter delivery

## Continuous film and in-strip management — 2026-10-18

Removed the three photo-management toolbar buttons. Clicking unoccupied film or its perforations offers Import Photos / Import Folder, followed by the corresponding native system picker. Photo/edge clicks select; right-click on an already-selected photo or Backspace/Delete removes the whole selection from the queue only. Drag/drop, multi-selection, details and conversion locks remain available.

Replaced individual paper cards and stationary perforation borders with a continuous dark film base, capsule perforations, larger image gates, and amber filename/frame-number edge lettering. Photos, lettering and perforations share canvas scroll coordinates. The borderless slider now sits below the film on the paper background. Twenty-one tests cover file/folder imports, removal behavior, unchanged source files, photo/lettering scroll synchronization, previews, conversion options, progress and stopping. Default/minimum window geometry visually checked. Conversion engine unchanged.

## Film-strip interactions — 2026-10-18

Added native in-window NEF/folder drops using tkinterdnd2/TkDND, including a platform-specific packaging hook and pinned dependency. Replaced the table with a horizontal contact strip: bounded background preview reader, sequential paper-to-photo reveal, selection/range/multiple removal, scrolling and per-frame result markers/details. Embedded previews respect source crop/orientation; no-preview files remain convertible. Removed items discard stale thumbnail results.

Replaced calibration/lens dropdowns with keyboard-accessible camera dials that retain all original engine choices. Replaced the standalone progress bar and stage text with an FM2-inspired lever inside the conversion button. The lever follows real core milestones and completed-file counts, freezes below 100% on early stop, and preserves the existing finish-current-photo behavior. RAW conversion code is unchanged.

Eighteen tests pass, covering preview crop/orientation, Unicode/space-containing drop paths, deduplication, locked controls, option dispatch, terminal progress, errors, early stop, stale thumbnail rejection and horizontal scrolling. Default 1080×850/minimum 980×800 windows checked. A real JAY_3989.NEF conversion passed through the new GUI with milestones 2/18/43/72/100%, one successful output and an unchanged source hash. Windows has not been visually verified.
User requested a complete converter under the explicit working assumption that existing color mappings generalize. Implemented standalone Apple Silicon macOS app + CLI, built-in image-free templates/profiles, source WB inference, ISO/illumination interpolation, metadata and previews, neutral/template lens policies, safe batch processing and audit JSON. Full 16-NEF batch passed. ISO800 raw arrays/WB match prior validated candidates; Adobe decodes both exactly. Frozen CLI, Unicode paths, orientation6/ISO640 and real background-worker failure isolation passed; five unit tests passed. App layout and file picking observed via CUA. Final bundle in outputs/Zf2Lumix. New metadata/default lens paths have not been rendered again by LUMIX Lab; do not claim otherwise. No additional model fitting or new-scene validation required under user's accepted assumption. Further changes await user feedback; do not keep modifying models on heartbeat alone.

## Interface refresh — 2026-10-18

Reworked the desktop presentation with warm paper colors and procedural grain, serif typography, camera/album/folder/dial icons, a film-perforated queue, and a shutter-style conversion button. No changes to the conversion engine, profiles, CLI, file formats, or conversion policies. User explicitly requested no unsolicited decorative copy; keep labels and instructions functional, with no slogans or decorative English headings.

Twelve existing tests pass. GUI smoke checks cover default 1040×820 and minimum 940×760 layouts, duplicate imports, empty/list transitions, locked controls, conversion-option dispatch, completion styling, and removal. Final window visually inspected. macOS build: `work/converter/dist/Zf2Lumix.app`. Windows appearance has not been inspected on Windows.

Typography correction: user rejected the rasterized ink effect as mosaic-like and supplied a reference with crisp, characterful monospaced text. Removed all bitmap text, grain masks, artificial ink damage and per-character compositing. Bundle unchanged OFL fonts (LXGW WenKai Mono for body/controls; VT323 for the title), register them only for the application process, and render labels, buttons and canvas text natively at display resolution. Preserve paper colors, photography controls, functionality and existing copy. Installed native fonts remain fallbacks.

Register fonts before creating Tk to avoid its family cache retaining fallback faces; the macOS bundle also declares its font resource directory. Source and frozen smoke checks explicitly verify the selected font families. Both pass, as do the twelve existing tests, native-control workflow checks, default/minimum window geometry, bundled font/license integrity and macOS signature verification. Final packaged window visually verified with the intended fonts.

## Windows port — 2026-10-17
Windows x64 source port added: platform helpers, UTF-8 metadata, Unicode-safe native encoder paths, Ctrl shortcuts, ICO, Windows PyInstaller spec, build/relocation verification scripts and manual CI workflow. Eight unit tests pass on macOS; rebuilt portable C++ encoder converts real orientation-6 ISO640 NEF with all 24,080,064 samples matching on both readbacks. Hidden Tk/helper smoke test passes on macOS. Windows dependency wheels exist. No Windows VM installed; Windows executable has NOT been built or tested. Deliverable outputs/Zf2Lumix-Windows is a source/build kit, not an EXE release. Existing macOS app left unchanged.

## In-camera NEF crops — 2026-10-17 / v1.0.1

Before changes, initialized Git at the project root and committed baseline `84106bb`, tagged `baseline-before-cropped-nef`. RAW samples, generated delivery bundles and caches remain on disk outside Git.

Replaced the hard-coded full-frame input geometry check with bounds-checked LibRaw crop coordinates. Keep the original 125/126 scale and even RGGB alignment; encode a centered inset in the unchanged 6008×4008 S5M2 codec shell. Synchronize Sensor*Border, Crop*, MakerNote image dimensions and all JPEG preview dimensions. Both RAW readbacks now verify crop coordinates as well as all samples. Audit JSON records source/output geometry.

Real sample JAY_3989.NEF: source inset 4032×4032, output 4000×4000. An independent expected-array calculation matches every encoded sample. Adobe DNG Converter preserves every RAW sample and reports a 4000×4000 default crop. All 16 original full-frame calibration samples produce RAW arrays and WB identical to the baseline. Twelve unit tests pass, including crop geometry, bounds, phase, metadata and previews. The rebuilt standalone macOS app passes GUI/helper smoke tests, real square conversion and signature verification. Detailed results: `crop-validation.json`.

LUMIX Lab could not launch on this Mac (authentication error / NSPOSIXErrorDomain 80); the new crop path has not been rendered by Lab. Windows shares the fixed engine but a Windows binary remains unbuilt and untested. New delivery: `outputs/Zf2Lumix-1.0.1`; earlier deliveries remain available.


## Red-maple console — 2026-10-18

Replaced the paper shell with a restrained procedural red-maple cabinet, centered native script engraving, a recessed film rail and a screwed dark control plate. Counts, output path and both dial values share inset green illuminated displays. Output selection and reveal actions use physical keys. Removed the subtitle, queue/settings headings, guide entry, version footer and stop button/menu command. Safe finish-current behavior on close is retained. Conversion engine, import/removal, thumbnail development and timer progress behavior remain unchanged. Film edge numbers and filenames now align to the actual visible preview's left and right edges, including portrait frames.

Panel typography uses native Heiti SC / sans-serif fallbacks and Menlo / monospaced fallbacks for appliance-like display lettering. The former typewriter fonts are no longer selected. The title keeps its requested script face. No bitmap text or decorative copy was added. Twenty-three tests cover the existing engine and interactions plus display binding, removed controls, minimum geometry and portrait-edge alignment.


## Console lettering correction — 2026-10-18

Panel and key legends now use paint-filled shallow engraving, with a restrained directional cut highlight instead of flat overlaid text. LCD windows alone use fixed 18-row on/off character cells drawn as whole square electrodes, including Chinese, Latin and numeric values; ordinary panel and film lettering remain native. Cached glyphs and the shared width calculation preserve display fitting and option/output bindings. Removed the one-pixel header spacer that visibly covered the wood at the center of the engraved title; header spacing now belongs to the rail margin. No conversion or film-interaction changes.
