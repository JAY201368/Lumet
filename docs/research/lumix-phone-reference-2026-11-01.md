# 手机原厂 JPG 对照与镜头几何恢复

2026-11-01。用户提供 `iso800标准.JPG` 与 `iso800自然.JPG`，对应 `Samples/rw2/daylight/iso800.rw2`。本次已实际运行完整传感器的独立 GPU 链路，尚不是 APP 完整交付。

## 输入与设置

两张手机图均为 6000×4000，ISO800、1/320s、f/5.6、拍摄时间 2024:01:11 02:53:12，与 RW2 一致；Exif ColorSpace=1、Orientation=1。Software=Ver.2.2 是保留的相机字段，不能据此认定手机 Lab 版本。用户随后确认：清晰度和降噪均为默认 50，范围 0–100；按用户要求，不再将手机版本号作为前置条件。

RW2 SHA256 `f70000961947073e90332b6c04c5f2af5ee0615b23aaea36471cc9dbd07f2c1c`；标准 JPG `70071d00fa31d938f251ed3438e0b169c006c474c2a63ff22db2cfc9a152a208`；自然 JPG `9c812a876fdcb3827147d75937556e54efe335cd5700db05e552880a1b57e618`。

[整图脚本](../../work/lumix-pipeline-analysis/compare_lab_exports.py) 使用 LibRaw 解包、扣黑 512、独立 frontEnd/pre/first/second、high 格调表及独立中性 cnv2；前端 WB=588/256、353/256，相对 WB=1、brightness=1、pixelMax=16383、clip=0。不使用图片颜色拟合。当前格调数据仍从本机安装资源读取，算法独立不等于已消除资源依赖。

`metal_oracle.swift` 新增 `-` 参数模式：不载入原厂 metallib，只编译重写的 Metal 源码。两种格调共 6 个作业，加入镜头畸变为 8 个作业，均是独立内核。裁切来自 LibRaw 的 `crop_left_margin/crop_top_margin=4`、`crop_width/height=6000/4000`；不能误用此样片为 0 的 `left_margin/top_margin`。

## 差异定位

最初整图平均绝对差标准 35.83、自然 33.79（8 位码值）。可视比较发现明显径向几何差异。一次仅作诊断的特征匹配/三次多项式对齐使标准低频误差下降到约 0.85；这个拟合没有进入实现或最终指标。

随后恢复 RW2 镜头元数据驱动的校正，不依赖手机照片拟合。最终 [对照结果](../../work/lumix-pipeline-analysis/phone-lens-comparison.json)：

| 指标（8 位码值） | 标准 | 自然 |
| --- | ---: | ---: |
| 全尺寸平均绝对差 | 4.851 | 4.588 |
| 全尺寸 RMSE | 8.085 | 7.761 |
| 平滑后平均绝对差 | 0.847 | 0.841 |
| 平滑后绝对差 P95 | 2.634 | 2.498 |
| 24 色块内部均值的平均绝对通道差 | 0.656 | 0.601 |
| 24 色块内部均值的最大绝对通道差 | 1.594 | 1.402 |

平滑指标先以全尺寸 sigma=8 高斯平滑，再按面积降至 750×500；它隐藏高频细节，不能替代全尺寸验收。相位相关估计位移两轴均小于 0.02 全尺寸像素（低频诊断，非精确几何保证）。色块使用固定 50×50 ROI，位置与逐块 RGB 均值保存在 [色卡结果](../../work/lumix-pipeline-analysis/phone-chart-patches.json)，可由 `compare_chart_patches.py` 复现。

这支持当前标准/自然颜色路径及镜头几何选择；没有证明其他格调、光源、ISO、相机、镜头或手机版本均一致。全尺寸剩余差异仍需核查色差/降噪/锐化、色差校正、JPEG 量化与处理顺序，未归因为某一个已确定原因。

## 镜头算法及验证

`GetCorrectionInfo`（0x1bbc24）从 0x0119 的 32 字节块读取系数；`getLensParam`（0x1c25f8）把四个 int16 除以 32768。顺序为原始 short 索引 5、8、4、11。样片为 −1354、−1547、287、−87；索引 12 为 3606。

`getLensRate`（0x1c269c）以 double 生成半径 0、0.04、0.08… 的映射点：`mapped = r * (1 + g2*r² + g4*r⁴ + g6*r⁶) / (1+g0)`，纵坐标为 `(r-mapped)/mapped`，原点显式为 (0,0)。达到半径上界或非单调段时按原始计数停止；再以原厂 polyline 规则在 0..1 采样 101 点，回写 float32。乘加使用 double fma。

