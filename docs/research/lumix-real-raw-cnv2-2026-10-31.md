# 真实 RW2 区域对照与 cnv2Process 格调入口

日期：2026-10-31。接续[去马赛克研究](lumix-demosaic-state-2026-10-31.md)。完整后端仍未完成；本轮扩大到真实样片像素，并补齐格调入口中明确关闭其他调整的分支。

## 真实像素暴露的浮点边界

用户指定的 `Samples/rw2` 有日光/弱光各 8 张 RW2，ISO100–12800。使用 rawpy 0.27.1 / LibRaw 0.22.1 只读取原始 Bayer，没有调用默认显影。所有文件为 6008×4008 RGGB，LibRaw 报告有效裁切为 (4,4,6000,4000)。每张抽取左上、中央、右下三个 24×24 偶数起点区域，每个区域分别测试前端 clip=0/1。WB 比例从根标签及数字增益获得；GPU ob 显式为零。没有从源格调推断 clip，也没有验证实际宿主默认设置。

共 96 条链路、55,296 像素，原厂 384 个 kernel 作业。Python 首段此前在人工输入上完全一致，但在真实像素上出现相差 1 的对数量化结果。整个 Python 链路有 28 条超出原定 2 码值容差，最大误差 379；失败记录保留，**不放宽容差，也不把旧人工测试推广成完整等价**。

对原厂每一段的输入单独运行参考实现，得到：

| 比较方式 | 最大码值差 |
| --- | ---: |
| Python frontEnd vs 原厂 frontEnd | 1 |
| CPU preProcess，输入为原厂 frontEnd | 0 |
| CPU firstProcess，输入为原厂 preProcess | 1 |
| CPU secondProcess，输入为原厂 firstProcess | 0 |
| 独立 Metal frontEnd vs 原厂 frontEnd | 0 |
| 独立 Metal frontEnd + 三段 CPU vs 四段原厂 | 1 |

独立 [reference_frontend.metal](../../work/lumix-pipeline-analysis/reference_frontend.metal) 按已恢复公式重新编写，通过 `makeLibrary(source:)` 使用 fast math 编译，不加载原厂代码来计算该分支。96 个新增独立 kernel 作业与原厂首段逐像素一致。首段改为该实现后，完整独立链路通过预设容差。原厂仍只作对照标准。

证据支持“CPU/Metal 浮点执行差异在首段量化边界产生 1 码值变化，并由后续自适应重建放大”；尚未把原因进一步唯一定位到 log 近似、乘加融合或重排中的某一项，不能声称已复现 GPU 的 CPU 位级数学库。当前已验证的是这台 Apple M1 Pro 上的独立 Metal 首段路径，其他设备/编译器尚未验证。

[脚本](../../work/lumix-pipeline-analysis/verify_raw_patches.py)与[完整结果](../../work/lumix-pipeline-analysis/raw-patches-verification.json)记录文件 SHA256、位置、参数和逐段误差。结果中的 `passed=false` 指整个纯 Python 链路未通过；`independent_metal_front_cpu_chain_passed=true` 指独立 Metal 首段加 CPU 后续通过。所有原片读前/读后 SHA256 一致。

边界：两边共用 LibRaw 解包结果，不能证明原厂压缩解包等价。各区域作为独立小图处理，不是完整照片中同一位置的最终输出，尤其区域边界行为不等价于整幅图。未验证宿主真实裁切、全部像素、NEF 转换结果或 Lab 导出。

## cnv2Process 中性调整分支

新 [reference_cnv2.py](../../work/lumix-pipeline-analysis/reference_cnv2.py) 恢复以下步骤，参数显式提供：

1. 读取 uint16 BGR，转 RGB 并除以 pixelMaxVal。
2. 乘 R/B 增益并夹至 [0,1]；再乘 brightness 并再次夹至 [0,1]。
3. 若启用格调，运行已恢复的格调曲线与三维表。
4. 输出通道乘 4095，向零截断，写入 uint16 BGR。存储宽度为 16 位，但数值标尺是 12 位，不能直接当作 0–65535 传给下一段。
5. validYCC=1 时改写为 `((G-B) mod 65536) XOR 32768, G, ((G-R) mod 65536) XOR 32768`。这是专用带偏置差分布局，不是标准视频 YCbCr。

本实现明确将 shading=0、sat=naturalSat=1、HSL=分离色调=0；这些是受控测试条件，**并非已证明的 Lab 默认参数**。没有静默忽略用户调整参数的通用接口。完整矩阵、暗角、自然饱和度等分支仍待还原。

