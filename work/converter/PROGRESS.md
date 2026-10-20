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


## Stacked controls and queue clear — 2026-10-19

Relabeled the output field 输出目录, placed matching-size 选择 / 打开 keys to its right, and stacked both dials on the left beneath it with the conversion control centered to their right. Added a compact 清空 physical key on the film rail border. Clear empties all queue entries and results, resets count/selection/scroll, preserves source files and ignores stale preview tokens. It is disabled during conversion. Reserved scrollbar space before allocating the resizable film canvas so the position rail remains visible at minimum window size. Twenty-four tests cover the engine, existing interactions and complete-queue clearing with safe source preservation.


Dial spacing refinement — 2026-10-19: shortened both setting displays by approximately 18% with a 440px maximum, increased separation from the knob markings by 16px, and aligned panel titles to the new display position. The remaining space forms a clear margin before the conversion-control divider. Existing choices and control behavior are unchanged.


Conversion-key depth refinement — 2026-10-19: added a recessed mounting socket, visible casting sidewalls, a raised beveled face with restrained tonal shading, and a layered metal timer hub with directional highlights and a cast lever shadow. Pressing lowers the face, lettering and mechanism together by 3px while the mounting socket stays fixed. Progress and conversion callbacks are unchanged.


Repositioned the vertical separator dynamically to the midpoint between the shortened LCD right edge and the conversion-key left edge, preserving balanced whitespace as the window resizes.


Changed the centered engraved title to “Zf to Lumix”, retaining its native script face and directional engraving treatment.


## Border import drawer — 2026-10-19

Removed import-on-click from blank film and perforations. Added a matching 64×28 physical 导入 key immediately left of 清空. Its downward drawer uses the existing dark control-plate colors and beveled physical keys for 导入文件 / 导入文件夹, replacing the native Tk popup menu. Both options retain native file/directory pickers. Drawer supports toggle, outside-click and Escape dismissal, arrow/Tab/Return/Space navigation, and closes/locks during conversion. Native NEF drag/drop remains unchanged. Twenty-four tests pass, including both picker actions, drawer dismissal, button dimensions, inert blank film, conversion locking and existing conversion/film workflows.


Engraved title spacing: position “Zf”, “to” and “Lumix” as separately measured native text runs with explicit 26px / 12px gaps, keeping the complete wordmark centered and avoiding the script f/to swashes visually joining.


## Import dismissal and dial hit-area fixes — 2026-10-19

Moved outside-click handling from the late toplevel binding to a dedicated application-scoped bindtag installed before widget handlers. This closes the drawer even when the clicked widget stops event propagation, while preserving option activation and import-key toggling. Regression tests generate real press/release events and explicitly exercise a propagation-stopping handler.

Dial pointer operations now require a hit on the 34px-radius knob body. Presses on LCDs, labels, printed stops and surrounding panel cannot start a click or drag; wheel events change values only while over the knob. Dragging may continue outside the body only after starting on it. Removed the full-panel dashed focus rectangle; keyboard focus uses a restrained solid ring around the knob. All 26 tests pass, including pointer hit-area, drag arming, wheel location, drawer dismissal, existing conversion, drag/drop and safe queue operations.


## Single calibration dial — 2026-10-19

Removed the lens-handling control from the desktop panel at the user's request and reduced the control plate height by one dial row. Color calibration and the conversion key remain balanced in one row; the film area gains the released space. Desktop conversion now explicitly passes neutral lens handling, as confirmed by the user: do not apply donor-template distortion or shading correction. CLI conversion options and the core engine are unchanged. Option-dispatch regression checks assert the neutral desktop policy.


The import drawer now uses a local pointer grab with root-coordinate hit testing, releasing it on every dismissal. This handles outside events delivered to the popup itself, consumes the dismissal click before it can operate underlying controls, and is covered by an explicit redirected-event/grab-release regression. Removed the idle NEF→RW2 caption and vertically centered the idle conversion label; active progress/completion counts remain.


## Direct file import — 2026-10-19

