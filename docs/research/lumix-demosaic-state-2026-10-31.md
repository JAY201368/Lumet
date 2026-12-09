# LUMIX Lab：裁剪状态与完整去马赛克参考链路

日期：2026-10-31。接续 [RAW 前端](lumix-raw-frontend-2026-10-30.md)。已打通追踪路径中的裁剪标志，确认对象初始黑电平状态，并独立还原三个去马赛克阶段。frontEnd → preProcess → firstProcess → secondProcess 已在人工 Bayer 上连续对照原厂 GPU；完整 RAW→JPG 后端未完成。本文更新取代早先“前置自适应插值未实现”的状态。

## 裁剪开关来自低 ISO 预曲线

仍适用于前述 SHA256 固定的 Lab 3.1.0 框架。`GetPhotoStyleLUT` 的 x7 为有效标志输出指针，保存到 x19（`0x1c3610`），初始写 0（`0x1c3650`）。实际生成完 2048 点预曲线后写 1（`0x1c3c0c…0x1c3c10`）。没有预曲线时跳过生成，保留 0。

Swift 包装在 `0x1fb464…0x1fb49c` 把这个输出写到滤镜对象 `+0xcc`（bValidToneCorrect）。RAW 处理入口 `0x1fc1e4…0x1fc260` 读取并传给 `0x2c013c`，后者在 `0x2c02b8…0x2c02d0` 传给 frontEndProc。frontEnd 参数偏移 20 接收该值，值为 1 才启用三通道最大值裁剪。

因此机型 100 的这条路径：

- 源格调 18/19/23：ISO100、125、160 启用预曲线及前端裁剪。
- 其他源格调：ISO50、64、80 启用。
- 其他 ISO：此选择分支不启用。

[reference_raw_state.py](../../work/lumix-pipeline-analysis/reference_raw_state.py) 新增 `valid_tone_correct` 字段。选择条件已有原厂选择片段对照，本轮串联后的字段传递为静态追踪；没有运行整个 Swift 对象或预曲线生成器。明确不把用户可选的任意调色曲线和这个内部标志混为一谈。

## GPU 参数 ob 与解码扣黑不同

滤镜初始化函数在 `0x1f67b8/0x1f67bc/0x1f67c0` 把对象 `+0xb0/+0xb4/+0xb8` 写为 0；`0x1f67d8` 将 `+0xcc` 写为 0。新增原厂初始化指令片段对照通过。

RAW 包装器 `0x1f8130/0x1f814c/0x1f8168` 将这三个字段的引用传入 readExifAndUnpack。已追踪的 C++ OpticalBlack 成功路径未回填这三个引用；失败路径则写零。之后 `0x1fc094…0x1fc110` 从同一对象字段读取参数，并在 `0x1fc238…0x1fc260` 传入处理入口。

可确认的范围：**新建对象、沿已追踪的读取/处理路径、无额外属性修改时，这三个 GPU ob 参数保留 0**。解码条带仍独立使用 RAW 元数据里的绿色黑电平扣黑。不能因为样片标签为 512 就再次把 512 自动作为 GPU ob。

类中存在 ob 属性 setter（写入位置 `0x1f4c00/0x1f4cd0/0x1f4da0`），尚未穷尽外部应用通过动态调用修改的情况。因此保留“受控路径”限定，参考 frontEnd 接口仍要求显式传参。当前三张样片采样上限为 16383；按上述零 ob 状态，启用裁剪时上限仍为 16383，而不是 15871。

## 去马赛克的数据阶段

原厂 AIR 显示：

| 阶段 | 输入 | 输出 | 当前还原范围 |
| --- | --- | --- | --- |
| frontEnd | 扣黑后的 Bayer uint16 | 对数标尺 Bayer uint16 | 独立公式及 GPU 对照完成 |
| preProcess | 对数 Bayer | 每像素 7×uint16，14 字节 | 独立实现及原厂 GPU 对照完成 |
| firstProcess | 14 字节中间像素 | Y:uint16、Cb:int16、Cr:int16，6 字节 | 独立实现及原厂 GPU 对照完成 |
| secondProcess | 6 字节 Y/Cb/Cr | B/G/R 各 uint16，6 字节 | 独立实现及原厂 GPU 对照完成 |

