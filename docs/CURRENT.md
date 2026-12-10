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
| 纯数据契约（`LumixRawFrame`、裁切/镜头/EXIF 结构、`kelvin_position`、sidecar 校验） | `converter/lumix_raw_contract.py` |
| 跨品牌 RAW 转换层（三轴注册表：来源适配器 / 目标松下规格与通用 RW2 容器 / 插件化映射策略；独立 CLI `python -m raw_converter`） | `converter/raw_converter/`、`converter/encode_pana8.cpp` |
| 松下原厂显影与预览层（`LumixModelRegistry`、`rw2_reader`、`Developer`、`PreviewEngine`、Metal 着色器；独立 CLI `python -m raw_developer` 仅接受松下 RW2） | `converter/raw_developer/`、`converter/jpeg_export.py` |
| 组合编排层（统一调度原生松下 RAW 与待转换外部 RAW 的预览与三种导出形态；统一 CLI `python -m workflow`） | `converter/workflow.py` |
| 桌面入口（启动 Studio，`--cli` 转发 `raw_converter`，`--develop` 转发 `workflow`，`--self-test`） | `converter/app.py` |
| Studio 原生 macOS 壳（`pywebview` WKWebView、动态扩展名对话框/拖放、安全退出） | `converter/studio_app.py` |
| Studio 暗房 WebGL2 前端（按后端 `capabilities` 动态注册松下机型 WB 校准、格调与目标机型选择） | `converter/web/` |
| Studio 本地 HTTP/SSE、队列撤销、逐张导出与停止 | `converter/studio_server.py` |
| Studio 托管 LUT、预设与设置 | `converter/studio_store.py` |
| 旧版 Zf→S5M2 兼容薄门面 | `converter/converter.py`、`converter/rw2.py` |
| 系统工具和路径差异、诊断、平台打包 | `platform_support.py`、`diagnostics.py`、两个 `.spec`、`windows/`（均在 `converter/`） |

离线运行使用随附的 profiles/templates；`prepare_assets.py` 是依赖原始色卡拟合数据的一次性来源脚本，不是日常构建前置条件。本地历史研究脚本与过程文档已于 2026-12-10 清理（保留 Git 历史与 `work/venv/` 运行环境）。

2026-12-09 源码验证使用 profiles 2.0.0。M1 Pro 上，指定的五张全幅 NEF 转换、回读和发布耗时 1.11–1.20 秒，方片为 0.82 秒。六份输出各回读 24,080,064 个样本，差异为零；Studio 从原片与对应 RW2 生成的缩略预览纹理逐字节相同。JPEG-only 路径生成了 6000×4000 成片。

两种光源各自的 8 档矩阵均由对应色卡拟合，绿色对角项归一至 1。按记录的绿色增益对齐曝光后，日光 ISO 100/200/400/800/1600 和暖光 ISO 100/400/800 在标准、自然、鲜艳、人像四套本地格调表上的 24 色块 ΔE00 中位数为 0.175–0.331。这是对校准色卡的拟合检查。四张明暗色卡实拍的归一化亮度拉普拉斯能量为原生像素对照的 100.56%–100.86%。

## 关键决策与证据边界

- 采用既有颜色映射可推广的工作假设，不要求重新采样才使用工具，也不把假设写成实测结论。2026-10-16 的 Lab 结果仅覆盖四张 ISO800 STD 导出、相同显影设置；不能推广为所有 Photo Style、新光源或新元数据路径均通过。
- RAW 裁切使用 1:1 原生像素和偶数 Bayer 对齐，保留 6008×4008 编码外壳；Sensor*Border、Crop*、MakerNote 尺寸、JPEG 预览须一致。不能用伸缩方形图片来替代裁切。依据：`converter.crop_geometry`、`rw2.prepare_metadata`。
- 原片不修改；输出不覆盖同名文件，使用同文件系统临时文件和硬链接发布，校验原片哈希并对最终组装文件执行一次全样本、白平衡及裁切回读。不支持硬链接的输出盘不能满足当前发布方式。
- 公开文件以 `release/manifest.json` 为准：只纳入清理且固定哈希的兼容模板，不发布原始供体数据或原厂软件资源；第三方组件保留原许可。来源与范围见 [声明与 licenses](../converter/THIRD_PARTY_NOTICES.md)。

