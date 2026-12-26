# RAW 显影与导出

`converter/raw_developer/` 承担 Lumet 可扩展完整管线 **「任意非松下相机 RAW → 任意松下相机 RAW → 显影与 LUT 套用」** 中的显影与 LUT 套用。它通过 `LumixModelRegistry` 路由 `LumixCameraProfile`，由 Python 调用本机 Swift/Metal runner（Windows 为多线程 CPU runner），接收原生松下 RW2 或跨相机转换得到的 `LumixRawFrame`／兼容 RW2。当前内置显影机型为 Panasonic DC-S5M2 与 Panasonic DC-S9，其中 DC-S5M2 搭配 Nikon Zf NEF 构成完整的跨品牌源/目标参考实现。

松下定制 LUT 以目标照片格调的色彩和影调输出为输入基准。其他品牌 RAW 的显影结果和机内 JPG 使用各自的色彩映射与反差曲线，直套会产生偏差。`workflow.PhotoWorkflow` 先将跨品牌线性 RAW 校准为目标机型的 `LumixRawFrame` 或兼容 RW2，再交给显影层应用目标白平衡、照片格调与 LUT。显影层对 `raw_converter` 和 `encode_pana8` 均为零依赖。Metal 导出、Studio 的 WebGL2 单图预览和 33³ LUT 库（`⌘ L`）的同屏预览卡片共用曝光、白平衡、照片格调及 3D LUT 运算。新来源和目标配置、Tier 1 实测机型对、Tier 1.5 同传感器族复用及 Tier 2 CIE XYZ PCS 标定见 [相机接入与 PCS 标定 SOP](CAMERA_ONBOARDING_SOP.md)。

## 命令行

