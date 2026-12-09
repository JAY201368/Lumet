# LUMIX Lab：S5M2 RAW 输入状态还原

日期：2026-10-30。延续 [格调运算还原](lumix-photo-style-reconstruction-2026-10-30.md)，本轮研究对象是格调运算前的宿主参数，不是完整 RAW 显影后端。APP 尚未接入新功能。

## 对象与可复现证据

本机 LUMIX Lab 3.1.0 / TECHOR_FilterKit，SHA256 `73eacb857a1c722226a1e1ff8c7c6af5b6535e4e64d0e363a1a6236a081fadc6`。下文地址均为该 Mach-O 的虚拟地址；换版本必须重新核实。`GetCameraID` 在 `0x1b9d7c` 将 DC-S5M2/DC-S5M2X 归为机型 100。

- [独立参考实现](../../work/lumix-pipeline-analysis/reference_raw_state.py)：颜色校正位置、格调编号映射、ISO 选择、白平衡输出、后续亮度处理。
- [原厂指令对照](../../work/lumix-pipeline-analysis/verify_raw_state.py)：Unicorn 2.1.4 执行本机原始 ARM64 指令片段，运行前核对框架哈希。未修改安装文件，也没有加载整个框架。
- [对照结果](../../work/lumix-pipeline-analysis/raw-state-verification.json)：16,100 组格调选择、1,932 组 WB 输出、10 组混合边界、16 组数字增益、2,016 组亮度处理，全部精确一致。
- [元数据读取脚本](../../work/lumix-pipeline-analysis/inspect_raw_metadata.py)及[三张样片记录](../../work/lumix-pipeline-analysis/raw-metadata-report.json)：只读指定字段，保存文件身份哈希，不保存像素或预览。

这些计数是受控状态下的指令对照，不是相同数量的实拍照片，也不是 Lab 导出一致性测试。虚拟 getter、文件读取、版本判断没有在指令对照中执行；输入由测试提供。混合函数的端点复制使用宿主 memcpy 替身。此前 61 组 GPU 对照未在本轮重复运行。

## 1. 初始化照片格调的 low/high 权重

`readExifAndUnpack` 在 `0x1c1f40` 调用 `GetCTempInfoForColorCorrection`。后者 `0x1bc01c` 读取根 IFD 的 `0x011c`，要求一个 SHORT。成功时直接使用该值 P；缺失/读取失败才由拍摄时 Kelvin 推算。

Kelvin 回退采用分段直线，节点为 `(3000,256)、(5000,512)、(6500,618)、(7500,725)`；区间外延长首尾直线，限制到 0…65535 后截断为整数。该转换目前是静态追踪，尚未独立执行其原厂指令。

`0x1c1fd8…0x1c2004` 初始化下界 L=256、上界 U=512、跨度 D=256。`internalGetPhotStyleCorrectLUT`（`0x1c3534`）的行为为：

- P≤256：直接复制 low；P≥512：直接复制 high。
- 中间：`(low*(512-P)+high*(P-256))/256`。
- 原对象的中间权重使用 uint16，但边界先判断，因此不能让超出范围后的整数回绕参与插值。

这里描述文件初次载入状态。后续用户显式修改 Kelvin 的路径可以更新 P，不能理解为 0x011c 永久压过用户白平衡。

## 2. 源照片格调与目标格调不是同一套编号

源 `PHOTO_STYLE` 的 2…27 依次映射到目标 `PANA_PHOTOSTYLE`：

```text
2,3,4,5,6,7,9,10,12,8,11,1,1,13,14,15,16,17,18,19,20,21,22,23,24,25
```

范围外映射到目标 1。映射位置 `0x1c1430…0x1c1458`，表 `0x346698`。例如源 17 对应目标 15（V-Log）；源 18/19 对应目标 16/17（Cinelike D2/V2）。不要把 UI 目标枚举直接当成拍摄时的源枚举。

机型 100 的 `GetPhotoStyleLUT` 选择规则：

| 源格调 | 实际 ISO → 预曲线名称 |
| --- | --- |
| 18、19、23 | 100→ISO50；125→ISO64；160→ISO80 |
| 其余源格调 | 50→ISO50；64→ISO64；80→ISO80 |

仅做精确匹配；未列出的 ISO 不使用这些预曲线，也不在它们之间插值。三张预曲线表地址分别为 `0x33bfc0、0x33d098、0x33e170`。静态追踪显示每个目标格调占 196 字节：49 个 uint16 x 与 49 个 uint16 y，除以 65535，再按分段直线生成 2048 点（i/2047）。曲线生成本身尚未纳入执行对照。

目标为 15（V-Log）时，clip：ISO320→3300、400→3400、500→3496，其他 ISO→3596；其他目标格调固定 4095。照片格调切换增益在该分支为 1.0。对照执行范围 `0x1c3630…0x1c3b50`，结束于预曲线生成之前。

## 3. RAW 白平衡与数字增益

`GetWhiteBalance2`（`0x1c01e0`）读取根 IFD 的 R/G/B 字段 `0x24/0x25/0x26`。RAW 版本达到 0320 后尝试数字增益 `0x18/0x19/0x1a`：非零增益使对应 level 变为 `trunc(level*gain/256)`；零增益保持原值。

