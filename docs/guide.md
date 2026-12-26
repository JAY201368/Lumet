# Lumet Studio 使用与构建

Lumet Studio 2.2.0 是一款适用于 macOS Apple Silicon 与 Windows x64 的离线 RAW 转换、调色与导出工作台，面向 **「任意非松下相机 RAW → 任意松下相机 RAW → 显影与 LUT 套用」** 完整管线。松下定制 LUT 依赖松下原生色彩科学与对应照片格调的响应，直接套用到其他品牌显影的 RAW 或机内 JPG 会明显偏离预期。Lumet 先将源相机的线性 RAW 校准为目标松下 RAW，再按目标机型的照片格调显影并套用 LUT。源与目标机型可独立接入，33³ LUT 库可用当前 RAW 同屏实时预览多个 LUT。

**Nikon Zf NEF → Panasonic DC-S5M2 RW2** 是当前内置的完整源/目标参考实现，原生 DC-S5M2 与 DC-S9 RW2 也可直接显影。Mac 安装包适用于运行 macOS 15 或更新版本的 Apple Silicon Mac。[下载 macOS 版](https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-macOS-arm64.zip)

[下载 Windows 版](https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-Windows-x64.zip)，完整解压后双击 `Lumet.exe`。安装与构建步骤见 [Windows 版指南](https://github.com/JAY201368/Lumet/blob/main/converter/WINDOWS.md)。下文中的 `⌘` 和 `⌥` 在 Windows 上分别对应 `Ctrl` 和 `Alt`，可从文件资源管理器拖入照片。设置和 LUT 库保存在 `%LOCALAPPDATA%\Lumet`。

## 导入、检片与对比

- 在 Studio 导入照片或文件夹，也可把 Finder 中的文件拖入窗口。`⌘ O` 打开文件导入。队列和网格均支持多选。
- 在「单图调色」中缩放或平移照片。按住 `Space` 或 `\` 看原图，松开回到调色结果。按 `S` 开启「分屏对比」后，拖动分割线查看同一位置的调色前后效果。
- 切到「网格检片」可以按统一版式浏览批次和筛选状态。底部自动收起重复的缩略图带，保留队列状态与操作。

| 分屏对比 | 网格检片 |
| --- | --- |
| ![左侧为原片基准，右侧为 Ektar100 Plady 调色](assets/studio-split.webp) | ![网格中展示同一帧的 NEF 与兼容 RW2，底部显示队列状态](assets/studio-grid.webp) |

## 可扩展源与目标相机路由

导入时 Studio 从 EXIF 识别来源相机。在检查器的「RAW 转换」中，可为需要转换的照片切换已注册的源配置和可用的目标 Lumix 机型。手动指定来源后，点击「恢复 EXIF」可恢复自动识别的来源。已注册的原生 Lumix RW2 直接进入显影。

检查器显示当前机型对的映射层级。默认优先选择 Tier 1「实测双光源」（显式实测机型对），其次是 Tier 1.5「同传感器族」（同一来源复用目标传感器族标定），最后是 Tier 2「CIE XYZ (PCS)」（独立机身矩阵合成）。PCS 用 `calibrate_pcs` 做 `m + n` 份独立标定，可覆盖 `m × n` 个组合。转换与显影通过 `LumixRawFrame` 衔接。新机型注册与验收见 [相机接入与 PCS 标定 SOP](CAMERA_ONBOARDING_SOP.md)。

## 逐张调色与批量同步

1. **多 LUT 同屏实时预览。** 按 `⌘ L` 或点击「LUT 库」打开 33³ LUT 画廊。全部 LUT 在多列画廊中各有一张 WebGL2 预览卡片，滚动时渲染可见卡片，可同屏并排比较。每张卡片单独套用该 LUT，保留当前 RAW 的曝光与白平衡，并使用该 LUT 的可用默认照片格调或当前格调。未加载照片时使用内置标准色阶参考图。有照片时可一键装入 `LUT 1` 或 `LUT 2`。库支持搜索、收藏筛选、就地改名、指定默认格调和删除。导入文件或文件夹时逐文件报告校验失败。托管 LUT 与设置保存在 `~/Library/Application Support/Lumet/`，首次启动会迁移旧版 `Zf2Lumix` 目录的数据。
2. **单图试色与双层 LUT。** 在检查器选择目标机型的照片格调，内置 S5M2 / S9 提供 16 种。悬停格调按钮即可在主画布试色。打开任一 LUT 菜单后，可用悬停或上下方向键试色，移开指针或按 `Esc` 恢复当前配方。可将 33³ `.cube` 文件直接拖入 LUT 槽位，按「互换」交换两层及其启用状态、浓度。0–2 层 LUT 按槽位顺序应用，每层浓度为 0–100%。
3. **快照 A。** 按「定格 A」留存当前照片配方，调出另一种格调或 LUT 后，按住 `A` 查看快照。开启分屏后可将参照从「原片基准」切换为「快照 A」。点击「换回 A」会交换当前配方与快照。
4. **暗房工具。** 用曝光（−3 至 +3 EV）、色温和色调（各 −100 至 +100）调整底色。内置 S5M2 / S9 使用 `IslZWBCalc` 和 LUMIX Lab 3.1.0 滑块映射。可用白平衡吸管在画布上取中性灰，或在二维靶盘同时调节色温与色调。按 `H` 打开 RGB／亮度直方图，按 `J` 查看高光／暗部斑马纹，按 `M` 或在画布上按住 `⌥` 使用测光放大镜。
5. **同步与历史。** 单张调整作用于当前照片。用「应用到选中」或「同步到全部」复制配方，可用撤销同步恢复。调色与队列操作（含移除和清空）支持当前会话内的多步撤销 `⌘ Z` 和重做 `⇧⌘ Z`。

![33³ LUT 库在同一张 Nikon Zf NEF 上以两行三列实时预览六款 LUT，所有卡片使用标准格调](assets/studio-lut-library.webp)

WebGL2 实时预览与全尺寸导出使用同源的曝光、白平衡、格调与 LUT 运算。Studio 以 `RGBA16F` 保存线性 RAW 预览纹理，用 `1089×33 RGBA32F` 纹理手动执行 3D LUT 三线性采样。主图先显示长边最多 1536 像素的快速预览，再从全尺寸去马赛克和镜头校正结果中加载当前视野的高清底图。拖动滑块时，WebGL2 即时更新调色。停止调节后，Mac 使用 Metal、Windows 使用多线程 CPU 补上与导出一致的降噪、锐化和 LUT 处理。打开预览说明可查看当前阶段。检查细节时切到 100%，等状态显示「完整显影」即可查看 JPEG 压缩前的原尺寸像素。格调标识符和各阶段顺序见 [RAW 显影与导出文档](raw-development.md)。

## 导出与停止

选择照片、已有输出目录和输出模式，再开始导出。

| 模式 | 非松下源相机 RAW（当前内置 Nikon Zf NEF） | 原生松下 RW2（当前内置 DC-S5M2 / DC-S9） |
| --- | --- | --- |
| 仅 JPG | 全尺寸 JPG。校准后的 `LumixRawFrame` 直通显影，无中间 RW2。内置参考实现使用 `encode_pana8 --map` | 直接显影为 JPG |
| RW2 + JPG | 兼容 RW2、同名 JSON 转换审计、全尺寸 JPG。JPG 显影失败时保留前两项 | 复用输入 RW2，写入 JPG |
| 仅 RW2 | 兼容 RW2 和 JSON 转换审计。RW2 可用于 LUMIX Lab | 标为跳过，保留现有 RW2 |

JPG 使用 4:4:4 和 sRGB ICC，质量默认 95，Studio 滑块范围 70–100，命令行范围 1–100。Studio 默认「仅 JPG」，导出遇到同名文件时，每批询问一次。选「自动编号」保留两个版本，选「跳过」只导出不重名的照片。选择「RW2 + JPG」时，任一输出（含配套 JSON）重名都会跳过整张照片。完成后可在批次结果里查看失败照片和原因，或回到调色视图。

「清空」「停止导出」「删除 LUT」都需要在原位置点第二次确认。首次点按后的确认状态在 3.5 秒后复位，也可按 `Esc` 取消。确认停止会先完成正在导出的一张，再结束批次。`Esc` 也可退出试色或关闭弹窗。

## 格式、裁切与文件安全

下表对应**当前内置机型（Nikon Zf → Panasonic DC-S5M2 参考实现，以及原生 DC-S5M2 / DC-S9 RW2 显影）**。新增来源和目标机型沿用同一数据契约、注册与验收流程，见 [相机接入 SOP](CAMERA_ONBOARDING_SOP.md)。

| 输入 | 像素与校正 |
| --- | --- |
| Nikon Zf 全幅 12/14 位 RGGB NEF | 6000×4000 有效像素 |
| Nikon Zf 1:1 NEF | 4032×4032 居中裁到 4000×4000 |
| Nikon Zf DX NEF | 3968×2640，保留有效像素 |
| Panasonic DC-S5M2 原生 14 位 RW2 | 按原生有效矩形输出，显影时默认按元数据校正镜头色差和畸变 |
| Panasonic DC-S9 原生 12/14 位 RW2 | 按原生有效矩形输出（默认 12 位电子快门读出，兼容 14 位），显影时默认按元数据校正镜头色差和畸变 |

NEF 转换保留逐像素 Bayer 对齐，裁切起点按偶数对齐。S5M2 兼容文件使用 6008×4008 编码外壳，传感器边界、裁切标签、MakerNote 尺寸和浏览预览共同描述有效矩形。LibRaw 对编码和最终组装结果回读，核对样本、裁切及白平衡。

Profiles 2.0.0 分别用日光和暖光色卡拟合 ISO 100、200、400、800、1600、3200、6400、12800 八个实测锚点。自动模式依据拍摄白平衡在两种光源之间混合，锚点之间按 log₂ ISO 插值。Studio 使用中性镜头策略，关闭模板的色差、畸变和暗角。重开转换 RW2 时，保留同名 JSON 审计可让显影按 SHA-256 识别中性策略。

希望 Zf 的室内照片更接近 S5M2 的拍摄白平衡和亮度时，在「高级显影与校准」选择「机身匹配」。这项设置影响预览和导出的 RW2、JPG。默认「自动」保留原有映射。机身匹配仅对具备配对补偿的组合显示，拍摄白平衡远离标定范围时会回到自动映射。详见[实拍对照与适用范围](camera-match.md)。

原片保持原样，发布前核对 SHA-256。输出先在同一文件系统写入临时文件，回读核对后用硬链接原子发布。选用支持硬链接的输出磁盘，例如本地 APFS。保留转换审计时，将 RW2 和同名 JSON 一起移动或改名。

## 实测结果与适用范围

以下测量使用内置 Nikon Zf → Panasonic DC-S5M2 参考实现与原生 DC-S5M2 对照样片。

| 测量 | 结果与条件 |
| --- | --- |
| RAW 回读与预览 | 全幅转换每份回读 24,080,064 个样本，差异为 0。NEF 和对应 RW2 的 Studio 预览纹理逐字节一致 |
| ColorChecker 拟合 | profiles 2.0.0 的 24 色块 ΔE00 中位数 0.175–0.331。日光 ISO 100/200/400/800/1600，暖光 ISO 100/400/800，标准、自然、鲜艳、人像格调 |
| 微反差 | 四张明暗色卡实拍的归一化亮度拉普拉斯能量为原生像素对照的 100.56%–100.86% |
| Metal JPG 对比 LUMIX Lab 手机导出 | ISO 800、6000×4000、质量 95、sRGB。标准 RGB MAE 1.450 / RMSE 2.083，自然 RGB MAE 1.388 / RMSE 2.002 |
| 原生 RW2 镜头校正 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对比同尺寸手机 JPG。RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 |
| M1 Pro 转换与导出 | NEF 转 RW2、回读与发布，全幅 1.11–1.20 s，方形 0.82 s。日光 ISO 800 全幅 NEF 仅 JPG 1.98 s，RW2 + JPG 3.21 s，解码像素差异为 0 |
| M1 Pro Metal 中间输出 | `--prune-intermediates` 将 Metal 阶段从 7.18 s 降至 0.96 s、写入量从 4.67 GB 降至 144 MB，runner 峰值约 1.44 GiB。末级缓冲 SHA-256 一致，JPEG 解码像素差为 0 |

ΔE00 测的是校准色卡拟合。对任意场景沿用这套颜色映射是工作假设。手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。

## 从源码运行与构建

在 Mac 上使用 macOS Apple Silicon、Python 3.12、`clang++` 和 Swift 工具链。依赖以 `converter/requirements.txt` 为准，其中包含 `pywebview`。完整工作区需有 S5M2 格调表、低 ISO 校准及降噪参数资源，范围见 [第三方声明](../converter/THIRD_PARTY_NOTICES.md)。

```sh
cd converter
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
python app.py
```

继续在 `converter/` 中运行对应模块。转换入口接受单个文件、多个文件或目录，递归收集支持的源 RAW。内置机型对的 `--profile` 可选 `auto`、`daylight`、`lowlight`，`--lens-policy` 默认 `neutral`，`template` 保留模板镜头参数。原生显影按 RW2 自身机型路由，转换和组合工作流可用 `--target` 指定已注册的目标。

```sh
python -m raw_converter /path/to/nef-folder --target DC-S5M2 -o /path/to/output
python -m raw_developer /path/to/native.RW2 -o /path/to/output --style natural
python -m workflow /path/to/photo.NEF --target DC-S5M2 \
  -o /path/to/output --output-mode jpg_only --style natural
python converter.py /path/to/nef-folder -o /path/to/output  # 旧版 Zf → S5M2 门面
```

### 模块索引

以下路径相对于完整工作区的 `converter/`。

| 文件或目录 | 职责 |
| --- | --- |
| `app.py` | Studio 入口、`--cli`、`--develop` 与 `--self-test` |
| `studio_app.py` | pywebview / WKWebView 原生窗口、文件对话框、Finder 拖放 |
| `lumix_raw_contract.py` | 跨层共享纯数据契约（`LumixRawFrame`、裁切/镜头/EXIF 结构） |
| `raw_converter/` | 跨品牌 RAW 转换层（来源适配器、目标松下容器、插件化映射策略与注册表） |
| `raw_developer/` | 纯松下原厂显影与预览层（机型注册表、RW2 读取、Swift runner 与 Metal 显影） |
| `workflow.py` | 组合编排层（原生松下 RAW 与外部 RAW 的预览及三种导出形态） |
| `studio_server.py` | 带令牌的本地 HTTP/SSE、队列、撤销和逐张导出 |
| `studio_store.py` | LUT 和设置的本机存储，以及供后端 API 使用的预设存储 |
| `web/` | 单图、分屏、网格、WebGL2 预览和导出结果 |
| `converter.py` / `rw2.py` | 旧版 Zf→S5M2 兼容薄门面 |
| `encode_pana8.cpp` | 通用 Bayer 映射与 Pana8 多条带编码器 |
| `jpeg_export.py` | 裁切方向、ICC、JPEG 编码、校验与发布 |
| `template_assets.py` | 清理并验证兼容模板 |

### 测试与整包

继续在 `converter/` 和上面的虚拟环境中操作。完整 Studio 使用 `Lumet.spec`，在构建时编译 Swift/Metal runner，收录前端和本地显影资源。产物位于 `dist/Lumet.app`。

```sh
python -m unittest discover -s tests -v
python -m PyInstaller --clean --noconfirm Lumet.spec
dist/Lumet.app/Contents/MacOS/Lumet --self-test /tmp/lumet-self-test.json
open dist/Lumet.app
```