[验证](../../work/lumix-pipeline-analysis/verify_cnv2.py)覆盖 16 个格调的 low/high 表共 32 组，以及 3 组亮度/WB × 两种输出布局共 6 组；每组 256 像素，包括端点、单通道、随机输入、先放大再压暗和先减弱再增亮。共 38 组、9,728 像素，最大误差 0，预设容差为 1。[结果](../../work/lumix-pipeline-analysis/cnv2-verification.json)。tone=0、colorspace=0、vlogClip=4095；未扩大到所有这些参数分支，也未把真实 Bayer 和此内核串成实际 Lab 显影路径。

## 后续宿主入口

在固定框架哈希下，cnv2Process 字符串位于 0x37798b；引用分别在 0x267978、0x28036c，对应函数入口 0x2675b0（数组路径）与 0x27fd88（MTLBuffer 路径）。后者已找到三个直接调用点 0x2d54a4、0x2d7258、0x2d8db8。0x2d7258 调用前明确设置 x7=0，另外两处从栈中加载该参数，仍需结合完整参数装配确认分支语义，不能据单个寄存器推断最终输出设置。

下一步核实这些调用点传入的 brightness、WB、pixelMaxVal、validYCC 及矩阵，连通 12 位输出与后续处理；并继续解决 PSL1 宿主加载、低 ISO 曲线、解包对齐、完整照片及 JPG 对照。APP 集成与最终工作流仍未交付。

## 继续执行：参数装配、相对白平衡与格调/双 LUT 连续对照

### 原厂参数装配执行

新增 [verify_cnv2_host.py](../../work/lumix-pipeline-analysis/verify_cnv2_host.py) 在 Unicorn 中执行 `0x280904…0x280958`、`0x280988…0x2809b4` 两段原厂指令，64 组输入、每组 15 个字段均与 AIR 的偏移一致。[结果](../../work/lumix-pipeline-analysis/cnv2-host-verification.json)。

确认字段包括 brightness、R/B 增益、暗角系数/角度、naturalSat、tone/style 开关、vlogClip、colorspace、pixelMaxVal、HSL/分离色调开关、HSL 限值及 validYCC。pixelMaxVal 的整数转 float 外部辅助函数未执行，测试从转换后的寄存槽开始。饱和度和矩阵的构造器不在本次范围内。这证明参数装配而非完整宿主默认值。

### 相对白平衡分支

调用链已静态连接：`0x237c88 → 0x2d3d70 → 0x2d54a4 → 0x27fd88 → cnv2Process`。前两层将相应浮点槽传入最终 R/B 参数，没有在这些转发位置额外乘以拍摄时增益。

在 `0x237194…0x23719c`，对象 `+0x68` 标志是否等于 1 决定两个 WB 换算分支：

- 等于 1：调用 `0x1f9c64`，直接保留其输出；该函数和标志的完整语义未还原。
- 不等于 1：调用 `0x1f9984`，随后分别将两个输出除以对象 `+0x78/+0x80`，存入 `+0x31f0/+0x31e8` 临时槽；后续转换为 float 并传到 cnv2Process。对象 `+0x78/+0x80` 也是已追踪 RAW 前端读取的 as-shot R/B 字段。

因此对后一条分支，格调入口增益是目标/拍摄时的相对比值，目标等于拍摄时增益时为 1。不能重复套用完整 as-shot 增益。新增 `relative_wb_for_cnv2` 仅接收已求得的两对 R/B 增益，不代替 Kelvin/DBB 换算器，不自行决定分支。

原厂除法片段 `0x237260…0x23727c` 和 `0x2372ac…0x2372bc` 的 64 组受控输入已执行对照，包含目标与基准相同的 16 组。比较 double 商再转 float 的结果一致；后续 Swift 数值转换调用未运行，静态调用链不等于整个 Swift 管线已经执行。

### 格调 → 双 LUT 的量化接口

新增 [verify_style_chain.py](../../work/lumix-pipeline-analysis/verify_style_chain.py) 将原厂 cnv2Process 输出文件直接作为原厂 backendProcess48 输入，CPU 独立运行两段公式。显式令后段输入上限为 4095、输出上限为 65535，并在两段之间保留 uint16 中的 12 位整数，未跳过中间量化。

覆盖 16 个格调 high 表 × 两层各 0、0.37、1 的浓度组合，共 144 条链路、36,864 像素、160 个原厂 kernel 作业。两个人工 LUT 不可交换，第二表含负值/超 1 的结果以检验先混合后裁切。其他调整中性，前段输入为 0–16383 的人工 BGR。

[结果](../../work/lumix-pipeline-analysis/style-chain-verification.json)：中间 12 位输出误差 0；后段同输入误差最大 1；连续最终输出误差最大 1，未超过预设 3 码值容差。这个验证建立了所选两内核在受控条件下的数值接口，**不证明 Lab 宿主总是直接相连**；真实默认路由中的锐化/降噪、validYCC 及相关转换仍需继续追踪。也没有完成 RAW→格调→双 LUT→JPG 的完整照片验收。