`lensDProcess` 按距中心的半径在线性表中插值，将位移系数加 1，反向映射源像素后做双线性取样。宿主片段 0x2bd9c4..0x2bd9f4 使用 `sqrt(cx²+cy²)` 作为半径标尺；本次中心取完整传感器宽高的一半，镜头校正后再裁切。没有把实际文件中的 DistortionN 擅自代替这一标尺。

- [独立源码](../../work/lumix-pipeline-analysis/reference_lens.py)、[Metal](../../work/lumix-pipeline-analysis/reference_lens.metal)。目前仅畸变，不含色差与暗角补偿。
- [宿主验证](../../work/lumix-pipeline-analysis/lens-host-verification.json)：20 组（4 个人工参数 + Samples 16 张实际参数）、2,020 个采样，逐字节一致。执行原始生成、SetPoint、ConvertInternal 指令；只用预分配存储替代 polyline 构造，不模拟文件读取。
- [GPU 验证](../../work/lumix-pipeline-analysis/lens-verification.json)：60 组、120 个作业、218,988 像素，最大差 0；覆盖五种尺寸、常量/渐变/随机场和四组参数。宿主当前测试 offset_y=0，不能推广成分条处理已验证。

这项校正仅用于原生 RW2 对照与新增显影研究，不修改现有 NEF→RW2 转换器的 neutral 镜头策略。

## 默认细节设置与六段降噪（2026-11-01）

用户确认手机导出的清晰度、降噪均为 50（范围 0–100）；版本号不作为继续工作的前置条件。独立 `reference_detail.py` 保留原始 float32 运算及四位小数舍入顺序：清晰度 50 → 0.5；降噪 50 → 50，50 以上的降噪值采用加倍斜率，100 → 150。`detail-host-verification.json` 覆盖 0..100、步长 0.1 的 1,001 个值，与原始 ARM 指令相符。格式专用 bypass 未计入这项验证。

`compare_lab_exports.py --lens --sharpness 50` 已接入独立锐化，12 个独立 GPU 作业、未加载原厂 Metal 库。结果见 [默认清晰度对照](../../work/lumix-pipeline-analysis/phone-sharp50-comparison.json)：

| 指标（8 位码值） | 标准 | 自然 |
| --- | ---: | ---: |
| 全尺寸平均绝对差 | 4.240 | 4.010 |
| 全尺寸 RMSE | 7.070 | 6.673 |
| 平滑后平均绝对差 | 0.791 | 0.791 |

这里尚未加入降噪，不能称为两项默认值均已复现。

`reference_nr.metal` 已独立实现六段降噪：颜色分解、局部平滑、高光低通、两个方向滤波阶段和最终重建。验证分层保存为 `nr-first-verification.json`、`nr-prepare-chain-verification.json`、`nr-directional-verification.json`、`nr-chain-verification.json`。最后一项为 192 条完整六段链路、2,496 个 GPU 作业、47,808 个输入像素，各阶段最大差均为 0；包含小图、随机、平滑、黑白输入及多组显式参数。方向滤波的横向停止条件使用本轮重试开始前的累计权重，不能改为上一次横向迭代的累计权重。

这些测试验证算法在显式参数下的数值行为，不验证手机默认值所选的实际参数。尚在恢复相机参数表到 GPU 参数的完整装配。已定位上游 `ReadPanaRaw::CalcNRParam`（0x0d540c）、`ReadPanaRawBase::CalcNRParam`（0x1c725c）、`internalCalcNRParam`（0x1c7c3c），Swift 调用点 0x1fb7f8；GPU 宿主入口为 0x2a3c48，调用点 0x2d5790 使用 pixelMax=4095。对象构造时的零值不代表运行时默认值，不能直接套入显影。参数计算与模型选择尚未端到端验证，不用测试参数替代它们。下述新增验证已补齐显式输入下的计算及部分宿主装配。

## LUT 文件入口及未完成项

新增 `cube_lut.py`：严格读取 33³ RGB、R-fastest 的 .cube，支持 TITLE、注释、BOM、DOMAIN_MIN/MAX，拒绝缺失/多余数据、非有限数值、非 33 网格、混合 1D 指令。按 R→G→B 三线性插值，每层分别按 0..1 强度混合并限幅；最多两层。`test_cube_lut.py` 的 4 项针对性测试通过，包含通道顺序、端点、非默认输入域、越界输出、两层混合及无效文件。这是独立文件入口与 CPU 处理能力，还未接入 APP 或宣称所有第三方方言都受支持。

