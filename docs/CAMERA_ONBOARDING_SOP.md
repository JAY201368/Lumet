# 相机接入与 PCS 标定 SOP

Lumet 的完整管线面向 **「任意非松下相机 RAW → 任意松下相机 RAW → 显影与 LUT 套用」**，目标是让其他品牌相机的调色效果尽可能接近松下原厂 RAW 套用松下定制 LUT。松下 LUT 依赖目标机型经照片格调显影后的色彩和影调响应，因此跨品牌接入要先将源传感器的线性 RAW 校准到目标机型。当前内置的完整源/目标参考实现是 **Nikon Zf → Panasonic DC-S5M2**。

按统一契约接入新来源相机（SOP A）或新目标 Lumix 机型（SOP B），完成独立 PCS 标定（SOP C）与回归验收（SOP D）后，即可复用 Studio 的实时调色、多 LUT 同屏预览与 Metal 导出管线。

在仓库根目录执行以下命令。源码环境使用 `.venv/bin/python` 和 `converter/requirements.txt`。转换验收需要 ExifTool 和 `encode_pana8`，完整显影与 macOS 成品验收需要支持 Metal 的 Apple Silicon 主机。样片路径使用本地 `Samples/` 中的 Nikon Zf 与 DC-S5M2，可替换成待接入机型的实拍原片。

## 架构与映射层级

```mermaid
flowchart LR
    S["SourceCameraAdapter"] --> M["ColorMapperStrategy\nTier 1 · direct_pair\nTier 1.5 · sensor_family_pair\nTier 2 · pcs_matrix"]
    M --> W["TargetLumixWriter\nRw2TemplateProvider"]
    W --> R["LumixRawFrame / .RW2"]
    R --> D["raw_developer\nLumixCameraProfile"]
    D --> P["PhotoWorkflow / Studio"]
    N["原生 Lumix .RW2"] --> D
```

`converter/lumix_raw_contract.py` 定义两层共用的 `LumixRawFrame` 与裁切、元数据契约。`converter/workflow.py` 中的 `PhotoWorkflow` 调度转换、原生显影和 Studio，原生 Lumix RW2 可直接进入显影层。Tier 2 使用 `m + n` 份独立机身标定覆盖 `m` 台来源和 `n` 台目标的组合。

| 层级 | `ConverterRegistry.resolve_pair()` 选择条件 | Zf → S5M2 日光机身 EV 对齐，中位 ΔE₀₀ |
| --- | --- | --- |
| Tier 1 · `direct_pair` | 来源与目标存在显式机型对 | 0.491，4 档 ISO |
| Tier 1.5 · `sensor_family_pair` | 同一来源存在信号域相容、优先级唯一最高的同族机型对 | 本轮基准未单测 |
| Tier 2 · `pcs_matrix` / 双边实测 `pcs_measured` | 两台相机各有实测 PCS，以 XYZ 合成 | `pcs_measured_inv` 0.551，4 档 ISO，留出 ISO 0.566 |
| Tier 2 · `pcs_matrix` / 混合 `pcs_hybrid` | 一侧实测，另一侧使用回退矩阵 | 本轮基准未单测 |
| Tier 2 · `pcs_matrix` / 回退 `pcs_libraw_fallback` | 来源用 LibRaw `rgb_xyz_matrix`，目标用规格中的 `xyz_to_cam` | 0.767，4 档 ISO |

数据来自 Zf / S5M2 主矩阵和 ISO 留出基准测试。实测 PCS 只用 ISO 800 拟合，日光留出档为 ISO 100、400、1600。机身 EV 对齐的统计来自 24 色块的实际 JPEG，覆盖标准、自然、鲜艳、人像。Zf 与 S5M2 的传感器接近，CFA 光谱响应差异更大的组合可能有更高的 LibRaw 回退误差。

## SOP A · 接入新来源相机

### A0 · 核对 RAW、EXIF 和像素网格

至少检查全幅、机内裁切与竖幅原片，再覆盖机型声明支持的代际、压缩和位深模式。以下用 Zf 样片示范。

```sh
source_raw=Samples/nef/daylight/iso800.nef
converter/vendor/exiftool -config '' -j -n -Make -Model -ISO -Orientation \
  -ExposureTime -FNumber -LensModel -DateTimeOriginal "$source_raw"
PYTHONPATH=converter .venv/bin/python - "$source_raw" <<'PY'
import sys
import rawpy
from lumix_raw_contract import normalize_bayer_pattern

with rawpy.imread(sys.argv[1]) as raw:
    print("visible", raw.raw_image_visible.shape, "LibRaw sizes", raw.sizes)
    print("Bayer", normalize_bayer_pattern(raw.raw_pattern, raw.color_desc))
    print("black", raw.black_level_per_channel, "white", raw.white_level,
          "per channel", raw.camera_white_level_per_channel)
    print("camera WB", raw.camera_whitebalance, "LibRaw matrix", raw.rgb_xyz_matrix)
PY
```

