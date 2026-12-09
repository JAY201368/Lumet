# RAW/RGB 白平衡分流与格调后色差处理

日期：2026-10-31。接续[真实 RAW 与格调入口](lumix-real-raw-cnv2-2026-10-31.md)。本轮还原三个色差处理内核，仍不是完整显影后端或整图验收。

## 白平衡分支的进一步证据

在已追踪 RAW 读取包装函数 `0x1f7f68` 中，`0x1f8358` 向对象 `+0x68` 写 0；另一输入初始化函数 `0x1fe50c` 在 `0x1ffeb8` 写 1。[宿主验证脚本](../../work/lumix-pipeline-analysis/verify_cnv2_host.py)新增两个原厂写入片段执行检查，均通过；没有模拟完整读取/初始化函数。

结合先前的 `0x237194` 条件分支，沿这条 RAW 读取路径且没有额外属性修改时，进入普通 Kelvin→WB 再除以 as-shot R/B 的路径。不能将此结论推广至外部属性修改后的所有对象状态。

两个 Swift 包装器的调用目标已确认：

| 包装器 | C++ 接口 | 实际 WB 模型 |
| --- | --- | --- |
| 0x1f9984 | ReadPanaRaw::kelvin2WB → ReadPanaRawBase::kelvin2WB (0x1c28b4) | 对象 +0x2e90 的 IslZWBCalc |
| 0x1f9c64 | ReadPanaRaw::kelvin2WB4RGB → ReadPanaRawBase::kelvin2WB4RGB (0x1c2994) | 对象 +0x3928 的 IslZWBCalc；必要时调用 wbcalc4MovieInit |

两者最终调用同一个 `IslZWBCalc::Kelvin2WB`（0x5514c），但模型状态不同。RGB 模型初始化包含固定颜色矩阵、色温及 DBB 参数；普通模型还包含相机校准折线等状态。仅有 Kelvin 数值不能忽略模型状态而套用通用色温公式。当前尚未恢复完整模型初始化及 Kelvin/DBB 运算；本轮没有把外部色温公式当作替代。

## 已定位的后续路由

在固定框架哈希的 `0x2d3d70` 路径：

1. `0x2d54a4` 调用 cnv2Process 的宿主函数。
2. 可选 `0x2d5530 → 0x2889c0`，函数创建 yccBlurHProcess、yccBlurVProcess 和 yccCNRProcess。
3. 可选 `0x2d5790 → 0x2a3c48`，该函数进一步调用多个处理阶段，完整降噪算法及触发状态仍未恢复。
4. 可选 `0x2d59ac → 0x286aac`，创建 sharpPreProcess 和 sharpProcess。
5. `0x2d5cdc → 0x2af4b0 → 0x2a9918` 进入后段包装链。

步骤 3/4 的调用位置显式传入 4095。这与 cnv2Process 的 12 位输出标尺吻合，但尚不能证明所有预览、导出、开关组合走同一路由。上一轮格调直接接双 LUT 的对照仍只代表明确关闭其他调整的受控接口。

## 三个色差内核的独立实现

[reference_chroma.py](../../work/lumix-pipeline-analysis/reference_chroma.py) 使用显式参数；输入中的第 0/2 字段为带 32768 偏置的 G−B/G−R，第 1 字段为绿色。没有使用标准视频 YCbCr 矩阵。

- **水平模糊**：绿色可选择三点浮点权重，向零取整；色差启用时对 ±radius 区间求整数均值，关闭时保留。所有邻居使用有符号坐标贴边复制。
- **垂直模糊**：同样处理绿色和色差。色差强度为 0 时，同时执行 `B=G+32768-Cb`、`R=G+32768-Cr` 并夹到 uint16；强度大于 0 时仍输出带偏置差分数据，供后续处理。
- **色差恢复**：以中心色差两倍为初始总和，分别检查水平/垂直距离 step、2×step、3×step 的六对邻居。只有 `abs(pairCb−2*centerCb)+abs(pairCr−2*centerCr)<256` 才纳入均值。均值去偏置后，与另一输入缓冲区的原色差按 strength/256 混合。此处除以 256 是算术右移，负数向负无穷取整；最后从绿色减去色差并夹到 uint16，恢复 BGR。

同一参数结构的最后一个整数，在模糊内核中作为除数、在 CNR 内核中作为取样间距。后续宿主追踪已确认共用缓冲区，取样间距为 2×radius+1，详见下节；此前独立间距测试仅作为内核接口覆盖。

