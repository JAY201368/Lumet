# 当前项目状态与维护边界

原转换器状态整理于2026-10-30；RAW后端更新于2026-11-01，已运行下述针对性测试与真实文件流程。该轮未重新验证桌面界面或构建产物；2026-11-16 的公开发布验证见下节。

## GitHub 发布（2026-11-16）

公开仓库为 https://github.com/JAY201368/zf2lumix ，展示页为 https://jay201368.github.io/zf2lumix/ 。本轮由 `release/manifest.json` 选取 372 个文件，并附逐文件哈希记录 `SOURCE_SELECTION.json`，在 `outputs/github-release/` 建立独立 Git 仓库后推送。该目录是公开仓库的本地 checkout；日常研究工作区的 Git 历史继续留在本地。后续发布继续按清单同步公开 checkout。

根 `README.md`、`docs/index.html`、`docs/style.css`、`docs/showcase.js`、`docs/assets/`、`docs/guide.md` 与 `docs/raw-development.md` 为新增公开展示和使用材料。GitHub Pages 从公开仓库 `main` 分支的 `/docs` 发布，内部 CURRENT、经验、归档及研究文档继续排除。

公开 macOS 下载包使用新增 `converter/Zf2Lumix-desktop.spec`，从清单导出的源码构建 NEF → RW2 桌面功能，附项目许可证、依赖与清理后的模板。原 `Zf2Lumix.spec` 保留本地显影后端整包配置。成品文件、SHA-256 及脱敏检查记录在 `outputs/publication-work/`，发布版本为 `v1.0.1`。

本轮通过 9 项转换核心、2 项模板清理和 4 项导出检查。macOS 15.7.5 / Apple Silicon 成品通过启动自检、原生拖放绑定、字体、ExifTool、中文路径编码器、签名与全部 16 组模板哈希检查。成品命令行完成一张全幅、一张方形裁切真实 NEF 转换，每张 24,080,064 个 RAW 样本回读差异为 0，裁切与原片哈希核对通过。展示截图取自当前源码的实际三张照片转换批次，页面已检查整页排版、截图切换、资源加载与浏览器错误。原生鼠标点击回归、Windows 实机和 Lab 新路径渲染仍属于原有未完成验证。

2026-11-16 发布文案修订：按用户要求移除公开材料中的 Windows 介绍及未完成事项描述，公开源码清单调整为 371 个文件。README、展示页、使用与后端说明、第三方组件介绍、Release 说明及应用包内文档同步更新。应用资源重新签名并检查归档完整性，`v1.0.1` 标签同步到修订提交。

## 产品与实现

2026-11-16 预发布文件整理：正式程序已从 `work/converter/` 移到根目录 `converter/`；`work/converter` 仅为本地研究脚本兼容链接，不是第二份源码。实验、原片、构建产物及已有研究记录保留在本地，未删除用户未提交工作。

发布候选文件由 `release/manifest.json` 逐文件限定。执行 `python3 tools/stage_release.py` 校验清单，执行 `python3 tools/stage_release.py --output outputs/source-release` 导出到新的目录；目标已存在时拒绝覆盖。导出包含 358 个候选文件：MIT 许可证、程序源码及既有技术说明、测试、构建配置、第三方声明与依赖源码/许可、项目拟合的 `assets/profiles.json` 及 16 组清理后的 RW2 模板。原预发布清单排除了 Git 历史、内部记录、原片、研究数据与现成本机二进制。当前新增介绍材料及公开下载见上方 GitHub 发布段落。`SOURCE_SELECTION.json` 随导出保存逐文件 SHA-256 和剩余发布事项。

NEF → RW2 的运行数据已补齐。`template_assets.py` 保留格式签名、目录偏移、编码及数值校准参数，清理供体设备/镜头/附件序列号、日期时间、自由文本、XMP、DataDump、人脸/位置容器及未引用字节；内嵌缩略图保留空分配区用于写入新 NEF 预览。`prepare_assets.py` 重新生成时同样调用清理；该脚本仍依赖本地实验数据，不作为公开运行/构建前置。清理后的模板 SHA-256 固定在发布清单，哈希缺失或不符时拒绝导出。原始模板仅在被忽略的 `outputs/template-originals-before-release-cleanup/` 保存本地备份。

项目原创源码和项目拟合校准参数按用户决定采用 MIT（根目录 `LICENSE`，署名 `Zf2Lumix contributors`）；第三方组件沿用各自许可证，不对原厂软件另授许可。显影后端的 `nr-parameter-curves.json` 及 LUMIX Lab 原厂格调/框架资源仍未纳入，JPG 显影不是独立可运行的公开发行版；本地 macOS 整包配置仍包含该后端，公开桌面构建另用 `Zf2Lumix-desktop.spec`。NEF → RW2 源码运行需安装声明的依赖并从随附 C++ 源码编译编码器；Windows ExifTool 运行组件由现有 Windows 构建脚本取得。保留第三方来源及分发义务核对。当前 Git 历史含未清理模板、本地研究和派生资产，不能直接将现有 Git 仓库转公开；后续以筛选后的文件建立新仓库。该预发布整理阶段的未发布状态已由本页上方 GitHub 发布记录更新。

