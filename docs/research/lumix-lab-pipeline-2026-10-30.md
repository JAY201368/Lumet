# LUMIX Lab 3.1.0 处理管线调查

日期：2026-10-30。对象：本机 `/Applications/LUMIX Lab.app`，版本 3.1.0 / build 3.1.0.15。

**状态：已定位核心框架与 S5M2 格调资源；原样加载失败，迁移未完成。没有可供 APP 调用的 RW2 → JPG 后端，也没有真实照片渲染通过的证据。** 本文不替代原需求，不将调查成果计作功能交付。

后续更新：[格调算法还原与原厂 GPU 对照](lumix-photo-style-reconstruction-2026-10-30.md)已解析 Metal 中间代码并完成 61 组人工像素比较，确认 Metal 库可在 macOS 独立执行。下文保留首次调查范围；其中“未尝试 Metal 加载”等描述不再代表最新进展。完整 RAW 后端仍未完成。

## 原需求与验收目标

在既有 NEF → S5M2-compatible RW2 后增加独立后端：读取 RW2、选择松下照片格调、选择一层或两层 33×33×33 `.cube` LUT、分别调节浓度、导出 JPG。照片格调必须参与 RAW 显影与后续 LUT 输入的匹配，不能用 LibRaw 默认 sRGB 输出冒充原厂 STD、V-Log 或其他格调。当前任务以后台能力为范围，未增加界面。

最终必须以实际 RW2 完成：不同格调的原厂参考对照；一层/两层 LUT 及各自 0%、中间值、100% 浓度；LUT 顺序与输入域；全幅与裁切、横竖方向；JPEG 尺寸、颜色空间及可读性；不改原片、不覆盖既有输出；错误与资源释放。以上均未执行，不能据符号存在声称已支持。

## 已核实事实

### 应用与平台

实际包在 `Wrapper/LUMIXLab.app`，不是原生 macOS 框架集合。Info.plist 的 `CFBundleSupportedPlatforms` 为 `iPhoneOS`；主程序与核心框架都是 ARM64、Mach-O `LC_BUILD_VERSION platform 2`（iOS）。相同 CPU 架构不代表可被 macOS Python 直接加载。

主程序存在 `LC_ENCRYPTION_INFO_64`，`cryptid=1`，本次看到的加密范围是偏移 954368 起的 4096 字节。不能把它说成整个应用不可分析。核心 `TECHOR_FilterKit.framework/TECHOR_FilterKit` 的 `cryptid=0`，导出符号可读。

### 核心框架

`Frameworks/TECHOR_FilterKit.framework` 包含动态库及 `default.metallib`，没有发现 `.h`、`.swiftinterface`、`.swiftmodule`、`.modulemap`。存在 Swift actor 管理层 `TECHOR_FilterMgr` / `FilterActor`、内部 `TECHOR_Filter`，以及 Objective-C 类 `ReadPanaRawWrapper`。

| 环节 | 实际导出接口或资源 | 证据边界 |
| --- | --- | --- |
| RAW 读取 | `readExifAndUnpack(index:binaryData:)` | 返回颜色地址、as-shot Kelvin/DBB、像素最大值、RAW 格调、颜色空间等；尚未用本项目 RW2 调用 |
| RAW/尺寸/裁切 | `ReadPanaRawWrapper` 的 `getRAW16…`、`getWidthHeight:height:`，管理层 `setValidRect…` | 存在入口；裁切与 Bayer 约定未验证 |
| 格调校正 | `getPhotStyleCorrectLUT(index:kelvin:lutLowerData:lutLowerSize:lutUpperData:lutUpperSize:)` | 参数包含 Kelvin；low/high 的确切定义不能仅凭文件名认定 |
| 格调生成 | `getPhotoStyleLUT(index:UsePanaPhotoStyle:lutLowerData:lutLowerSize:lutUpperData:lutUpperSize:)` | 返回 `photoStyleCorrectData`、`validToneCorrect`、`toneCorrectData`、`nVlogClip`、`fPhotoStyleChangeGain` |
| RAW/颜色处理 | `cnv2Metal` / `cnv2Metal16` | 同时接受曝光、白平衡、降噪、锐化、HSL、曲线、格调与双 LUT 参数 |
| LUT 1 | `cubeData: [Float]`、`cubeFact: Float` | 独立数据及浓度入口存在；数值范围、混合空间与内部顺序未实测 |
| LUT 2 | `cubeData2: [Float]`、`cubeFact2: Float`，另有 `cubeSize: Int32` | 同上；不能仅凭参数顺序认定执行顺序 |
| 格调送入渲染 | `bValidPhotoStyle`、`photoStyleGammaLUT`、`photoStyleCorrectData`、`validToneCorrect`、`toneCorrectData`、`vlogClip` | 说明独立格调资产本身不足以完整显影 |
| 释放 | `freeAllImageData(index:)` | 生命周期入口存在，未执行 |
| JPEG | 渲染方法返回 `Foundation.Data` 和状态文字 | 未定位并验证最终 JPEG 保存调用链；不能把返回 Data 等同于 JPEG |