验证的数字增益算术范围为 `0x1c03f0…0x1c045c`。参考代码拒绝乘积超出有符号 32 位范围，未尝试模拟溢出照片；这不影响本次真实样片的 256 增益。数字增益读失败和老版本的分支需要在实际元数据接入时保持区分。

机型 100 返回 `(R/G, B/G, baseGain=1.0, greenGain=G/256)`；以下条件额外令 greenGain 乘 0.98：

- 源 18/19：ISO<200。
- 源 17：ISO<640。
- 其他源（源 12 除外）：ISO<100。
- 源 12 不乘 0.98。

机型跳表 `0x3382d0` 的第 `100-42` 项落在 `0x1c0640`，其虚拟 ISO getter 后从 `0x1c0650` 开始对照，止于 `0x1c09b8`。这里得到的四个数还不是最终 shader 参数，也不是 Kelvin/DeltaBlackBody 换算结果。

## 4. 后续亮度和像素上限

`readExifAndUnpack` 机型跳表 `0x338354` 的第 `100-51` 项落在 `0x1c18e4`。源 18/19/23 且 ISO<200 时跳过此层调整；其他情况：

```text
factor = max((1/baseGain + 2)/3, 0.85)
greenGain *= factor
pixelMax = clamp(ceil(pixelMax*factor - 1e-10), 0, 65535)
```

常量 0.85 位于 `0x338298`，舍入偏移 1e-10 位于 `0x3b8fd8`。不是简单的“四舍五入”。原厂对照覆盖 `0x1c18f4…0x1c1b18`，包括非单位合成输入和边界上限。

**正常 S5M2 的上一步 baseGain=1，所以此层 factor=1。** 分支的存在不意味着这三张样片必然被额外改变亮度；非单位 gain 用于确认公式，不宣称是真实 S5M2 文件状态。

RAW 位深初始化所读上界常量 `0x2e3d88` 实际为 2147483647.0，不能凭猜测写成 65536。正常样片 14 位对应初始 16383；完整像素上限还要结合后续 RAW 路径。

## 5. 当前转换文件对接的实际影响

读取下列文件：

| 文件 | ISO | R/G/B level | 0x011c |
| --- | --- | --- | --- |
| daylight_ISO800_reference.rw2 | 800 | 588/256/353 | 1125 |
| daylight_ISO800_NEF_to_RW2.rw2 | 800 | 588/256/353 | 1125 |
| JAY_3989_S5M2.RW2 | 100 | 526/256/415 | 1125 |

三者都是 DC-S5M2、版本字节 0500、14 位、R/G/B 黑电平 512、数字增益 256。所查根目录没有 0x17；所查 EXIF IFD 没有 0xa001。后者不能直接推出原厂最终颜色空间状态，因为其 getter 可能有其他来源/默认规则。

依照已恢复的初始化规则，三者的 P=1125 均落入 high 端点，即使 WB level 不同也不自动改变初始权重。当前 `converter/rw2.py:prepare_metadata` 更新 WB 0x24/25/26，但保留模板 0x011c。此轮记录这个行为，不擅自“修正”转换器；改字段会改变原厂显影起点，须先厘清与现有校准的关系。

## 尚未打通的路径与下一落点

1. **RAW 解码到 frontEnd 的像素准备**：`IslInputBayerPanaRAW::Decode`（`0x92a94`）处理 CF2 元数据；`GetRAWData16`（`0x93288`）复制裁切后的 Bayer。已找到读取 OpticalBlack 的调用 `0x1c1398`，尚未证明具体在哪一步扣黑、缩放以及重排 Bayer。读取到 black=512 不等于可以直接在任意阶段减 512。
2. **frontEnd 宿主参数**：原厂 AIR 已显示 36 字节结构：偏移 0/4/8 为 `c_fEpsiron/c_fLogEpsion/c_fMulNum`，12/16 为 `asshot_wbr/asshot_wbb`，20 为 `bValidCLIP`，24/28/32 为 `maxValR/G/B`。按 Bayer RGGB 奇偶位置处理 R/B，启用时限制通道上限，再执行 `floor((log(value+epsilon)-logEpsilon)*mulNum+0.5)` 并夹到 uint16。仍需追踪宿主赋值、归一化和真正调用顺序。
3. **WB/色彩矩阵与资源准备**：Kelvin/DBB 校准、颜色空间 getter 的完整来源、PSL1 载荷装配/重排、ISO 预曲线完整生成、零亮度 tone 分支尚未全部执行验证。
4. **完整输出闭环**：真实 RW2 与 Lab 同设置导出对照、JPEG 色彩配置/元数据、后端接口和 APP 接入均未完成。已有规则不得包装成可交付显影模块。

下一步从 `readExifAndUnpack` 的 Swift 调用者继续连接 OpticalBlack 输出、frontEnd 参数及首次 GPU dispatch，并对小块 Bayer 输入做数值验证；保持最终照片格调、两层独立浓度 LUT 与 JPG 的完整目标。

## 后续证据更新

上述第 1/2 项中的条带扣黑位置、有效 Bayer 裁切和 frontEnd 参数已在 [RAW 前端报告](lumix-raw-frontend-2026-10-30.md) 中进一步确认并加入原厂对照；解码扣黑使用绿色通道值。GPU 裁剪所用 ob 引用输出的真实传递仍需核实，不能直接拿元数据标签值代替。
