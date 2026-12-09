# LUMIX Lab：扣黑、Bayer 裁切与 frontEnd

日期：2026-10-30。接续 [RAW 输入状态](lumix-raw-input-state-2026-10-30.md)。本轮连接了条带解码后的扣黑、Bayer 裁切和首个 GPU 核心的数学处理；尚未实现整条 RAW 解码/显影、JPG 导出或 APP 后端。

## 证据与范围

仍以本机 Lab 3.1.0 的 TECHOR_FilterKit 为研究对象，框架 SHA256 `73eacb857a1c722226a1e1ff8c7c6af5b6535e4e64d0e363a1a6236a081fadc6`；Metal 库 SHA256 `916c60283df88dcf8c0047f1db32073c8ea28995f23c12ff40253d202c40170b`。脚本执行前强制比对，两者变化均拒绝套用本轮地址。

- [参考实现](../../work/lumix-pipeline-analysis/reference_frontend.py)：统一扣黑、有效范围裁切、宿主参数及 frontEnd 运算。
- [验证脚本](../../work/lumix-pipeline-analysis/verify_frontend.py)：原始 ARM64 片段/函数与安装包中原厂 GPU 内核对照。
- [验证结果](../../work/lumix-pipeline-analysis/frontend-verification.json)：6 组宿主参数、6 个条带（1,536 像素）、24 组裁切、24 组 GPU（6,132 像素），全部通过；GPU 最大误差 0。

Unicorn 执行原始代码，未改安装包。宿主片段的外部 `logf` 调用由本机 libSystem 提供，未加载 iOS 框架。GPU 运行在 Apple M1 Pro。以上输入均为受控人工像素，不等于真实 RW2 解码或 Lab 导出验证；不覆盖其他 GPU 的 fast-math 舍入行为。GPU 脚本允许最多 1 个整数码值误差，本次实际为 0。

## 1. 条带拼接阶段统一扣绿色黑电平

`GetOpticalBlack`（`0x1badb0`）读取根 IFD `0x1c/0x1d/0x1e`，生成四个 SHORT：`R、G、G、B`（写入 `0x1baed8…0x1baef4`）。

`readExifAndUnpack` 在 `0x1c201c…0x1c2030` 取该数组第二项，作为 `IslInputBayerPanaRAW::Decode` 的第 4 个参数。`Decode` 将此参数保留在 x19，调用 `DecodeStrip` 后再把各条带放入完整 Bayer 平面：

```text
decoded_plane[y,x] = clamp(strip_pixel - optical_black_G, 0, 65535)
```

该循环在 `0x92e60…0x92eb0`；对所有 Bayer 位置使用同一 G 黑电平。不是逐位置减 R/G/B，也不是先白平衡再减黑。本轮以 16×16 条带放到 20×20 画布的 (2,2)，测试 black=0、1、255、512、1024、65535，并检查画布外圈未被改写。

这里的输入是 **DecodeStrip 的输出**。压缩码流到该输出之间可能还包含 CF2 逆映射，本轮没有把 LibRaw 的 raw_image 与它直接认定为等价。

## 2. GetRAWData16 保留 Bayer 位置

`GetRAWData16`（`0x93288…0x93330`）对有效输入只按行复制，没有再次扣黑、白平衡、缩放或通道交换。left/top 必须非负且为偶数，维持 Bayer 奇偶位置。上层调用点见 `0x1c2be0`；另有降采样路径调用 `GetRAWData16_step`（`0x1c2d48`），本轮没有验证降采样路径。

原函数的越界判断分支并不足以作为安全接口照搬。参考实现要求所有尺寸/范围有效，仅对有效输入作数值一致性声明；没有复制潜在越界行为。24 组原函数对照包含完整裁切、内部裁切、奇数宽高的小区域；奇数宽度可检查换行后 Bayer 位置是否仍按 x/y 计算。

## 3. frontEnd 的宿主参数已定位

通过 Mach-O `LC_FUNCTION_STARTS`、字符串 `frontEnd`（`0x377705`）及本地 Swift 类型信息定位函数范围 `0x2520f0…0x253ad8`。参数签名包含 img16、width/height、asshot_wbr/wbb、obR/G/B、三通道 SamplingMax、isoasa 和 bValidToneCorrect。调用点 `0x2c02d0`。

