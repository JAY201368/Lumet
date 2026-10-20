# 全窗登记页与毛玻璃叠放经验

日期：2026-10-20。关联长期记忆：[MEMORY.md](../../MEMORY.md)。

## Tk Canvas 的窗口层级命令

给 `InspectionCard` 加入兄弟控件 `GlassBackdrop` 后，需要把毛玻璃 Canvas 放到纸卡 Frame 下方。直接调用 `glass.lower(card)` 会进入 `tkinter.Canvas.lower()` 的 `tag_lower` 实现，而不是通用 Tk 窗口层级命令；测试中展开页面会抛出 `TclError: invalid boolean operator in tag search expression`。

有效写法是直接调用 Tk 的窗口命令：

```python
glass.tk.call('lower', glass._w, card._w)
```

它指定两个兄弟窗口的前后关系，不把 Frame 路径误当成 Canvas 标签表达式。完整桌面测试会触发记录页和详情页打开，能在实际启动界面前发现这类异常。

## 画面与输入验证

- macOS Python 3.12.11 / Tk 9.0 源码界面加载两张 NEF 后，冲印记录显示每张缩略图、状态及查看/定位动作；检片详情显示单张预览、源路径与状态。
- 原生按键打开记录、进入详情并以 Escape 收起；关闭后的截图显示胶片、滚动条和控制面板恢复。
- 本次 CUA 原生点击的 Tk 事件落在窗口外，`winfo_containing()` 返回空。点击标记与鼠标指针覆盖图不作为成功证据；故此次视觉操作由键盘完成，不记录为真实鼠标按钮验收。
- 截图背景先由 `ImageGrab` 采集，再做高斯模糊和暖灰混合；如果系统不允许抓屏则退回低对比度玻璃色。用户界面截图确认背景模糊层已显示。

当次自动测试为 40 项通过；PyInstaller 6.22.3 重建 arm64 `.app` 成功，深度严格签名校验通过。由打包程序路径启动并载入两张样片，截图确认记录页和详情页，Escape 后底层恢复。窗口坐标只记录为当次诊断证据，后续环境应重新确认。