- 核对 ExifTool 的 `Make`、`Model`、正整数 `ISO`、`Orientation`、快门、光圈、拍摄时间和镜头字段。元数据读取可沿用 `platform_support.exiftool_command()` 和 `run_tool()`。
- 当前转换器的 Bayer 网格支持 RGGB、BGGR、GRBG、GBRG。按 `raw_pattern` 把黑电平映射到四个 Bayer 位置，核对 RAW 白电平、有效信号上限和 12/14 位缩放。离线标定也支持三通道索引的 X-Trans RAW 采样。接入转换器仍须满足转换层的 Bayer 约束。
- 核对 `pixel_aspect == 1`、可见区与有效裁切的坐标基准、偶数 Bayer 对齐和目标可容纳区域。原生像素保持 1:1，方向使用 EXIF 元数据。分别核对光学校正范围和目标外壳有效区。

### A1 · 实现并注册来源适配器

在 `converter/raw_converter/sources/<source_id>.py` 继承 `SourceCameraAdapter`。参照 [`NikonZfAdapter`](../converter/raw_converter/sources/nikon_zf.py)，填写 `source_id`、`brand`、`display_name`、`extensions`、`default_lens_name`。使用 PCS 的机型保留默认的 `supports_pcs = True`。

| 必须实现的方法 | 交付内容 |
| --- | --- |
| `matches_metadata(exif)` | 用机身标识匹配，同扩展名下区分不同机型 |
| `read_metadata(path, *, home)` | 读取实际拍摄元数据，报告不支持的机型或无效 ISO |
| `read_raw_info(raw)` | 返回 `SourceRawInfo`，填入 Bayer 位置黑电平、白电平、缩放、上限、可见尺寸、拍摄 WB，并用 `extract_libraw_xyz_to_cam(raw)` 填 `xyz_to_cam` |
| `compute_crop_geometry(sizes, visible_shape, target)` | 返回 `CropGeometry`，按 `TargetLumixSpec` 验证原生像素裁切 |
| `format_exif_summary(exif, path)` | 返回 `PhotoExifSummary`，供预览和 Studio 列表使用 |

在 `converter/raw_converter/registry.py` 的 `default_registry()` 调用 `registry.register_source(...)`。首次引入文件格式时，在 `converter/Lumet.spec` 的 `CFBundleDocumentTypes` → `CFBundleTypeExtensions` 声明扩展名。

仅接入来源相机时，`raw_developer/`、`workflow.py`、`studio_server.py` 和 `web/` 的现有接口可直接复用。Tier 2 由注册表生成组合，`pair.json` 仅用于 A3 的可选覆盖。

### 可选的高像素 Bayer 几何

方形像素的新适配器核对有效区后，可从 `raw_converter.sources.bayer_fit` 调用 `fit_bayer_geometry(visible_shape, sensor_crop, visible_crop, target)`。两个裁切矩形分别使用传感器绝对坐标及可见区相对坐标。超出目标时保持完整有效视角，输出宽高与起点按偶数对齐，按四个 Bayer 位置独立做 Lanczos3 降采样并补偿采样相位。两个绿色位置各自保留黑电平。映射器的 NumPy、原生映射和合并编码路径共用此步骤，审计保留实际源裁切与 `bayer_lanczos3_by_site`。Zf 继续使用现有 1:1 裁切。

在 M1 Pro 上用带边界标记的合成 16 位 Bayer 数组做单次检查，8256 × 5504、9504 × 6336 缩到 6000 × 4000 的重采样各约 0.41、0.49 秒。两端标记均保留。计时仅包括预处理，未包含解包、矩阵映射和编码。接入实机时需复核细线伪色、高光振铃、边缘细节与实际视角。此选项不代表已支持新的相机型号。

### A2 · 标定并安装来源 PCS

按 SOP C 生成文件，验收后安装至 `converter/assets/sources/<source_id>/pcs.json`。对现有 Zf → S5M2 组合测试 PCS 时显式传入 `--strategy pcs_matrix`，使默认机型对优先级退出该次验证。无实测标定时，来源适配器须能提供有效 LibRaw 矩阵。

默认 `--fit-direction xyz_to_cam` 使用无采样噪声的色卡 XYZ 作自变量，运行时从该矩阵求逆。反向直接回归以有噪声的相机 RGB 作自变量，容易受到测量误差引起的回归衰减。基准暖光机身 EV 对齐的中位 ΔE₀₀ 为求逆 2.371、双向直拟 3.377。日光为 0.551、0.586。`both` 可用于保留两套独立拟合的对照校准。

### A3 · 可选的 Tier 1 实测覆盖