## 未完成验证与已知限制

| 事项 | 现有证据及解除条件 |
| --- | --- |
| Windows x64 成品 | 现存源码、构建与验证脚本；仓库记录未证明 EXE 实机完成。需在 Windows 构建、启动并带真实 NEF 运行验证。详见 [WINDOWS.md](../converter/WINDOWS.md) |
| 新裁切在 LUMIX Lab 的渲染 | 历史 LibRaw/Adobe 裁切与像素校验已通过，但当时 Lab 因认证错误无法启动。需 Lab 恢复后实际导入/渲染裁切输出 |
| 新 WB 推断、自动光源插值、元数据/默认镜头路径的 Lab 效果 | 本地检查不替代 Lab 验收；需对应路径实测后才能扩大兼容性声明。更多 Photo Style、新光源、细节/噪声仍属证据缺口，不自动启动新拟合工作 |
| 最新全窗登记页的原生鼠标验收 | 2026-10-20 记录有源码/包截图及键盘操作，但鼠标落在窗口外，未计按钮验收；2026-10-19 的真实收起点击仅覆盖当时版本。需交互验收时核对实际接收控件和画面 |
| 构建与正在运行的版本 | 2026-11-16 公开下载包的构建与检查见上方发布记录；本轮截图来自单独启动的源码进程，其他历史安装包与进程版本继续独立核实 |

## RAW 显影后端（2026-11-01）

`converter/raw_developer` 使用独立 Swift/Metal/Python 实现，可输入 NEF 或 S5M2 RW2，选择 16 种照片格调并顺序应用至多两层 33³ `.cube` 与独立浓度，导出 JPG。源码、CLI 和 Studio 默认从该目录读取 S5M2 格调表与低 ISO 校准 JSON。`Zf2Lumix.spec` 也纳入这些文件。`jpeg_export.py` 负责裁切后的方向、sRGB ICC、4:4:4 编码、回读及不覆盖发布。详见 [接口与使用](../converter/raw_developer/README.md)。

真实 ISO800 NEF 全流程及生成 RW2 重新打开已通过，像素一致。新后端修正了转换模板 tag0x11b 仍启用色差的问题：NEF 流程强制关闭模板镜头校正，RW2 根据内容哈希匹配的 neutral 转换记录关闭；不修改既有转换器。缺失记录时需显式关闭镜头校正。针对性接口/JPEG测试9项通过，ISO6400 V-Log及ISO100自然格调叠加37%/63%双LUT已导出，尺寸/方向/ICC回读通过。

2026-12-09 起，镜头色差和畸变在去马赛克后、照片格调前处理完整的 14 位线性 RGB。JPEG 与 Studio CPU/WebGL 预览均在两层 LUT 后直接截断至 8 位。ISO800 标准/自然手机参考的质量 95 JPEG 全幅 MAE / RMSE 为 1.450 / 2.083 和 1.388 / 2.002。镜头有效矩形生命周期及更多 ISO、格调和场景仍待核对。Windows 显影尚未实现；macOS 桌面前端已于 2026-12-09 接入全新 Studio（`pywebview` + WebGL2）。

Stage 2 P2 将恢复的 S5M2 `IslZWBCalc` 和 LUMIX Lab 3.1.0 滑块映射接入 Metal 导出与 Studio CPU/WebGL2 预览。RW2 白平衡锚点来自 `0x0027`，缺失时使用 S5M2 默认值。格调混合权重沿用拍摄元数据，缺少 `0x011c` 时从拍摄色温推算。Studio 原生 RW2 预览在缩放前按全传感器坐标校正畸变和横向色差，并沿用导出的 neutral 转换记录校验。日光 ISO800 标准格调的 1536×1024 CPU 预览对比同尺寸手机 JPG，RGB MAE 从关闭校正时的 33.150 降至 4.135（RMSE 8.622）。

