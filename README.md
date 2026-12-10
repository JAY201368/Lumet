<div align="center">
  <img src="docs/assets/icon.png" width="72" height="72" alt="">
  <h1>Lumet</h1>
  <p>Nikon Zf 14-bit NEF → S5M2 兼容 RW2 → 16 种松下照片格调 &amp; 双层 33³ LUT → Metal 导出</p>
  <p>
    <a href="https://jay201368.github.io/zf2lumix/">展示页</a> ·
    <a href="docs/guide.md">使用与构建</a> ·
    <a href="docs/raw-development.md">显影后端</a> ·
    <a href="https://github.com/JAY201368/zf2lumix/releases">Releases</a>
  </p>
</div>

Lumet Studio 1.0.1 是 macOS Apple Silicon 上的离线 RAW 调色与导出工作台。它将已支持的非松下相机 RAW（当前内置 Nikon Zf NEF）转成松下兼容 RW2，也能直接读取原生松下 RW2（当前内置 DC-S5M2），在本机调色并导出全尺寸 JPEG。

> 展示素材使用 `docs/assets/studio-grading.png`（Studio 单图暗房，建议 2800×1800）和 `docs/assets/compare-original.png`（左侧 Studio 导出，右侧 LUMIX Lab 对照）。放入实图后，解除下方对应的 Markdown 注释，并按[素材说明](docs/guide.md#展示页素材)启用展示页图片。

<!-- ![Lumet Studio 单图暗房实机截图](docs/assets/studio-grading.png) -->
<!-- ![Lumet 与 LUMIX Lab 同源显影对照](docs/assets/compare-original.png) -->

## 完整管线

1. **NEF / RW2 输入。** 解包 Zf NEF、扣除黑电平，按 profiles 2.0.0 做 Bayer 色彩校准、高光滚降与中性镜头处理。原生 S5M2 RW2 直接进入显影。
2. **14 位线性显影。** 去马赛克后，对原生 RW2 在全传感器线性 RGB 上校正镜头色差与畸变。应用 ±3 EV 曝光及 S5M2 `IslZWBCalc` 白平衡，色温和色调沿用 LUMIX Lab 3.1.0 滑块映射。
3. **格调与细节。** 应用 16 种 S5M2 照片格调之一及对应色温混合和低 ISO 预曲线。Metal 在全尺寸执行色度降噪、六段亮度降噪和锐化，再依次混合 0–2 层独立浓度的 33³ `.cube` LUT。
4. **输出。** 截断至 8 位，按有效矩形裁切并物理旋转，编码为带 sRGB ICC 的 4:4:4 JPEG。NEF 也可单独保留为经回读校验的 S5M2 兼容 RW2。

| 模式 | Nikon Zf NEF 输出 | 原生 S5M2 RW2 |
| --- | --- | --- |
| 仅 JPG | `encode_pana8 --map` 将校准后的 Bayer 直接送入 Metal，仅写全尺寸 JPG。实测与 `RW2 + JPG` 的解码像素差为 0 | 导出 JPG |
| RW2 + JPG | RW2、JSON 转换审计和 JPG。显影失败时保留 RW2 与审计 | 复用现有 RW2，导出 JPG |
| 仅 RW2 | RW2 与 JSON 转换审计，供 LUMIX Lab 导入 | 保留现有 RW2，跳过转换 |

## 原厂效果还原准确性

| 测量 | 结果 | 条件 |
| --- | --- | --- |
| RAW Bayer 回读 | 每份全幅输出 24,080,064 个样本，差异为 0 | LibRaw 编码及组装回读。Studio 从 NEF 与其转换 RW2 取得的预览纹理逐字节一致 |
| ColorChecker · profiles 2.0.0 | 24 色块 ΔE00 中位数 0.175–0.331 | 日光 ISO 100/200/400/800/1600，暖光 ISO 100/400/800。标准、自然、鲜艳、人像格调 |
| 微反差 | 原生像素对照的 100.56%–100.86% | 四张明暗色卡实拍，归一化亮度拉普拉斯能量 |
| 原厂标准格调 | RGB MAE 1.450 / RMSE 2.083 | ISO 800，6000×4000，质量 95 sRGB JPEG，全幅对比 LUMIX Lab 手机导出 |
| 原厂自然格调 | RGB MAE 1.388 / RMSE 2.002 | 同上，自然格调 |
| 原生 RW2 预览镜头校正 | RGB MAE 33.150 → 4.135，校正后 RMSE 8.622 | 日光 ISO 800 标准格调，1536×1024 CPU 预览对比同尺寸手机 JPG |
| M1 Pro 显影与直通 | Metal 阶段 0.96 s，NEF 仅 JPG 全流程 1.98 s | 前者使用 `--prune-intermediates`，后者为日光 ISO 800、6000×4000 直通导出 |

ΔE00 来自校准色卡的拟合检查，颜色映射可推广到其他场景是工作假设。手机原厂全幅对照覆盖 ISO 800 的标准与自然样本。

## Lumet Studio 桌面工作台

- 用 WebGL2 实时预览曝光、白平衡、16 种 S5M2 照片格调及双层 LUT，预览与 Metal 导出共用色彩运算。可在单图调色、分屏原图对比和网格检片之间切换。
- 从文件、文件夹或 Finder 拖入照片。可以逐张微调、应用到选中或同步到全部，并撤销同步、移除或清空。
- 本机 33³ LUT 库支持校验、收藏和改名，可设默认照片格调，在检查器内悬停试色，并保存格调与 LUT 组合或全参数预设。
- 选择三种输出形态之一。停止导出、清空队列和删除库项目采用原地二次确认。停止后会完成正在处理的一张，再结束批次。

## 快速开始（源码与命令行）

[GitHub Releases](https://github.com/JAY201368/zf2lumix/releases) 提供 NEF → RW2 转换包。以下 Studio 和 JPEG 命令使用含本地显影资源的完整工作区。先准备 Python 3.12、可用的 `clang++` 和 Swift 工具链，依赖包含 `pywebview`。

从仓库根目录执行以下命令，将示例路径换成自己的文件和已有输出目录。

```sh
cd converter
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
clang++ -std=c++17 -O3 -pthread encode_pana8.cpp -o encode_pana8
python app.py
```

在同一个环境中可以直接批量转换 NEF。回到仓库根目录后，可用显影 CLI 导出自然格调 JPG。

```sh
python converter.py /path/to/photo.NEF -o /path/to/output
cd ..
PYTHONPATH=converter python3 -m workflow /path/to/photo.NEF \
  -o /path/to/output --output-mode jpg_only --style natural
```

## 支持范围与文件安全

| 项目 | 范围 |
| --- | --- |
| 输入 | Nikon Zf 12/14 位 RGGB NEF，Panasonic DC-S5M2 原生 14 位 RW2 |
| 有效像素 | 全幅 6000×4000，方形 4032×4032 居中裁至 4000×4000，DX 3968×2640 |
| 校准 | profiles 2.0.0，ISO 100–12800 的八档实测矩阵，每档有日光、暖光两组 |
| 文件安全 | 原片 SHA-256 校验。输出先在同一文件系统临时写入，再以硬链接原子发布。使用支持硬链接的磁盘，例如本地 APFS |
| 运行环境 | macOS Apple Silicon，处理过程离线，无需联网 |

## 文档与许可

- [使用与构建指南](docs/guide.md)
- [RAW 显影与导出文档](docs/raw-development.md)
- [MIT License](LICENSE)
- [第三方声明](converter/THIRD_PARTY_NOTICES.md)
