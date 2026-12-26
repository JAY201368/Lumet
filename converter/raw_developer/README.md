# 独立松下 RAW 显影后端

本模块承担 Lumet 可扩展完整管线 **「任意非松下相机 RAW → 任意松下相机 RAW → 显影与 LUT 套用」** 的最后一段，让非松下 RAW 的照片格调与松下定制 LUT 调色尽可能接近原厂 RAW 显影。内置原生显影支持 **Panasonic DC-S5M2**（14 位）与 **Panasonic DC-S9**（12/14 位），其中 DC-S5M2 与 **Nikon Zf** 在 `workflow` 中组成完整的源/目标参考实现。Studio 的单图调色与多 LUT 同屏预览共用 Metal / CPU 导出的色彩运算。

入口为 `Developer.develop_rw2`（别名 `Developer.render`，处理原生松下 RW2）与 `Developer.develop_frame`（处理符合 `lumix_raw_contract.LumixRawFrame` 契约的纯松下中间帧）。本模块按 `LumixModelRegistry` 路由松下机型配置（内置 `DC-S5M2`、`DC-S9`），实现照片格调、0–2 层 33³ `.cube`、逐层浓度及 JPG 安全导出，**对跨品牌转换层 `raw_converter` 与 `encode_pana8` 零依赖**。

跨品牌来源 RAW 的转换与显影组合流程由上层 `workflow.PhotoWorkflow`（`python -m workflow`）与 Studio 编排调用。新目标机型注册与资源准备见 [相机接入与 PCS 标定 SOP](../../docs/CAMERA_ONBOARDING_SOP.md) 的 SOP B。

## 使用

从仓库根目录执行，输出目录须已存在：

```sh
# 1. 纯松下 RW2 显影（仅依赖 raw_developer）
PYTHONPATH=converter python3 -m raw_developer Samples/rw2/daylight/iso800.rw2 \
  -o /absolute/output --style natural \
  --lut /absolute/first.cube --strength 0.37 \
  --lut /absolute/second.cube --strength 0.63

# 2. 跨品牌 RAW 转换 + 显影统一工作流（workflow 编排 raw_converter 与 raw_developer）
PYTHONPATH=converter python3 -m workflow Samples/nef/daylight/iso800.nef \
  -o /absolute/output --output-mode jpg_only --style natural \
  --lut /absolute/first.cube --strength 0.37
```

省略 LUT 参数即可仅应用照片格调。浓度范围 0–1，省略所有 `--strength` 时每层默认为 1；提供浓度时须与 LUT 个数一致。`--sharpness`、`--noise-reduction` 为 0–100，默认均为 50；`--quality` 为 1–100、默认 95。进度写入 stderr，成功后的 JSON 审计写入 stdout，可重定向保存。输出为原名 `.jpg`，默认存在时拒绝覆盖（可用 `--collision rename` 自动编号）。

```python
from pathlib import Path
from raw_developer import Developer, RenderOptions, LUTLayer
from workflow import PhotoWorkflow

# 纯松下 RW2 显影
developer = Developer()
styles = developer.styles('DC-S5M2')  # 仅返回本机资源完整的格调
report = developer.develop_rw2(
    Path('/absolute/native.RW2'), Path('/absolute/output/native.jpg'),
    RenderOptions(photo_style='natural', luts=(
        LUTLayer(Path('/absolute/first.cube'), 0.37),
        LUTLayer(Path('/absolute/second.cube'), 0.63),
    )),
    progress=print,
)

# 跨品牌 RAW 转换并显影（直通 LumixRawFrame 或同时产出 RW2）
workflow = PhotoWorkflow()
result = workflow.process_file(
    Path('/absolute/input.NEF'), Path('/absolute/output'),
    RenderOptions(photo_style='natural'),
    output_mode='jpg_only',
    progress=print,
)
```

接口同步运行，不访问 GUI；调用者应使用后台线程并自行转发进度。返回审计包含机型、原片/输出/格调数据/LUT 哈希、有效镜头策略、ISO、裁切与降噪参数。`workflow` 的 `rw2_and_jpg` 模式在显影失败时保留已生成的 RW2 及转换记录；`jpg_only` 模式由 `raw_converter.convert_to_frame(region='full_shell')` 生成 `LumixRawFrame` 后直通 `Developer.develop_frame()`，跳过 RW2 编码、落盘和回读，与 `rw2_and_jpg` 的 JPG 解码像素逐值一致。

## 机型选择

原生 RW2 按文件中的机身型号选择 `LumixCameraProfile`，内存帧按 `metadata.camera_model` 选择。未显式指定 `--style` 或 `RenderOptions.photo_style` 时，显影和预览使用该机型的默认格调。机型配置提供原生标签布局、黑电平规则、对数变换、镜头校正、格调混合和亮度响应。详见[目标机型接入步骤](../../docs/CAMERA_ONBOARDING_SOP.md)。

## 白平衡与曝光

内置 DC-S5M2 / DC-S9 的导出与 Studio 的 Python CPU、WebGL2 预览使用恢复的 `IslZWBCalc` 校准和 LUMIX Lab 3.1.0 滑块映射。RW2 从 IFD0 `0x0027` 读取四个白平衡锚点，缺失或无效时使用对应机型默认值。零白平衡调整保留拍摄时的增益，曝光倍率为 `2 ** exposure_ev`。

