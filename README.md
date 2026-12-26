<div align="center">
  <img src="docs/assets/icon.png" width="72" height="72" alt="Lumet 图标">
  <h1>Lumet</h1>
  <p>把其他相机拍的 RAW 转成松下色彩，直接套用松下照片格调与实时 LUT</p>
  <p>
    <a href="https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-macOS-arm64.zip"><strong>下载 macOS 版</strong></a> ·
    <a href="https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-Windows-x64.zip"><strong>下载 Windows 版</strong></a> ·
    <a href="https://jay201368.github.io/Lumet/">展示页</a> ·
    <a href="https://github.com/JAY201368/Lumet/releases">Releases</a> ·
    <a href="docs/guide.md">使用与构建指南</a> ·
    <a href="#开发者指南与技术细节">开发者文档</a>
  </p>
</div>

Lumet 是一款适用于 macOS 和 Windows x64 的离线修图与 RAW 转换工具。它可以把其他品牌相机拍的 RAW 转换成松下风格色彩，让你直接套用松下照片格调和各种 `.cube` LUT，也可以把照片转成松下兼容的 RW2 文件，直接导入手机端 LUMIX Lab 继续调色。

除了跨品牌转换，Lumet 也直接支持处理松下相机原生拍出的 RW2 照片。目前内置支持 **Nikon Zf（NEF）**、**Panasonic DC-S5M2（RW2）** 与 **Panasonic DC-S9（RW2）**，软件架构也支持继续扩展更多相机型号。

