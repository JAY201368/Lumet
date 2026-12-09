# 照片格调算法还原：文件、CPU 逻辑与原厂 GPU 对照

2026-10-30，续 [首次管线调查](lumix-lab-pipeline-2026-10-30.md)。按用户确认的方向继续分析原厂实现，不改为近似滤镜。

**结论：已恢复并数值验证一部分格调/双 LUT 运算。未完成 RAW 显影后端。** 本次有真实 GPU 执行证据，且无需加载 iOS 动态框架；但输入是人工像素和显式配置的表格，不是经 Lab 主程序准备的 RAW 状态。

## 新证据：Metal 内核可独立运行

`TECHOR_FilterKit.framework/default.metallib` SHA-256 为 `916c60283df88dcf8c0047f1db32073c8ea28995f23c12ff40253d202c40170b`。

- 库内 38 个 bitcode wrapper 均可由 llvmlite 解析成 AIR/LLVM 中间代码，包括去马赛克、格调、降噪、锐化、双 LUT 等内核。
- `MTLDevice.makeLibrary(URL:)` 在本机 Apple M1 Pro 上成功加载未经修改的原厂 Metal 库。
- `cnvProcess`、`backendProcess48` 已成功创建计算管线并实际运行。
- 因此，首次调查的“iOS 动态框架不能直接加载”仍然成立，但**不能扩大为 Metal 计算代码不可运行**。原厂内核现在可以作为独立实现的数值对照工具。
- 这不代表完整 Swift 管理层、RAW 解包层或原厂 APP 已跑通，也不代表全部 38 个内核均已执行。

[IR 清单](../../work/lumix-pipeline-analysis/metal-ir-inventory.json)记录了模块位置、函数与哈希；[提取脚本](../../work/lumix-pipeline-analysis/extract_metal_ir.py)可重新生成。IR 原文只在临时目录分析，没有将原厂动态库、Metal 库或格调数据加入项目。

## PSL1 文件结构

对当前 S5M2 的全部 48 个文件建立了可用的读取模型：

| 字节偏移 | 当前观察 |
| --- | --- |
| 0–3 | `PSL1` |
| 4 | 基础曲线为 0；三维表为 1 |
| 5–6 | little-endian uint16，分别为 2048、33 |
| 7–9 | 当前文件为 `00 00 01`；字段语义未还原 |
| 10 起 | NUL 结尾的表名；确切名称字段边界和其余保留字段语义未还原 |
| 88 起 | little-endian IEEE binary16 值 |

基础曲线为 2048 个 half；三维表为 33³×3 个 half。全部 48 个文件的载荷均通过 half → Python 浮点 → half 的逐字节回写核对，长度匹配且无非有限值。该证据支持数据解码模型，**不等于已跟踪确认主程序的资源加载/重排逻辑**。

例如 Standard 曲线从 0 到 1；V-Log 曲线从 0.125 到约 0.878418。Standard low 三维表的值域约为 −0.068726 到 1.000977，不能在读文件时预先裁切。不得把这些归一化浮点表按 uint16/65535 处理。

GPU 接口中的三维表是 `float4`，前三个分量为 RGB；参考工具将文件三个分量扩展为四个，第四分量填 0。CPU 混表函数处理的也是 `size³×4` 个 float。

## 已恢复的格调运算

依据模块 17 `cnvProcess` 内的 `ApplyPhotoStyleLut`：

1. `bValidPhotoStyle != 1` 时直接返回输入。
2. `colorspace == 2` 有额外的分段通道交叉校正。整数 2 的实际色彩空间名称未从宿主代码确认，不擅自命名。参考实现包含这组公式，已在安全输入范围验证。
3. `validToneCorrect == 1` 时，先算 `Y = 0.299R + 0.587G + 0.114B`，采样 2048 点修正曲线，以 `Y_corrected / Y` 同比调整三个通道并裁切至 [0,1]。
4. 对 RGB 分别采样同一条 2048 点格调曲线：`p = x×2047`，`i = min(trunc(p), 2046)`，用 `p-i` 在第 i 和 i+1 点间线性插值，随后裁切至 [0,1]。
5. 对 33³ 格调表做**三线性插值**，不是四面体插值。位置 `p = RGB×32`，基点各轴最多为 31，索引为 `r + 33g + 1089b`，即 R 最快。先沿 R，再 G，再 B 插值。
6. 插值结果先限制到 [0,1]，再限制到 `vlogClip / 4095`。

`cnvProcess` 的调用位置也已确认：输入去马赛克像素乘亮度/白平衡、按 `pixelMaxVal` 归一化并裁切后，进入格调函数；随后还有矩阵、HSL、分离色调、对比度、其他曲线等处理。这说明不能把显示用 sRGB 图像不加区分地当作格调函数输入。

**边界**：tone 分支在纯黑处存在 `0/0`，IR 有 fast-math 标记；未确认宿主如何避免/处理它。参考实现明确拒绝该输入，验证排除该点，不把自己的黑点处理当成原厂行为。colorspace=2 的极端饱和输入可能离开曲线安全域，本次只验证输入映射到 [0.2,0.8] 的该分支。

## CPU 混合与 ISO 曲线