`runner.swift --prune-intermediates` 在内存中保留 Metal 中间缓冲，仅写入末级输出。日光 ISO800 原生 RW2 实测，Metal 阶段从 7.18 秒降至 0.96 秒，输出写入量从 4.67 GB 降至 144 MB，runner 峰值内存约 1.44 GiB。两种模式的末级缓冲 SHA-256 相同，JPG 解码像素差异为 0。NEF 的 `jpg_only` 通过 `encode_pana8 --map` 送入共用显影管线。日光 ISO800 NEF 实测仅 JPG 耗时 1.98 秒，RW2 + JPG 耗时 3.21 秒，两张 6000×4000 JPG 解码像素差异为 0。

## Zf2Lumix Studio 桌面前端（2026-12-09）

`converter/app.py` 启动 Studio（`converter/studio_app.py` + `converter/web/`；旧版 Tk 界面及 `--legacy-tk` 已于 2026-12-10 移除）。采用“暗房中性深灰画布 + 克制复古仪器控件”架构，通过 `pywebview 6.2.1`（WKWebView）与本地 Token 鉴权 HTTP/SSE 服务运行：
- 支持导入 NEF 与 S5M2 RW2（文件、文件夹、原生 Finder 拖放），提供单图调色与网格检片视图（网格视图下自动收起底部重复胶片缩略图带，仅保留状态与操作栏）。
- WebGL2 基于 `RGBA16F` 线性 RAW 预览与 `1089×33` `RGBA32F` 手动三线性查找实现 60fps 实时预览：16 种 S5M2 格调、0–2 层 33³ `.cube` LUT 及独立浓度、曝光（±3 EV）、白平衡（色温/色调）、按住对比原图与拖拽分屏对比；全尺寸六段降噪与锐化于导出时在 Metal GPU 执行。
- 支持本地持久化 33³ LUT 库（单文件/文件夹导入、严格校验逐条报错、收藏、重命名、移除）与组合预设（格调+LUT 或全参数），支持单张微调、应用到选中/同步到全部及撤销同步，清空与导出中安全停止均采用警告色阳刻转阴刻原地二次确认（3.5s / Esc 自动复位）。
- 支持按选择导出 `仅 JPG` / `RW2 + JPG` / `仅 RW2`，同名文件可自动编号或跳过报错。批次结束时弹窗确认结果，并列出失败照片、错误原因与返回调色的入口。
- 本轮验证：98 项全套测试通过；`impeccable detect` 对 `converter/web/` 0 告警；真实 `1400×900` 浏览器验收通过单图分屏、双 LUT 实时渲染、同步到全部、清空确认/Esc 复位、网格视图与毛玻璃 LUT 库；真实 24MP 竖幅 NEF 经 `StudioSession` 端到端导出 `自然 + 双 LUT + EV/WB` 4000×6000 sRGB JPG 通过（9.89s，临时 RW2 自动清理）。
- 2026-12-09 整包重建与验收：已使用 `work/venv`（PyInstaller 6.22.3）按 `converter/Zf2Lumix.spec` 重建 `converter/dist/Zf2Lumix.app`（arm64，222 MB，内置最新 `encode_pana8`、`raw-developer-runner`、`wb-calibration.json`、全部 Metal 着色器与 `web/` 前端），`/Users/jay/Applications/Zf2Lumix.app` 软链指向该构建。成品独立通过 `codesign --verify --deep --strict`、`--self-test`、无 `PYTHONPATH` 启动 Studio HTTP 服务、NEF/RW2 预览及真实 `jpg_only` Metal 导出（6000×4000 sRGB ICC，2.86s，无中间 RW2 落盘）；已清理 `converter/build`、`converter/dist/Zf2Lumix`、`work/windows-wheels` 及 `outputs/` 下旧构建/历史验证目录（保留原片、模板备份、`outputs/github-release`、历史对照报告与测试夹具 `iso800_S5M2.RW2`），清理后 74 项测试与 `stage_release.py` 371 文件校验全部通过。源码运行入口仍为 `PYTHONPATH=converter work/venv/bin/python converter/app.py`；桌面窗口交互点击验收仍待实机打开 `.app` 复核。

## 跨品牌转换与松下显影三层解耦（2026-12-10）