`RenderOptions` 支持 `exposure_ev`（−3 至 3）、`wb_temp` 和 `wb_tint`（均为 −100 至 100），也可用 `wb_kelvin`（2000 至 90000 K）和 `wb_dbb`（−0.05 至 0.05）直接指定目标。DBB 按目标色温限制到有效范围。导出审计记录拍摄及目标 Kelvin、DBB 与实际倍率。S5M2 / S9 格调混合权重使用原始 `0x011c`，该标签缺失时根据拍摄色温计算。

## 格调与 LUT

支持 `standard`、`vivid`、`natural`、`monochrome`、`landscape`、`portrait`、`l_monochrome`、`709like`、`l_monochrome_d`、`flat`、`vlog`、`cinelike_d2`、`cinelike_v2`、`l_monochrome_s`、`l_classicneo`、`leica_monochrome`。这些格调读取对应 S5M2 数据，包含低/高色温混合及相应 ISO 处理，不以普通滤镜代替。

`.cube` 要求 `LUT_3D_SIZE 33` 与完整的 35,937 行 RGB 数据，支持 `DOMAIN_MIN/MAX`，拒绝 1D、其他尺寸、非有限数和不完整表。这里的 33 指每轴网格点数。先选择 LUT 制作者要求的照片格调，再按第一层、第二层顺序应用三线性采样与浓度混合；各层范围独立。程序不猜测 LUT 适用格调。

S5M2 / S9 的处理顺序为 RAW 解包/扣黑与增益 → 去马赛克 → 全传感器线性 RGB（S5M2 14 位、S9 12/14 位）镜头色差/畸变校正 → 格调/色调 → 色差降噪 → 六段降噪 → 锐化 → 两层 LUT → 8 位截断 → 裁切与方向 → JPG。JPG 为 4:4:4，嵌入 sRGB ICC，方向物理转换并记录为 1；不复制全部原始拍摄 EXIF。V-Log 保留格调编码，适合再接对应 LUT，色彩标签不代表已自动转换成普通标准格调。

## 环境与镜头策略

- 当前显影实现要求 macOS Metal；开发运行需要可用的 Swift 编译器，首次运行缓存独立 runner。macOS `Lumet.spec` 已包含 runner 编译及 Metal/JSON 数据打包配置。Windows 原有 NEF 转换能力不受影响，但显影目前没有 Windows 实现。
- 默认使用 `converter/raw_developer/` 内置的 16 套 S5M2 照片格调表与 `low-iso-prelut.json` 低 ISO 校准曲线。源码运行、命令行与本地 macOS 整包均可直接使用。可通过 `Developer(bundle=...)` 或 `--bundle` 指定外部资源目录。外部目录缺少校准 JSON 时，后端读取经 SHA-256 验证的框架数据，版本不匹配时会报错。
- 内置显影配置接受原生及兼容 DC-S5M2 的 14 位 RGGB RW2、原生 DC-S9 的 12/14 位 RGGB RW2，以及上层将 Nikon Zf NEF 转换得到的 `LumixRawFrame`。缺失关键元数据或资源时拒绝输出。默认细节路径为新建 RAW 编辑记录的正常分支，尚未覆盖全部原厂特殊编辑功能。
- NEF 显影沿用 neutral 策略，强制关闭模板镜头校正。重新打开转换 RW2 时，若同名 `.json` 的 `converter=Lumet`（兼容旧署名 `Zf2Lumix`），且 `output_sha256` 与当前内容一致、`lens_policy=neutral`，同样关闭校正。记录可随文件一起改名，不依赖记录中的旧路径。过期、缺失或无效记录不作为证据；移动此类 RW2 应同时保留记录，丢失记录时显式用 `--no-lens-correction` 或 `lens_correction=False`。原生 RW2 默认按元数据应用镜头色差/畸变。
- Studio 原生 RW2 预览用完整传感器坐标，在缩放前对 Bayer 四像素合成的线性 RGB 应用畸变和横向色差校正。经哈希验证的 neutral 转换 RW2 与 NEF 沿用原有预览取样，纹理逐字节一致。预览元数据以 `lens_corrected` 标记是否应用校正。
- 输入不修改，同名文件（含悬空链接）不覆盖；JPG 在同目录临时写入、回读校验后硬链接发布。显影以 `runner.swift --prune-intermediates` 运行，Metal 中间缓冲留在内存中，最后一次读取完成即释放。全尺寸样片的 runner 实测峰值内存约 1.44 GiB，仅写入约 144 MB 的末级缓冲，省下约 4.53 GB 的中间输出写入。省略该参数可保留每级输出供研究检查。

## 精度与边界

内置 DC-S5M2 显影的 ISO 800 标准与自然格调对照 LUMIX Lab 手机导出（6000×4000、质量 95 sRGB JPEG）的全幅 RGB MAE / RMSE 分别为 1.450 / 2.083（标准）和 1.388 / 2.002（自然）。镜头有效矩形在其他输入上的行为，以及更多格调、ISO 和场景的对照仍待补充。

原厂资源与派生校准数据的来源边界见 [第三方声明](../THIRD_PARTY_NOTICES.md)。
