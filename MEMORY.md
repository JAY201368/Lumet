# Zf2Lumix 项目记忆索引

最近整理：2026-10-30。此处只保留导航和难以从代码直接恢复的约束；实现现状、预期行为、历史验证分别判断。

## 当前入口

- 使用、构建、产品行为及转换约束：[转换器 README](work/converter/README.md)。
- 架构导航、当前状态及未完成事项：[CURRENT.md](docs/CURRENT.md)。
- 依赖许可和模板资产边界：[第三方声明](work/converter/THIRD_PARTY_NOTICES.md)。

## 必须保留的决策

- 用户已接受“颜色映射可推广”为工作假设，不代表已有跨场景实测证据；没有新需求或输入，不重启拟合。ISO800 保持已验证的 400/1600 插值。
- 桌面版固定 neutral 镜头策略，不套用模板畸变和暗角；命令行仍有 template 选项。
- 导入直接打开系统多文件窗口；空白胶片不触发导入。无暂停/中止按钮，关闭时完成当前照片再停止后续处理。
- 历史“不要标语”已被后续明确采用待机文案 `At the Heart of the Image` 和相机像素图标的决定局部替代，不应据旧记录删掉现有待机显示。来源见归档 converter 记录的 Interface refresh 与 Idle slogan 段落。
- 源码、磁盘上的构建产物、正在运行的进程分别核实；历史的 `~/Applications` 链接与启动状态不能当作当前事实。用户已有导入批次时，不为更新包强制退出。

## 按主题读取经验

| 需要解决的问题 | 经验与适用边界 |
| --- | --- |
| macOS Tk 卡片逻辑隐藏但画面残留；原生点击落点偏差 | [检片卡片收起](docs/lessons/2026-10-19-inspection-card-dismissal.md)：Expose 底层重绘与输入证据；坐标只属于当次诊断 |
| Canvas 位图缩放、材质缓存、浅凹表面、LCD 字体与纸卡印签 | [材质绘制](docs/lessons/2026-10-20-material-rendering.md)：历史尺寸只作来源，改动须同步视觉、命中和焦点范围 |
| 全窗登记页、背景抓屏降级、Canvas 兄弟窗口层级 | [全窗登记页](docs/lessons/2026-10-20-full-window-inspection-register.md)：窗口层级用 Tk lower 命令，不能误用 Canvas.lower |

经验中的环境、测试数量、原生操作和包检查均为特定历史版本的证据，不计作本次通过。仅在有具体信息缺口时查 [历史归档](docs/archive/README.md)。
