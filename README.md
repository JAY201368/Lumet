<div align="center">
  <img src="docs/assets/icon.png" width="72" height="72" alt="">
  <h1>Lumet</h1>
  <p>任意非松下相机 RAW → 任意松下相机 RAW → 松下原厂级显影与多 LUT 同屏实时预览</p>
  <p>
    <a href="https://github.com/JAY201368/Lumet/releases/download/v2.0.0/Lumet-2.0.0-macOS-arm64.zip"><strong>下载 macOS 完整版</strong></a> ·
    <a href="https://jay201368.github.io/Lumet/">展示页</a> ·
    <a href="docs/guide.md">使用与构建</a> ·
    <a href="docs/raw-development.md">显影后端</a> ·
    <a href="docs/CAMERA_ONBOARDING_SOP.md">相机接入与标定</a> ·
    <a href="https://github.com/JAY201368/Lumet/releases">Releases</a>
  </p>
</div>

Lumet Studio 2.0.0 是 macOS Apple Silicon 上的离线 RAW 转换、调色与导出工作台，面向 **「任意非松下相机 RAW → 任意松下相机 RAW → 显影与 LUT 套用」** 完整管线。

- **源与目标机型独立接入。** `raw_converter` 与 `raw_developer` 通过 `LumixRawFrame` 解耦，以 Tier 1 实测机型对、Tier 1.5 同传感器族和 Tier 2 CIE XYZ PCS 映射，让其他品牌相机的照片格调和松下定制 LUT 调色效果尽可能接近松下原厂 RAW 显影。
- **多 LUT 同屏实时预览。** 按 `⌘ L` 在 33³ LUT 库中用当前 RAW 并排试色，再用检查器悬停试色和快照 A 比较配方。WebGL2 实时预览与全尺寸 Metal 导出共用曝光、白平衡、照片格调和 3D LUT 运算。

**Nikon Zf（12/14 位 NEF）→ Panasonic DC-S5M2（14 位兼容 RW2）** 是当前内置的一对完整源/目标参考实现，也是下文实测基线。原生 DC-S5M2 RW2 可直接进入显影。

![Lumet Studio 单图暗房实机截图，使用自然格调和 Ektar100 Plady 调整 Nikon Zf NEF](docs/assets/studio-grading.webp)

## 为什么要先转松下 RAW 再套 LUT

松下 LUT 依赖松下原生色彩科学和对应照片格调（Photo Style）的影调与色彩响应。其他品牌 RAW 经本品牌色彩流程显影，机内 JPG 则已固化本品牌的反差曲线与色彩渲染，两者直接套用松下 LUT 都会因传感器色彩响应、白平衡和前置曲线不匹配而明显偏离预期。Lumet 在 14 位线性 RAW 阶段将源相机数据校准为目标松下 RAW，也可通过 `LumixRawFrame` 直接送入显影，再应用目标机型的照片格调与 LUT，尽量还原该 LUT 在松下机身上的预期表现。

| Lumet 导出（转松下 RAW + 自然格调 + 同款 LUT） | 尼康 JPG 直接套同款 LUT | 尼康 Zf 机内直出 JPG（未套 LUT） |
| --- | --- | --- |
| ![Lumet 从 NEF 转为松下 RAW、自然格调显影并套用 Ektar100 Plady 的山谷村落](docs/assets/compare-lumet.webp) | ![尼康 Zf 机内直出 JPG 直接套用同款 Ektar100 Plady 的山谷村落](docs/assets/compare-nikon-lut.webp) | ![尼康 Zf 机内直出的山谷村落](docs/assets/compare-nikon.webp) |

三张图来自 Nikon Zf 的同一次曝光（`JAY_5390`），左图和中图使用同款 `Ektar100 Plady` LUT。中图高光泛白，天空和山林的色相偏移明显，左图保留了更多高光层次，右图为未套 LUT 的尼康直出参考。

## 完整管线

1. **跨品牌 RAW 转换与原生松下输入。** `SourceCameraAdapter` 解包源 RAW，由匹配的 `ColorMapperStrategy` 校准 Bayer。`TargetLumixWriter` 支持写出目标兼容 RW2，转换帧也可通过 `LumixRawFrame` 直通。已注册的原生松下 RW2 直接显影。内置 Zf → S5M2 解包 12/14 位 NEF、扣除黑电平，按 profiles 2.0.0 校准（也可选 PCS），对信号顶端 6% 做高光滚降并采用中性镜头策略。
2. **14 位线性显影与白平衡。** `LumixModelRegistry` 选择目标机型配置。去马赛克后，默认在原生 RW2 的全传感器线性 RGB 上校正镜头色差与畸变，再应用 ±3 EV 曝光与目标机型白平衡。内置 S5M2 使用 `IslZWBCalc` 与 LUMIX Lab 3.1.0 色温、色调滑块映射。
3. **照片格调与多 LUT 调色。** Studio 应用目标机型格调，可把多个 33³ `.cube` 的效果放在同一画廊实时比较，并顺序套用 0–2 层独立浓度的 LUT。内置 S5M2 提供 16 种格调、低／高色温混合与低 ISO 预曲线。全尺寸导出时，Metal 在混合双层 LUT 之前执行色度降噪、六段亮度降噪和锐化。
4. **安全输出。** 截断至 8 位，按有效矩形裁切并物理旋转，编码为带 sRGB ICC 的 4:4:4 JPEG。跨品牌源 RAW 也可输出经回读校验的目标 RW2，例如可直接导入 LUMIX Lab 的 S5M2 兼容 RW2。