preProcess 的字段顺序为 `v、RG_R、RG_G、dRG、BG_B、BG_G、dBG`，用 `colorAdr XOR Bayer奇偶位置` 分派。它调用方向误差计算和水平/垂直插值，不能以普通双线性插值替代。

firstProcess 按位置调用 DemosaicR/B/GinR 等插值函数，对所得三个对数分量执行 `exp(value*mulNum+logEpsilon)-epsilon`。第一个分量加 0.5 后取 floor 并夹至 uint16；另两个分量分别先截断为 int，再减去第一个分量截断值，最后夹至 int16。上述运算已独立实现并对照。宿主函数 `0x255620` 在 `0x255a18…0x255a5c` 准备 epsilon=819、logEpsilon=logf(819)、mulNum=(logf(17199)−logf(819))/4095，各步为 float32；宿主参数目前为静态追踪，尚未指令模拟该初始化片段。

这里的 Y/Cb/Cr 名称来自结构字段，不是标准视频 YCbCr 编码。secondProcess 将 Y 原样写到 G；两项色差分别加回 Y 得到 B/R。

## secondProcess 的实际运算

[参考代码](../../work/lumix-pipeline-analysis/reference_demosaic.py) 独立实现如下行为。对 Cb/Cr 分别使用 3×3 权重，再除以 16、**向零截断**：

```text
1 2 0
2 5 2
1 2 1
```

权重并非对称高斯：右上角不参与，中心权重是 5。原厂 IR 的 `%96…%100` 明确使中心贡献 5 次；单点输入已验证每个位置的贡献。

邻居坐标先按 uint32 运算，再做无符号 clamp；因此 x=0 时的 x-1 变为 0xffffffff，最终选到 width-1，y 同理。右/下溢出正常夹到最后一列/行。复现保留这一非对称边界行为，不以通常的贴边复制替换。

```text
B = clamp(Y + filtered_Cb, 0, 65535)
G = Y
R = clamp(Y + filtered_Cr, 0, 65535)
```

参数 buffer 2 虽然要求 16 字节，但该 kernel 不读取其内容；不能将其参数名误当作该段还在执行对数逆变换。

## preProcess 方向选择

四点插值取偏移 −3、−1、+1、+3，令值为 a、b、c、d：

```text
clamp(trunc((4*(b+c) + trunc((c-a)/2) + trunc((d-b)/-2))/8), 0, 65535)
```

所有有符号除法向零截断。方向误差在 7×7 邻域内计算，权重是 `[1,2,3,4,3,2,1]` 的外积。每个位置计算相邻两点的水平/垂直绝对差，误差为 `min(65535, weighted_sum*16//256)`；中心和取样坐标都保留 uint32 溢出后夹边行为。只有垂直误差严格更小时选垂直，否则选水平。

## firstProcess 自适应重建

在 3×3 邻域分别寻找 RG/BG 最小误差，门限为 `333*min_error//256`。仅平均误差严格小于门限的颜色减绿色差值；无入选项时使用第一个严格最小误差项，全为 65535 哨兵时差值为零。依据 Bayer 位置保留本像素采样通道，重建另两通道。

普通邻域限幅使用八个相邻原始 v 的最小/最大值；红蓝位置的绿色限幅使用四个正交邻居，并在两侧各扩展一个最大最小差。这里越界邻居以待限幅值代替，**不同于方向判断和色差平滑的无符号夹边**。原 IR 另取两步远的邻域，但其对应修正被非负 spread 的零界限消去。

