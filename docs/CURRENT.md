# 当前项目状态与维护边界

整理日期：2026-10-30。依据当前源码与仓库文档核实；本次只治理文档，没有重新运行转换、桌面界面或构建产物。

## 产品与实现

转换器版本常量为 1.0.1。产品行为和转换约束统一在 [转换器 README](../work/converter/README.md) 维护，面向使用者的操作说明在 [使用说明](../work/converter/使用说明.html)。全窗纸质登记页、毛玻璃背景、记录缩略图清单及详情预览已存在于源码，不再是早期仅限胶片区域的纸卡。

| 责任 | 当前代码 |
| --- | --- |
| 界面装配、队列/批次、后台转换与事件、关闭时安全停止 | `work/converter/app.py` |
| 胶片选中/滚动、缩略图、单步撤销移除 | `work/converter/filmstrip.py` |
| 记录/详情共用页面、纸面动作、玻璃背景与底层重绘 | `work/converter/batch_card.py` |
| 材质、LCD、旋钮、实体键与原生窗口装饰 | `retro_ui.py`、`camera_controls.py`、`window_chrome.py`（均在 `work/converter/`） |
| 校准/白平衡、裁切、编码调度、回读、原片哈希和安全发布 | `work/converter/converter.py` |
| RW2 元数据、裁切字段、预览与文件组装 | `work/converter/rw2.py`、`encode_pana8.cpp` |
| 系统工具和路径差异、诊断、平台打包 | `platform_support.py`、`diagnostics.py`、两个 `.spec`、`windows/`（均在 `work/converter/`） |

离线运行使用随附的 profiles/templates；`prepare_assets.py` 是依赖原始实验目录的一次性来源脚本，不是日常构建前置条件。校准研究脚本和数据仍留在 `work/mapping/`、`work/lab-round1/` 及 `work/`，因为脚本间和资产来源仍引用这些路径；不因归档文档移动它们。

## 关键决策与证据边界

- 采用既有颜色映射可推广的工作假设，不要求重新采样才使用工具，也不把假设写成实测结论。2026-10-16 的 Lab 结果仅覆盖四张 ISO800 STD 导出、相同显影设置；不能推广为所有 Photo Style、新光源或新元数据路径均通过。依据：[mapping 历史进度](archive/mapping-progress-2026-10-16-to-20.md)。
- RAW 裁切继续使用 125/126 缩放和偶数 Bayer 对齐，保留 6008×4008 编码外壳；Sensor*Border、Crop*、MakerNote 尺寸、JPEG 预览须一致。不能用伸缩方形图片来替代裁切。依据：`converter.crop_geometry`、`rw2.prepare_metadata` 与 [裁切历史记录](archive/converter-progress-2026-10-16-to-20.md)。
- 原片不修改；输出不覆盖同名文件，使用同文件系统临时文件和硬链接发布，校验原片哈希并执行两次全样本/裁切回读。不支持硬链接的输出盘不能满足当前发布方式。
- 本地使用交付不等于可公开分发；相机派生模板没有新授予的再分发许可。开源/发布前另行审查资产权利和依赖义务，保留 [声明与 licenses](../work/converter/THIRD_PARTY_NOTICES.md)。

## 未完成验证与已知限制

| 事项 | 现有证据及解除条件 |
| --- | --- |
| Windows x64 成品 | 现存源码、构建与验证脚本；仓库记录未证明 EXE 实机完成。需在 Windows 构建、启动并带真实 NEF 运行验证。详见 [WINDOWS.md](../work/converter/WINDOWS.md) |
| 新裁切在 LUMIX Lab 的渲染 | 历史 LibRaw/Adobe 裁切与像素校验记录在 `work/converter/crop-validation.json`、`adobe_verification.json`；当时 Lab 因认证错误无法启动。需 Lab 恢复后实际导入/渲染裁切输出 |
| 新 WB 推断、自动光源插值、元数据/默认镜头路径的 Lab 效果 | 本地检查不替代 Lab 验收；需对应路径实测后才能扩大兼容性声明。更多 Photo Style、新光源、细节/噪声仍属证据缺口，不自动启动新拟合工作 |
| 最新全窗登记页的原生鼠标验收 | 2026-10-20 记录有源码/包截图及键盘操作，但鼠标落在窗口外，未计按钮验收；2026-10-19 的真实收起点击仅覆盖当时版本。需交互验收时核对实际接收控件和画面 |
| 构建与正在运行的版本 | 历史 macOS 包、签名、链接和 40 项测试结果仅代表当次环境；当前磁盘包和运行进程未在此次检查。按后续任务风险决定是否重建/验证 |

## 读取与维护

默认从根入口、MEMORY、本文件及相关源码开始；按需读产品说明和经验。历史不批量载入。具体定位见 [归档说明](archive/README.md)。后续直接更新当前知识与开放事项；普通成功日志无需追加永久进度。此处未配置工具级全局搜索排除，检索时应显式限定当前文档与 `work/converter/` 源码，并排除其中的 `PROGRESS.md`、vendor、licenses、build、dist。