- 源码已完成三层架构解耦：`converter/lumix_raw_contract.py` 定义零依赖纯契约 `LumixRawFrame` / `LumixRawMetadata` / `SensorCrop` / `LensCalibrationData` 与 `kelvin_position` / `verify_neutral_conversion_sidecar`；`converter/raw_converter/` 独立承载来源相机适配器（`NikonZfAdapter`）、目标松下容器与规格（通用 `rw2_container.py` + `S5M2Rw2Writer`）、插件化色彩映射策略（`ColorMapperStrategy` + `DualIlluminantMatrixMapper`）和三轴注册表（`ConverterRegistry`），对外输出物理 `.RW2`（`convert_to_rw2`）或纯松下中间帧（`convert_to_frame`）；`converter/raw_developer/` 彻底移除对 `converter` / `rw2` / `encode_pana8` 的依赖，引入 `LumixCameraProfile` / `LumixModelRegistry`（首批注册 `DC-S5M2`）与 `rw2_reader.py`，仅接受原生松下 `.RW2` 或 `LumixRawFrame`；`converter/workflow.py` 作为唯一组合层承接多格式编排、缓存预览、三种导出形态与 Studio 能力下发。
- `converter/encode_pana8.cpp`（及重编后的本机 arm64 `converter/encode_pana8`）已移除 Zf/S5M2 固定尺寸上限，通过向后兼容的 V2 参数头支持 4 种 Bayer 相位与通用信号缩放/位深，并新增独立多条带编码命令 `--encode` 供任意映射策略复用；`reference_frontend.metal` 同步支持 `bayerXor` 参数。
- Studio 后端与前端（`studio_server.py`、`studio_store.py`、`studio_app.py`、`web/wb_model.js`、`preview.js`、`app.js`、`index.html`）改为由 `PhotoWorkflow.capabilities()` 与响应头 `X-Camera-Model` 动态驱动，支持按松下机型注册 WB 校准、格调表及目标机型选择。
- 源码验证（2026-12-10）：99 项全套单元测试通过（含 `test_architecture_boundaries.py` 静态 AST 与独立子进程零依赖检查、16 种跨 Bayer 相位 C++/NumPy 对照、模拟第二品牌来源与第二松下机型端到端测试、Node.js 多机型 WB 校准对照）；全部 7 项重构前 24MP 真实样片黄金基线（日光/暖光 NEF 转 RW2 全样本、NEF/原生 RW2 全尺寸 `RGBA16F` 预览纹理、NEF `jpg_only` 与 `rw2_and_jpg`、原生 RW2 标准双 LUT 及 ISO100 V-Log Metal 导出）逐比特 SHA-256 一致；`app.py --self-test` 通过。
- 2026-12-10 打包配置清理与整包重建：按用户要求移除 `release/manifest.json`、`tools/stage_release.py`、`tools/tests/test_stage_release.py` 与旧 `converter/Zf2Lumix-desktop.spec`；更新 `converter/Zf2Lumix.spec`、`converter/Zf2Lumix-windows.spec`（自动收集 `raw_converter` / `raw_developer` 子模块、`photoStyleLUT` 资源与 `lumix_raw_contract` / `workflow`）并新增 `converter/hook-workflow.py` 覆盖第三方同名 PyInstaller hook。已使用 `work/venv` 重建 `converter/dist/Zf2Lumix.app`（arm64，218 MB，清理中间 `build/` 与 `dist/Zf2Lumix/`）并将 `/Users/jay/Applications/Zf2Lumix.app` 软链更新指向该成品。无 `PYTHONPATH` 下成品独立通过 `codesign --verify --deep --strict`、`--self-test`、`--cli` 真实 NEF 转 RW2（24,080,064 样本 SHA-256 与基线一致）、`--develop --output-mode jpg_only` 真实 6000×4000 sRGB Metal 导出（无中间 RW2 落盘）以及 `--no-open` Studio `/api/bootstrap` 能力与 16 种格调校验；桌面窗口实机交互点击验收仍待打开 `.app` 复核。
- 2026-12-10 目标机型模板接口化与资产归属迁移：新增 `converter/raw_converter/targets/templates.py`（`Rw2TemplateProvider`、`TemplateContext`、`Rw2TemplateShell` 及内置 `DirectoryRw2TemplateProvider` / `SingleShellTemplateProvider` / `DualIlluminantIsoTemplateProvider` / `S5M2TemplateProvider`），将模板所有权与机身 `xyz_to_cam` 收敛至 `TargetLumixWriter`（`S5M2Rw2Writer` 读取 `converter/assets/targets/DC-S5M2/spec.json`，不再依赖 `assets/profiles.json`），`ConversionPairSpec` 移除 `template_dir`，`MappingPlan` 改为提供可选 `warm_light_weight` / `preferred_template_id` 提示；32 个 S5M2 模板文件已全部迁至 `converter/assets/targets/DC-S5M2/templates/`。本轮源码验证通过 102 项全套单元测试及全部 7 项 24MP 黄金基线逐比特一致性复核；磁盘上已有 `converter/dist/Zf2Lumix.app` 仍为模板迁移前构建，如需同步打包需重跑 `Zf2Lumix.spec`。