**[2.2.0 更新](https://github.com/JAY201368/Lumet/releases/tag/v2.2.0)** · 现在可以直接导入松下 LUMIX S9 拍摄的 RW2，预览 16 种照片格调、叠加 LUT 并批量导出 JPG。感谢 [@latteye](https://github.com/latteye) 在 [PR #1](https://github.com/JAY201368/Lumet/pull/1) 中贡献 S9 支持。

![Lumet Studio 单图调色界面，使用自然格调和 Ektar100 Plady 调整 Nikon Zf 照片](docs/assets/studio-grading.webp)

## 为什么不能直接给其他相机的照片套松下 LUT

松下的 LUT 都是按照松下机身自带的色彩风格和「照片格调（Photo Style）」来调校的。如果直接拿尼康等其他相机的机内直出 JPG、或者用普通修图软件打开的 RAW 去套松下 LUT，因为各家相机的色彩响应、白平衡和对比度曲线本来就不一样，套出来的画面很容易高光泛白、整体偏色。

Lumet 会在处理 RAW 原始数据的阶段，先把画面色彩校准到松下机身的基准，再套上对应的松下照片格调和 LUT，让其他相机拍出来的照片尽量接近松下机身直出的效果。

| Lumet 处理（转松下色彩 + 自然格调 + 同款 LUT） | 尼康直出 JPG 直接套同款 LUT | 尼康 Zf 机内直出 JPG（未套 LUT） |
| --- | --- | --- |
| ![Lumet 从 NEF 转为松下色彩并套用 Ektar100 Plady 的山谷村落](docs/assets/compare-lumet.webp) | ![尼康 Zf 机内直出 JPG 直接套用同款 Ektar100 Plady 的山谷村落](docs/assets/compare-nikon-lut.webp) | ![尼康 Zf 机内直出的山谷村落](docs/assets/compare-nikon.webp) |

三张图来自 Nikon Zf 的同一次拍摄（`JAY_5390`），左图和中图套用了同一款 `Ektar100 Plady` LUT。中图的高光明显泛白，天空和山林的颜色也偏掉了；左图保留了更自然的高光层次与色彩；右图是没有套 LUT 的尼康原片直出参考。

## 主要功能

下文快捷键以 Mac 为例，Windows 上请用 `Ctrl` 代替 `⌘`，用 `Alt` 代替 `⌥`。

- **多款 LUT 同屏实时预览。** 按 `⌘ L` 打开 LUT 库，把你的 `.cube` LUT 铺在屏幕上，直接用当前正在修的照片并排看效果，不用一个个点开试色。支持搜索、收藏、重命名，点击预览图会优先填入第一个空槽，两个槽位都已占用时可选择替换其中一个或取消；还没导入照片时也会用内置参考图预览。
- **双层 LUT 叠加与顺手试色。** 最多同时叠加两层 LUT，每层可以独立调节浓度（0–100%），支持直接把 `.cube` 文件拖进槽位，也能一键互换两层顺序。鼠标悬停在照片格调或 LUT 菜单上（或用方向键切换）就能实时看画面变化。
- **随时对比调色前后。** 点「定格 A」可以把当前配方存成对比快照，之后按住 `A` 键或打开「分屏对比」就能查看差别，也可以点「换回 A」把两套配方互换。
- **常用修图与批量整理工具。** 单图模式提供曝光调整、白平衡吸管与色温／色调二维靶盘、直方图（`H`）、高光／暗部过曝欠曝提醒（`J`）和局部放大镜（`M` 或按住 `⌥`）。支持从访达或文件资源管理器直接拖入照片或文件夹，切到网格视图批量挑选、同步参数，并支持多步撤销和重做（`⌘ Z` / `⇧⌘ Z`）。
- **相机机型切换。** 在右侧检查器里可以切换已支持的源相机与目标松下机型，也可以点「恢复 EXIF」还原照片原本识别出的机型。

### 三种导出方式

| 导出模式 | 适用于其他品牌 RAW（目前内置 Nikon Zf NEF） | 适用于原生松下 RW2（目前内置 DC-S5M2 / DC-S9） |
| --- | --- | --- |
| **仅导出 JPG** | 直接输出调色后的全尺寸 JPG，不额外生成中间文件 | 直接导出调色后的 JPG |
| **同时导出 RW2 和 JPG** | 同时保存松下兼容 RW2 与调色后的 JPG | 保留原 RW2，导出调色后的 JPG |
| **仅导出 RW2** | 只生成可导入 LUMIX Lab 的松下兼容 RW2 | 保持原片不变，跳过转换 |

批量导出时，停止导出、清空队列和删除库项目都带有二次确认；中途点击停止会等当前这一张处理完再结束，避免产生残缺文件。

## 下载与安装

### Windows

适用于 Windows 10 / 11 x64（Intel 或 AMD），需要 WebView2 和 WebGL2。完整解压 ZIP，保留同目录的 `_internal` 文件夹，双击 `Lumet.exe` 即可启动。建议输出至本地 NTFS 磁盘。

[下载 Lumet 2.2.0（Windows x64）](https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-Windows-x64.zip) · [Windows 使用与构建说明](converter/WINDOWS.md)

### macOS

- **系统要求：** 搭载 Apple 芯片（M 系列）且运行 macOS 15 或更新版本的 Mac。所有处理都在本机离线完成，不需要联网，也不会上传照片。
- **安装步骤：** 下载下方压缩包并解压，将 `Lumet.app` 拖进「应用程序」文件夹即可使用。应用已内置所有运行组件，不需要自己装依赖。
- **首次打开提示：** 应用目前使用临时签名，尚未经过 Apple 公证。如果首次打开时被 macOS 拦截，前往「系统设置 → 隐私与安全性」点击「仍要打开」即可（参考 [Apple 官方说明](https://support.apple.com/zh-cn/102445)）。

[下载 Lumet 2.2.0（macOS）](https://github.com/JAY201368/Lumet/releases/download/v2.2.0/Lumet-2.2.0-macOS-arm64.zip) · [版本说明与校验信息](https://github.com/JAY201368/Lumet/releases/tag/v2.2.0)

## 当前支持的相机与原片安全

- **内置相机支持：** Nikon Zf 的 12/14 位 NEF（支持全画幅 6000×4000、1:1 方形裁切至 4000×4000、DX 3968×2640），以及 Panasonic DC-S5M2 原生 14 位 RW2 与 Panasonic DC-S9 原生 12/14 位 RW2。内置 16 种松下照片格调。
- **原片安全：** Lumet 不会改动你的原始 RAW 文件；导出时也会先写完再落盘，避免中途中断导致文件损坏（建议导出到本地 APFS 或 NTFS 磁盘）。

---

## 开发者指南与技术细节

以下内容面向希望了解内部色彩管线、查阅实测精度、从源码构建，或为 Lumet 接入新相机机型的开发者。

### 处理管线与可扩展架构

Lumet 面向 **「任意非松下相机 RAW → 任意松下相机 RAW → 原厂级显影与多 LUT 套用」** 完整管线，核心层按零依赖契约解耦：

1. **跨品牌 RAW 转换与原生输入。** `raw_converter/` 中的 `SourceCameraAdapter` 解包源 RAW，由匹配的 `ColorMapperStrategy` 完成 Bayer 色彩校准。`TargetLumixWriter` 写出目标兼容 RW2，也可通过零依赖数据契约 `lumix_raw_contract.py` 中的 `LumixRawFrame` 直接将转换帧送入显影层；已注册的原生松下 RW2 则直接进入显影。内置 Zf → S5M2 实现解包 12/14 位 NEF、扣除黑电平，按 profiles 2.0.0（ISO 100–12800 八档日光／暖光实测矩阵，也可选 PCS）校准，对信号顶端 6% 做高光滚降并采用中性镜头策略。
2. **12/14 位线性显影与白平衡。** `raw_developer/` 对 `raw_converter` 与 `encode_pana8` 均为零依赖。`LumixModelRegistry` 选择目标机型的 `LumixCameraProfile`；去马赛克后，默认在原生 RW2 的全传感器线性 RGB 上校正镜头色差与畸变，再执行 ±3 EV 曝光与目标机型白平衡（内置 S5M2 / S9 使用 `IslZWBCalc` 与 LUMIX Lab 3.1.0 色温／色调滑块映射）。
3. **照片格调、降噪锐化与多 LUT 运算。** WebGL2 实时预览（33³ `.cube` 纹理，LUT 库滚动按需加载）与全尺寸导出（Mac 使用 Metal，Windows 使用多线程 CPU）共用曝光、白平衡、照片格调和 3D LUT 运算。内置 S5M2 / S9 提供 16 种格调、低／高色温混合与低 ISO 预曲线。Studio 主图先显示快速预览，再按屏幕物理像素加载高清底图。停止调节后，显影引擎按导出顺序执行色度降噪、六段亮度降噪、锐化和双层 LUT 混合。切到 100% 可查看原尺寸细节。
4. **原子输出与校验。** 截断至 8 位，按有效矩形裁切并物理旋转，编码为带 sRGB ICC 的 4:4:4 JPEG。原片进行 SHA-256 校验；输出先在同一文件系统写入临时文件，再以硬链接原子发布（需支持硬链接的文件系统，如本地 APFS）。`workflow.py` 中的 `PhotoWorkflow` 统一调度跨品牌转换与原生显影：
   - `jpg_only`：通过 `LumixRawFrame` 直通显影，仅写全尺寸 JPG；内置参考实现使用 `encode_pana8 --map`，实测与 `RW2 + JPG` 解码像素差为 0。
   - `rw2_and_jpg`：输出回读校验后的 RW2、JSON 转换审计与 JPG；显影失败时保留 RW2 与审计。
   - `rw2_only`：仅输出 RW2 与 JSON 转换审计（原生 RW2 跳过转换）。

#### 机型接入与映射层级

接入源机型时在 `raw_converter/` 注册 `SourceCameraAdapter`；接入目标机型时注册 `TargetLumixWriter` 与提供已清理 RW2 外壳的 `Rw2TemplateProvider`，并在 `raw_developer/` 注册对应的 `LumixCameraProfile` 与格调资源。

`ConverterRegistry.resolve_pair()` 默认按以下顺序解析映射策略：

| 层级 | 选择条件 |
| --- | --- |
| Tier 1 · `direct_pair` | 来源与目标存在显式双光源实测机型对 |
| Tier 1.5 · `sensor_family_pair` | 同一来源复用已有机型对的标定，且两个目标机型属于同一传感器族 |
| Tier 2 · `pcs_matrix` | 通过 CIE XYZ Profile Connection Space 合成源至目标矩阵。使用 `calibrate_pcs` 做 `m + n` 份独立机身标定可覆盖 `m × n` 个组合，按来源记录 `pcs_measured`、`pcs_hybrid` 或 `pcs_libraw_fallback` |

完整的适配器编写、目标外壳清理、独立 PCS 标定与回归验收步骤见 [相机接入与 PCS 标定 SOP](docs/CAMERA_ONBOARDING_SOP.md)。

### 原厂效果还原精度与性能实测

以下实测基线基于当前内置参考实现（**Nikon Zf → Panasonic DC-S5M2**）：

| 测量项 | 结果 | 测试条件 |
| --- | --- | --- |
| RAW Bayer 回读 | 每份全幅输出 24,080,064 个样本，差异为 0 | LibRaw 编码及组装回读；Studio 从 NEF 与其转换 RW2 取得的预览纹理逐字节一致 |
| ColorChecker · profiles 2.0.0 | 24 色块 ΔE00 中位数 0.175–0.331 | 日光 ISO 100/200/400/800/1600，暖光 ISO 100/400/800；标准、自然、鲜艳、人像格调 |
| 微反差 | 原生像素对照的 100.56%–100.86% | 四张明暗色卡实拍，归一化亮度拉普拉斯能量 |
| 原厂标准格调 | RGB MAE 1.450 / RMSE 2.083 | ISO 800，6000×4000，质量 95 sRGB JPEG，全幅对比 LUMIX Lab 手机导出 |
| 原厂自然格调 | RGB MAE 1.388 / RMSE 2.002 | 同上，自然格调 |
| 原生 RW2 预览镜头校正 | RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对比同尺寸手机 JPG |
| M1 Pro 显影与直通耗时 | Metal 阶段 0.96 s，NEF 仅 JPG 全流程 1.98 s | 前者使用 `--prune-intermediates`，后者为日光 ISO 800、6000×4000 直通导出 |

> 说明：ΔE00 来自校准色卡的拟合检查，颜色映射推广到一般场景属于工作假设；手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。同一参考机型对的日光机身 EV 对齐基准见 [PCS 标定 SOP](docs/CAMERA_ONBOARDING_SOP.md#架构与映射层级)（中位 ΔE00：Tier 1 `0.491`、Tier 2 双边实测 PCS `0.551`、LibRaw 回退 `0.767`）。

### 从源码运行与 CLI 入口

在 macOS 上运行 Studio 和 JPEG 导出需要包含本地显影资源的完整工作区，以及 Python 3.12、`clang++`、Swift 工具链和 `pywebview` 等依赖。

从仓库根目录执行：

```sh
cd converter
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
python app.py
```

在同一个虚拟环境中，也可从 `converter/` 直接调用转换、原生显影和组合工作流 CLI（示例使用内置参考机型，请替换为实际路径）：

```sh
python3 -m raw_converter /path/to/photo.NEF --target DC-S5M2 -o /path/to/output
python3 -m raw_developer /path/to/native.RW2 -o /path/to/output --style natural
python3 -m workflow /path/to/photo.NEF --target DC-S5M2 \
  -o /path/to/output --output-mode jpg_only --style natural
```

`converter.py` 保留旧版 Zf → S5M2 命令行入口。

### 文档与许可

- [使用与构建指南](docs/guide.md)
- [RAW 显影与导出文档](docs/raw-development.md)
- [相机接入与 PCS 标定指南](docs/CAMERA_ONBOARDING_SOP.md)
- [MIT License](LICENSE)
- [第三方声明](converter/THIRD_PARTY_NOTICES.md)