2026-11-16 本轮验证：9 项转换核心、2 项模板清理及 4 项导出工具测试通过；全部 16 组模板的私有字段字节和组装文件元数据检查通过，模板编码参数与本地原始备份一致。直接从待发布源码在临时目录编译编码器，对日光、低照度两张 ISO800 真实 NEF 完成转换：每张 24,080,064 个 RAW 样本回读差异为 0，裁切回读通过，输出 6000×4000，源文件哈希不变。本轮未重新验收桌面交互、Windows 成品或 LUMIX Lab 渲染，不扩大既有画质/格调兼容性结论。

转换器版本常量为 1.0.1。产品行为和转换约束统一在 [转换器 README](../converter/README.md) 维护，面向使用者的操作说明在 [使用说明](../converter/使用说明.html)。全窗纸质登记页、毛玻璃背景、记录缩略图清单及详情预览已存在于源码，不再是早期仅限胶片区域的纸卡。

| 责任 | 当前代码 |
| --- | --- |
| 桌面入口（默认启动 Studio；`--legacy-tk` 保留旧 Tk 界面、`--cli` 与 `--self-test`） | `converter/app.py` |
| Studio 原生 macOS 壳（`pywebview` WKWebView、原生对话框/拖放、安全退出） | `converter/studio_app.py` |
| Studio 暗房 WebGL2 前端（单图调色/分屏/网格检片/LUT 库/批次报告） | `converter/web/` |
| Studio 本地 HTTP/SSE、队列撤销、逐张导出与停止 | `converter/studio_server.py` |
| Studio 格调包、线性预览纹理与 CPU 颜色对照 | `converter/raw_developer/preview.py` |
| Studio 托管 LUT、预设与设置 | `converter/studio_store.py` |
| 胶片选中/滚动、缩略图、单步撤销移除 | `converter/filmstrip.py` |
| 记录/详情共用页面、纸面动作、玻璃背景与底层重绘 | `converter/batch_card.py` |
| 材质、LCD、旋钮、实体键与原生窗口装饰 | `retro_ui.py`、`camera_controls.py`、`window_chrome.py`（均在 `converter/`） |
| 校准/白平衡、裁切、编码调度、回读、原片哈希和安全发布 | `converter/converter.py` |
| RW2 元数据、裁切字段、预览与文件组装 | `converter/rw2.py`、`encode_pana8.cpp` |
| 系统工具和路径差异、诊断、平台打包 | `platform_support.py`、`diagnostics.py`、两个 `.spec`、`windows/`（均在 `converter/`） |

离线运行使用随附的 profiles/templates；`prepare_assets.py` 是依赖原始实验目录的一次性来源脚本，不是日常构建前置条件。校准研究脚本和数据仍留在 `work/mapping/`、`work/lab-round1/` 及 `work/`，因为脚本间和资产来源仍引用这些路径；不因归档文档移动它们。

2026-12-09 源码验证使用 profiles 2.0.0。M1 Pro 上，指定的五张全幅 NEF 转换、回读和发布耗时 1.11–1.20 秒，方片为 0.82 秒。六份输出各回读 24,080,064 个样本，差异为零；Studio 从原片与对应 RW2 生成的缩略预览纹理逐字节相同。JPEG-only 路径生成了 6000×4000 成片。

两种光源各自的 8 档矩阵均由对应色卡拟合，绿色对角项归一至 1。按记录的绿色增益对齐曝光后，日光 ISO 100/200/400/800/1600 和暖光 ISO 100/400/800 在标准、自然、鲜艳、人像四套本地格调表上的 24 色块 ΔE00 中位数为 0.175–0.331。这是对校准色卡的拟合检查。四张明暗色卡实拍的归一化亮度拉普拉斯能量为原生像素对照的 100.56%–100.86%。

## 关键决策与证据边界