The user canceled further drawer-dismissal work and requested direct file selection. Removed the complete import drawer, folder-picker action, pointer capture, dismissal bindtags, focus hooks and hit-testing logic. Import key, File menu and Command/Ctrl-O now open the native multi-file NEF picker directly; canceled selection preserves the current queue. Blank film remains inert and existing drag/drop behavior remains available. Other console, single calibration dial and neutral lens-policy changes are preserved.

## Gate lettering and processing ticket — 2026-10-19

Aligned frame numbers and filenames to the full landscape gate rather than the visible thumbnail, so portrait images retain the same lettering space as landscape images. Filename truncation reserves the measured number width and a gap. Replaced the empty-strip slogan with a responsive warm-paper processing ticket, dark red print, perforated claim stub and 待冲扫 stamp. Verified both states in the desktop interface; all 25 tests pass, including the updated portrait alignment and non-overlap regression.


Label refinement — 2026-10-19: replaced the processing ticket with a simple warm-paper lab label. Its only text is a random six-digit number, local date and E-6. Removed all ticket headings, claim-stub elements, stamp captions and import instructions. The number is generated once per film-strip session so repainting does not change it.


## Consolidated conversion results — 2026-10-19

Moved the batch outcome and success/failure counts into the conversion button, replacing its post-conversion processed/total count and removing the duplicated lower-left summary. Button headings distinguish 转换完成, 部分失败, 转换失败 and 已停止; active percentage/count behavior and per-photo error details remain available. Retry clears previous totals before processing. Verified the completed button visually; regression coverage includes success, mixed results, failure, stop and retry.


## New batch reset — 2026-10-19

Clear now resets the conversion button, including counts, outcome, lever progress and any pending progress animation. After any terminal batch outcome, the next valid import replaces the previous queue and results before adding fresh records; this applies to the picker, drag/drop and macOS file-open events. Canceled/invalid imports preserve the previous batch, and pre-conversion imports still append. Fresh tokens reject stale thumbnails even when the same source is reimported. Regression coverage verifies reset, animation cancellation, all terminal outcomes, canceled import, stale thumbnails and source preservation.


## LCD for every changing panel readout — 2026-10-19

Replaced engraved conversion-button text with a recessed two-line LCD using the existing electrode renderer, covering idle, running, completion, failure and stopped states. Widened the physical key to preserve room for both outcome counts. Contextual notices now use a matching LCD that is hidden when empty; count, directory and calibration displays retain their existing LCDs. Static engraved labels and film-strip lettering retain their treatments. Verified the smallest supported window visually, and added regression coverage for LCD-only button lettering, electrode bounds, and contextual notice binding/visibility.

## Retro skeuomorphic application icon — 2026-10-19

Replaced the flat application icon with a textured maple cabinet, olive metal faceplate, silver mechanical lever, green dot-matrix LCD and photographic film. Saved the transparent master and generation prompt under assets, and added build_icons.py to package the macOS ICNS and Windows ICO. Verified alpha transparency, decoded both icon containers and inspected the 32px rendition. Rebuilt the local macOS application with the new ICNS; the Windows icon asset is updated for its next platform build.


## Integrated macOS window controls — 2026-10-19

Enabled the Aqua fullsizecontentview style so the wooden surface extends beneath the native red/yellow/green controls, removing the separate white title strip. Hide only the native title text through AppKit while retaining the window title for system menus and accessibility. The native titled/closable/miniaturizable/resizable window and WM_DELETE_WINDOW callback remain intact; no borderless override or replacement traffic-light buttons. Other platforms and older Tk versions retain standard chrome. Visually inspected the top of the window and verified native minimize/restore, original control availability and platform fallback behavior.


## Physical window-control mounting plate — 2026-10-19

Added a recessed olive-metal mounting plate and individual silver collars, socket shadows and directional highlights behind the native traffic-light buttons. Read native NSButton bounds in content coordinates at initialization so the passive canvas metalwork matches the real controls rather than assuming fixed positions. Cache the bounds before repainting, since AppKit may release the native window before Tk finishes child-canvas teardown. The plate has no mouse bindings and is hidden in full screen; AppKit still owns button appearance, hover and actions. Verified the close-up rendering and native control/mount alignment, minimize/restore and existing interface behavior.