### 三级色彩映射

- `ConverterRegistry` 依次解析显式 `direct_pair`、同源且同传感器族的 `sensor_family_pair` 和 `pcs_matrix`。S5M2 的传感器族为 `lumix_imx410_24mp`。来源适配器可用 `supports_pcs = False` 停用 PCS 合成。转换 API 的 `ConversionOptions.strategy` 和 `python -m raw_converter --strategy pcs_matrix` 可指定策略。
- PCS 优先读取适配器或 writer 提供的校准，其次读取 `assets/sources/<source_id>/pcs.json` 和 `assets/targets/<model_id>/pcs.json`，最后回退至 LibRaw 与目标规格矩阵。文件支持日光、可选暖光、ISO 锚点和独立标定的双向矩阵。转换审计记录 `pcs_measured`、`pcs_hybrid` 或 `pcs_libraw_fallback` 及两侧来源，回退会提示色彩精度限制。
- 121 项源码测试通过。新增覆盖包括矩阵方向和全局缩放不变性、ISO 与白平衡插值、三种校准等级与策略覆盖、无机型对文件的来源相机完成预览和 JPG 导出，以及真实 ISO 800 NEF 的 PCS 帧与 RW2 逐样本一致性（24,080,064 个样本，零差异）。
- 7 项 24 MP 黄金基线的像素校验和及元数据逐比特一致，默认 Zf → S5M2 的 `jpg_only` 与 `rw2_and_jpg` 导出得到相同的 JPG 解码像素。
- 2026-12-10 整包重建（含 `Rw2TemplateProvider` 模板迁移与三级 PCS 映射）：`Zf2Lumix.spec` / `Zf2Lumix-windows.spec` 改为仅在存在时打包旧 `使用说明.html`，`diagnostics.py` 同步移除该文件强制校验。已使用 `work/venv` 重建 `converter/dist/Zf2Lumix.app`（arm64，218 MB，`/Users/jay/Applications/Zf2Lumix.app` 软链指向该成品，本机当时无运行中 `Zf2Lumix` 进程）。无 `PYTHONPATH` 下独立通过 `codesign --verify --deep --strict`、包内 `assets/targets/DC-S5M2/` 检查（无旧 `assets/templates/`）、`--self-test`、`--cli` 默认直转（24,080,064 样本 SHA-256 逐比特匹配基线）、`--cli --strategy pcs_matrix`（零误差回读）、`--develop --output-mode jpg_only`（6000×4000 无中间 RW2）及 `--no-open` Studio `/api/bootstrap`（`tier=direct_pair`、16 种格调）；桌面窗口实机交互点击验收仍待打开 `.app` 复核。

当前实现以上述后端源码与 [RAW 显影说明](../converter/raw_developer/README.md) 为准。

## 读取与维护

默认从根入口、MEMORY、本文件及相关源码开始；按需读产品说明。后续直接更新当前知识与开放事项；普通成功日志无需追加永久进度。检索时显式限定当前文档与 `converter/` 源码，并排除其中的 vendor、licenses、build、dist。