逆对数前，G 按 uint16 解释，B/R 的存储槽按 int16 解释。恢复线性后再量化成 `(G, B-G, R-G)`；参考代码拒绝超出已审计 int32 转换域的输入，未把任意 uint16 对数输入当作有效 RAW 范围。

## 本轮验证

[验证脚本](../../work/lumix-pipeline-analysis/verify_demosaic.py)与[结果](../../work/lumix-pipeline-analysis/demosaic-verification.json)：68 组、2,980 像素、8,940 个通道整数全部精确一致。包括 1×1、单行/单列、2×2、奇数宽高、16×16 随机场、正负常量、3×3 每个位置的正负单点输入、上下限饱和。

共享 [Metal 验证器](../../work/lumix-pipeline-analysis/metal_oracle.swift) 新增可选二维网格，省略时保留原有一维派发。修改后重新运行 RAW frontEnd 定向回归：24 组、6,132 像素仍误差 0；旧照片格调/双 LUT 全套未重跑。初始化指令片段、6 组宿主参数、条带扣黑及裁切检查也随该定向脚本通过，见更新的 [frontEnd 记录](../../work/lumix-pipeline-analysis/frontend-verification.json)。

新增对照结果：

| 范围 | 组数 | 像素数 | 最大码值误差 | 预设容差 |
| --- | ---: | ---: | ---: | ---: |
| preProcess 七字段 | 148 | 8,532 | 0 | 0 |
| firstProcess 三字段 | 148 | 8,532 | 1 | 2 |
| 四阶段连续 BGR 输出 | 12（48 个 GPU 作业） | 1,914 | 1 | 2 |

脚本与记录分别为 [preProcess](../../work/lumix-pipeline-analysis/verify_preprocess.py)、[其结果](../../work/lumix-pipeline-analysis/preprocess-verification.json)，[firstProcess](../../work/lumix-pipeline-analysis/verify_firstprocess.py)、[其结果](../../work/lumix-pipeline-analysis/firstprocess-verification.json)，[连续链路](../../work/lumix-pipeline-analysis/verify_bayer_chain.py)、[其结果](../../work/lumix-pipeline-analysis/bayer-chain-verification.json)。前两项覆盖全部四种 colorAdr、单行/单列、奇数尺寸、随机、条纹、常量与单点输入。连续链路使用 RGGB、9×7/16×16、随机/黑/渐变、裁剪开关两值，原厂每段读取上段原厂输出，CPU 独立串联。1 个码值差异不能据此归因于唯一浮点运算，也不构成逐位一致保证。

这些验证没有读取真实 RAW 像素，也没有把当前成果接入 APP。下一步是核实 cnv2Process 参数来源和格调入口，随后仍须完成真实解包/裁切链路、格调资源装配、真实 RAW 对照及 JPG 输出。

## 后续格调入口的静态证据

模块 5 `cnv2Process` 接收 BGR 三个 uint16，并重排为 RGB，除以参数第 15 字段 pixelMaxVal。它先乘暗角系数以及 R/B 增益并裁切到 [0,1]，再乘 brightness 并再次裁切，之后才按 bValidPhotoStyle 进入格调曲线/三维表。暗角系数在 shadingFact 为零时为 1。参数缓冲区为 352 字节，另有尺寸、格调曲线、格调三维表、tone 曲线缓冲区。

这是对原厂 AIR 的静态读取，尚未为该内核新增执行对照；不把前端已施加的 WB 与此处参数自动重复套用。两个增益阶段之间有裁切，不能无条件合并乘数。矩阵和其他调整位于后续代码，完整宿主默认参数及调用关系仍待核实。

## 真实样片扩展更正

后续 Samples 对照发现纯 Python 首段的 1 码值舍入差异可能被整链放大到 379，旧人工输入通过不能推广到真实照片。独立 Metal 首段已在 16 张样片的 96 条区域链路通过对照；范围、失败记录与后续格调入口见[真实 RAW 报告](lumix-real-raw-cnv2-2026-10-31.md)。