以下虚拟地址仅适用于首次报告哈希对应的框架：

- `0x1c33c0`：`GetPhotStyleCorrectLUT`。
- `0x1c3534`：`internalGetPhotStyleCorrectLUT`。
- `0x1c35f0`：`GetPhotoStyleLUT`。
- `0x15ff58`：`IslZCnvPolyLine::ConvertInternal`。

混表函数先检查两表尺寸及指针；读取对象中的当前位置 P、下界 L、上界 U、分母 D 和两个权重。P≤L 复制 low，P≥U 复制 high，其余逐 float 计算：

```text
result = (low × weightLow + high × weightHigh) / D
```

Kelvin 接口使用四个折线控制点 `(3000,256)、(5000,512)、(6500,618)、(7500,725)`；折线转换在端点之外线性外推，结果限制到 uint16 范围并截断，再写入位置和权重字段。控制点来自 `__TEXT:0x3383c8`，不是依据文件名猜测。**L/U/D 的元数据来源及默认状态尚未还原，不能直接把 3000K/7500K 当作 low/high 的锚点。** 本次数值测试使用显式 0、0.5、1 混表权重，未宣称验证了实际 Kelvin 映射。

另发现命名为 `preLUT_S5M2_ISO50/64/80` 的常量表。相关分支按格调索引取每项 196 字节：49 个 uint16 横坐标及 49 个 uint16 纵坐标，除以 65535，再将折线采样为 2048 点（输入 i/2047）。实际选择还依赖相机编号、ISO、原始/目标格调等分支。原厂也会按这些条件改变 `vlogClip`。尚未把机型编号映射与 RAW 元数据来源全部核对，不能声称已有 S5M2 所有 ISO 的完整选择器。

## 双 LUT 运算

依据模块 20 `backendProcess48`，两个 33³ 表同样采用 R 最快的三线性插值。层次明确为：

```text
x1 = saturate((1-a) × x0 + a × LUT1(x0))
x2 = saturate((1-b) × x1 + b × LUT2(x1))
```

每层只有浓度大于 0 才执行；第二层输入是第一层完成混合和裁切后的结果。保留表里的负值/超范围值，**先混合再裁切**。不应先裁切 LUT 结果再混合，也不应将两个 LUT 分别作用于原图再加权合成。

注意 `ApplyRGBLut` 这个函数名在相关模块里实际指分别处理 R/G/B 的一维曲线；用户三维 cube 的运算在 kernel 中展开。不能仅凭名字建立错误的调用图。完整宿主如何选择预览/导出内核仍需继续追踪。

## 原厂 GPU 对照结果

[参考实现](../../work/lumix-pipeline-analysis/reference_style.py)使用 Python 编写；[验证脚本](../../work/lumix-pipeline-analysis/verify_reference.py)生成固定随机种子和端点测试像素，[Swift 工具](../../work/lumix-pipeline-analysis/metal_oracle.swift)调用安装包内未经修改的内核。

| 覆盖 | 组数 | 比较像素数 | 最大输出码值误差 |
| --- | ---: | ---: | ---: |
| 16 种格调 × low/中间/high 表 | 48 | 12288 | 1 / 255 |
| 恒等基线、裁切、colorspace=2、tone 分支 | 4 | 1023 | 1 / 255 |
| 两个不交换的人工 LUT，各浓度 0、0.37、1 | 9 | 2304 | 1 / 65535 |

共 61 组、15615 个像素对照，均通过预设容差（格调 1、双 LUT 3 个输出码值）。误差包含 Python double / GPU float 与量化差异；不是逐位一致声明。[完整结果](../../work/lumix-pipeline-analysis/shader-verification.json)。

**证据范围必须保留**：CPU 与 GPU 使用相同的已解码/显式混合表；这证明参考运算接近原厂 shader，不证明资源解析与主程序准备过程相同，也不证明与 Lab 导出的照片相同。比较中其他可配置调整设为中性；tone 黑点排除；没有 RW2 解码、JPEG 或 UI 验收。

## 继续还原的明确入口

1. 主程序 PSL1 加载器：是否做反转、重排、额外归一化，格调枚举如何映射资源。
2. `ReadPanaRawBase::readExifAndUnpack` 与格调相关状态初始化：白平衡、P/L/U/D、相机编号、源格调、ISO 及 preLUT 选择。
3. RAW → 格调入口的黑电平、默认增益、颜色空间与去马赛克输出。已有 LibRaw 不能未经比较就替代该阶段。
4. 完整 RAW 路径中各 Metal 内核的宿主调度、矩阵/默认参数、预览与高位深导出的差别。
5. 同一 RW2 的 Lab 原厂导出对照及 JPEG 颜色管理、裁切、方向与保存行为。

当前研究代码不接入生产 APP、不提供假 RAW 渲染接口。完整目标保持不变；以上缺口仍是实现与验收所必需的工作。

## 后续 RAW 宿主参数证据

同日继续还原的 S5M2 初始化权重、ISO/V-Log 选择、数字增益、WB 和亮度处理见 [RAW 输入状态报告](lumix-raw-input-state-2026-10-30.md)。该报告缩小了本文的宿主参数缺口，但不代表 RAW 像素准备或完整输出已经完成。