在完整工作区安装 [开发依赖](guide.md#从源码运行与构建)，激活 Python 3.12 虚拟环境后从仓库根目录执行。输出目录须已存在。

```sh
# 跨品牌 RAW 转换 + 显影统一工作流（以内置参考机型为例）
PYTHONPATH=converter python3 -m workflow /path/to/photo.NEF --target DC-S5M2 \
  -o /path/to/output --output-mode jpg_only --style natural \
  --exposure -0.5 --wb-temp 25 --wb-tint 10 \
  --lut /path/to/first.cube --strength 0.37 \
  --lut /path/to/second.cube --strength 0.63

# 纯松下 RW2 显影（零转换层依赖）
PYTHONPATH=converter python3 -m raw_developer /path/to/photo.RW2 \
  -o /path/to/output --style natural
```

| 参数 | 用法 |
| --- | --- |
| `--output-mode jpg_only` | 源 RAW 转换后的 `LumixRawFrame` 直通显影，跳过中间 RW2 的编码、写盘和回读。内置参考实现通过 `encode_pana8 --map` 生成校准后的 14 位 Bayer，直通审计标为 `conversion.direct_bypass=true`。原生 RW2 直接显影。输出 JPG |
| `--output-mode rw2_and_jpg`（默认） | 源 RAW 先发布 RW2 和 JSON 转换审计，再输出 JPG。JPG 失败时保留前两项。原生 RW2 直接复用原文件 |
| `--output-mode rw2_only` | 源 RAW 输出 RW2 和 JSON 转换审计。原生 RW2 标为跳过，保留原文件 |
| `--target` | `workflow` 为需要转换的 RAW 选择已注册的目标机型。原生 RW2 按文件机型显影 |
| `--style` | 下表标识符，默认 `standard` |
| `--lut` / `--strength` | 最多两层。浓度为 0–1，省略全部浓度时每层为 1，否则逐层指定 |
| `--exposure` / `--wb-temp` / `--wb-tint` | 曝光 −3 至 +3 EV，色温与色调各 −100 至 +100，默认均为 0 |
| `--noise-reduction` / `--sharpness` | 各 0–100，默认 50 |
| `--quality` | 1–100，默认 95 |
| `--collision error\|rename` | JPG 重名时严格报错（默认）或安全编号 |
| `--profile auto\|daylight\|lowlight` | `workflow` 的转换校准选项。内置参考机型对支持这三种模式，默认 `auto` |
| `--no-lens-correction` | 显式关闭镜头色差与畸变校正 |
| `--bundle` | 指定本地 Lumix 显影资源目录 |

进度写入 stderr，成功后的 JSON 审计写入 stdout。转换生成的 RW2 另有同名 JSON 转换审计。输出使用同一文件系统的临时文件，经回读校验后以硬链接原子发布，须选择支持硬链接的输出目录。原片保持原样，同名输出含悬空符号链接均不会被覆盖。

## Python 接口

```python
from pathlib import Path

from raw_developer import Developer, LUTLayer, RenderOptions
from workflow import PhotoWorkflow

developer = Developer()
available_styles = developer.styles("DC-S5M2")
options = RenderOptions(
    photo_style="natural",
    luts=(
        LUTLayer(Path("/path/to/first.cube"), 0.37),
        LUTLayer(Path("/path/to/second.cube"), 0.63),
    ),
    exposure_ev=-0.5,
    wb_temp=25,
    wb_tint=10,
)

# 跨品牌 RAW 转换并显影（直通 LumixRawFrame 或同时产出 RW2）
workflow = PhotoWorkflow()
report = workflow.process_file(
    Path("/path/to/photo.NEF"),
    Path("/path/to/output"),
    options,
    target_model="DC-S5M2",
    output_mode="jpg_only",
    progress=print,
)
```

- `Developer(bundle=…)` 可指定本机资源目录。`styles(model_id)` 列出资源完整的格调。
- `PhotoWorkflow.process_file(source, output_directory, options=None, *, source_camera=None, target_model=None, profile='auto', progress=None, output_mode='rw2_and_jpg', collision='error')` 接收已注册的源 RAW 或原生松下 RW2，按模式返回输出路径与审计。显影审计记录源文件、成片、格调资源和 LUT 哈希，以及镜头策略、ISO、裁切和细节参数。
- `Developer.develop_rw2(source, destination, options=None, *, collision='error', progress=None)`（别名 `render`）直接显影已注册的原生松下 RW2，`destination` 是完整 JPG 路径。`Developer.develop_frame()` 接收转换得到的 `LumixRawFrame`。
- 接口同步执行。桌面调用应在后台线程运行，再把 `progress` 回调转发到界面。

## 照片格调与 LUT

照片格调及校准资源由目标机型配置选取。下表列出内置 DC-S5M2 / DC-S9 的 16 种照片格调。色彩表按低／高色温混合，并在适用的低 ISO 路径使用预 LUT 曲线。

| 格调 | 标识符 | 格调 | 标识符 |
| --- | --- | --- | --- |
| 标准 | `standard` | 鲜艳 | `vivid` |
| 自然 | `natural` | 单色 | `monochrome` |
| 风景 | `landscape` | 人像 | `portrait` |
| L.单色 | `l_monochrome` | Like709 | `709like` |
| L.单色D | `l_monochrome_d` | 平坦 | `flat` |
| V-Log | `vlog` | 电影风格D2 | `cinelike_d2` |
| 电影风格V2 | `cinelike_v2` | L.单色S | `l_monochrome_s` |
| L.ClassicNeo | `l_classicneo` | Leica Monochrome | `leica_monochrome` |

`.cube` 使用 UTF-8，要求 `LUT_3D_SIZE 33` 及恰好 35,937 行 RGB 浮点数据，红色索引变化最快。每个数须为有限 float32 值。可选 `TITLE` 和 `DOMAIN_MIN` / `DOMAIN_MAX`，域默认 0–1，各通道的上界必须大于下界。解析器拒绝 1D、其他网格尺寸、缺失或多余数据、重复或滞后的头部以及超过 16 MiB 的文件。两层按顺序分别用三线性采样和各自的浓度混合。按 LUT 的用途选格调，例如用适合 V-Log 编码的 LUT 处理 V-Log。

## 处理顺序

1. **RAW 解包与 Bayer 校准。** 转换层按来源及目标映射交付 `LumixRawFrame` 或兼容 RW2。内置 Zf → S5M2 扣除黑电平，将 12 位 NEF 信号扩展到 14 位。profiles 2.0.0 使用日光与暖光各八个 ISO 实测锚点（100–12800），按 log₂ ISO 插值。浮点 32 位 Malvar-He-Cutler 模板重建相邻颜色以应用矩阵，拍摄白平衡的倒数向量随矩阵变换，信号顶端 6% 做高光滚降。原生 RW2 使用自身元数据。
2. **去马赛克与线性镜头校正。** 在原生位深（S5M2 14 位、S9 12/14 位）线性 RGB 和全传感器坐标上依序处理横向色差、畸变，再进入格调阶段。
3. **曝光与白平衡。** 曝光倍率为 `2 ** exposure_ev`，白平衡由机型配置决定。内置 S5M2 / S9 使用恢复的 `IslZWBCalc` 和 LUMIX Lab 3.1.0 滑块映射。RW2 从 IFD0 `0x0027` 读取四个锚点，缺失或无效时使用对应机型默认值。零调整保留拍摄白平衡。Python `RenderOptions` 也可用 `wb_kelvin`（2000–90000 K）和 `wb_dbb`（−0.05 至 +0.05）直接指定目标。DBB 按目标色温约束到有效范围，审计记录拍摄及目标 Kelvin、DBB 与实际倍率。
4. **照片格调与色调。** 应用目标机型的格调与色调资源。内置 S5M2 / S9 的格调混合权重沿用拍摄记录 `0x011c`，缺失时由拍摄色温推算，再应用相应低 ISO 预曲线与格调色彩表。
5. **Metal 全尺寸细节处理。** 顺序为色度降噪、六段亮度降噪、锐化。
6. **LUT 与 JPEG。** 顺序应用 0–2 层 33³ LUT 后截断为 8 位，按有效矩形裁切并物理转换方向。JPEG 使用 4:4:4、嵌入 sRGB ICC，方向标记为 1。

### 中性镜头与转换审计

原生 RW2 默认按元数据启用镜头色差和畸变校正。外部 RAW 转换用 `neutral`，关闭模板的色差、畸变和暗角。重开转换 RW2 时，后端查找同名 `.json`，当 `converter=Lumet`（兼容历史 `Zf2Lumix` 与 `raw_converter`）或匹配 `lumix-raw-conversion/v1` schema、`output_sha256` 与当前 RW2 内容一致、`lens_policy=neutral` 时关闭镜头校正。RW2 与审计可一起改名。转换记录缺失时，可对已知的中性 RW2 用 `--no-lens-correction` 或 `RenderOptions(lens_correction=False)` 显式关闭。

Studio 的原生 RW2 快速预览和缩略图共用一次解码，用完整传感器坐标对 Bayer 四像素合成的线性 RGB 先校正再缩放。预览元数据 `lens_corrected` 表示是否应用校正。NEF 与通过审计核验的中性 RW2 保持同一取样路径。

### Studio 主图与导出复用

主图以完整传感器边界进行 Metal 去马赛克和镜头校正。后端保留一份全尺寸线性结果，按有效矩形和 EXIF 方向提取视野，以屏幕实际像素为限传输 `RGBA16F`。调节结束后，后端从线性结果继续显影，缓存全尺寸、压缩前的 `RGB8`，再提取视野。100% 视图一个图像像素对应一个屏幕物理像素。

仅导出 JPG 时，原片、转换路径、格调资源、LUT 与调节参数匹配即可复用全尺寸结果。修改 JPEG 质量只影响编码。发布前仍会核对原片哈希。组合导出先用 LibRaw 回读并校验 RW2 样本、裁切和白平衡，再将核验过的 Bayer 数据与已发布 RW2 的元数据和哈希一起送入显影。

### Metal 中间缓冲

`--prune-intermediates` 是底层 Swift runner 的选项。正常 Python API、显影 CLI 和 Studio 导出已由后端带上该选项。Metal 阶段的中间缓冲留在内存，根据各阶段最后一次读取的位置复用存储空间，每次运行只将末级缓冲写盘。直接研究 runner 时可省略该选项，保留各级输出供检查。

## 精度与耗时

以下为内置 Nikon Zf → Panasonic DC-S5M2 参考实现及原生 DC-S5M2 对照的实测结果，含 Apple M1 Pro 耗时和 LUMIX Lab 手机导出对照。

| 项目 | 实测条件与结果 |
| --- | --- |
| Bayer 回读 | 每份全幅输出 24,080,064 个样本，差异为 0。NEF 与对应 RW2 的 Studio 预览纹理逐字节一致 |
| ColorChecker · profiles 2.0.0 | 日光 ISO 100/200/400/800/1600、暖光 ISO 100/400/800，标准、自然、鲜艳、人像四种格调，24 色块 ΔE00 中位数 0.175–0.331 |
| 微反差 | 四张明暗色卡的归一化亮度拉普拉斯能量为原生像素对照的 100.56%–100.86% |
| Metal 对比 LUMIX Lab 手机导出 | ISO 800，6000×4000，质量 95 sRGB JPEG。标准 RGB MAE 1.450 / RMSE 2.083，自然 RGB MAE 1.388 / RMSE 2.002 |
| 原生 RW2 预览镜头校正 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对同尺寸手机 JPG。RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 |
| M1 Pro NEF 转 RW2 | 转换、回读及发布，全幅 1.11–1.20 s，方形 0.82 s |
| M1 Pro NEF 直通 | 日光 ISO 800 全幅 NEF 导出 6000×4000 JPEG，`jpg_only` 1.98 s，`rw2_and_jpg` 3.21 s，解码像素逐值相同 |
| M1 Pro Metal 中间缓冲 | 日光 ISO 800 原生 RW2，开启精简后 Metal 阶段 7.18 s → 0.96 s，写入 4.67 GB → 144 MB，runner 峰值约 1.44 GiB。两种运行的末级缓冲 SHA-256 一致，JPEG 解码像素差为 0 |

ΔE00 区间来自校准色卡拟合。颜色映射在其他场景可推广是工作假设，手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。

## 运行资源与许可

全尺寸显影使用 Apple Silicon 上的 macOS Metal。源码运行需要 Swift 编译器，首次使用时缓存独立 runner。完整本地工作区或 Studio 整包提供 S5M2 格调表、`low-iso-prelut.json` 与降噪参数。外部资源目录缺少低 ISO 校准 JSON 时，后端可读取通过 SHA-256 验证的框架数据。

公开源码清单随附独立实现及项目校准数据。原厂格调、框架和本地显影参数资源按各自许可使用。项目原创代码采用 MIT，资源来源和范围见[第三方声明](../converter/THIRD_PARTY_NOTICES.md)。