Window-control refinement — 2026-10-19: removed the shared metal mounting plate and bright silver collars at the user’s request. The native buttons now sit in individual shallow wooden recesses with narrow brown shadows and a fine warm lower bevel. This keeps the cabinet continuous and the control treatment understated. Native geometry, hit areas and window actions are unchanged.


## Fixed conversion key and permanent compact readout — 2026-10-19

Replaced the temporary full-width notice LCD with a permanent 310px-wide, two-line screen directly below the matching-width conversion key. The key now carries only the fixed engraved 转换 label while retaining its animated mechanical lever. Progress, terminal outcomes and contextual notices share the new readout; idle and reset states show 留住光影. Notices are shortened for this screen, and multiline LCD text is fitted per line. Increased control-panel space and centered the calibration dial against the button/readout group. Visually checked idle and success layouts at 980×800; all 32 tests pass, including fixed label, readout bounds/alignment, persistent screen geometry, notices, batch reset, retry and failure/stop behavior.


Conversion footer refinement — 2026-10-19: reduced the fixed 转换 engraving from 23pt to 16pt, added 22px clearance above the key, and reduced the permanent readout from 58px to 34px. Progress and outcomes now use compact single-line text, keeping the LCD visually subordinate to the physical key. All 32 tests pass, including permanent-screen layout, status/result display and batch reset.


Idle slogan — 2026-10-19: changed the idle/reset text to “At the Heart of the Image” and aligned the compact readout to the left. Added a hand-designed monochrome camera glyph to the existing LCD electrode renderer, following the text in the same green pixels. Adjusted the safe text-fitting margin so the complete slogan and camera fit without truncation.


LCD baseline correction — 2026-10-19: replaced per-character vertical centering for Latin LCD glyphs with a shared baseline. Capitals, lowercase letters and digits now align naturally, while descenders such as g stay below the baseline. The hand-drawn camera glyph and CJK cell placement are unchanged. Added a raster regression for aligned non-descenders and preserved lowercase descenders.


## High-resolution strip scrolling and progress-following playback — 2026-10-19

Added Tk 8.7/9 TouchpadScroll bindings alongside conventional wheel and Shift-wheel support. Decode the packed signed horizontal/vertical deltas with Tk’s native helper, use the dominant axis for diagonal gestures, and scroll at pixel resolution without requiring keyboard focus. Traditional wheel steps remain comfortable and X11 button-wheel fallbacks remain available. Replaced jump-to-visible behavior during conversion with a frame-rate-independent eased viewport target derived from actual batch milestones and completed-file counts. The active frame approaches the viewport center within strip bounds; movement settles without inventing progress, manual browsing interrupts it until the next milestone, and clearing or closing cancels callbacks. Stops retain the last actual progress. All 35 tests pass, including generated dual-axis input events, intermediate animation positions, settling, manual interruption, batch completion, stop and clear/reset.

## Photographic instrument refinement — 2026-10-19

Implemented the approved concept direction without any stop/pause conversion control. Three calibration detents bound pointer, wheel and keyboard travel; dragging previews the pointer and release commits the nearest stop. The conversion key stays depressed during actual work. Refined restrained maple grain, matte mounting margins, resin-key shading, LCD glass, darker masking and shaded film perforations. Selection uses small registration corners; per-photo states use text and symbols outside the photo.

Right-click now opens explicit detail/remove actions, with removal disabled while running. One-step Undo Remove restores queue order, selection and details using fresh thumbnail tokens; available as a border key and Command/Ctrl-Z. Import, Clear and conversion invalidate it. Added a folded batch label and paper record/detail overlay with actual outcomes, captured output directory, scrollable per-photo actions, keyboard navigation, Escape dismissal and locating the selected frame. Batch numbers change on valid new-batch imports. Running cards refresh from actual results and retain scroll position. Native file pickers remain unchanged.

Visual QA caught and fixed a macOS Canvas-window stacking issue by mounting the overlay within the film container. Paper cards use matching physical keys and a subtle scroll rail rather than white native controls. Regression coverage includes card visibility/hit testing at 980×800, mixed results, detail/location, new-batch reset, undo ordering/stale previews, explicit context removal and dial release/end stops. The local macOS application is built at work/converter/dist/Zf2Lumix.app (the existing ~/Applications symlink points here). RAW conversion algorithms unchanged.