参考代码限制在已审计域：非负且归一化的绿色权重，模糊半径/取样间距 1–32，强度 0–256，模糊除数等于 2×radius+1；这不是已证明的原厂 UI 数值范围。

## 本轮验证及范围

[verify_chroma.py](../../work/lumix-pipeline-analysis/verify_chroma.py) 与[结果](../../work/lumix-pipeline-analysis/chroma-verification.json)：456 个原厂 GPU 作业、25,992 像素，全部整数输出误差 0。覆盖单像素、单行/单列、2×2、7×9、16×16，全 uint16 随机、常量、平滑变化、突变；模糊半径 1/2/4、绿色开关、强度 0/128/256，CNR 间距 1/2/4。这批测试绿色权重为 (0.25,0.5,0.25)；非二进制权重的新增验证见下节。

水平→垂直→CNR 的 GPU 输入来自前一段 GPU 输出，CPU 独立连续计算。第二区别输入以测试源图作为 original；这批测试证明内核参数接口与运算；后续静态追踪补充了宿主 original 输入的来源。

共享 Metal 验证器新增可选 `outputBufferIndex`，CNR 输出在 buffer 2；默认仍为 1。改动后重跑原来的格调/双 LUT 连续链路：144 组、36,864 像素，最大误差仍为 1。宿主定向测试仍通过 64 组装配、64 组相对白平衡及新增 2 个标志写入检查。

本轮没有重新读取 Samples、没有整图/JPG 验证，也没有修改 APP。完整宿主默认值、锐化/完整降噪算法、格调资源加载及 RAW/JPG 全流程仍未完成。

## 宿主权重及共享缓冲区（后续验证）

`0x2889c0` 的 `0x289558..0x289618` 以 float32 运算生成高斯权重：side=expf(−1/(2σ²))，total=(side+1)+side，三项为 side/total、1/total、side/total；操作顺序保留单精度舍入。构造函数 `0x28b654` 装配 28 字节的三个 float 和四个整数。

[verify_chroma_host.py](../../work/lumix-pipeline-analysis/verify_chroma_host.py) 执行原厂算术和构造片段，expf 使用系统函数，九个 σ、两个绿色开关、四种强度、四个半径，共 **288 组逐字节一致**。见[结果](../../work/lumix-pipeline-analysis/chroma-host-verification.json)。这没有恢复上游 UI 到 σ/半径/强度的映射；代码限制 σ=0.01–100、半径=1–15 是研究域。

静态追踪：`0x289b4c` 从 sp+0x9b0 建立参数缓冲区，`0x289b74` 保存到 x29−0xb8，`0x28a610..0x28a638` 将同一对象绑定 CNR buffer 3；所查区间没有中途修改。因此最后字段 2×radius+1 同时是模糊除数与 CNR 间距。`0x28a568..0x28a58c` 将初始输入 sp+0x7f0 绑定 CNR buffer 1。

`verify_chroma.py --host-params` 使用生成的完整参数，覆盖 σ=0.25/0.7/1.3/2，半径 1/2/4、对应实际间距 3/5/9，以及强度 0/128/256。**1,056 个 GPU 作业、60,192 像素，最大误差 1，低于测试前设定容差 2**；见[结果](../../work/lumix-pipeline-analysis/chroma-host-chain-verification.json)。每个案例包含独立配置编号，三个 GPU 阶段连续使用前段输出。此项是小尺寸人工数据对照，不是整图验收。

## 锐化预处理

新增 [reference_sharp.py](../../work/lumix-pipeline-analysis/reference_sharp.py) 的 sharp_preprocess：保存 BGR 原值，另存三路有符号 16 位残差。背景均值取 5×5 区域去掉四角和中心后的 20 点，残差为中心减去均值向下取整；残差按 16 位回绕保存。负坐标先转换 uint32 再夹取，因此顶部/左侧越界会取到另一端边界，与色差模糊的有符号贴边规则不同。

[verify_sharp.py](../../work/lumix-pipeline-analysis/verify_sharp.py) 的 **49 组、2,457 像素逐字段完全一致**，包含单像素、单行/列、小尺寸、12/16 位随机、黑白、渐变、跳变及脉冲输入；见[结果](../../work/lumix-pipeline-analysis/sharp-pre-verification.json)。仅验证 sharpPreProcess，最终 sharpProcess 的邻域限幅、增益与宿主开关仍未完成，不代表完整锐化已实现。