- 采用既有颜色映射可推广的工作假设，不要求重新采样才使用工具，也不把假设写成实测结论。2026-10-16 的 Lab 结果仅覆盖四张 ISO800 STD 导出、相同显影设置；不能推广为所有 Photo Style、新光源或新元数据路径均通过。依据：[mapping 历史进度](archive/mapping-progress-2026-10-16-to-20.md)。
- RAW 裁切使用 1:1 原生像素和偶数 Bayer 对齐，保留 6008×4008 编码外壳；Sensor*Border、Crop*、MakerNote 尺寸、JPEG 预览须一致。不能用伸缩方形图片来替代裁切。依据：`converter.crop_geometry`、`rw2.prepare_metadata` 与 [裁切历史记录](archive/converter-progress-2026-10-16-to-20.md)。
- 原片不修改；输出不覆盖同名文件，使用同文件系统临时文件和硬链接发布，校验原片哈希并对最终组装文件执行一次全样本、白平衡及裁切回读。不支持硬链接的输出盘不能满足当前发布方式。
- 公开文件以 `release/manifest.json` 为准：只纳入清理且固定哈希的兼容模板，不发布原始供体数据或原厂软件资源；第三方组件保留原许可。来源与范围见 [声明与 licenses](../converter/THIRD_PARTY_NOTICES.md)。

## 未完成验证与已知限制

| 事项 | 现有证据及解除条件 |
| --- | --- |
| Windows x64 成品 | 现存源码、构建与验证脚本；仓库记录未证明 EXE 实机完成。需在 Windows 构建、启动并带真实 NEF 运行验证。详见 [WINDOWS.md](../converter/WINDOWS.md) |
| 新裁切在 LUMIX Lab 的渲染 | 历史 LibRaw/Adobe 裁切与像素校验记录在 `converter/crop-validation.json`、`adobe_verification.json`；当时 Lab 因认证错误无法启动。需 Lab 恢复后实际导入/渲染裁切输出 |
| 新 WB 推断、自动光源插值、元数据/默认镜头路径的 Lab 效果 | 本地检查不替代 Lab 验收；需对应路径实测后才能扩大兼容性声明。更多 Photo Style、新光源、细节/噪声仍属证据缺口，不自动启动新拟合工作 |
| 最新全窗登记页的原生鼠标验收 | 2026-10-20 记录有源码/包截图及键盘操作，但鼠标落在窗口外，未计按钮验收；2026-10-19 的真实收起点击仅覆盖当时版本。需交互验收时核对实际接收控件和画面 |
| 构建与正在运行的版本 | 2026-11-16 公开下载包的构建与检查见上方发布记录；本轮截图来自单独启动的源码进程，其他历史安装包与进程版本继续独立核实 |

## RAW 显影后端（2026-11-01）

已新增可调用的 `converter/raw_developer`：NEF 经原有 neutral 转换后或直接输入 S5M2 RW2，选择16种照片格调，顺序应用至多两层33³ `.cube` 及独立浓度，导出 JPG。使用独立 Swift/Metal/Python 实现，读取本机已安装的原厂格调及校准数据，不执行原厂库。详见 [接口与使用](../converter/raw_developer/README.md)。`jpeg_export.py` 负责裁切后的方向、sRGB ICC、4:4:4编码、回读及不覆盖发布。macOS打包配置已纳入后端资源，但未执行新整包构建；现有 GUI 尚无显影控件，正在运行的 APP 未更新。

真实 ISO800 NEF 全流程及生成 RW2 重新打开已通过，像素一致。新后端修正了转换模板 tag0x11b 仍启用色差的问题：NEF 流程强制关闭模板镜头校正，RW2 根据内容哈希匹配的 neutral 转换记录关闭；不修改既有转换器。缺失记录时需显式关闭镜头校正。针对性接口/JPEG测试9项通过，ISO6400 V-Log及ISO100自然格调叠加37%/63%双LUT已导出，尺寸/方向/ICC回读通过。

2026-12-09 起，镜头色差和畸变在去马赛克后、照片格调前处理完整的 14 位线性 RGB。JPEG 与 Studio CPU/WebGL 预览均在两层 LUT 后直接截断至 8 位。ISO800 标准/自然手机参考的质量 95 JPEG 全幅 MAE / RMSE 为 1.450 / 2.083 和 1.388 / 2.002。镜头有效矩形生命周期及更多 ISO、格调和场景仍待核对。Windows 显影尚未实现；macOS 桌面前端已于 2026-12-09 接入全新 Studio（`pywebview` + WebGL2）。

Stage 2 P2 将恢复的 S5M2 `IslZWBCalc` 和 LUMIX Lab 3.1.0 滑块映射接入 Metal 导出与 Studio CPU/WebGL2 预览。RW2 白平衡锚点来自 `0x0027`，缺失时使用 S5M2 默认值。格调混合权重沿用拍摄元数据，缺少 `0x011c` 时从拍摄色温推算。Studio 原生 RW2 预览在缩放前按全传感器坐标校正畸变和横向色差，并沿用导出的 neutral 转换记录校验。日光 ISO800 标准格调的 1536×1024 CPU 预览对比同尺寸手机 JPG，RGB MAE 从关闭校正时的 33.150 降至 4.135（RMSE 8.622）。