Final validation: all 38 unit/desktop tests pass, including a visible/hit-testable record overlay and reserved 28px action row at minimum size. PyInstaller macOS build and git diff whitespace checks pass. Packaged app launch, native import and record-card rendering were inspected; the final computer-use follow-up timed out, so the last action-row adjustment is covered by desktop layout tests rather than a fresh screenshot. Windows packaging was not run on this Mac.

## Inspection-card dismissal repaint — 2026-10-19

Reproduced the reported stuck card with native pointer-event logging. Close did execute: visible became false, the place manager was removed, and winfo_ismapped returned zero, while the screenshot still showed the complete paper card. The inactive card was a stale macOS Tk Canvas backing image, explaining why its visible buttons no longer responded. The earlier deferred-dismissal/button-binding change did not fix this and has been removed.

Dismissal now queues full-area Expose events for the album background and its mapped descendants after unmapping the card. This repaints both the film and scroll canvases. Native mouse presses/releases on the actual Close button were verified twice for inspection details and once for batch records; each screenshot showed the card disappear. A subsequent native click reached FilmStrip, and keyboard selection/reopening worked. A temporary diagnostic launcher aligned the unchanged application window with the native pointer because computer-use coordinate clicks were otherwise delivered at the physical cursor's fixed position; no diagnostic geometry or logging was added to the application.

Added a regression covering button dismissal, full underlay exposure and restored strip input for both card modes. All 25 tests in test_desktop_ui.py pass. Rebuilt and replaced both local macOS application outputs; the existing ~/Applications symlink still targets dist/Zf2Lumix.app. The rebuilt package was launched and the sample imported. RAW conversion code was not changed.

## Project memory established — 2026-10-19

Recorded the dismissal root cause, ineffective first repair, native-click targeting failures and verification boundaries in [the experience document](../../docs/lessons/2026-10-19-inspection-card-dismissal.md). Added the repository-level [memory index](../../MEMORY.md) and [agent entry instructions](../../AGENTS.md), and linked them from the converter README so later tasks can retrieve and maintain these lessons. Observed coordinate mismatch is distinguished from unverified tool/platform internals; source-interface mouse validation is distinguished from packaged-app checks.

## 2026-10-20 — 保持布局的材质绘制精化

- 参照展示页，细化木框、面板倒角与接缝、螺丝、旋钮、浅色实体按键、蚀刻文字和液晶背光；保留原有拨杆、刻度、文案、布局和交互。
- 绘制集中在 `retro_ui.py` 与 `camera_controls.py`；未改应用装配与转换逻辑。
- 源码窗口截图已检查；25 项桌面回归通过。材质缓存和紧凑按键位图缩放规则见 [经验记录](../../docs/lessons/2026-10-20-material-rendering.md)。
- 本地 `.app` 与独立运行目录已重新构建，深度严格签名校验通过；通过应用包路径启动并检查最终截图。`~/Applications/Zf2Lumix.app` 仍链接到该产物。当前启动的是此次新包；Windows 未验证。

### 2026-10-20 — 根据局部参考再次细化

- 面板/LCD 改为方向性内阴影和下沿细亮边，去掉对称亮框；蚀刻文字增加浅切口的上下光影。
- 液晶英文与数字改用展示页同款 VT323，字符占位、中文字体与全部文案保持不变。
- 25 项桌面回归通过，源码实际截图检查完成；经验补充在同日材质记录中。
- 二次调整后的新包已重建、通过深度严格签名检查，重新启动并核对最终画面；当前运行窗口为本次新包。

### 2026-10-20 — 展示页同款旋钮

- 颜色校准旋钮改为深绿哑光盘面、细密径向齿圈、柔和下投影和短米色指示条，去掉旧中央帽与长指针；保留原档位角度与操作。
- 按用户追加要求，直径由约 68 增至 76 逻辑像素（约 12%），中心不动；命中半径同步改为 38，三档标签半径增至 52，焦点轮廓随之调整。
- 放大后的最终版本 25 项桌面自动回归通过；新包重建及严格签名校验通过，已启动并核对实际画面。未执行原生鼠标点击验收。

