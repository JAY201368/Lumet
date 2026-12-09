# LUMIX Lab 管线研究工具

研究结果与边界见 [格调还原报告](../../docs/research/lumix-photo-style-reconstruction-2026-10-30.md)。这里不是可交付的 RAW 后端。

- `inspect_bundle.py`：只读清单与可选动态框架加载探测。
- `extract_metal_ir.py`：需单独研究环境安装 llvmlite；提取 AIR 函数清单，可将 IR 写入临时目录。
- `inspect_raw_metadata.py`：只读 RW2 指定元数据和身份哈希；不显影。
- `reference_raw_state.py` + `verify_raw_state.py`：S5M2 初始化/ISO/WB/亮度规则和原始 ARM64 指令片段对照；需要独立环境安装 `unicorn==2.1.4`，详见 [RAW 输入状态报告](../../docs/research/lumix-raw-input-state-2026-10-30.md)。
- `reference_frontend.py` + `verify_frontend.py`：条带扣黑、Bayer 裁切、首个 GPU 对数处理及原厂对照，见 [RAW 前端报告](../../docs/research/lumix-raw-frontend-2026-10-30.md)。
- `reference_demosaic.py`：三个去马赛克阶段的独立实现；`verify_preprocess.py`、`verify_firstprocess.py`、`verify_demosaic.py` 分段对照，`verify_bayer_chain.py` 对照含 frontEnd 的连续链路，见 [状态报告](../../docs/research/lumix-demosaic-state-2026-10-31.md)。
- `reference_style.py`：PSL1 数据读取、格调 shader 部分运算、双 LUT 参考实现；不包含 RAW 解码/参数选择。
- `verify_reference.py` + `metal_oracle.swift`：用人工像素与安装包中原厂 GPU 内核做数值对照，需 macOS、Metal 和 Swift 工具链。临时像素/表格文件在结束时删除，不写入应用。

仓库根目录执行：

```sh
python3 work/lumix-pipeline-analysis/inspect_bundle.py --probe-load
python3 work/lumix-pipeline-analysis/verify_reference.py --report /tmp/lumix-shader-verification.json
```

IR 分析使用独立环境（本次 llvmlite 版本见清单）：

```sh
python3 -m venv /tmp/lumix-analysis-env
/tmp/lumix-analysis-env/bin/pip install llvmlite
/tmp/lumix-analysis-env/bin/python work/lumix-pipeline-analysis/extract_metal_ir.py --ir-dir /tmp/lumix-air
```

JSON 是本次安装版本的历史证据，不能用于自动认定其他版本通过。参考代码使用 Python 浮点，容差验证不代表逐位相同。原厂二进制、格调载荷和 IR 原文未加入仓库；脚本从本机安装读取。运行验证不会运行完整 Lab，也不会处理用户照片。

宿主规则验证（仅适用于记录的框架哈希）：

```sh
/tmp/lumix-analysis-env/bin/pip install unicorn==2.1.4
/tmp/lumix-analysis-env/bin/python work/lumix-pipeline-analysis/verify_raw_state.py --report /tmp/lumix-raw-state.json
python3 work/lumix-pipeline-analysis/inspect_raw_metadata.py outputs/mapping/daylight_ISO800_reference.rw2 --report /tmp/lumix-raw-metadata.json
```

RAW 前端验证（同样使用上述 Unicorn 环境，另需 Swift/Metal）：

```sh
/tmp/lumix-analysis-env/bin/python work/lumix-pipeline-analysis/verify_frontend.py --report /tmp/lumix-frontend.json
```

去马赛克分段与连续链路验证：

```sh
python3 work/lumix-pipeline-analysis/verify_preprocess.py --report /tmp/lumix-preprocess.json
python3 work/lumix-pipeline-analysis/verify_firstprocess.py --report /tmp/lumix-firstprocess.json
python3 work/lumix-pipeline-analysis/verify_demosaic.py --report /tmp/lumix-demosaic.json
python3 work/lumix-pipeline-analysis/verify_bayer_chain.py --report /tmp/lumix-bayer-chain.json
```

## 真实样片与格调入口

