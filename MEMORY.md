# Zf2Lumix 项目记忆索引

最近整理：2026-12-09。此处只保留导航和难以从代码直接恢复的约束；实现现状、预期行为、历史验证分别判断。

## 当前入口

- 公开使用与构建：[使用指南](docs/guide.md)；完整产品行为及转换约束：[转换器 README](converter/README.md)。
- 架构导航、当前状态及未完成事项：[CURRENT.md](docs/CURRENT.md)。
- 依赖许可和模板资产边界：[第三方声明](converter/THIRD_PARTY_NOTICES.md)。
- 预发布文件范围：`release/manifest.json`；导出工具：`tools/stage_release.py`。正式源码在 `converter/`，`work/converter` 为本地兼容链接。只导出清单文件；当前 Git 历史、原片与研究记录不在发布范围。NEF→RW2 所需 profiles 和清理后的 16 组模板已纳入，模板导出必须匹配清单中的 SHA-256；生成脚本同样调用 template_assets 清理。原创源码及项目拟合参数采用 MIT，第三方许可不变。JPG 显影的 NR 曲线、S5M2 格调表和低 ISO 校准 JSON 随本地整包提供，均排除在公开清单之外。

## 公开发布入口

- GitHub：`https://github.com/JAY201368/zf2lumix`；展示页：`https://jay201368.github.io/zf2lumix/`；公开版本 `v1.0.1`。
- 公开仓库本地 checkout 在 `outputs/github-release/`，由发布清单导出并新建历史。后续同步继续以清单为准；原研究工作区保留其本地历史。
- 公开 macOS 桌面包使用 `converter/Zf2Lumix-desktop.spec`。`Zf2Lumix.spec` 仍是包含本地显影后端资源的整包配置。展示、下载与本轮检查详情见 CURRENT 的 GitHub 发布段落。

## 必须保留的决策

- 公开 README、展示页、Release 说明与包内使用说明只介绍已实现功能和已有验证结果，删除 Windows 介绍及未完成事项措辞（2026-11-16 用户要求）。

- 用户已接受“颜色映射可推广”为工作假设，不代表已有跨场景实测证据；没有新需求或输入，不重启拟合。2026-12-09 起使用 v2 实测 ISO 800 矩阵，历史 400/1600 插值记录仅适用于 v1 校准。
- 桌面版固定 neutral 镜头策略，不套用模板畸变和暗角；命令行仍有 template 选项。
- 2026-12-09 起 `converter/app.py` 默认启动新版 Studio（`pywebview` + 暗房 WebGL2 前端，支持 NEF/RW2 文件/文件夹/拖放导入、16 种 S5M2 格调、双层 33³ LUT 实时预览与持久化库、曝光/白平衡微调、单张与批量同步、三种输出形态、清空/停止原地二次确认与完成当前张后安全停止）；旧红木胶片 Tk 界面保留在 `--legacy-tk` 入口。
- 旧 Tk 界面约束（仅适用于 `--legacy-tk`）：导入直接打开系统多文件窗口；空白胶片不触发导入；无暂停/中止按钮，关闭时完成当前照片再停止；待机文案保留 `At the Heart of the Image` 与相机像素图标。
- 源码、磁盘上的构建产物、正在运行的进程分别核实；历史的 `~/Applications` 链接与启动状态不能当作当前事实。用户已有导入批次时，不为更新包强制退出。

## 按主题读取经验

| 需要解决的问题 | 经验与适用边界 |
| --- | --- |
| macOS Tk 卡片逻辑隐藏但画面残留；原生点击落点偏差 | [检片卡片收起](docs/lessons/2026-10-19-inspection-card-dismissal.md)：Expose 底层重绘与输入证据；坐标只属于当次诊断 |
| Canvas 位图缩放、材质缓存、浅凹表面、LCD 字体与纸卡印签 | [材质绘制](docs/lessons/2026-10-20-material-rendering.md)：历史尺寸只作来源，改动须同步视觉、命中和焦点范围 |
| 全窗登记页、背景抓屏降级、Canvas 兄弟窗口层级 | [全窗登记页](docs/lessons/2026-10-20-full-window-inspection-register.md)：窗口层级用 Tk lower 命令，不能误用 Canvas.lower |

经验中的环境、测试数量、原生操作和包检查均为特定历史版本的证据，不计作本次通过。仅在有具体信息缺口时查 [历史归档](docs/archive/README.md)。