### 2026-10-20 — 冲印记录的手写填写与印签操作

- 将记录中的动态值与固定表单标签区分：前者采用内置文楷与灰蓝墨色，后者保留印刷字体；标题、文案和动作不变。
- 行内操作去掉绿色下划线，改为纸面印签样式；保留行点击回调、悬停指针与底部键盘操作。
- 25 项桌面测试通过，临时样例记录源码截图检查完成。构建新包后保留用户当前应用进程及其导入批次，需下次启动使用更新。

### 2026-10-20 — 统一纸卡与详情来源

- 冲印记录和检片详情统一为印刷模板、灰蓝手写动态字段、纸面印签动作；收起与底部按钮也改为印签，行内印签左右增加普通空格留白。
- 详情入口显式传递 `from_batch`；直接打开只显示收起，从记录打开保留返回记录/定位照片，刷新保持入口来源。
- 增加来源切换、刷新保持、返回回调及行内留白回归；源码临时样例窗口已检查记录页及直接详情画面。
- 最终 26 项桌面回归通过，新包重建和深度严格签名校验通过；源码预览检查了记录页、直接详情和记录来源详情。保留用户正在运行的旧包及其批次，下次启动生效。

## 2026-10-20 — 校准旋钮与液晶比例调整

- 依据局部示意放大旋钮并下移，为标题和三档文字留出空间；可见直径约 106px，命中半径 56px、标签半径 68px、焦点框同步。
- 校准 LCD 左缘 x=210、宽 186–205px，上缘 y=46、高 45，与上方输出目录 LCD 的可见玻璃等高；“颜色校准”左缘与 LCD 左缘对齐，文字与屏幕作为一组排列。使用更紧凑的文字边距，当前完整中文文案仍可显示。
- 源码 Tk 窗口截图检查完成；桌面测试坐标已同步，本次未运行测试。最终 macOS `.app` 构建和深度严格签名验证情况在下方续记。
- 保留当前已启动的旧 `.app` 进程，未强制关闭；新包下次启动生效。无 Windows 构建/验证。
- 详细尺寸和验证边界见 [材质与比例经验](../../docs/lessons/2026-10-20-material-rendering.md)。

### 同日布局复核

- 按用户反馈将“颜色校准”改为与 LCD 左边缘对齐，并将校准屏下移 10px；屏幕高度按可见玻璃设置为 45，和上方输出目录 LCD 的实际可见区域一致。
- 源码窗口截图确认标题和屏幕排布、完整校准文案和旋钮留白；未运行测试。
- 最终 PyInstaller 构建成功；`codesign --verify --deep --strict` 确认包在磁盘有效且满足签名要求。旧 `.app` 进程继续运行，不强制关闭；更新在下次启动生效。Windows 未验证。

### 2026-10-20 — 全窗登记页与毛玻璃背景

- 冲印记录和检片详情共用的大号登记页改为覆盖应用内容区；页面展开时先截取底层界面，做高斯模糊和暖灰玻璃叠色，无法截图时显示低对比度底色。
- 冲印记录改为三列缩略图清单，每张保留查看详情和定位照片；检片详情并排显示单张缩略图与记录内容。缩略图加载完成后，已打开的登记页同步刷新。
- 第一轮完整测试发现 Tkinter `Canvas.lower()` 被解析为画布标签操作，展开时抛错；改用 Tk 窗口层级命令后修复。
- macOS Python 3.12.11 下完整 40 项测试通过。源码窗口加载两张 NEF 后检查冲印记录与单张详情截图；缩略图和登记内容正常，Escape 收起后胶片与面板恢复。
- 原生鼠标探针记录到点击落在应用窗口外（`winfo_containing` 返回空），未计为鼠标按钮验收；页面入口以键盘方式验证。
- PyInstaller 6.22.3 重建 arm64 `.app` 成功，`codesign --verify --deep --strict` 通过；`~/Applications/Zf2Lumix.app` 仍指向 `dist/Zf2Lumix.app`。从打包程序路径启动并载入两张样片，截图确认记录/详情页面，Escape 后底层恢复。Windows 未验证。