| 模式 | 非松下源相机 RAW（当前内置 Nikon Zf NEF） | 原生松下 RW2（当前内置 DC-S5M2） |
| --- | --- | --- |
| 仅 JPG | 通过 `LumixRawFrame` 直通显影，仅写全尺寸 JPG。内置参考实现使用 `encode_pana8 --map`，实测与 `RW2 + JPG` 的解码像素差为 0 | 导出 JPG |
| RW2 + JPG | RW2、JSON 转换审计和 JPG。显影失败时保留 RW2 与审计 | 复用现有 RW2，导出 JPG |
| 仅 RW2 | RW2 与 JSON 转换审计，供 LUMIX Lab 导入 | 保留现有 RW2，跳过转换 |

## 可扩展架构与内置实现

`lumix_raw_contract.py` 是零依赖的数据契约。接入来源时在 `raw_converter/` 注册 `SourceCameraAdapter`。接入目标时注册 `TargetLumixWriter` 和提供已清理 RW2 外壳的 `Rw2TemplateProvider`，并在 `raw_developer/` 注册对应的 `LumixCameraProfile` 与格调资源。显影层对 `raw_converter` 和 `encode_pana8` 均为零依赖。`workflow.py` 中的 `PhotoWorkflow` 统一调度跨品牌转换和原生显影，`jpg_only` 模式下可将转换帧直接交给显影。

下表为 `ConverterRegistry.resolve_pair()` 默认的映射选择顺序。

| 层级 | 选择条件 |
| --- | --- |
| Tier 1 · `direct_pair` | 来源与目标有显式双光源实测机型对 |
| Tier 1.5 · `sensor_family_pair` | 同一来源复用已有机型对的标定，两个目标机型属于同一传感器族 |
| Tier 2 · `pcs_matrix` | 通过 CIE XYZ Profile Connection Space 合成源至目标矩阵。用 `calibrate_pcs` 做 `m + n` 份独立机身标定可覆盖 `m × n` 个组合，按矩阵来源记录 `pcs_measured`、`pcs_hybrid` 或 `pcs_libraw_fallback` |

适配器、目标外壳、独立 PCS 标定与回归验收步骤见 [相机接入与 PCS 标定 SOP](docs/CAMERA_ONBOARDING_SOP.md)。

## 原厂效果还原准确性

以下实测基于当前内置参考实现（**Nikon Zf → Panasonic DC-S5M2**），用于验证非松下 RAW 经本管线逼近松下原厂 RAW 显影与调色效果的精度。

| 测量 | 结果 | 条件 |
| --- | --- | --- |
| RAW Bayer 回读 | 每份全幅输出 24,080,064 个样本，差异为 0 | LibRaw 编码及组装回读。Studio 从 NEF 与其转换 RW2 取得的预览纹理逐字节一致 |
| ColorChecker · profiles 2.0.0 | 24 色块 ΔE00 中位数 0.175–0.331 | 日光 ISO 100/200/400/800/1600，暖光 ISO 100/400/800。标准、自然、鲜艳、人像格调 |
| 微反差 | 原生像素对照的 100.56%–100.86% | 四张明暗色卡实拍，归一化亮度拉普拉斯能量 |
| 原厂标准格调 | RGB MAE 1.450 / RMSE 2.083 | ISO 800，6000×4000，质量 95 sRGB JPEG，全幅对比 LUMIX Lab 手机导出 |
| 原厂自然格调 | RGB MAE 1.388 / RMSE 2.002 | 同上，自然格调 |
| 原生 RW2 预览镜头校正 | RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对比同尺寸手机 JPG |
| M1 Pro 显影与直通 | Metal 阶段 0.96 s，NEF 仅 JPG 全流程 1.98 s | 前者使用 `--prune-intermediates`，后者为日光 ISO 800、6000×4000 直通导出 |

ΔE00 来自校准色卡的拟合检查，颜色映射可推广到其他场景是工作假设。手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。