- `reference_frontend.metal`：独立 Metal 首段。真实样片发现纯 Python 首段舍入差异会被自适应重建放大，不能将 Python 首段当作已等价实现。
- `verify_raw_patches.py`：从 Samples/rw2 读取三个区域，逐段及连续对照；需要 rawpy。结果分别报告纯 Python 失败和独立 Metal 首段 + CPU 后续通过，不等于原厂解包/完整照片通过。
- `reference_cnv2.py`、`verify_cnv2.py`：cnv2Process 中性调整分支与 12 位输出布局对照；不推断宿主默认状态。
- 详见[真实 RAW 与 cnv2 报告](../../docs/research/lumix-real-raw-cnv2-2026-10-31.md)。

```sh
python3 work/lumix-pipeline-analysis/verify_raw_patches.py --samples Samples/rw2 --report /tmp/lumix-real-patches.json
python3 work/lumix-pipeline-analysis/verify_cnv2.py --report /tmp/lumix-cnv2.json
```

宿主参数和格调/双 LUT 连续接口：

```sh
/tmp/lumix-analysis-env/bin/python work/lumix-pipeline-analysis/verify_cnv2_host.py --report /tmp/lumix-cnv2-host.json
python3 work/lumix-pipeline-analysis/verify_style_chain.py --report /tmp/lumix-style-chain.json
```

前者仅执行原厂参数装配及相对白平衡除法片段，后者保留 12 位中间量化，使用显式中性配置；均不代表完整宿主路由或 JPG 验收。

色差处理：`reference_chroma.py` 恢复 yccBlurH/V 和 yccCNR；`verify_chroma.py` 连续对照三个内核。参数仍显式提供，完整宿主配置未恢复，见[色差路由报告](../../docs/research/lumix-chroma-route-2026-10-31.md)。

```sh
python3 work/lumix-pipeline-analysis/verify_chroma.py --report /tmp/lumix-chroma.json
```

色差宿主权重和共享间距已恢复，上游默认值仍未恢复；锐化预处理已独立实现，完整锐化尚未完成。

```sh
/tmp/zf2lumix-lab-analysis-venv/bin/python work/lumix-pipeline-analysis/verify_chroma_host.py --report /tmp/lumix-chroma-host.json
python3 work/lumix-pipeline-analysis/verify_chroma.py --host-params --report /tmp/lumix-chroma-host-chain.json
python3 work/lumix-pipeline-analysis/verify_sharp.py --report /tmp/lumix-sharp-pre.json
```

## 独立 GPU 与资源装载

见[当前独立实现报告](../../docs/research/lumix-independent-gpu-2026-10-31.md)。整幅 Bayer 已有实测，不等于完整 Lab JPG 通过。

```sh
python3 work/lumix-pipeline-analysis/verify_metal_demosaic.py --report /tmp/lumix-metal-bayer.json
python3 work/lumix-pipeline-analysis/verify_fullframe_bayer.py Samples/rw2/daylight/iso800.rw2 --report /tmp/lumix-fullframe.json
python3 work/lumix-pipeline-analysis/verify_sharp.py --full --independent-metal --report /tmp/lumix-metal-sharp.json
python3 work/lumix-pipeline-analysis/verify_style_chain.py --independent-metal --report /tmp/lumix-metal-style.json
/tmp/zf2lumix-lab-analysis-venv/bin/python work/lumix-pipeline-analysis/verify_psl_host.py --report /tmp/lumix-psl-host.json
/tmp/zf2lumix-lab-analysis-venv/bin/python work/lumix-pipeline-analysis/verify_tone_host.py --report /tmp/lumix-tone-host.json
```

## 手机导出与镜头校正（2026-11-01）

结果与范围见 [手机对照报告](../../docs/research/lumix-phone-reference-2026-11-01.md)。此脚本会读取指定用户照片，生成整图 PNG、对照预览和中间缓冲区（约数 GB）；输出使用独立目录。它不运行完整 Lab，格调数据从本机安装读取。

```sh
python3 work/lumix-pipeline-analysis/compare_lab_exports.py Samples/rw2/daylight/iso800.rw2 --standard /path/to/standard.JPG --natural /path/to/natural.JPG --output /tmp/lumix-phone --lens
python3 work/lumix-pipeline-analysis/compare_chart_patches.py --rendered /tmp/lumix-phone --standard /path/to/standard.JPG --natural /path/to/natural.JPG --report /tmp/lumix-chart.json
python3 work/lumix-pipeline-analysis/verify_lens.py --report /tmp/lumix-lens.json
/tmp/lumix-analysis-env/bin/python work/lumix-pipeline-analysis/verify_lens_host.py --report /tmp/lumix-lens-host.json
python3 -m unittest discover -s work/lumix-pipeline-analysis -p test_cube_lut.py
```