仍未完成：特殊分支与更多输入的降噪/色差执行验证、更多格调入口、最终 JPEG/方向/色彩配置安全导出、后端产品接口及 APP 接入。保留完整目标，不能把当前研究脚本称为已完成后端。


## 降噪宿主参数与真实权重（2026-11-01 后续）

`reference_nr_parameters.py` 现已实现固定 model-9 的 15 个 pre-RPF 参数。`nr-parameter-curves.json` 保存 22 条小型标定曲线及来源；它们属于原厂标定数据，算法独立实现不等于资产再分发权已获确认。`nr-parameters-verification.json` 本次重跑 630 组显式输入，每组 15 字段，与原始曲线构造、插值和参数计算逐字节一致。覆盖 ISO50–51200、亮度/色度级别、随机降噪和分辨率因子；不证明 UI50 实际同时选用亮度50、色度50。

新增独立实现与验证：

| 部分 | 本次证据 | 范围 |
| --- | --- | --- |
| 正 sigma 高斯窗口及归一化权重 | `nr-gaussian-verification.json`：13 组、5,693 权重逐位一致 | 执行原始窗口选择、逐元素计算、求和及除法；替换 Swift 数组遍历，不覆盖 sigma≤0 回退 |
| 第二/第五段 GPU 参数 | `nr-remaining-buffers-verification.json`：36 组，每组两个缓冲逐字节一致 | 第二段初始 maximum=16383 随后被调用方值覆盖；实际路径为4095，不能保留初始常量 |
| 固定亮度系数 | `nr-gain-threshold-verification.json`：3 组入口 WB 输入，结果一致 | 原始叉积及归一化执行；系数约为 B=.359169、G=.507887、R=.132944，不是标准 YCbCr |
| 亮度编码与最终差异阈值 | 同报告：32 组亮度、24 组阈值逐位一致 | 保留 powf、float32 运算顺序；最终阈值包含 `(2×SizeAvgAbsDiffL+1)²` 窗口面积 |
| 相机参数接入六段 GPU 链 | `nr-host-chain-verification.json`：24 条链、312 作业、5,976 输入像素，各段最大差0 | 采用恢复的正向系数、高斯权重、不同方向参数及最终阈值；逆变换系数和 RPF 禁用仍是显式测试输入 |

第三、第四段的参数装配不是同一缓冲：第三段使用完整阈值及较短搜索范围，第四段阈值减半、中心权重改变、步长增大且重试最多一次。`nr-directional-host-verification.json` 的 96 组、每组两个缓冲已提供逐字节对照。原始 `.up` 舍入分支单独执行，Swift 舍入枚举分配不属于对照范围。

高斯窗口选择使用双精度逐步扩大半径，当下一项小于累计一维权重的 `1e-10` 时停止；二维指数系数先按 float32 计算，再以双精度求幂，最终按 float32 顺序累加并归一化。不能用固定3×3或常见3σ截断替代。

### 后续追踪入口（未闭合）

必须区分相似的显影方法，不能只凭相同参数名拼接调用链：通向 `0x237c88 → 0x2d3d70` 的上游参数调用是 **0x236ae8**，所属函数为 `0x23597c`；`0x23c45c` 是另一方法中的参数调用，尚未证明适用于这条路径。实际方法由 `0x1e3bb4` 调入。

在 `0x236ae8`，亮度来自本方法 w5（保存至 frame+0xde4），色度来自 w6（frame+0xde8），但受 w7 的布尔开关控制，关闭时设0（0x2361ec–0x236214）；RPF 来自栈参数（frame+0xd88），分辨率来自 frame+0xaa4。仍需连接 APP 编辑值到该公开方法的调用，以及确认逆矩阵、RPF 参数、启用条件。尚未把上述参数当成手机默认值，也未重新声明整图误差已下降。


## 默认降噪与独立色差处理整图闭合（后续）

前述“APP 参数路由、逆矩阵/RPF 未完成”已由以下证据部分更新。范围限新建 RAW 编辑记录、中性 HSL、全分辨率；格式专用 bypass、全部效果复位及异步对象生命周期没有完整模拟。