`runner.swift --prune-intermediates` 在内存中保留 Metal 中间缓冲，仅写入末级输出。日光 ISO800 原生 RW2 实测，Metal 阶段从 7.18 秒降至 0.96 秒，输出写入量从 4.67 GB 降至 144 MB，runner 峰值内存约 1.44 GiB。两种模式的末级缓冲 SHA-256 相同，JPG 解码像素差异为 0。NEF 的 `jpg_only` 通过 `encode_pana8 --map` 送入共用显影管线。日光 ISO800 NEF 实测仅 JPG 耗时 1.98 秒，RW2 + JPG 耗时 3.21 秒，两张 6000×4000 JPG 解码像素差异为 0。

## Zf2Lumix Studio 桌面前端（2026-12-09）

`converter/app.py` 默认启动全新 Studio（`converter/studio_app.py` + `converter/web/`），旧 Tk 界面保留于 `--legacy-tk`。采用“暗房中性深灰画布 + 克制复古仪器控件”架构，通过 `pywebview 6.2.1`（WKWebView）与本地 Token 鉴权 HTTP/SSE 服务运行：
- 支持导入 NEF 与 S5M2 RW2（文件、文件夹、原生 Finder 拖放），提供单图调色与网格检片视图（网格视图下自动收起底部重复胶片缩略图带，仅保留状态与操作栏）。
- WebGL2 基于 `RGBA16F` 线性 RAW 预览与 `1089×33` `RGBA32F` 手动三线性查找实现 60fps 实时预览：16 种 S5M2 格调、0–2 层 33³ `.cube` LUT 及独立浓度、曝光（±3 EV）、白平衡（色温/色调）、按住对比原图与拖拽分屏对比；全尺寸六段降噪与锐化于导出时在 Metal GPU 执行。
- 支持本地持久化 33³ LUT 库（单文件/文件夹导入、严格校验逐条报错、收藏、重命名、移除）与组合预设（格调+LUT 或全参数），支持单张微调、应用到选中/同步到全部及撤销同步，清空与导出中安全停止均采用警告色阳刻转阴刻原地二次确认（3.5s / Esc 自动复位）。
- 支持 `仅 JPG` / `RW2 + JPG` / `仅 RW2` 三种输出形态与自动编号/跳过报错策略，批次导出报告支持筛选、逐张可读审计字段与 Finder 定位。
- 本轮验证：98 项全套测试通过；`impeccable detect` 对 `converter/web/` 0 告警；真实 `1400×900` 浏览器验收通过单图分屏、双 LUT 实时渲染、同步到全部、清空确认/Esc 复位、网格视图与毛玻璃 LUT 库；真实 24MP 竖幅 NEF 经 `StudioSession` 端到端导出 `自然 + 双 LUT + EV/WB` 4000×6000 sRGB JPG 通过（9.89s，临时 RW2 自动清理）。
- 2026-12-09 整包重建与验收：已使用 `work/venv`（PyInstaller 6.22.3）按 `converter/Zf2Lumix.spec` 重建 `converter/dist/Zf2Lumix.app`（arm64，222 MB，内置最新 `encode_pana8`、`raw-developer-runner`、`wb-calibration.json`、全部 Metal 着色器与 `web/` 前端），`/Users/jay/Applications/Zf2Lumix.app` 软链指向该构建。成品独立通过 `codesign --verify --deep --strict`、`--self-test`、无 `PYTHONPATH` 启动 Studio HTTP 服务、NEF/RW2 预览及真实 `jpg_only` Metal 导出（6000×4000 sRGB ICC，2.86s，无中间 RW2 落盘）；已清理 `converter/build`、`converter/dist/Zf2Lumix`、`work/windows-wheels` 及 `outputs/` 下旧构建/历史验证目录（保留原片、模板备份、`outputs/github-release`、历史对照报告与测试夹具 `iso800_S5M2.RW2`），清理后 74 项测试与 `stage_release.py` 371 文件校验全部通过。源码运行入口仍为 `PYTHONPATH=converter work/venv/bin/python converter/app.py`；桌面窗口交互点击验收仍待实机打开 `.app` 复核。

证据入口：[手机参考及后端对照](research/lumix-phone-reference-2026-11-01.md)、[独立 GPU 与资源装载](research/lumix-independent-gpu-2026-10-31.md)。此前的逐阶段研究记录描述对应时间点，当前实现以上述后端源码与说明为准。

## 读取与维护

默认从根入口、MEMORY、本文件及相关源码开始；按需读产品说明和经验。历史不批量载入。具体定位见 [归档说明](archive/README.md)。后续直接更新当前知识与开放事项；普通成功日志无需追加永久进度。此处未配置工具级全局搜索排除，检索时应显式限定当前文档与 `converter/` 源码，并排除其中的 `PROGRESS.md`、vendor、licenses、build、dist。