宿主在 `0x25262c…0x25277c` 构建 36 字节参数。前 24 字节经原始指令执行对照；后 12 字节的减法/转换由静态指令追踪得到。

| 偏移 | 内容 | 来源 |
| --- | --- | --- |
| 0 | epsilon | 固定 819.0，浮点位模式 0x444cc000 |
| 4 | logEpsilon | `logf(819)`；0x2e26f4 导入符号确认为 logf |
| 8 | mulNum | `4095 / (logf(17199)-logf(819))`，各步 float32 |
| 12/16 | wr/wb | 拍摄时白平衡 R/B 增益，直接写入 float32 |
| 20 | validClip | frontEndProc 的 bValidToneCorrect 参数，Int32 |
| 24/28/32 | maxValR/G/B | 对应 SamplingMax 减对应传入的 obR/G/B，然后转换 float32 |

参数缓冲装配位置 `0x252ebc`，长度 36。kernel ABI 的 buffer 0 为输入 UInt16、1 为输出 UInt16、2 为参数、3 为 uint2 宽高；RGGB 中的颜色位置通过行列奇偶确定。

前端运算的输入已经扣黑。每个位置：

```text
RGGB 左上 R：v = sample * wr
RGGB 右下 B：v = sample * wb
两个 G：v = sample
若 validClip == 1：v = min(v, 对应 maxVal)
output = clamp(floor((log(v+819)-logEpsilon)*mulNum+0.5), 0, 65535)
```

输出使用 UInt16 存储，但该对数标尺令 `v=16380` 对应约 4095；不能把它直接理解为归一化到 65535 的普通 RGB，更不能把已经显影到 sRGB 的图像送入这一段当成等价输入。即使超过 4095，kernel 也只是到 65535 才饱和。

GPU 对照覆盖无裁剪/开启裁剪、单位增益、两组三张样片中出现的 WB 比例、不等通道上限、black=0/512、16/15 宽度、黑附近与高值边界及固定种子随机像素。测试时 ob 和 SamplingMax 显式提供，未从文件字段静默推导未证实的状态。

## 4. 仍需核实的 ob 参数传递

已确认 **解码阶段** 的绿色扣黑值来自 OpticalBlack 数组。但 `readExifAndUnpack` 中 OpticalBlack 读取成功后，尚未找到把 R/G/B 分别写回其 obR/G/B 引用输出的指令；失败分支 `0x1c13c0…0x1c13e4` 则明确写 0。因此，不能直接假设 frontEndProc 最终收到的 obR/G/B 就是根目录里的三个标签值。

这一差异只涉及 GPU 通道上限的宿主参数来源，不否定已执行确认的条带扣黑规则。须继续追踪 Swift 对象字段初始值、readExif 调用及异步处理入口之间的赋值；在确认前，参考实现要求调用者显式提供 ob，不能用“合理默认”掩盖此缺口。bValidToneCorrect 是否开启也须从实际目标格调路径确认。

三张现有 RW2 的新增只读字段检查：0x0e/0x0f/0x10 均为 16383，黑电平标签均为 512。若传入 ob=512，则通道上限为 15871；若宿主保留 ob=0，则为 16383。当前不把任一种推断写成完整 Lab 实测结果。详见 [元数据报告](../../work/lumix-pipeline-analysis/raw-metadata-report.json)。

## 下一落点

继续追踪 ob 与 bValidToneCorrect 的真实调用状态，并恢复紧接 frontEnd 的 `preProcess`、`firstProcess`、`secondProcess` 去马赛克过程及输出色彩空间。前端已确认的对数数值范围会约束这些步骤；这些步骤完成后才能将输出接入已经恢复的照片格调和双 LUT 运算。真实 RAW 解码等价性、JPEG 色彩管理与 APP 接入仍保留为完整交付要求。

## 2026-10-31 状态追踪更新

[后续报告](lumix-demosaic-state-2026-10-31.md) 已确认滤镜对象 obR/G/B 初始为 0，并串联预曲线有效标志到 frontEnd 裁剪开关。新建对象沿已追踪读取路径保留零 ob；尚未穷尽外部动态属性修改。该报告也还原并验证了去马赛克末段 secondProcess，前置自适应插值仍未完成。