框架 Metal 库可见 `cnvProcess`、`ApplyRGBLut` 等函数标记，以及像素/处理参数的反射字符串；它是已编译库，不是可直接迁移的 Metal 源码。本次未尝试加载 Metal 库，未还原具体算法或调用布局。

据接口可提出待验证的调用模型：读取 RW2 → 准备所选机型/格调资源及相关曲线 → 配置 RAW 渲染和双 LUT → 得到像素 → 颜色管理与 JPEG 编码。此模型是接口推断，不是已经追踪确认的原厂逐步调用链。

### S5M2 照片格调资产

`photoStyleLUT/S5M2/` 有 48 个 `.bin`：16 组，每组基础文件及 `_low` / `_high` 各一个。基础文件 4184 字节，low/high 文件 215710 字节，均以 ASCII `PSL1` 开头。

实际组名：`709like`、`cinelike_d2`、`cinelike_v2`、`flat`、`l_classicneo`、`l_monochrome`、`l_monochrome_d`、`l_monochrome_s`、`landscape`、`leica_monochrome`、`monochrome`、`natural`、`portrait`、`standard`、`vivid`、`vlog`。

可供后续格式研究的尺寸关系：4184 = 88 + 2048×2；215710 = 88 + 33³×3×2。这仅是结构线索，尚未确认头长、端序、归一化、通道顺序、插值或输入/输出域。不能直接按 Float 数组或普通 `.cube` 读取。

应用根目录另有 `identity_33.cube`、`STD_to_VLOG_2nd.cube` 及多种其他格调到 V-Log 的 cube。抽查前两者头部确有 `LUT_3D_SIZE 33`。`STD_to_VLOG` 是具方向含义的资源名，不等同于 RAW → STD 显影，也不能用它替代完整照片格调处理。

## 实测阻塞

以本机 Python 的 `ctypes.CDLL` 加载未修改的核心框架，系统实际报错：

```text
incompatible platform (have 'iOS', need 'macOS')
```

加载在调用 RAW 或 Metal 之前已经失败。框架依赖 Foundation、Metal、Swift 运行时等，并含弱链接的 Swift UIKit 依赖。只复制到项目、写 Python 包装或按 ARM64 链接不能解决这次失败。

没有在安装包里找到开发接口文件，Swift 异步函数的导出签名也不是可以直接交给 ctypes 调用的 C ABI。恢复参数语义、生命周期与运行宿主仍是必要工作。

本机存在 Xcode 与 iPhoneOS26.0 SDK；因此**不能归因为缺少 Xcode，也不能据本次失败断言所有跨进程/iOS 宿主方案均不可能**。本次未建立可运行的 iOS 辅助进程与 IPC、未测试签名及部署可行性、未修改二进制平台声明、未解密主程序。

解除直接迁移阻塞需要一条实际通过的执行路径：兼容 macOS 的核心框架及调用接口，或经验证可运行的兼容宿主和跨进程桥接。之后仍须恢复格调资源解释与调用约定，并完成上述真实照片验证。独立重实现也需要相同颜色行为的证据，不能擅自改成近似滤镜方案。

## 复现材料与本次验证

- [只读检查脚本](../../work/lumix-pipeline-analysis/inspect_bundle.py)：读取版本、平台/加密标记、框架接口文件、导出签名及 S5M2 资源清单/哈希。`--probe-load` 在子进程中进行原样动态加载；不修改或复制原厂程序和格调数据。
- [本机调查结果](../../work/lumix-pipeline-analysis/installed-3.1.0-report.json)：包含本次二进制 SHA-256、完整选定签名、48 个文件的元数据及原始加载错误。仅代表这一安装版本。

在仓库根目录运行：

```sh
python3 work/lumix-pipeline-analysis/inspect_bundle.py --probe-load
```

本次执行了 plist/资源清点、Mach-O 头和依赖检查、Swift 导出符号还原、Objective-C 方法元数据检查，以及原样动态加载探测（失败，符合上述阻塞）。没有运行原厂界面、照片渲染、JPG 导出或现有转换器全套测试。调查脚本成功生成报告不代表原厂加载或后端通过。
