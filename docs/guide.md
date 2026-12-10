# Lumet Studio 使用与构建

Lumet 1.0.1 在 macOS Apple Silicon 上离线处理跨相机 RAW 转换与松下原厂管线显影（当前内置 Nikon Zf NEF 与 Panasonic DC-S5M2 RW2）。Studio 提供实时调色和三种导出模式。公开 [Releases](https://github.com/JAY201368/zf2lumix/releases) 提供转换包。完整 Studio 的源码运行与整包构建使用本地配套显影资源。

## 导入、检片与对比

- 在 Studio 导入照片或文件夹，也可把 Finder 中的文件拖入窗口。`⌘ O` 打开文件导入。队列和网格均支持多选。
- 在「单图调色」中缩放或平移照片。按住 `Space` 或 `\` 看原图，松开回到调色结果。开启「分屏对比」后，拖动分割线查看同一位置的调色前后效果。
- 切到「网格检片」可以按统一版式浏览批次和筛选状态。底部自动收起重复的缩略图带，保留队列状态与操作。

## 逐张调色与批量同步

1. 选定一张照片，在检查器选择 16 种 S5M2 照片格调之一。用曝光（−3 至 +3 EV）、色温和色调（各 −100 至 +100）调整底色。白平衡使用 S5M2 `IslZWBCalc` 和 LUMIX Lab 3.1.0 滑块映射。
2. 按需要启用 0–2 个 33³ `.cube` 槽位。每层浓度为 0–100%，按槽位顺序应用。格调按 LUT 的设计用途选择，也可在库中给 LUT 指定默认格调。
3. 在检查器的 LUT 菜单里悬停试色。移开指针或按 `Esc` 恢复当前配方，选中 LUT 后保存该搭配。库可导入单个文件或文件夹，逐文件报告校验失败，也可收藏、改名和移除条目。托管 LUT、预设和设置保存在 `~/Library/Application Support/Lumet/`（首次启动会自动迁移旧版 `Zf2Lumix` 目录的数据）。
4. 将当前调色保存为格调和 LUT 组合预设，或保存全参数预设。单张调整只作用于当前照片。用「应用到选中」或「同步到全部」复制配方，再用撤销同步恢复。队列移除和清空可用 `⌘ Z` 撤销。

WebGL2 实时预览与 Metal 导出使用同源的曝光、白平衡、格调与 LUT 运算。Studio 以 `RGBA16F` 保存线性 RAW 预览纹理，用 `1089×33 RGBA32F` 纹理手动执行 3D LUT 三线性采样。全尺寸去马赛克、六段亮度降噪和锐化由导出管线执行。格调标识符和各阶段顺序见 [RAW 显影与导出文档](raw-development.md)。

## 导出与停止

选择照片、已有输出目录和输出模式，再开始导出。

| 模式 | NEF 的输出 | 原生 RW2 的处理 |
| --- | --- | --- |
| 仅 JPG | 全尺寸 JPG。校准后的 Bayer 通过 `encode_pana8 --map` 直通显影，无中间 RW2 | 直接显影为 JPG |
| RW2 + JPG | 兼容 RW2、同名 JSON 转换审计、全尺寸 JPG。JPG 显影失败时保留前两项 | 复用输入 RW2，写入 JPG |
| 仅 RW2 | 兼容 RW2 和 JSON 转换审计。RW2 可用于 LUMIX Lab | 标为跳过，保留现有 RW2 |

JPG 使用 4:4:4 和 sRGB ICC，质量可设 1–100，默认 95。Studio 默认「仅 JPG」，重名时自动编号，也可以选择严格报错。完成后可在批次结果里查看失败照片和原因，或回到调色视图。

「清空」「停止导出」「删除 LUT／预设」都需要在原位置点第二次确认。首次点按后的确认状态在 3.5 秒后复位，也可按 `Esc` 取消。确认停止会先完成正在导出的一张，再结束批次。`Esc` 也可退出试色或关闭弹窗。

## 格式、裁切与文件安全

| 输入 | 像素与校正 |
| --- | --- |
| Nikon Zf 全幅 12/14 位 RGGB NEF | 6000×4000 有效像素 |
| Nikon Zf 1:1 NEF | 4032×4032 居中裁到 4000×4000 |
| Nikon Zf DX NEF | 3968×2640，保留有效像素 |
| Panasonic DC-S5M2 原生 14 位 RW2 | 按原生有效矩形输出，显影时默认按元数据校正镜头色差和畸变 |

NEF 转换保留逐像素 Bayer 对齐，裁切起点按偶数对齐。S5M2 兼容文件使用 6008×4008 编码外壳，传感器边界、裁切标签、MakerNote 尺寸和浏览预览共同描述有效矩形。LibRaw 对编码和最终组装结果回读，核对样本、裁切及白平衡。

Profiles 2.0.0 分别用日光和暖光色卡拟合 ISO 100、200、400、800、1600、3200、6400、12800 八个实测锚点。自动模式依据拍摄白平衡在两种光源之间混合，锚点之间按 log₂ ISO 插值。Studio 使用中性镜头策略，关闭模板的色差、畸变和暗角。重开转换 RW2 时，保留同名 JSON 审计可让显影按 SHA-256 识别中性策略。

原片保持原样，发布前核对 SHA-256。输出先在同一文件系统写入临时文件，回读核对后用硬链接原子发布。选用支持硬链接的输出磁盘，例如本地 APFS。保留转换审计时，将 RW2 和同名 JSON 一起移动或改名。

## 实测结果与适用范围

| 测量 | 结果与条件 |
| --- | --- |
| RAW 回读与预览 | 全幅转换每份回读 24,080,064 个样本，差异为 0。NEF 和对应 RW2 的 Studio 预览纹理逐字节一致 |
| ColorChecker 拟合 | profiles 2.0.0 的 24 色块 ΔE00 中位数 0.175–0.331。日光 ISO 100/200/400/800/1600，暖光 ISO 100/400/800，标准、自然、鲜艳、人像格调 |
| 微反差 | 四张明暗色卡实拍的归一化亮度拉普拉斯能量为原生像素对照的 100.56%–100.86% |
| Metal JPG 对比 LUMIX Lab 手机导出 | ISO 800、6000×4000、质量 95、sRGB。标准 RGB MAE 1.450 / RMSE 2.083，自然 RGB MAE 1.388 / RMSE 2.002 |
| 原生 RW2 镜头校正 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对比同尺寸手机 JPG。RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 |
| M1 Pro 转换与导出 | NEF 转 RW2、回读与发布，全幅 1.11–1.20 s，方形 0.82 s。日光 ISO 800 全幅 NEF 仅 JPG 1.98 s，RW2 + JPG 3.21 s，解码像素差异为 0 |
| M1 Pro Metal 中间输出 | `--prune-intermediates` 将 Metal 阶段从 7.18 s 降至 0.96 s、写入量从 4.67 GB 降至 144 MB，runner 峰值约 1.44 GiB。末级缓冲 SHA-256 一致，JPEG 解码像素差为 0 |

ΔE00 测的是校准色卡拟合。对任意场景沿用这套颜色映射是工作假设。手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。

## 从源码运行与构建

使用 macOS Apple Silicon、Python 3.12、`clang++` 和 Swift 工具链。依赖以 `converter/requirements.txt` 为准，其中包含 `pywebview`。完整工作区需有 S5M2 格调表、低 ISO 校准及降噪参数资源，范围见 [第三方声明](../converter/THIRD_PARTY_NOTICES.md)。

```sh
cd converter
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
python app.py
```

只转换 NEF 时可直接运行 `converter.py`。它接受单个文件、多个文件或目录，递归收集 NEF。`--profile` 可选 `auto`、`daylight`、`lowlight`。`--lens-policy` 默认 `neutral`，`template` 则保留模板镜头参数。

```sh
python converter.py /path/to/nef-folder -o /path/to/output
```

### 模块索引

以下路径相对于完整工作区的 `converter/`。

| 文件或目录 | 职责 |
| --- | --- |
| `app.py` | Studio 入口、`--cli`、`--develop` 与 `--self-test` |
| `studio_app.py` | pywebview / WKWebView 原生窗口、文件对话框、Finder 拖放 |
| `lumix_raw_contract.py` | 跨层共享纯数据契约（`LumixRawFrame`、裁切/镜头/EXIF 结构） |
| `raw_converter/` | 跨品牌 RAW 转换层（来源适配器、目标松下容器、插件化映射策略与注册表） |
| `raw_developer/` | 纯松下原厂显影与预览层（机型注册表、RW2 读取、Swift runner 与 Metal 显影） |
| `workflow.py` | 组合编排层（原生松下 RAW 与外部 RAW 的预览及三种导出形态） |
| `studio_server.py` | 带令牌的本地 HTTP/SSE、队列、撤销和逐张导出 |
| `studio_store.py` | LUT、预设和设置的本机存储 |
| `web/` | 单图、分屏、网格、WebGL2 预览和导出结果 |
| `converter.py` / `rw2.py` | 旧版 Zf→S5M2 兼容薄门面 |
| `encode_pana8.cpp` | 通用 Bayer 映射与 Pana8 多条带编码器 |
| `jpeg_export.py` | 裁切方向、ICC、JPEG 编码、校验与发布 |
| `template_assets.py` | 清理并验证兼容模板 |

### 测试与整包

继续在 `converter/` 和上面的虚拟环境中操作。完整 Studio 使用 `Lumet.spec`，在构建时编译 Swift/Metal runner，收录前端和本地显影资源。产物位于 `dist/Lumet.app`。

```sh
python -m unittest discover -s tests -v
python -m PyInstaller --clean --noconfirm Lumet.spec
dist/Lumet.app/Contents/MacOS/Lumet --self-test /tmp/lumet-self-test.json
open dist/Lumet.app
```

## 展示页素材

将采集的截图直接放入下表路径，然后在 `docs/showcase.js` 的对应 `VIEWS` 项将 `ready` 改为 `true`。Studio 截图建议使用 2800×1800，启用后可以点图放大。

| 路径 | 截图内容 |
| --- | --- |
| `docs/assets/studio-grading.png` | 加载 NEF，使用自然格调与双层 LUT 的单图暗房 |
| `docs/assets/studio-split.png` | 同一张照片的分屏原图对比和分割线 |
| `docs/assets/studio-grid.png` | 多张照片的网格检片与底部状态栏 |
| `docs/assets/studio-lut-library.png` | LUT 库列表、收藏与默认格调 |

对照照片使用同一 RAW、格调和裁切。在 `docs/assets/compare-original.png` 中等宽并排放置两张完整照片，左侧为 Lumet，右侧为 LUMIX Lab。把 `COMPARISON.ready` 改为 `true` 后，分割线按同一画面坐标对照两侧。如使用两张独立 PNG，保留上述主文件名作为 Lumet 单图，将 LUMIX Lab 单图存为 `docs/assets/compare-lumix.png`，同时启用 `COMPARISON.referenceReady`。