- `verify_nr_app_route.py` 执行新建记录、滑杆映射、保留字段、编辑记录装配及公开接口取参片段，5 个 UI 值通过。UI50 对应亮度50、色度0、RPF级别0、色度启用；不能把两个级别都设为50。
- RPF级别0不等于关闭：原始计算产生 T=.8、size=1、F/H=.2。`nr_zero_rpf_parameters` 恢复亮度编码、限制和整数比例；`nr-zero-rpf-verification.json` 的24组逐字节一致。全分辨率三尺度窗口为1/1/1。
- 逆变换使用固定矩阵，`verify_nr_inverse.swift` 通过系统 `simd_inverse` 检查取值位模式，得到 −2×B亮度系数、−2×R亮度系数。
- `normal_raw_nr_buffers` 组装正常分支的八个缓冲区。`normal-nr-chain-verification.json` 覆盖 ISO125/800/6400、UI10/50/100、随机及平滑输入，共18条链、216个原厂/独立作业、10,602输入像素，各阶段最大差0。

另定位到独立于 NR UI 的色差处理：新建编辑记录 +0x104 为192，+0x108 为半径5，+0x64 的绿色模糊 sigma为2；中性 HSL 数组使绿色模糊开关为0。APP 构造 `0x10049f050..0x10049f064`、保留 `0x10049f230`、回填 `0x1004a2284` 的受控执行见 `chroma-app-route-verification.json`。HSL 零值扫描与非零对照均通过；没有模拟 Swift 数组分配。

静态调用链补充：APP `0x100454420` 读取色差强度；框架包装保留参数，经 `0x235bd8` 写入 frame+0xd78，再于 `0x237b5c` 送入 cnv2 的 w7。`0x2d5164..0x2d5180` 在强度大于0时启用这条路径，同时让 cnv2 输出带32768偏置的差分数据。该步骤在六段 NR 之前；不能把普通 BGR 直接送入色差内核。

`reference_chroma.metal` 新增独立水平/垂直模糊及色差重建。`chroma-metal-verification.json` 覆盖小图、随机/平滑/边缘输入、不同权重和强度，含192/半径5；1,344原厂与1,344独立作业、76,608输入像素，最大差1，满足既定容差2。与先前 CPU 对照分开记录。

`compare_lab_exports.py --lens --sharpness 50 --noise-reduction 50 --chroma` 完成30个独立 GPU 作业，不加载原厂可执行库，仍读取已安装照片格调数据。没有对手机参考做颜色拟合或配准变形：

| 指标（8位码值） | 标准 | 自然 |
| --- | ---: | ---: |
| 仅接入 NR50 后整图 MAE | 3.266 | 3.043 |
| 再接入默认色差处理后整图 MAE | 2.184 | 2.133 |
| 再接入默认色差处理后 RMSE | 3.626 | 3.664 |
| 再接入默认色差处理后平滑 MAE | 0.678 | 0.633 |
| 再接入默认色差处理后绝对差 P95 | 6 | 6 |

报告为 `phone-nr50-comparison.json`、`phone-chroma-nr50-comparison.json`。原片哈希保持不变。细节差异尚存，不能宣称原厂一致或扩大到其他格调/ISO；镜头色差、暗角、JPEG量化与处理顺序仍需核查，产品接口和 APP 接入仍未完成。

首次整图运行因临时盘空间不足中断。`metal_oracle.swift --prune-intermediates` 在最后一个消费者完成后删除本次清单生成的中间文件，保留源输入及终端输出；默认对照模式不删除。已用共享输入的三作业分支检查生命周期，并在上述30作业整图运行中验证。仅删除自己生成的缓冲区，未清理用户素材。


## 镜头色差校正（继续核查）

样片的 root tag0x011b 为64字节，byte29=1，启用镜头色差。`inspect_raw_metadata.py` 现读取此标签；它与前述格调后色差降噪是不同处理。

`aberration_rates` 从该标签恢复两张1024项位移表，4个原始半径位于byte34/32/8/22；红通道位移在24/46/16/52，蓝通道在54/20/40/58。半径按有效矩形半对角线归一化，位移按 `signed_value / -1000 / radius` 转换，含原点共5个折线节点。表采样是 `i/1024`，GPU索引却用1023，两者不可擅自统一。

`verify_aberration_host.py` 对Samples16张RW2、两组显式有效尺寸及无效矩形回退分别执行原始参数运算/折线插值，96张表、98,304值逐字节一致；分配由预分配存储替代。S5M2型号匹配返回camera ID100，`GetActiveRect` 对此ID走不写入矩形的返回分支；无效矩形的计算回退已以6008×4008入口尺寸执行，但未模拟完整对象构造/TIFF读取生命周期。