`metal_oracle.swift` 的库参数为 `-` 时不加载任何原厂 Metal 库，仅运行独立源码内核。`cube_lut.py` 是严格的 33³ 文件入口和独立双层 CPU 运算，还未接入 APP。

## 手机默认细节参数与降噪验证

手机参考的清晰度、降噪均为 50。`reference_detail.py` 负责 UI 数值映射，`verify_detail_host.py --report detail-host-verification.json` 在带 Unicorn 的 Python 环境运行；不覆盖格式专用 bypass。

`compare_lab_exports.py` 可添加 `--lens --sharpness 50`，结果见 `phone-sharp50-comparison.json`。省略 sharpness 时仍为 0，以便隔离颜色路径。

六段降噪源码为 `reference_nr.metal`。`verify_nr_first.py`、`verify_nr_prepare_chain.py`、`verify_nr_directional.py`、`verify_nr_chain.py` 均接受 `--report <JSON>`；需 Swift/Metal 及本机原厂库作为数值对照。完整链路报告为 `nr-chain-verification.json`。测试使用明确给定的参数，尚未恢复 UI 默认降噪 50 的完整参数装配；没有把这些参数设为产品默认值。


### 降噪宿主数值对照

`reference_nr_parameters.py` 提供 model-9 显式参数、高斯权重、第三/第四段独立缓冲、第二/第五段装配、固定正向颜色系数及最终差异阈值。以下验证脚本均接受 `--report <JSON>`，需带 Unicorn 的 Python 及本机指定 SHA 的框架：

- `verify_nr_parameters.py`：630 组 ×15字段。
- `verify_nr_directional_host.py`：96 组 ×2方向缓冲。
- `verify_nr_gaussian.py`：13 组、5,693 权重，限正 sigma。
- `verify_nr_remaining_buffers.py`：36 组 ×2缓冲。
- `verify_nr_gain_threshold.py`：3组正向系数、32组亮度编码、24组差异阈值。

`python3 verify_nr_chain.py --host-parameters --report nr-host-chain-verification.json` 接入上述已恢复参数，覆盖24条六段链，各段最大差0。逆变换系数和禁用 RPF 仍为显式输入；该模式不是手机默认显影，也未接入 APP。完整追踪边界见手机对照报告。


### 新建中性 RAW 默认链（后续）

`normal_raw_nr_buffers` 已恢复全分辨率 UI 到 NR 参数装配；UI50为亮度50/色度0，并保留非禁用的零级别RPF。`verify_nr_app_route.py`、`verify_nr_zero_rpf.py`、`verify_normal_nr_chain.py` 均接受 `--report`；前两者使用 Unicorn。`swift verify_nr_inverse.swift` 检查逆矩阵系数。旧 `--host-parameters` 的显式输入测试范围不变。

`reference_chroma.metal` 提供三段独立色差处理；`verify_chroma.py --host-params --independent-metal --report <JSON>` 与原厂比较。`verify_chroma_app_route.py` 核对新建记录强度192、半径5及中性HSL门控。

完整手机研究对照命令增加 `--lens --sharpness 50 --noise-reduction 50 --chroma`，当前结果见 `phone-chroma-nr50-comparison.json`。可选项仍显式开启，避免改变隔离测试。整图默认清理已被最后消费者使用的生成缓冲，保留源输入与最终图，缓解临时盘不足。所有这些仍是研究入口，不是已集成的APP后端；特殊分支及最终JPEG未验收。


`verify_lens.py --aberration --report <JSON>` 对照独立镜头色差内核；`verify_aberration_host.py --report <JSON>` 在 Unicorn 中核对元数据位移表。整图的 `--aberration` 需要 `--lens`，使用完整传感器尺寸作有效矩形回退；这条路径的对象初始化及最终位深仍需核查。结果与尚存差异见 `phone-aberration-comparison.json` 和手机对照报告。

## 可调用后端

研究实现已接入 [raw_developer](../converter/raw_developer/README.md)，提供NEF/RW2→照片格调→双LUT→JPG的API与CLI。2026-11-01真实NEF、重新打开转换RW2、低ISO双LUT及高ISO V-Log验证见 [手机对照报告](../../docs/research/lumix-phone-reference-2026-11-01.md)。研究脚本和生产模块目前分别保留，算法修改需同步并针对性核对；本目录历史阶段状态不代表生产接口仍缺失。