同一参考机型对的日光机身 EV 对齐基准见 [PCS 标定 SOP](docs/CAMERA_ONBOARDING_SOP.md#架构与映射层级)。中位 ΔE00 为 Tier 1 `0.491`、Tier 2 双边实测 PCS `0.551`、LibRaw 回退 `0.767`。

## Lumet Studio 桌面工作台

- **多 LUT 同屏实时预览。** 按 `⌘ L` 打开 33³ LUT 库，全部 LUT 各有一张 WebGL2 预览卡片，滚动时加载可见卡片，可同屏并排比较。卡片保留当前 RAW 的曝光与白平衡，使用该 LUT 的可用默认照片格调或当前格调。未加载照片时使用内置标准色阶参考图。支持搜索、收藏筛选、改名与一键装入 `LUT 1` 或 `LUT 2`。
- **试色与快照 A。** 在 Retina 画布上悬停试用照片格调，或在 LUT 槽菜单中悬停或用方向键试色。每层浓度独立调整 0–100%，可将 `.cube` 拖入槽位，或按「互换」交换两层。用「定格 A」保存当前配方，按住 `A` 或用「分屏对比」查看快照，也可按「换回 A」交换当前与快照配方。
- **相机路由与暗房工具。** 检查器可切换已注册的源与目标机型，或用「恢复 EXIF」恢复识别到的源机型。单图调色提供 RGB／亮度直方图（`H`）、高光／暗部斑马纹（`J`）、测光放大镜（`M` 或按住 `⌥`）及白平衡吸管与二维靶盘。
- 从文件、文件夹或 Finder 拖入照片，可切到网格检片、逐张微调、应用到选中或同步到全部。调色和队列操作支持多步撤销与重做（`⌘ Z` / `⇧⌘ Z`）。
- 选择三种输出形态之一。停止导出、清空队列和删除库项目采用原地二次确认。停止后会完成正在处理的一张，再结束批次。

## 下载与安装

完整版适用于搭载 Apple 芯片且运行 macOS 15 或更新版本的 Mac。解压 ZIP，将 `Lumet.app` 拖到「应用程序」并打开。应用自带 Python、RAW 转换与显影组件。

应用采用临时签名，未经 Apple 公证。首次打开时，若 macOS 拦截，可在「系统设置 → 隐私与安全性」中选择「仍要打开」。[Apple 的打开说明](https://support.apple.com/zh-cn/102445)

[下载 Lumet 2.0.0](https://github.com/JAY201368/Lumet/releases/download/v2.0.0/Lumet-2.0.0-macOS-arm64.zip) · [版本说明与 SHA-256 校验](https://github.com/JAY201368/Lumet/releases/tag/v2.0.0)

## 从源码运行

Studio 和 JPEG 命令使用含本地显影资源的完整工作区。先准备 Python 3.12、可用的 `clang++` 和 Swift 工具链，依赖包含 `pywebview`。

从仓库根目录执行以下命令，将示例路径换成自己的文件和已有输出目录。

```sh
cd converter
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
python app.py
```

在同一个环境中继续从 `converter/` 运行以下入口，分别执行转换、原生显影和组合工作流。示例使用内置参考机型。

```sh
python3 -m raw_converter /path/to/photo.NEF --target DC-S5M2 -o /path/to/output
python3 -m raw_developer /path/to/native.RW2 -o /path/to/output --style natural
python3 -m workflow /path/to/photo.NEF --target DC-S5M2 \
  -o /path/to/output --output-mode jpg_only --style natural
```

`converter.py` 保留旧版 Zf → S5M2 命令行入口。

## 支持范围与文件安全

框架按已注册的来源适配器、目标 writer 与显影机型配置运行。下表的格式、像素与校准数据对应当前内置 Nikon Zf → Panasonic DC-S5M2 参考实现。

| 项目 | 范围 |
| --- | --- |
| 输入 | Nikon Zf 12/14 位 RGGB NEF，Panasonic DC-S5M2 原生 14 位 RW2 |
| 有效像素 | 全幅 6000×4000，方形 4032×4032 居中裁至 4000×4000，DX 3968×2640 |
| 校准 | profiles 2.0.0，ISO 100–12800 的八档实测矩阵，每档有日光、暖光两组 |
| 文件安全 | 原片 SHA-256 校验。输出先在同一文件系统临时写入，再以硬链接原子发布。使用支持硬链接的磁盘，例如本地 APFS |
| 运行环境 | macOS Apple Silicon，处理过程离线，无需联网 |

## 文档与许可

- [使用与构建指南](docs/guide.md)
- [RAW 显影与导出文档](docs/raw-development.md)
- [相机接入与 PCS 标定指南](docs/CAMERA_ONBOARDING_SOP.md)
- [MIT License](LICENSE)
- [第三方声明](converter/THIRD_PARTY_NOTICES.md)
