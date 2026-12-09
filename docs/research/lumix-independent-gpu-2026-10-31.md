# 独立 GPU、整幅 Bayer 与资源装载验证

日期：2026-10-31。本轮推进可处理整幅输入的独立 GPU 实现；APP 显影功能和原厂 JPG 对照仍未完成。原厂二进制/IR 不进入仓库，仍仅从本机安装读取作数值对照。

## 独立 GPU 与整幅输入

- [reference_demosaic.metal](../../work/lumix-pipeline-analysis/reference_demosaic.metal) 实现 preProcess、firstProcess、secondProcess，接续独立 frontEnd。标量结构保持 14/6 字节布局；包含无符号越界夹取、方向误差、候选限幅和逆对数。
- [区域验证](../../work/lumix-pipeline-analysis/metal-demosaic-verification.json)：192 条链路（96 人工 + Samples 全部 16 张 RW2 的 96 区域链路），672 个阶段比较、412,896 个阶段像素，误差全部为 0。三个 32×32 区域/文件，裁剪开关 0/1；人工数据覆盖四种 Bayer 地址。
- [整幅验证](../../work/lumix-pipeline-analysis/fullframe-bayer-verification.json)：Samples/rw2/daylight/iso800.rw2 的 6008×4008，即 24,080,064 像素，四阶段全部字段一致。原厂与独立链路分别从同一个 LibRaw 解包输入连续运行。8 个 GPU 作业连同编译载入、文件读写约 6.23 秒，不能作为产品净显影耗时。clip=0；原片哈希未改变。
- 这证明完整传感器缓冲区上的 GPU 运算，不证明原厂熵解码、有效区裁切顺序、默认宿主设置或最终 JPG 等价。

## 锐化与格调 GPU

[reference_sharp.py](../../work/lumix-pipeline-analysis/reference_sharp.py) 和 [reference_sharp.metal](../../work/lumix-pipeline-analysis/reference_sharp.metal) 现含预处理及主阶段。主阶段使用邻域第二大/第二小残差限幅，再按 pixelMax/512、pixelMax×22/1024 两个阈值分段调整。整数除法向零取整，输出上限固定 4095，不能误把 pixelMax 当作输出上限。

[锐化验证](../../work/lumix-pipeline-analysis/metal-sharp-verification.json)：2,401 个原厂 + 2,401 个独立 GPU 作业，120,393 个比较像素；CPU 和独立 GPU 均误差 0。覆盖连续预处理输入、独立生成的全 int16 残差、标尺 1023/4095/65535、系数 −4/−1/0/0.1/0.5/1/2/4。研究范围不等于 UI 范围；锐化默认系数和触发状态未据此确认。

[reference_color.metal](../../work/lumix-pipeline-analysis/reference_color.metal) 实现显式中性 cnv2 与双 LUT。三维插值按 R→G→B 逐轴计算，不能以八点加权和替代浮点执行顺序：初次加权和实现曾产生 1 个 12 位差值并放大为 32 个最终码值；修正后[144 条连续链路](../../work/lumix-pipeline-analysis/metal-style-chain-verification.json)的独立 GPU 输出与原厂全部一致。CPU 参考最终最大差异仍为 1。此项覆盖 16 个 high 格调表、九种双 LUT 强度组合；不表示 Metal 的 tone、colorspace=2 或其他调整分支均已覆盖。

## 主程序资源装载

本机主程序 SHA256：`e1b32b1649202f030a8a3a256b3b3446d518b478acf1791b51fbea024c16066a`。

静态路径：`0x10004c6c4` 选择相机目录和格调资源名；`0x1004566e4` 调用选择器，基础曲线在 `0x100456774 → 0x10004bf44`，high/low 在 `0x1004567b8 / 0x100456804 → 0x10004c380`。后两包装最终使用 `0x10026b97c` 解析文件。基础资源优先查找 .tone，再回退 .bin；当前 S5M2 安装载荷为 .bin。

解析器确认头长 88 字节、kind 在 4、尺寸为 5–8 的小端 uint32、编码在 9、UTF-8 名称在 10–73。修正此前只读两字节尺寸/把名称读到 88 的参考解析器，并拒绝未审计的编码（当前文件均为 1，即 half）。

half 基础曲线逐项转 float；三维表顺序每三个 half 转成三个 float，再补 0 为第四项，没有通道交换或格点重排。`0x10026c614` 实现这一装配，`0x10026d028` 为 half 转换函数。

[verify_psl_host.py](../../work/lumix-pipeline-analysis/verify_psl_host.py) 实际执行这两个原厂指令路径；Swift 的唯一所有权检查返回 true，预先分配输出数组，文件 I/O/完整对象生命周期不模拟。[结果](../../work/lumix-pipeline-analysis/psl-host-verification.json)：63,488 个有限 half 位型（含正负零及次正规数）转 float 逐位一致；32 个三维文件、1,149,984 个 RGB 格点的补零装配逐字节一致。没有把安装资源复制进仓库。

## 低 ISO 预曲线

[reference_tone.py](../../work/lumix-pipeline-analysis/reference_tone.py) 按原厂规则先把 49 对 uint16 坐标分别除以 65535 并舍入 float32，再以 double 运算采样 i/2047，最后回写 float32。重复端点按 SetPoint 规则处理。

[verify_tone_host.py](../../work/lumix-pipeline-analysis/verify_tone_host.py) 执行 `0x1c3b54..0x1c3c14`，包括原厂 SetPoint 和 ConvertInternal，仅把构造函数替换为预分配点存储。[66 条曲线、135,168 个值逐字节一致](../../work/lumix-pipeline-analysis/tone-host-verification.json)。三个具名 S5M2 表各有 22 行（0–21）；target 22–25 的低 ISO 表访问范围需要进一步追踪，未越过具名表边界来伪造已验证支持。

## 实际原厂导出状态

2026-10-31 本轮再次通过原生应用入口尝试启动 LUMIX Lab，系统返回 Launch failed / Authentication error（NSPOSIXErrorDomain 80）；未取得界面或导出文件。用户说明电脑端功能受限，可以在手机导出。已请求 Samples/rw2/daylight/iso800.rw2 的 Standard / Natural 最高质量 JPG，保持拍摄白平衡、不加 LUT、不裁切、其他调整默认；2026-11-01 已收到两张手机导出并完成首轮整图对照，原厂参考图缺失的阻塞已解除；见 [手机对照与镜头恢复](lumix-phone-reference-2026-11-01.md)。

尚未完成：实际默认参数链、完整降噪、RAW 解包等价、有效区处理/方向与色彩配置、JPG 安全导出、APP 接入。上述已验证组件不能冒充完整交付。