有两台机身的成对原片时，可参考[用 16 对样片建立 Zf → S5M2 直配的实例](#zf-s5m2-pair)。这条路径直接拟合两台机身的线性 RGB。只有各自独立拍摄的色卡时，按 SOP C 标定 PCS。

需要专为一对机身优化时，分别拍摄两台机身在同一光源和 ISO 下的色卡，按实际码值和共同曝光基准提取色块。参照 `converter/assets/profiles.json` 与 `converter/prepare_assets.py` 的配对拟合结构。保留 `version`、`iso_anchors` 和两组 `scenes` 数据。每个锚点保存行向量 RGB 映射（绿色对角项归一为 1）、原始 `measured_green_gain`、两侧灰阶 WB 和目标模板 ID。用实际 JPEG 和留出样片复验。

将标定资产与 `converter/assets/pairs/<pair_id>/pair.json` 同目录存放。清单使用 `ConversionPairSpec` 的字段 `pair_id`、`source_id`、`target_model_id`、`strategy_id`、`profile_path`、`version`、`tier`。沿用现有配对映射时，`strategy_id` 为 `dual_illuminant_matrix`，`tier` 为 `direct_pair`，`profile_path` 相对清单所在目录。注册表在启动时发现文件。模板 ID 必须能被目标 provider 解析，回读检查仍以目标 writer 为准。

新增配对补偿时可在清单中设置 `match_path`。生成与检查步骤见[机身匹配与成片色差评估](camera-match.md)。客户端应使用 `registry.modes_for_pair(pair)` 读取特定组合可选模式。

## SOP B · 接入新目标 Lumix

已有相同 `sensor_family` 的目标机身时，先核对 CFA、信号域和实际色卡响应。同族复用要求位深、黑电平、最大码值、有效信号上限和 Bayer 排列一致。直配清单可用 `family_targets` 指定可继承的型号列表，空列表禁止继承，省略时允许信号域相容的同族型号。多份候选按整数 `family_priority` 取唯一最高者，默认 0。并列时转到可用的 PCS，缺少有效目标矩阵和独立标定时不生成该 PCS 组合。来源的 LibRaw 矩阵仍须在读取原片后确认。例如 S5M2 使用 `lumix_imx410_24mp`。新传感器族使用独立标识，通过 `pcs_matrix` 与已启用 PCS 的来源组合。两种分支均需要各自机型号的 RW2 外壳和显影资产。

### B1 · 转换层，注册 RW2 规格、模板与 writer

1. 用 ExifTool 和 LibRaw 核对供体原生 RW2 的型号、coded/active 区域、位深、CFA、黑白电平、WB、条带布局和编码参数。分别保留日光、暖光及各生产 ISO 所需的原生供体。仅提交清理后的压缩模板。
2. 按 [`prepare_assets.generate_templates()`](../converter/prepare_assets.py) 的顺序提取外壳。下面的单供体命令直接调用 [`sanitize_templates()`](../converter/template_assets.py)，可将变量替换为新机型实测值后反复执行。多模板时把 ID 设为 `daylight_800`、`lowlight_800` 等对应锚点。若遇到新的 MakerNote、GPS、内嵌 JPEG 布局或编码，先检查其偏移、隐私字段与回读兼容性。

   ```sh
   donor=Samples/rw2/daylight/iso800.rw2
   template_id=default
   template_dir=$(mktemp -d)/templates
   PYTHONPATH=converter .venv/bin/python - "$donor" "$template_dir" "$template_id" <<'PY'
   from pathlib import Path
   import struct
   import sys
   import zlib
   from raw_converter.targets.rw2_container import root
   from template_assets import sanitize_templates

   donor = Path(sys.argv[1]).read_bytes()
   out = Path(sys.argv[2])
   template_id = sys.argv[3]
   tags = root(donor)
   cut = min(tags.tags[tag][3] for tag in (0x2e, 0x127))
   jpeg = tags.get(0x2e)
   if jpeg[:4] != bytes.fromhex('ff d8 ff e1'):
       raise ValueError("Expected a leading JPEG EXIF segment")
   length = struct.unpack_from('>H', jpeg, 4)[0]
   prefix, exif = sanitize_templates(donor[:cut], jpeg[6:4 + length])
   out.mkdir(parents=True, exist_ok=True)
   for part, data in (('prefix', prefix), ('exif', exif)):
       (out / f'{template_id}.{part}.z').write_bytes(zlib.compress(data, 9))
   PY
   ```

3. 将成对 `<id>.prefix.z`、`<id>.exif.z` 放到 `converter/assets/targets/<model_id>/templates/`。单外壳用 `SingleShellTemplateProvider`。实测有双光源和 ISO 外壳时，用 `DualIlluminantIsoTemplateProvider`，传入已具备完整模板的 ISO 锚点。后者按对数 ISO 就近选择，并按暖光权重或色温位置选择光源。内存直出通过 `TemplateTagLayout(maxima=..., digital_gains=..., wb_info=...)` 读取模板。将布局传给 provider 的 `layout` 参数，缺少的可选字段设为 `None`。使用其他容器结构时可直接实现 `read_render_tags()`。
4. 参照 [S5M2 的 `spec.json`](../converter/assets/targets/DC-S5M2/spec.json) 编写 `converter/assets/targets/<model_id>/spec.json`。填入 `model_id`、名称、`sensor_family`、`coded_size`、`active_max_size`、`active_inset`、`bayer_pattern`、`bit_depth`、`pedestal`、`raw_max`、`target_ceiling`、`xyz_to_cam`、`min_processing_iso`、`default_source_style` 和 `wb_unit`。直配矩阵和 PCS 都按 `wb_unit` 将绿色归一化的白平衡倍率量化为目标整数，S5M2 取 256。尺寸按宽、高，`active_inset` 按 x、y。`xyz_to_cam` 按列向量约定。S5M2 writer 从 JSON 另取 `iso_anchors` 构建 provider，按新机型的模板实际配置处理。
5. 在 `converter/raw_converter/targets/<model>.py` 实现 `TargetLumixWriter`，参照 [`S5M2Rw2Writer`](../converter/raw_converter/targets/s5m2.py) 实现元数据、编码参数、浏览 JPEG、色温位置、组装和 LibRaw 回读。核对预览去马赛克的 Bayer 相位与色彩矩阵。由 `codec_parameters(prefix)` 返回目标的 `MosaicEncoder`。实现 `encode(mosaic, work_dir, *, home)` 即可接收映射完成的 Bayer 平面并返回编码数据块。可选的 `encode_matrix` 将矩阵映射和编码合并执行。只有容器和条带格式兼容时才复用 `rw2_container.py` 和 `Pana8Encoder`。用 `registry.register_target(...)` 注册至 `default_registry()`。
6. 按 SOP C 以该机身的原生 RAW 标定，可选安装 `converter/assets/targets/<model_id>/pcs.json`。校验转换 sidecar 的 `calibration_tier`、`source_pcs_origin` 和 `target_pcs_origin`。单边实测应得到 `pcs_hybrid`，两边实测应得到 `pcs_measured`。

### B2 · 显影层，注册原生 RW2 与格调资源

- 在 `converter/raw_developer/cameras/<model>.py` 继承 `LumixCameraProfile`，参照 [`S5M2CameraProfile`](../converter/raw_developer/cameras/s5m2.py)。使 `model_id` 与 writer 和原生 RW2 机身标识一致。实现 `style_paths()`、`style_policy()`、`style_weight()`、`wb_calibration_data()`、`wb_outputs()`、`cnv2_brightness()`、`low_iso_tone()`、`low_iso_tone_source()`、`bundle_tone_valid()`、`nr_buffers()`。核对 Bayer、像素上限、默认 WB 锚点、镜头校正支持、格调 ID 和分组。
- 原生 RW2 先读 TIFF Model，随后按该机型的 `Rw2Layout` 选择处理 ISO、采样上限、黑电平、白平衡和可选镜头等标签。`black` 可以是单个标签或按 RGB 排列的三个标签。格调字段由 `style_field` 指定。遇到不同的数据编码时可覆盖 `read_sensor_tags()` 和 `parse_wb_info()`。仅处理内存帧的 profile 可以不声明原生布局。
- 用 `LogEncoding(epsilon, linear_span)` 同时定义 Metal 前端的对数变换与去马赛克的逆变换。核对写入器与显影配置的 `wb_unit`、Bayer 排列一致，`raw_max`、`pixel_max` 与三个采样上限的最大值一致。这里的上限属于输入传感器，后续格调和降噪使用的 12 位工作精度独立于输入位深。
- 启用镜头校正时在 `lens_tables(meta)` 解码该机型的镜头块。共用内核接受 101 项畸变表和红、蓝各 1024 项色差表。缺少的表返回 `None`。快速预览与 Metal 共用该结果的定义和禁用条件。Studio 按 `cnv2_brightness()` 生成曝光滑块各档的倍率，线性响应只传一个系数。
- 在显影资源根目录准备新机型的 `photoStyleLUT/` 资产，并由 `style_paths()` 解析。S5M2 路径为 `photoStyleLUT/S5M2/lut_<格调数值ID>{,_low,_high}.bin`。按新机型核对格调混合、低 ISO pre-LUT 及其来源摘要和 NR 曲线，参考 `low-iso-prelut.json`、`reference_raw_state.py`、`reference_nr_parameters.py` 与 `nr-parameter-curves.json`。
- 参考 `wb-calibration.json` 的机型矩阵、锚点与滑块标定字段，让 `wb_calibration_data()` 返回当前机型的数据。注册后 `PhotoWorkflow.capabilities()` 将其放入 `capabilities.developer_models[model_id].wb_calibration`，Studio 从 `/api/bootstrap` 接收并用 `registerModelCalibration()` 注册给 WebGL。
- 在 `converter/raw_developer/registry.py` 的 `default_model_registry()` 注册 profile。用原生 RW2 与转换帧各做一次实际显影，覆盖标准格调、低 ISO、非默认 WB、双 LUT、裁切与方向。打包时核对 profile 所引用的资源均可在包内定位，尤其是新建的子目录。

### B3 · 检查能力与默认值

在 `PhotoWorkflow.capabilities()` 中检查新目标的 `output_modes`、`can_preview` 和 `limitation`。只有写入器时支持单独导出 RW2。匹配的显影配置还可预览和直出 JPG，联合导出需要原生 RW2 回读布局。显影还需相应格调文件。未指定目标时默认使用首个注册的写入器。未指定格调时使用目标 profile 的 `default_photo_style`。

从仓库根目录运行 `PYTHONPATH=converter:converter/tests .venv/bin/python -m unittest test_target_policies`。其中的 LAB12 是 12 位 BGGR 测试配置，使用合成数据以及已有的白平衡和格调资源。它检查机型切换和参数传递。实机验收仍需对照原生 RW2、直出 JPG 和写入回读后的 JPG。

## SOP C · 标定工具操作

### 拍摄

- 采用 6 × 4 的 ColorChecker Classic。将色卡置于画面内并均匀照明，避免混合光、阴影、反光和色块污染。适度充满画面，留出外缘以便检测。
- 为每台机身独立拍摄。先拍日光，再在独立暖光下拍第二张。可从 ISO 800 或机身原生基础 ISO 开始。多 ISO 时逐档记录光源与真实 ISO，优先覆盖基础 ISO、增益切换点和常用范围。
- 在 RAW 通道不裁切的前提下向右曝光（ETTR）。检查 #19 White 及饱和色块，确认暖光下的弱通道仍高于黑电平。预览使用拍摄 WB，避免强色偏导致 B/G/R 校验失败。

### 运行

以下命令使用临时目录保存中间资产。核对诊断后，把选用的 `pcs.json` 安装到 A2 或 B1 的目录。

```sh
export PYTHONPATH=converter
pcs_work=$(mktemp -d)
day=Samples/nef/daylight/iso800.nef
warm=Samples/nef/lowlight/iso800.nef
```

标准双光源，每个光源一个 ISO 无关锚点。

```sh
.venv/bin/python -m calibrate_pcs --daylight "$day" --lowlight "$warm" \
  -o "$pcs_work/dual/pcs.json" --debug-overlay "$pcs_work/dual/overlay" \
  --report "$pcs_work/dual/report.json"
```

仅日光。

```sh
.venv/bin/python converter/calibrate_pcs.py --daylight "$day" \
  -o "$pcs_work/day/pcs.json"
```

多 ISO。每个光源内部统一使用 `ISO=PATH`，也可在另一光源使用一个裸路径。运行时按对数 ISO 插值，超界时使用最近锚点并记录提示。

```sh
.venv/bin/python -m calibrate_pcs \
  --daylight 100=Samples/nef/daylight/iso100.nef --daylight "800=$day" \
  --lowlight 100=Samples/nef/lowlight/iso100.nef --lowlight "800=$warm" \
  -o "$pcs_work/iso/pcs.json" --report "$pcs_work/iso/report.json"
```

手动角点。使用 `raw_image_visible` 的像素坐标，`x` 向右、`y` 向下。可用 `raw.postprocess(use_camera_wb=True, no_auto_bright=False, output_bps=8, half_size=False, user_flip=0)` 导出与 RAW 逐像素对齐的预览来取点。按色卡正常阅读方向标记色块矩阵的外轮廓 TL、TR、BR、BL（从 Dark Skin 一侧开始）。工具把外轮廓投影为 6 × 4 网格。匹配优先级为完整路径、命令传入的路径、文件名、`daylight:800` 或 `lowlight:800`、`daylight` 或 `lowlight`。两张同名 `iso800.nef` 用光源键或各自完整路径区分。

```sh
cat > "$pcs_work/corners.json" <<'JSON'
{
  "daylight": [[2401, 526], [3551, 522], [3577, 1261], [2431, 1291]],
  "lowlight": [[2452, 519], [3564, 522], [3597, 1298], [2421, 1272]]
}
JSON
.venv/bin/python -m calibrate_pcs --daylight "$day" --lowlight "$warm" \
  --corners-json "$pcs_work/corners.json" -o "$pcs_work/manual/pcs.json" \
  --debug-overlay "$pcs_work/manual/overlay" --report "$pcs_work/manual/report.json"
```

示例坐标适用于上述 Zf 样片。新图像使用重新测量的坐标。自动路径需要 OpenCV 提供 `cv2.mcc`，缺失该接口或检测失败时使用手动角点。默认内缩比例 0.5，可按反光和色块面积调整 `--inner-scale`，合法范围为 `(0.1, 0.9]`。`--daylight-kelvin` / `--lowlight-kelvin` 的默认值为 6504 / 2856 K，用于标记锚点。两种光源统一采用 Bradford 适配后的 D65 XYZ 色卡参考。暖光响应由对应矩阵承担。保留共同的 `reference_xyz` 与单独的 `illuminant_xyz`，避免仅目标标定时把暖光投影到日光端点。可用 `--calibration-source` 记录批次来源。色卡参考来自 [Pascale 2006 表 3 下半部，BabelColor 20 张色卡平均值](https://babelcolor.com/index_htm_files/RGB%20Coordinates%20of%20the%20Macbeth%20ColorChecker.pdf#page=6)。

### 诊断与放行

- 逐张查看 PNG。黄线应围住色卡，编号 1–24 应按色卡顺序落在正确色块内。采样框应避开隔缝、污点、渗光与反射。绿框通过裁切检查，红框表示该块存在 RAW 裁切。
- 要求零裁切。报错会列出受影响的块号、名称、像素数。降低曝光重拍。`--allow-clipped` 用于诊断比较，带裁切的锚点不纳入验收。
- 要求所有 RAW RGB 均值为正，#19–24 的 RAW 绿色和预览线性 Y 分别严格递减，#13–15 的预览通道分别为 B/G/R 主导。复核灰阶 WB 的 G=1，排查每通道 RMSE 明显偏高的光源或 ISO。
- 要求拟合可逆，正常目标为 `xyz_to_cam` 条件数低于 20。超过 20 会写入 stderr 和报告。检查色序、光照及曝光并复拍后再评审。保留报告中的原片 SHA-256、矩阵、采样位置、逐通道计数、WB、条件数和 RMSE。
- CLI 返回 0 且显示 `Verified measured PCS` 时，输出已由 `load_pcs_calibration()` 回读。实际转换的颜色和元数据仍按 SOP D 验收。

## SOP D · 验收和回归

### 源码与真实样片

```sh
export PYTHONPATH=converter
.venv/bin/python -m unittest discover -s converter/tests -v
.venv/bin/python -m unittest discover -s converter/tests -p test_architecture_boundaries.py -v
.venv/bin/python -m unittest discover -s converter/tests -p test_template_assets.py -v
.venv/bin/python -m unittest discover -s converter/tests -p test_calibrate_pcs.py -v
.venv/bin/python -m calibrate_pcs --help
git diff --check -- converter docs/CAMERA_ONBOARDING_SOP.md
```

没有已编译编码器时，先执行 `clang++ -std=c++17 -O3 -pthread converter/encode_pana8.cpp -o converter/encode_pana8`。执行下列真实回读，替换环境变量即可验收已注册的机型。对暖光、竖幅、机内裁切和代表性 ISO 分别运行。对 Tier 1 / 1.5 默认路径再测一次，省略 `--strategy pcs_matrix` 并核对 `pair_tier`。

```sh
check_dir=$(mktemp -d)
target_model=DC-S5M2
source_raw=Samples/nef/daylight/iso800.nef
.venv/bin/python -m raw_converter "$source_raw" --target "$target_model" \
  --strategy pcs_matrix --profile auto -o "$check_dir"
.venv/bin/python - "$check_dir" "$source_raw" "$target_model" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

output_dir, source, model = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
(audit_path,) = output_dir.glob('*.json')
audit = json.loads(audit_path.read_text())
with source.open('rb') as stream:
    assert audit['source_sha256'] == hashlib.file_digest(stream, 'sha256').hexdigest()
assert audit['target_model'] == model and audit['strategy'] == 'pcs_matrix'
assert audit['raw_roundtrip_mismatch_count'] == 0 and audit['crop_roundtrip_verified']
assert audit['decoded_samples'] == audit['raw_shape'][0] * audit['raw_shape'][1]
print(audit['calibration_tier'], audit['decoded_samples'], audit['target_wb_levels'])
PY
```

检查目标型号、模板 ID、映射来源、WB、方向、EXIF ISO、预览、裁切、警告及像素回读。对新目标比较转换 RW2、`LumixRawFrame` 与对应原生 RW2 的显影流程，覆盖 `jpg_only`、`rw2_and_jpg`、`rw2_only`。在给定格调、LUT 与曝光设置下检查重新打开输出 RW2 的效果，并用留出 ISO 或实景检查色差与高光。

若本地存有黄金基线回归夹具（含原片、LUT 与基线校验和），同步复核转换、预览与显影的逐比特结果以及 `jpg_only` 与 `rw2_and_jpg` 的 JPEG 一致性。

### macOS 构建与独立运行

在 `converter/` 执行 PyInstaller 构建，回到仓库根目录测试包内可执行文件。Windows 构建请按 [Windows 说明](../converter/WINDOWS.md)（使用 `Lumet-windows.spec`）。

```sh
(cd converter && ../.venv/bin/pyinstaller --noconfirm Lumet.spec)
app_bundle=converter/dist/Lumet.app
app_bin="$app_bundle/Contents/MacOS/Lumet"
pack_check=$(mktemp -d)
mkdir -p "$pack_check/rw2" "$pack_check/jpg" "$pack_check/store"
codesign --verify --deep --strict "$app_bundle"
env -u PYTHONPATH "$app_bin" --self-test "$pack_check/self-test.json"
env -u PYTHONPATH "$app_bin" --cli Samples/nef/daylight/iso800.nef \
  --target DC-S5M2 --strategy pcs_matrix -o "$pack_check/rw2"
env -u PYTHONPATH "$app_bin" --develop Samples/nef/daylight/iso800.nef \
  --target DC-S5M2 --style standard --output-mode jpg_only -o "$pack_check/jpg"
env -u PYTHONPATH "$app_bin" --no-open --port 0 --store-dir "$pack_check/store"
```

检查 `self-test.json` 的 `ok: true`、包内新机型资产，以及真实 RW2/JPG 输出。`--no-open` 保持服务运行并打印含 `url` 和 `token` 的 JSON。另开终端，将对应值设为 `studio_url` 和 `studio_token`，执行 `curl -fsS -H "X-Studio-Token: $studio_token" "${studio_url%/}/api/bootstrap"`。核对新机型、扩展名、档案层级、格调与 WB 标定后，用 Ctrl+C 退出。涉及新增 Finder 文件类型或 Studio 导入、调色交互时，以成品窗口实际导入和导出确认。

交付时保存样片清单、标定报告、转换 sidecar、基线结果与成品检查记录，分别记录源码验收、成品路径及实际启动版本。

<a id="zf-s5m2-pair"></a>

## 实例 · 用 16 对样片建立 Zf → S5M2 直配

这次接入先留出 ISO 800，检验能否用相邻两档学到的映射，从 Zf NEF 预测同场景的 S5M2 RAW 响应。确认实验文件能在 LUMIX Lab 显影后，再将全部八档用于内置直配，让转换器从 NEF 推算白平衡、生成预览。

### 1 · 按光源和 ISO 配对，单独记录曝光差

日光（`daylight`）和暖光（`lowlight`）各拍 ISO 100、200、400、800、1600、3200、6400、12800。每档各有一张 Zf NEF 和一张原生 S5M2 RW2，共 32 张。以日光 ISO 800 为例，`Samples/nef/daylight/iso800.nef` 是转换输入，`Samples/rw2/daylight/iso800.rw2` 提供实拍参照和 RW2 外壳。记录每张原片的 SHA-256、机型、ISO、快门、光圈、黑白电平、Bayer 排列和拍摄 WB。

两机均用 85 mm、f/5.6，但日光 ISO 3200 的快门分别为 1/1250 s 和 1/1300 s，暖光 ISO 100 为 3 s 和 3.2 s。按 EXIF 快门比校正后，前一组的 ISO 与色块双重留出误差从 9.86% 降到 5.64%，后一组却从 2.27% 升到 9.07%。**新机型遇到曝光不一致，优先锁定照明和曝光重拍。** 无法重拍时保留两种计算结果，避免把快门、镜头透光或照明波动都归因于传感器。

### 2 · 对齐色块，比较映射方法

1. 在两机各自的可见 RAW 上按 Bayer 位置扣黑电平。每个 4 × 4 区域按位置求均值，合并两个绿色位置，再除以 16384，得到本批 14 位样片的线性 RGB。采样前不套用 WB、色彩矩阵或伽马。
2. 两机取景有偏移，局部物体也有移动。以日光 ISO 100 的 NEF 为基准，先做全图透视配准，再分别对色卡和四处打印人像做局部仿射配准。只把采样框映射到各张图，在 24 个色块内部取均值。另取 12 个打印人像区域，仅用于检查色卡以外的表现。
3. 按相同色号组成两张 `24 × 3` 表，源为 `X`，目标为 `Y`。用加权最小二乘拟合行向量映射 `X @ M ≈ Y`。每行两边同乘 `1 / max(‖Yᵢ‖₂, 0.025)`，兼顾暗色块并限制近黑噪声的权重。这里的 0.025 对应上一步的归一化尺度。

以色块相对 RGB 误差 `‖预测值 − 实拍值‖₂ / ‖实拍值‖₂` 的中位数比较。ISO 100 按快门比对齐后，同光源的 3 × 3 矩阵优于逐通道缩放，换用另一光源的矩阵时误差明显上升，因此分别保留日光和暖光锚点。

| ISO 100 测试光源 | 同光源逐通道缩放 | 同光源 3 × 3 拟合 | 套用另一光源的 3 × 3 矩阵 |
| --- | ---: | ---: | ---: |
| 日光 | 0.592% | 0.371% | 14.537% |
| 暖光 | 0.994% | 0.674% | 18.024% |

### 3 · 留出整档 ISO，分别验收写入、RAW 响应和成片

**双重留出用于比较模型。** 每次去掉一整档 ISO。预测某个色块时，再从相邻训练档中去掉同一色号，避免同一色块的相邻像素同时参与拟合和验收。以 ISO 800 为例，逐通道缩放的日光、暖光相对 RGB 误差中位数分别为 1.010%、1.084%，换用 3 × 3 矩阵后为 0.735%、1.001%。

**制作实验文件时只留出整档 ISO 800。** 分别用同光源 ISO 400 和 1600 的完整色卡拟合矩阵。ISO 800 恰在两档的 log₂ ISO 中点，两个矩阵各占一半。两张实验 RW2 的验收结果如下。

| 检查 | 日光 ISO 800 | 暖光 ISO 800 |
| --- | ---: | ---: |
| LibRaw 和 Adobe DNG Converter 各自回读，与写入数组不符的采样数 | 0 / 24,080,064 | 0 / 24,080,064 |
| 从写出的 RW2 重新采样，与原生 RW2 比较，24 色块相对 RGB 误差中位数 | 0.775% | 0.947% |
| LUMIX Lab 同设置、标准格调导出 sRGB JPEG，24 色块 ΔE₀₀ 中位数 | 0.412 | 0.426 |

实验 RW2 的感光像素全部来自 NEF，但沿用了对应 S5M2 的 WB、镜头等元数据和旧预览。因此要进入 RAW 编辑，分别显影转换片和原生片，再比较四张导出图。回读零差异只验证编码，表中的 ΔE₀₀ 也只覆盖当时的实验文件。打印人像不能替代真实肤色验证，混合光、新光谱、细节和噪声仍需另拍检查。

### 4 · 固化直配，让日常转换只依赖源片和内置资产

- **离线拟合。** [`build_profiles()`](../converter/prepare_assets.py) 使用两组光源全部八档的实测色块均值，不另按 EXIF 快门比修正。保存 `M[1,1]` 为 `measured_green_gain`，将矩阵除以它。用 #19–22 的灰阶取 `G/R`、`G/B` 中位数，源端 G 归一到 1，目标端 G 取 256。每档绑定模板 ID 和供体摘要。当前 [`profiles.json`](../converter/assets/profiles.json) 版本为 2.0.0，**ISO 800 已参与拟合**。
- **运行时转换。** [自动模式](../converter/raw_converter/mappers/dual_illuminant_matrix.py) 先按 log₂ ISO 插值，再把源片拍摄 WB 投影到对数白平衡空间的日光与暖光连线上，混合两组矩阵。用同一矩阵映射源 WB 的倒数，取倒数并归一化得到目标 WB。全幅按 1:1 居中裁到 6000 × 4000，写入 6008 × 4008 外壳，从转换像素重建预览。可选的[机身匹配](camera-match.md)另行补偿曝光和 WB。
- **当前回归。** 按 SOP D 分别将两张 ISO 800 NEF 转换到不同的临时目录，省略 `--strategy pcs_matrix`。把策略断言 `audit['strategy'] == 'pcs_matrix'` 换成 `audit['strategy'] == 'dual_illuminant_matrix' and audit['pair_tier'] == 'direct_pair'`，其余检查不变。两张样片的 `template_id` 应分别为 `daylight_800` 和 `lowlight_800`。要评估新场景，另拍未参与拟合的成对原片。

### 复核内置矩阵

完整 Git 历史中的 `9345b95` 保留了 `work/mapping/` 下的测量数据、`cross_validation.json`、`candidate_verification.json` 和 `docs/archive/mapping-progress-2026-10-16-to-20.md` 的 LUMIX Lab 记录。以下命令从已测色块重建 16 个锚点，临时文件自动清理。直接运行 `prepare_assets.py` 会改写内置配置。

```sh
PYTHONPATH=converter .venv/bin/python - <<'PY'
import json, subprocess, tempfile
from pathlib import Path
import numpy as np
import prepare_assets

with tempfile.TemporaryDirectory() as tmp:
    prepare_assets.MAPPING = Path(tmp)
    for name in ("inventory.json", "patch_samples.json"):
        data = subprocess.check_output(["git", "show", f"9345b95:work/mapping/{name}"])
        (Path(tmp) / name).write_bytes(data)
    rebuilt = prepare_assets.build_profiles()

saved = json.loads(Path("converter/assets/profiles.json").read_text())
for scene, entries in rebuilt["scenes"].items():
    for iso, entry in entries.items():
        ref = saved["scenes"][scene][iso]
        for key in ("matrix", "measured_green_gain", "source_wb", "target_wb"):
            np.testing.assert_allclose(entry[key], ref[key], atol=1e-10)
        assert entry["template_source_sha256"] == ref["template_source_sha256"]
print("Verified", sum(map(len, rebuilt["scenes"].values())), "anchors")
PY
```