`recoveredLensA` 独立实现红蓝分通道双线性采样、绿色保留及开关旁路。`verify_lens.py --aberration` 的120作业、218,988像素最大差0。宿主静态顺序：先绑定A管线（0x2bef70），其输出buffer1来自sp+0x670（0x2befd4）；随后D管线（0x2bf264）的输入buffer0取同一sp+0x670（0x2bf28c），因此A在D前。

整图命令增加 `--aberration`，保持其余设置不变，执行32个独立GPU作业。结果见 `phone-aberration-comparison.json`：标准/自然整图MAE为2.281/2.227，平滑MAE为0.653/0.615。**低频略改善但全尺寸差异略增加**，不能以此宣称细节一致，也不按参考图调参掩盖差异。完整导出中的镜头输入位深/最大值、有效矩形初始化及处理调用仍需核查；当前开关保持显式研究选项。JPEG、更多格调及APP集成目标不变。

## 可调用后端与 JPG 验证

本节更新此前“JPEG/产品接口未完成”的状态；GUI 控件和新应用整包仍未交付。`converter/raw_developer` 已提供 `Developer.render` / `render_file` 与命令行，支持16种格调、0–2层33³ cube、独立浓度、默认50清晰度/降噪及JPG。生产代码包含独立处理实现，不调用原厂可执行库，仍读取本机原厂资源。接口说明见 [后端 README](../../converter/raw_developer/README.md)。

亮度入口进一步核查：C++对象+3910的greenGain经0x1c1ec0..0x1c1ecc写入首个Double输出；Swift包装映射至对象+70，0x237a58读取后Double→Float，再于0x237a70..78乘UI亮度。`s5m2_cnv2_brightness` 使用float32乘法；`brightness-route-verification.json` 的15组受控指令对照通过。生产接口不再因greenGain不等于1而拒绝低ISO输入。

用户cube使用独立 `recoveredFileLUT`，每层具有独立domain和浓度，按顺序混合并裁剪。`file-lut-verification.json` 中真实解析的cube、非默认domain、随机和端点像素、6种浓度组合共3,162像素，与CPU最大差1。`phone-two-lut-workflow.json` 记录完整标准/自然双LUT链，测试表为人工暖色/对比变化，不是对用户照片的调色建议。

镜头入口改用14位标度后，`phone-backend14-comparison.json` 的标准/自然整图MAE为2.28484/2.22991，平滑差0.65756/0.61569。最终质量95 JPG对手机MAE约2.36137/2.32626、P95=7。生产接口的标准输出与研究链路最终JPG解码像素最大差0。没有按手机参考拟合颜色或配准。

实际交付验证输出位于 `outputs/raw-developer-check-2026-11-01/`：

- `neutral-fixed-report.json`：ISO800 NEF → 原有neutral转换 → 自然JPG，RAW回读24,080,064样本差异0，裁切通过。
- `reopened-neutral-report.json`：同一转换RW2再次显影，JPG解码像素最大差0；ICC创建时间字段不同导致文件哈希不同，不能把文件哈希断言失败误判为显影像素差异。
- `vlog-report.json`：原生ISO6400 V-Log导出通过，vlog_clip=3596。
- `lowiso-two-luts-report.json`：原生ISO100自然格调，源格调不触发低ISO预曲线（valid_tone_correct=0），叠加人工cube的0.37/0.63浓度，完成导出。上述三种实际输出均回读为6000×4000、orientation1且带ICC；没有对应手机低ISO或V-Log参考，不声称原厂一致。

真实NEF验收发现：既有neutral转换关闭畸变/暗角，但root tag0x11b仍保留模板色差开关。新后端原先直接读取该开关，会误套用模板镜头色差。修复限定在新后端：NEF入口强制关闭镜头校正；重新打开RW2时核对旁边JSON的converter、output_sha256、lens_policy，匹配neutral才禁用模板校正。过期/缺失/无效记录不触发推断；没有记录的转换RW2需显式禁用镜头校正。旧转换器及用户输入未修改。首次 `nef-workflow-report.json` 属于修复前证据，不是通过结果。

针对性 `test_raw_developer.py` 与 `test_jpeg_export.py` 共9项通过，覆盖有效neutral选项、内容哈希匹配/失配、非法输入、缺失格调、同名保护、方向/ICC及发布失败清理。生产Python与spec语法检查通过；未执行整包构建、GUI验收或无关全套测试。原厂细节等价、有效矩形生命周期和更广样片覆盖仍开放。
