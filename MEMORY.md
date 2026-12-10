# Zf2Lumix 项目记忆索引

最近整理：2026-12-10。此处只保留导航和难以从代码直接恢复的约束；实现现状、预期行为、历史验证分别判断。

## 当前入口

- 公开使用与构建：[使用指南](docs/guide.md)；完整产品行为及转换约束：[转换器 README](converter/README.md)。
- 架构导航、当前状态及未完成事项：[CURRENT.md](docs/CURRENT.md)。
- 依赖许可和模板资产边界：[第三方声明](converter/THIRD_PARTY_NOTICES.md)。
- 正式源码在 `converter/`。原创源码及项目拟合参数采用 MIT，第三方许可不变；NEF→RW2 所需 profiles 和清理后的 16 组模板随仓库提供（`template_assets.py` 负责清理模板私有字段）；JPG 显影的 NR 曲线、S5M2 格调表和低 ISO 校准 JSON 随本地 `converter/raw_developer/` 提供。
- 2026-12-10 已按用户要求移除 `release/manifest.json`、`tools/stage_release.py`、`tools/tests/test_stage_release.py` 与旧 `converter/Zf2Lumix-desktop.spec`；当前 macOS 整包构建统一使用 `converter/Zf2Lumix.spec`（含 `converter/hook-workflow.py` 覆盖第三方同名 PyInstaller hook）。

## 必须保留的决策

- 公开 README、展示页、Release 说明与包内使用说明只介绍已实现功能和已有验证结果，删除 Windows 介绍及未完成事项措辞（2026-11-16 用户要求）。

- 用户已接受“颜色映射可推广”为工作假设，不代表已有跨场景实测证据；没有新需求或输入，不重启拟合。2026-12-09 起使用 v2 实测 ISO 800 矩阵，历史 400/1600 插值记录仅适用于 v1 校准。
- 桌面版固定 neutral 镜头策略，不套用模板畸变和暗角；命令行仍有 template 选项。
- 2026-12-09 起 `converter/app.py` 启动新版 Studio（`pywebview` + 暗房 WebGL2 前端，支持 NEF/RW2 文件/文件夹/拖放导入、16 种 S5M2 格调、双层 33³ LUT 实时预览与持久化库、曝光/白平衡微调、单张与批量同步、三种输出形态、清空/停止原地二次确认与完成当前张后安全停止）；2026-12-10 已移除旧红木胶片 Tk 界面（`--legacy-tk`）及其源码与测试。
- 2026-12-10 已将跨品牌 RAW 转换与松下原厂管线显影彻底解耦为仓内三层架构：`lumix_raw_contract.py`（纯数据契约 `LumixRawFrame` 与共用纯函数）、`raw_converter/`（来源相机适配器 × 目标松下规格/RW2 容器/`Rw2TemplateProvider` 模板接口 × 插件化色彩映射策略，零依赖显影层；S5M2 目标规格与 16 组模板归属至 `converter/assets/targets/DC-S5M2/`）、`raw_developer/`（多松下机型注册表 + 纯松下 RW2/帧显影与预览，零依赖转换层）及 `workflow.py`（唯一组合编排层与 Studio 后端/前端接入点）；`converter.py` / `rw2.py` 保留薄兼容门面。
- 色彩映射按 `direct_pair` → `sensor_family_pair` → `pcs_matrix` 解析。相同来源相机可跨同一传感器族复用机型对标定。启用 PCS 的其余已注册组合通过各机型的 CIE XYZ 矩阵合成，审计区分双边实测、混合和 LibRaw/目标规格回退。
- 源码、磁盘上的构建产物、正在运行的进程分别核实；历史的 `~/Applications` 链接与启动状态不能当作当前事实。用户已有导入批次时，不为更新包强制退出。
