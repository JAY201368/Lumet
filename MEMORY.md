# Zf2Lumix 项目记忆索引

最近整理：2026-12-10。此处只保留导航和难以从代码直接恢复的约束；实现现状、预期行为、历史验证分别判断。

## 当前入口

- 公开使用与构建：[使用指南](docs/guide.md)；完整产品行为及转换约束：[转换器 README](converter/README.md)。
- 架构导航、当前状态及未完成事项：[CURRENT.md](docs/CURRENT.md)。
- 依赖许可和模板资产边界：[第三方声明](converter/THIRD_PARTY_NOTICES.md)。
- 预发布文件范围：`release/manifest.json`；导出工具：`tools/stage_release.py`。正式源码在 `converter/`。只导出清单文件；当前 Git 历史与原片不在发布范围。NEF→RW2 所需 profiles 和清理后的 16 组模板已纳入，模板导出必须匹配清单中的 SHA-256；生成脚本同样调用 template_assets 清理。原创源码及项目拟合参数采用 MIT，第三方许可不变。JPG 显影的 NR 曲线、S5M2 格调表和低 ISO 校准 JSON 随本地整包提供，均排除在公开清单之外。

## 公开发布入口

- GitHub：`https://github.com/JAY201368/zf2lumix`；展示页：`https://jay201368.github.io/zf2lumix/`；公开版本 `v1.0.1`。
- 后续同步公开仓库继续以 `release/manifest.json` 和 `tools/stage_release.py` 为准，原工作区保留其本地 Git 历史。
- 公开 macOS 桌面包使用 `converter/Zf2Lumix-desktop.spec`。`Zf2Lumix.spec` 仍是包含本地显影后端资源的整包配置。展示、下载与本轮检查详情见 CURRENT 的 GitHub 发布段落。

## 必须保留的决策

- 公开 README、展示页、Release 说明与包内使用说明只介绍已实现功能和已有验证结果，删除 Windows 介绍及未完成事项措辞（2026-11-16 用户要求）。

- 用户已接受“颜色映射可推广”为工作假设，不代表已有跨场景实测证据；没有新需求或输入，不重启拟合。2026-12-09 起使用 v2 实测 ISO 800 矩阵，历史 400/1600 插值记录仅适用于 v1 校准。
- 桌面版固定 neutral 镜头策略，不套用模板畸变和暗角；命令行仍有 template 选项。
- 2026-12-09 起 `converter/app.py` 启动新版 Studio（`pywebview` + 暗房 WebGL2 前端，支持 NEF/RW2 文件/文件夹/拖放导入、16 种 S5M2 格调、双层 33³ LUT 实时预览与持久化库、曝光/白平衡微调、单张与批量同步、三种输出形态、清空/停止原地二次确认与完成当前张后安全停止）；2026-12-10 已移除旧红木胶片 Tk 界面（`--legacy-tk`）及其源码与测试。
- 源码、磁盘上的构建产物、正在运行的进程分别核实；历史的 `~/Applications` 链接与启动状态不能当作当前事实。用户已有导入批次时，不为更新包强制退出。
